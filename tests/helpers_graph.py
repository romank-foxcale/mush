"""A small project with git history for the knowledge graph tests."""

import os
import subprocess
from pathlib import Path

from mush import config as cfg
from mush.workspace import Workspace


def git(cwd: Path, *args: str, day: str = "2026-12-01") -> None:
    env = {**os.environ, "GIT_AUTHOR_DATE": f"{day}T12:00:00", "GIT_COMMITTER_DATE": f"{day}T12:00:00"}
    subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.com", "-c", "commit.gpgsign=false", "-c",
                    "core.autocrlf=false", *args], cwd=cwd, check=True, capture_output=True, env=env)


def write(root: Path, files: dict[str, str]) -> None:
    for name, text in files.items():
        target = root / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding="utf-8", newline="\n")


def commit(root: Path, files: dict[str, str], day: str = "2026-12-01") -> None:
    write(root, files)
    if not (root / ".git").exists():
        git(root, "init", "-q", "-b", "main")
    git(root, "add", "-A")
    git(root, "commit", "-q", "-m", "work", day=day)


def project(root: Path, files: dict[str, str], data: dict | None = None) -> Workspace:
    """One repo that is its own workspace."""
    root.mkdir(parents=True, exist_ok=True)
    commit(root, {".gitignore": ".mush/\n", "mush.toml": "", **files})
    return Workspace(root, cfg.Config(root / "mush.toml", data or {}))


def hub(root: Path, repos: dict[str, dict[str, str]], files: dict[str, str] | None = None) -> Workspace:
    """A hub: each repo is a clone in .mush/repos; its areas have the names of the repos."""
    for name, content in repos.items():
        commit(root / ".mush" / "repos" / name, content)
    write(root, {"mush.toml": "", **(files or {})})
    data = {"repos": {n: {"url": f"github.com/acme/{n}", "branch": "main"} for n in repos}, "areas": {n: {"repo": n} for n in repos}}
    return Workspace(root, cfg.Config(root / "mush.toml", data))


def note(kind: str, summary: str, body: str = "Why.", **more: str) -> str:
    head = "".join(f"{k}: {v}\n" for k, v in {"kind": kind, "status": "active", "summary": summary, **more}.items())
    return f"---\n{head}---\n\n{body}\n"
