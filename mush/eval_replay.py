"""Historical inputs for local flow evaluation. Keep the scoring repository outside the agent clone."""

from __future__ import annotations

import re
import subprocess
import tarfile
import tempfile
import tomllib
from datetime import datetime, timezone
from pathlib import Path

from mush import config as cfg
from mush.workspace import Workspace, git, git_out


def parse_time(value) -> datetime:
    if not isinstance(value, (str, datetime)):
        raise ValueError("expected an ISO task start timestamp")
    when = value if isinstance(value, datetime) else datetime.fromisoformat(value)
    if when.tzinfo is None:
        raise ValueError("started must include a time zone")
    return when.astimezone(timezone.utc)


def safe_file(name: str) -> bool:
    return bool(name) and not any(c in name for c in ("\\", ":", "\0")) and all(
        part.rstrip(" .").lower() not in ("", ".git", ".mush") for part in name.split("/"))


def resolve(root: Path, ref: str) -> str:
    if not re.fullmatch("[0-9a-fA-F]{7,64}", ref):
        raise ValueError("use a pinned commit ID")
    return git_out(root, "rev-parse", "--verify", ref + "^{commit}")


def cutoff(hub, task):
    repo = hub / ".mush" / "repos" / task.repo
    base = resolve(repo, task.base)
    stamp = parse_time(git_out(repo, "show", "-s", "--format=%cI", base))
    when = parse_time(task.started) if task.started else stamp
    if stamp > when:
        raise ValueError("base commit is after the task start")
    exclusions = [] if task.started else ["no_task_start"]
    if task.kind == "review":
        head = resolve(repo, task.head)
        if task.started and parse_time(git_out(repo, "show", "-s", "--format=%cI", head)) > when:
            raise ValueError("review head is after task start")
        if task.merge and resolve(repo, task.merge) == head:
            raise ValueError("review head is the solution commit")
    else:
        solution = resolve(repo, task.merge)
        if solution == base or git(repo, "merge-base", "--is-ancestor", solution, base, check=False).returncode == 0:
            raise ValueError("solution is already part of the base")
        if task.started and parse_time(git_out(repo, "show", "-s", "--format=%cI", solution)) <= when:
            raise ValueError("task must start before its solution")
    # Walk first parents. Equal timestamps are ambiguous and must not admit a same-second answer.
    revision = git(hub, "rev-list", "--first-parent", "-1", "--before=@" + str(int(when.timestamp()) - 1),
                   "HEAD", check=False).stdout.strip()
    if not revision:
        raise ValueError("no hub snapshot before task start")
    return {"base": base, "repo": task.repo, "cutoff": when.isoformat(), "hub_revision": revision, "exclusions": exclusions}


def archive(repo: Path, ref: str, destination: Path, paths=()):
    """Extract tracked regular files from the pinned revision. Reject links escaping the snapshot."""
    with tempfile.TemporaryFile() as buf:
        subprocess.run(["git", "-C", str(repo), "archive", "--format=tar", ref, "--", *paths],
                       stdout=buf, stderr=subprocess.PIPE, check=True)
        buf.seek(0)
        with tarfile.open(fileobj=buf, mode="r:") as tar:
            for member in tar:
                if not (member.isreg() or member.isdir()) or not safe_file(member.name):
                    raise ValueError("unsupported snapshot entry")
                tar.extract(member, destination, filter="data")


def frozen_hub(hub: Path, snapshot: dict, copy: Path):
    rev = snapshot["hub_revision"]
    names = git_out(hub, "ls-tree", "--name-only", "-z", rev).split("\0")
    allowed = {"memory", "notes", "plans", "docs", "skills", "styles", "prompts", "gates", "agents",
               "roles", cfg.FILE, "mush.lock"}
    paths = [n for n in names if n in allowed or n in ("AGENTS.md", "CLAUDE.md")]
    if cfg.FILE not in paths:
        raise ValueError("no historical mush.toml")
    # Include root-level prompt files that the frozen configuration explicitly selects.
    config = tomllib.loads(git_out(hub, "show", f"{rev}:{cfg.FILE}").lstrip("\ufeff"))
    refs = [v.get("prompt", "") for v in config.get("agents", {}).values()]
    refs += list(config.get("style", {}).values())
    paths.extend(p for p in refs if isinstance(p, str) and p in names and p.endswith(".md") and p not in paths)
    archive(hub, rev, copy, paths)
    if config.get("repos", {}).get(snapshot["repo"], {}).get("after"):
        snapshot["exclusions"].append("unavailable_dependency_repo")
    if any(config.get(k) for k in ("hooks", "triggers", "sources", "plugins")):
        snapshot["exclusions"].append("live_integrations_disabled")
    if "mush.lock" not in paths:
        snapshot["exclusions"].append("missing_dependency_lock")
    if not {"memory", "notes"}.intersection(paths):
        snapshot["exclusions"].append("missing_memory_history")


