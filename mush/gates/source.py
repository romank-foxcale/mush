"""What a gate tests: the tree git would commit from a folder, and a fresh copy of it with a marker (M06)."""

from __future__ import annotations

import os
import secrets
import shutil
import subprocess
import tempfile
from pathlib import Path

MARKER = ".mush-gate-marker"
DEPS = ".mush-deps"


class SourceError(Exception):
    pass


def _git(folder: Path, *args: str, env: dict[str, str] | None = None) -> str:
    result = subprocess.run(["git", "-c", "core.longpaths=true", *args], cwd=folder, env=env, capture_output=True,
                            text=True, encoding="utf-8", errors="replace")
    if result.returncode != 0:
        raise SourceError(f"git {args[0]} failed in {folder}: {result.stderr.strip()}")
    return result.stdout


def tree(folder: Path) -> str:
    """The git tree of every file git would commit from folder (tracked and new files, not ignored ones), as it
    is on disk now. The folder's own index is not touched. Any edit gives another tree."""
    with tempfile.TemporaryDirectory(prefix="mush-index-") as tmp:
        env = {**os.environ, "GIT_INDEX_FILE": str(Path(tmp) / "index")}
        if subprocess.run(["git", "rev-parse", "--verify", "--quiet", "HEAD"], cwd=folder,
                          capture_output=True).returncode == 0:
            _git(folder, "read-tree", "HEAD", env=env)
        _git(folder, "add", "-A", env=env)
        return _git(folder, "write-tree", env=env).strip()


def _long(path: Path) -> Path:
    """On Windows, a path longer than 260 characters needs the `\\\\?\\` form, or Python reports that it does not
    exist. A deep hub copy (the eval) has such paths; the gate then left those files out with no error."""
    if os.name != "nt":
        return path
    text = os.path.abspath(path)
    if text.startswith("\\\\"):
        return path
    return Path("\\\\?\\" + text)


def files(folder: Path) -> list[str]:
    listed = _git(folder, "ls-files", "-z", "--cached", "--others", "--exclude-standard")
    return [name for name in listed.split("\0") if name]


GATE_GIT = {"GIT_CONFIG_COUNT": "1", "GIT_CONFIG_KEY_0": "safe.directory", "GIT_CONFIG_VALUE_0": "*"}
"""Set for every gate check: the copy belongs to another user inside a container, and git refuses such a repo."""


def copy(folder: Path, target: Path) -> str:
    """Copy what git would commit from folder into target and write a fresh marker. Returns the marker's nonce:
    a gate checks it inside, so it never runs on an old copy.

    The copy is a git repo with one commit of exactly these files and no history, so a test that asks git about
    the tracked files (`git ls-files`, `git status`) works; the marker and dependencies stay out of it."""
    target.mkdir(parents=True, exist_ok=True)
    for name in files(folder):
        source = _long(folder / name)
        if source.is_file():  # a deleted file is still listed until it is staged
            destination = _long(target / name)
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, destination)
    _commit_copy(target)
    nonce = secrets.token_hex(16)
    (target / MARKER).write_text(nonce, encoding="utf-8")
    return nonce


def _commit_copy(target: Path) -> None:
    quiet = ["-c", "core.autocrlf=false", "-c", "core.safecrlf=false", "-c", "core.longpaths=true"]
    _git(target, "init", "--quiet")
    (target / ".git" / "info").mkdir(parents=True, exist_ok=True)
    (target / ".git" / "info" / "exclude").write_text(f"/{MARKER}\n/{DEPS}/\n", encoding="utf-8")
    _git(target, *quiet, "add", "--force", "--all", "--", ".", f":(exclude){MARKER}", f":(exclude){DEPS}")
    _git(target, *quiet, "-c", "user.name=mush gate", "-c", "user.email=gate@mush.invalid", "-c",
         "commit.gpgsign=false", "commit", "--quiet", "--no-verify", "--allow-empty", "-m", "mush gate: the tested tree")


def archive(repo: Path, commit: str, target: Path) -> None:
    """The files of one commit of repo, extracted into target (for a dependency at its locked commit)."""
    target.mkdir(parents=True, exist_ok=True)
    data = subprocess.run(["git", "-c", "core.longpaths=true", "archive", "--format=tar", commit], cwd=repo,
                          capture_output=True)
    if data.returncode != 0:
        raise SourceError(f"git archive {commit[:12]} failed in {repo}: {data.stderr.decode(errors='replace').strip()}")
    import io
    import tarfile
    with tarfile.open(fileobj=io.BytesIO(data.stdout)) as tar:
        tar.extractall(target, filter="data")


def commit_tree(repo: Path, commit: str) -> str:
    return _git(repo, "rev-parse", f"{commit}^{{tree}}").strip()
