"""Run one gate target on one source folder.

- The gate runs on a fresh copy of what git would commit, with a marker that the gate checks first (M06).
- Every check of the target runs and is reported; the target passes only when all pass (M08).
- A docker gate runs in the sandbox: no network except its services' internal network, a read-only root, and
  writable /tmp and /out (M12, M13). A host gate (none, mise, pixi, nix) runs on this machine with its prefix.
- A pass is cached under a key of every input: tree, dependencies, checks, env, the image's Dockerfile or pinned
  name, mush.lock and the gate code version. A gate with an unknown input (env none, or a host env without its lockfile) is never cached (M04).
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import tempfile
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path

from mush import sandbox
from mush.gates import LOCKFILES, PREFIX, Target, pins, source
from mush.sandbox import clean
from mush.sandbox.engine import LABEL, Engine, SandboxError
from mush.workspace import Workspace

VERSION = 1  # bump when the way a gate runs changes, so old cached passes no longer count
STALE = 97  # exit code of a gate that found the wrong marker
TAIL = 4000


class GateError(Exception):
    """The gate could not run (not: the gate ran and failed)."""


@dataclass
class CheckResult:
    command: str
    returncode: int | None
    seconds: float
    output: str  # the last part of stdout and stderr

    @property
    def passed(self) -> bool:
        return self.returncode == 0


@dataclass
class TargetResult:
    target: Target
    tree: str
    status: str  # passed | cached | failed | error
    checks: list[CheckResult] = field(default_factory=list)
    detail: str = ""
    key: str | None = None


@dataclass
class Dependency:
    name: str
    folder: Path | None  # a trail worktree, or None: use the locked commit
    tree: str = ""


def env_name(repo: str) -> str:
    return "MUSH_DEP_" + re.sub(r"[^A-Za-z0-9]", "_", repo).upper()


def cache_key(target: Target, tree: str, deps: dict[str, str], image_id: str | None, lock_text: str) -> str:
    data = {"version": VERSION, "repo": target.repo, "target": target.name, "gate": target.config(), "tree": tree,
            "deps": dict(sorted(deps.items())), "image": image_id, "lock": lock_text}
    return hashlib.sha256(json.dumps(data, sort_keys=True).encode()).hexdigest()


HUB = "hub:"  # image = "hub:<path>": a Dockerfile kept in the workspace, for a repo the team does not change
WORKSPACE_VAR = "MUSH_WORKSPACE"  # a host check gets the workspace root here, e.g. for a tool environment kept in it


def dockerfile(workspace: Workspace, target: Target, copy: Path) -> tuple[Path, Path] | None:
    """(Dockerfile, build context) of a docker gate, or None for a named image. A Dockerfile in the repo builds
    with the repo copy as its context; `hub:<path>` builds with the Dockerfile's own folder in the workspace."""
    if target.env != "docker" or not target.image:
        return None
    if target.image.startswith(HUB):
        path = workspace.root / target.image[len(HUB):]
        if not path.is_file():
            raise GateError(f"{target.image}: no such file in {workspace.root}")
        return path, path.parent
    path = copy / target.image
    return (path, copy) if path.is_file() else None


def services_file(workspace: Workspace, target: Target, copy: Path) -> Path | None:
    """The gate's compose file: in the repo copy, or `hub:<path>` in the workspace."""
    if not target.services:
        return None
    if target.services.startswith(HUB):
        path = workspace.root / target.services[len(HUB):]
        if not path.is_file():
            raise GateError(f"{target.services}: no such file in {workspace.root}")
        return path
    return copy / target.services


def _folder_digest(folder: Path) -> str:
    digest = hashlib.sha256()
    for path in sorted(p for p in folder.rglob("*") if p.is_file()):
        digest.update(path.relative_to(folder).as_posix().encode() + b"\0")
        digest.update(path.read_bytes().replace(b"\r\n", b"\n") + b"\0")
    return digest.hexdigest()


def image_input(workspace: Workspace, target: Target, copy: Path) -> str | None:
    """What decides a docker gate's image. Two builds of the same Dockerfile get different image ids, so the id
    is no cache input. The pin lint makes the Dockerfile's text (pinned FROM and installs) and its context decide
    the image: the repo tree (already in the key), or for a hub Dockerfile its whole folder; a named image is
    pinned by digest."""
    if target.env != "docker" or not target.image:
        return None
    found = dockerfile(workspace, target, copy)
    if found is None:
        return "image:" + target.image
    path, context = found
    text = hashlib.sha256(path.read_bytes().replace(b"\r\n", b"\n")).hexdigest()
    return "dockerfile:" + text + (f" context:{_folder_digest(context)}" if context != copy else "")