def isolated_origin(clone, origin, base, branch):
    # An ordinary local clone (even --single-branch) can copy unreachable objects and all tags.
    origin.mkdir()
    git(origin, "init", "--quiet", "--bare")
    git(origin, "fetch", "--quiet", "--no-tags", "--no-write-fetch-head", "--no-recurse-submodules",
        str(clone.resolve()), f"{base}:refs/heads/{branch}")
    git(origin, "symbolic-ref", "HEAD", f"refs/heads/{branch}")


def workspace(copy: Path) -> Workspace:
    """Avoid importing current shared models, connections, host hooks or remote updates."""
    path = copy / cfg.FILE
    text = path.read_text(encoding="utf-8-sig")
    data = tomllib.loads(text)
    if "global:" in text:
        raise ValueError("global skills must be frozen as project skills before replay")
    for key in ("sources", "hooks", "triggers", "plugins"):
        data.pop(key, None)
    data.setdefault("memory", {}).update(history=False, update="off")
    from mush import style
    for slot in style.SLOTS:
        ref = style.choice(cfg.Config(path, data), slot)
        if not re.fullmatch(r"[a-z][a-z0-9-]*", ref):
            if not safe_file(ref.removeprefix("./")) or ref.startswith("~") or not (copy / ref).is_file():
                raise ValueError("unavailable historical style")
    def check_skills(refs):
        for ref in refs:
            name = ref.removeprefix("project:")
            if not safe_file(name):
                raise ValueError("unsupported skill path")
            if ref.startswith("project:") and not (copy / "skills" / name / "SKILL.md").is_file():
                raise ValueError("unavailable historical skill")

    for flow in data.get("flows", {}).values():
        if not isinstance(flow, dict):
            continue
        for node in flow.get("nodes", []):
            check_skills(node.get("skills", []))
            if isinstance(node.get("jobs"), list):
                check_skills([job.rpartition("#")[0] for job in node["jobs"] if "#" in job])
    for spec in (data.get("agents") or {}).values():
        check_skills(spec.get("skills", []))
        prompt = spec.get("prompt", "")
        if prompt.startswith("builtin:") and not re.fullmatch(r"builtin:[a-z0-9-]+", prompt):
            raise ValueError("invalid built-in prompt")
        if prompt and not prompt.startswith("builtin:"):
            if not safe_file(prompt.removeprefix("./")) or not (copy / prompt).is_file():
                raise ValueError("unavailable historical prompt")
            from mush.agents import skills
            meta, _ = skills.split(copy / prompt)
            check_skills(re.findall(r"[\w:./-]+", meta.get("skills", "")))
            if "global:" in (copy / prompt).read_text(encoding="utf-8"):
                raise ValueError("unavailable global skill in a prompt")
    return Workspace(copy, cfg.Config(path, data))


def trial_folder(out: Path) -> Path:
    """Never reuse a previous checkout, hidden test, object database or agent output."""
    out.mkdir(parents=True, exist_ok=True)
    if any(out.iterdir()):
        return Path(tempfile.mkdtemp(dir=out, prefix="trial-"))
    return out


def review_diff(task) -> bytes:
    base = resolve(task._source, task.base)
    head = resolve(task._source, task.head)
    return subprocess.run(["git", "-C", str(task._source), "diff", "--binary", "--no-ext-diff", "--no-textconv",
                           f"{base}...{head}"], capture_output=True, check=True).stdout


def apply_review(task, target):
    patch = review_diff(task)
    if patch:
        subprocess.run(["git", "-C", str(target), "apply", "--index", "--binary", "-"], input=patch,
                       capture_output=True, check=True)
    return patch.decode("utf-8", errors="replace").strip()
