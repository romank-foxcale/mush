"""Trails: one git worktree per repo in .mush/trails/<name>/<repo>, on the branch <name>.

A trail is never removed while it holds work that exists nowhere else: uncommitted changes, or commits that no
remote branch and no default branch contains.
"""

from __future__ import annotations

import re
from pathlib import Path

from mush.workspace import Workspace, WorkspaceError, git, git_out

NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*")


def root(workspace: Workspace, name: str) -> Path:
    return workspace.state / "trails" / name


def path(workspace: Workspace, name: str, repo: str) -> Path:
    return root(workspace, name) / repo


def check_name(base: Path, name: str) -> None:
    if not NAME.fullmatch(name) or name.endswith(".lock") or ".." in name:
        raise WorkspaceError(f"bad trail name '{name}': use letters, digits, '.', '_' and '-'")
    if git(base, "check-ref-format", "--branch", name, check=False).returncode != 0:
        raise WorkspaceError(f"bad trail name '{name}': git does not accept it as a branch name")


def _pick(workspace: Workspace, repos: list[str] | None) -> dict[str, Path]:
    known = workspace.repos()
    unknown = sorted(set(repos or []) - set(known))
    if unknown:
        raise WorkspaceError(f"unknown repo(s): {', '.join(unknown)}; known: {', '.join(sorted(known))}")
    return {name: base for name, base in known.items() if repos is None or name in repos}


def default_branch(base: Path) -> str:
    """origin's default branch if known, else the branch the base clone has checked out."""
    remote = git(base, "symbolic-ref", "--quiet", "--short", "refs/remotes/origin/HEAD", check=False)
    if remote.returncode == 0 and remote.stdout.strip():
        return remote.stdout.strip()
    return git_out(base, "symbolic-ref", "--quiet", "--short", "HEAD")


def open_trail(workspace: Workspace, name: str, repos: list[str] | None = None) -> dict[str, Path]:
    """Create the trail's worktrees (or reuse those that exist). Returns repo name -> worktree."""
    chosen = _pick(workspace, repos)
    opened: dict[str, Path] = {}
    for repo, base in chosen.items():
        if not (base / ".git").exists():
            raise WorkspaceError(f"{repo} is not cloned at {base}; run `mush init`")
        check_name(base, name)
        target = path(workspace, name, repo)
        if not (target / ".git").exists():
            target.parent.mkdir(parents=True, exist_ok=True)
            if git(base, "show-ref", "--verify", "--quiet", f"refs/heads/{name}", check=False).returncode == 0:
                git(base, "worktree", "add", "--quiet", str(target), name)
            else:
                git(base, "worktree", "add", "--quiet", "--no-track", "-b", name, str(target), default_branch(base))
        opened[repo] = target
    return opened


def task_files(workspace: Workspace, task: str) -> list[str]:
    """Workspace files that the task names, such as `plans/x.md`, as paths relative to the workspace root."""
    root_dir, state = workspace.root.resolve(), workspace.state.resolve()
    found: list[str] = []
    for word in task.split():
        word = word.strip("`'\"()[]<>,;").rstrip(".:")
        if not word or ("/" not in word and "\\" not in word and "." not in word):
            continue
        try:
            candidate = Path(word) if Path(word).is_absolute() else workspace.root / word
            target = candidate.resolve()
            if not target.is_file() or not target.is_relative_to(root_dir) or target.is_relative_to(state):
                continue
        except (OSError, ValueError):
            continue
        rel = target.relative_to(root_dir).as_posix()
        if rel not in found:
            found.append(rel)
    return found


def copy_task_files(workspace: Workspace, task: str, folder: Path) -> tuple[list[str], list[str]]:
    """Make the files that the task names readable in the trail. Returns (copied, warnings).

    A hub trail root is not a git repo, so a copy at the same relative path is safe and the task path stays right.
    A single-repo trail is a worktree of the repo: a copy there could be committed, so mush only warns when the
    named file is not committed (the trail starts from the default branch and does not have it).
    """
    copied: list[str] = []
    warnings: list[str] = []
    for rel in task_files(workspace, task):
        source = workspace.root / rel
        if workspace.hub:
            if Path(rel).parts[0] in workspace.repos():
                continue
            target = folder / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(source.read_bytes())
            copied.append(rel)
        elif git_out(workspace.root, "status", "--porcelain", "--", rel):
            warnings.append(f"{rel} is not committed; the trail starts from the default branch and does not have "
                            "it, so the agents cannot read it. Commit it, then run the command again")
    return copied, warnings


def list_trails(workspace: Workspace) -> dict[str, list[str]]:
    """Trail name -> repos that have a worktree in it."""
    trails = workspace.state / "trails"
    if not trails.is_dir():
        return {}
    return {t.name: sorted(r.name for r in t.iterdir() if (r / ".git").exists())
            for t in sorted(trails.iterdir()) if t.is_dir()}


def unsafe(worktree: Path, base: Path) -> str | None:
    """Why removing this worktree would lose work, or None when it is safe."""
    if git_out(worktree, "status", "--porcelain"):
        return "has uncommitted changes"
    count = int(git_out(worktree, "rev-list", "--count", "HEAD", "--not", "--remotes",
                        f"refs/heads/{default_branch(base).removeprefix('origin/')}"))
    if count:
        return f"has {count} commit(s) that no remote branch and no default branch contains"
    return None


def remove_trail(workspace: Workspace, name: str, repos: list[str] | None = None) -> list[Path]:
    """Remove the trail's worktrees. Refuses all of them if any one would lose work; keeps the branches."""
    chosen = {repo: base for repo, base in _pick(workspace, repos).items()
              if (path(workspace, name, repo) / ".git").exists()}
    if not chosen:
        raise WorkspaceError(f"no trail '{name}'")
    problems = [f"{path(workspace, name, repo)} {reason}" for repo, base in chosen.items()
                if (reason := unsafe(path(workspace, name, repo), base))]
    if problems:
        raise WorkspaceError("refusing to remove the trail:\n" + "\n".join(f"- {p}" for p in problems))
    removed = []
    for repo, base in chosen.items():
        target = path(workspace, name, repo)
        git(base, "worktree", "remove", str(target))
        removed.append(target)
    folder = root(workspace, name)
    if folder.is_dir() and not any((child / ".git").exists() for child in folder.iterdir()):
        _drop_task_copies(workspace, folder)
    if folder.is_dir() and not any(folder.iterdir()):
        folder.rmdir()
    return removed


def _drop_task_copies(workspace: Workspace, folder: Path) -> None:
    """Delete the files that copy_task_files made, when they still equal the workspace file, and empty folders."""
    for item in sorted(folder.rglob("*"), key=lambda p: len(p.parts), reverse=True):
        if item.is_file():
            source = workspace.root / item.relative_to(folder)
            if source.is_file() and source.read_bytes() == item.read_bytes():
                item.unlink()
        elif item.is_dir() and not any(item.iterdir()):
            item.rmdir()