def services_input(workspace: Workspace, target: Target, copy: Path) -> str | None:
    """A hub compose file is outside the tested tree, so its folder is a cache input of its own."""
    if not target.services or not target.services.startswith(HUB):
        return None
    return "services:" + _folder_digest(services_file(workspace, target, copy).parent)


def cacheable(target: Target, copy: Path) -> bool:
    if target.env == "docker":
        return True
    lockfile = LOCKFILES.get(target.env)
    return lockfile is not None and (copy / lockfile).is_file()


def _cache_file(workspace: Workspace, key: str) -> Path:
    return workspace.state / "cache" / "gates" / f"{key}.json"


def _tail(text: str) -> str:
    return text if len(text) <= TAIL else "…" + text[-TAIL:]


def _image(workspace: Workspace, eng: Engine, target: Target, copy: Path) -> str:
    """Build the gate's Dockerfile (after the pin lint) or check its pinned image; returns the image id."""
    found = dockerfile(workspace, target, copy)
    if found is not None:
        path, context = found
        problems = pins.lint(path.read_text(encoding="utf-8-sig"))
        if problems:
            raise GateError(f"{target.image}: not pinned:\n" + "\n".join(f"  {p}" for p in problems))
        tag = f"localhost/mush-gate-{re.sub(r'[^a-z0-9]', '-', target.repo.lower())}-{target.name}:latest"
        eng.run("build", "--label", LABEL, "-f", str(path), "-t", tag, str(context), timeout=3600)
        clean.mark_used(tag)  # the image age rule of `mush clean` counts from the last use
        return eng.run("image", "inspect", "--format", "{{.Id}}", tag).stdout.strip()
    problem = pins.image_ref_error(str(target.image))
    if problem:
        raise GateError(problem)
    if eng.run("image", "inspect", str(target.image), check=False).returncode != 0:
        eng.run("pull", str(target.image), timeout=1800)
    return eng.run("image", "inspect", "--format", "{{.Id}}", str(target.image)).stdout.strip()


def build_image(workspace: Workspace, eng: Engine, target: Target, folder: Path) -> str:
    """The gate's image, outside a gate run. A Dockerfile in the repo builds from a clean copy, as in the gate."""
    if str(target.image).startswith(HUB) or not (folder / str(target.image)).is_file():
        return _image(workspace, eng, target, folder)
    with tempfile.TemporaryDirectory(prefix="mush-g-", ignore_cleanup_errors=True) as tmp:
        copy = Path(tmp).resolve() / "src"
        source.copy(folder, copy)
        return _image(workspace, eng, target, copy)


class _Services:
    """The gate's compose services on an internal network of their own; nothing else is reachable."""

    def __init__(self, eng: Engine, compose: Path, work: Path):
        self.eng, self.compose, self.work = eng, compose, work
        self.project = f"mush-gate-{uuid.uuid4().hex[:10]}"
        self.network = f"{self.project}-net"

    def start(self) -> str:
        self.eng.run("network", "create", "--internal", "--label", LABEL, *clean.owner_args(), self.network)
        override = self.work / "mush-services.yml"
        override.write_text(f"networks:\n  default:\n    name: {self.network}\n    external: true\n", encoding="utf-8")
        result = self.eng.run("compose", "-f", str(self.compose), "-f", str(override), "-p", self.project, "up", "-d",
                              "--wait", "--quiet-pull", timeout=900, check=False)
        if result.returncode != 0:
            raise GateError(f"services in {self.compose.name} did not start: {result.stderr.strip()[-1500:]}")
        return self.network

    def stop(self) -> None:
        override = self.work / "mush-services.yml"
        self.eng.run("compose", "-f", str(self.compose), "-f", str(override), "-p", self.project, "down", "-v",
                     "--remove-orphans", timeout=300, check=False)
        self.eng.run("network", "rm", self.network, check=False)


def _run_docker(eng: Engine, image: str, check: str, copy: Path, out: Path, nonce: str, env: dict[str, str],
                network: str | None, timeout: float) -> CheckResult:
    guard = (f'[ "$(cat /trail/{source.MARKER} 2>/dev/null)" = "{nonce}" ] || '
             f'{{ echo "mush: stale or missing sources in the gate" >&2; exit {STALE}; }}; ')
    result = sandbox.run(sandbox.Call(sandbox.Kind.GATE, ["sh", "-c", guard + check], image, trail=copy, output=out,
                                      services_network=network, env=env, timeout=timeout), eng)
    code = None if result.killed else result.returncode
    return CheckResult(check, code, result.seconds,
                       _tail(result.stdout + result.stderr + (f"\ntimed out after {timeout:.0f} s" if result.killed else "")))


def _run_host(target: Target, check: str, copy: Path, nonce: str, env: dict[str, str], timeout: float) -> CheckResult:
    marker = copy / source.MARKER
    if not marker.is_file() or marker.read_text(encoding="utf-8") != nonce:
        return CheckResult(check, STALE, 0.0, "mush: stale or missing sources in the gate")
    prefix = PREFIX[target.env]
    if prefix and shutil.which(prefix[0]) is None:
        raise GateError(f"{prefix[0]} not found: env = \"{target.env}\" needs it on this machine")
    started = time.monotonic()
    command = subprocess.list2cmdline(prefix) + " " + check if prefix else check
    try:
        result = subprocess.run(command, shell=True, cwd=copy, env={**os.environ, **env}, capture_output=True,
                                text=True, encoding="utf-8", errors="replace", timeout=timeout)
        code, output = result.returncode, result.stdout + result.stderr
    except subprocess.TimeoutExpired as error:
        code, output = None, f"{error.stdout or ''}{error.stderr or ''}\ntimed out after {timeout:.0f} s"
    return CheckResult(check, code, round(time.monotonic() - started, 1), _tail(str(output)))


def run(workspace: Workspace, target: Target, folder: Path, deps: list[Dependency], lock_text: str,
        eng: Engine | None, timeout: float = 3600, use_cache: bool = True) -> TargetResult:
    """Run every check of one target on a fresh copy of folder."""
    from mush.gates import lock  # lock imports gates; keep the cycle lazy

    tree = source.tree(folder)
    # short: Windows path limits (M34). A file that Windows still holds just after the container ends must not fail
    # the gate when the copy is deleted ("[WinError 145] The directory is not empty" in the flows eval): it stays
    # in %TEMP% instead
    with tempfile.TemporaryDirectory(prefix="mush-g-", ignore_cleanup_errors=True) as tmp:
        # The long form: on Windows %TEMP% can be a short 8.3 path (C:\Users\ABCDEF~1\...), and some tools (vite,
        # vitest) then fail to find files below a working folder given in that form.
        work = Path(tmp).resolve()
        copy, out = work / "src", work / "out"
        out.mkdir()
        try:
            nonce = source.copy(folder, copy)
            dep_trees, env = {}, {}
            for dep in deps:
                place = copy / source.DEPS / dep.name
                if dep.folder is not None:
                    source.copy(dep.folder, place)
                    (place / source.MARKER).unlink()
                    dep_trees[dep.name] = source.tree(dep.folder)
                else:
                    dep_trees[dep.name] = lock.dependency(workspace, dep.name, place)
                inside = f"/trail/{source.DEPS}/{dep.name}" if target.env == "docker" else str(place)
                env[env_name(dep.name)] = inside
            env.update(source.GATE_GIT)
            if target.env != "docker":  # a host check runs in a temporary copy: this is how it finds hub files
                env[WORKSPACE_VAR] = str(workspace.root)
            if target.env == "docker" and eng is None:
                raise GateError("a docker gate needs a container engine")
        except (GateError, SandboxError, source.SourceError) as error:
            return TargetResult(target, tree, "error", detail=str(error))
        try:
            inputs = " ".join(x for x in (image_input(workspace, target, copy),
                                           services_input(workspace, target, copy)) if x) or None
            key = (cache_key(target, tree, dep_trees, inputs, lock_text) if cacheable(target, copy) else None)
            compose = services_file(workspace, target, copy)
        except GateError as error:
            return TargetResult(target, tree, "error", detail=str(error))
        if use_cache and key and _cache_file(workspace, key).is_file():
            return TargetResult(target, tree, "cached", key=key, detail="a pass with the same inputs is cached")
        try:
            image = _image(workspace, eng, target, copy) if target.env == "docker" and eng else None
        except (GateError, SandboxError) as error:
            return TargetResult(target, tree, "error", detail=str(error), key=key)

        services = _Services(eng, compose, work) if compose and eng else None
        results: list[CheckResult] = []
        try:
            network = services.start() if services else None
            for check in target.checks:
                if target.env == "docker":
                    if os.name != "nt":
                        for path in (copy, out):
                            path.chmod(0o777)
                    results.append(_run_docker(eng, image, check, copy, out, nonce, env, network, timeout))
                else:
                    results.append(_run_host(target, check, copy, nonce, env, timeout))
        except (GateError, SandboxError) as error:
            return TargetResult(target, tree, "error", results, str(error), key)
        finally:
            if services:
                services.stop()
    passed = bool(results) and all(r.passed for r in results)
    if passed and key:
        cache = _cache_file(workspace, key)
        cache.parent.mkdir(parents=True, exist_ok=True)
        cache.write_text(json.dumps({"repo": target.repo, "target": target.name, "tree": tree,
                                     "time": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}), encoding="utf-8")
    return TargetResult(target, tree, "passed" if passed else "failed", results, key=key)
