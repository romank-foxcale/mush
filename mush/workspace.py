"""Workspaces with 0, 1 or N repos, and `mush init`.

A workspace is a folder with mush.toml. With [repos] it is a hub: the clones live in .mush/repos/<repo>.
Without [repos] the workspace folder is the one repo (0 repos becomes 1 repo at init).
"""

from __future__ import annotations

import json  # a JSON string is a valid TOML basic string
import re
import subprocess
from dataclasses import dataclass
from pathlib import Path

from mush import config as cfg

STATE = ".mush"


class WorkspaceError(Exception):
    pass


def git(cwd: Path, *args: str, check: bool = True) -> subprocess.CompletedProcess[str]:
    """Run git with UTF-8 text (plan D5) and long paths on Windows (M34)."""
    result = subprocess.run(["git", "-c", "core.longpaths=true", *args], cwd=cwd, capture_output=True,
                            text=True, encoding="utf-8", errors="replace")
    if check and result.returncode != 0:
        raise WorkspaceError(f"git {' '.join(args)} failed in {cwd}: {result.stderr.strip() or result.stdout.strip()}")
    return result


def git_out(cwd: Path, *args: str) -> str:
    return git(cwd, *args).stdout.strip()


@dataclass
class Workspace:
    root: Path
    config: cfg.Config

    @property
    def hub(self) -> bool:
        return bool(self.config.data.get("repos"))

    @property
    def state(self) -> Path:
        return self.root / STATE

    def repos(self) -> dict[str, Path]:
        """Repo name -> base clone. A single-repo workspace names its repo after the folder."""
        if self.hub:
            return {name: self.state / "repos" / name for name in self.config.data["repos"]}
        return {self.root.name: self.root}


def load(root: Path) -> Workspace:
    path = root / cfg.FILE
    if not path.is_file():
        raise WorkspaceError(f"no {cfg.FILE} in {root}; run `mush init`")
    return Workspace(root, cfg.load(path))


def clone_url(url: str, base: Path) -> str:
    """`github.com/acme/api` means https; URLs with a scheme, scp-style URLs and local paths are kept."""
    if "://" in url or url.startswith("git@") or (base / url).exists() or Path(url).is_absolute():
        return url
    return f"https://{url}"


def repo_name(url: str) -> str:
    name = url.rstrip("/\\").replace("\\", "/").rsplit("/", 1)[-1].rsplit(":", 1)[-1]
    return name.removesuffix(".git")


def _toplevel(folder: Path) -> Path | None:
    result = git(folder, "rev-parse", "--show-toplevel", check=False)
    return Path(result.stdout.strip()) if result.returncode == 0 else None


def _ignore_state(root: Path, actions: list[str], dry_run: bool) -> None:
    ignore = root / ".gitignore"
    lines = ignore.read_text(encoding="utf-8-sig").splitlines() if ignore.is_file() else []
    if any(line.strip() in (f"{STATE}/", STATE, f"/{STATE}/", f"/{STATE}") for line in lines):
        return
    actions.append(f"add {STATE}/ to {ignore}")
    if not dry_run:
        gap = "\n" if ignore.is_file() and ignore.read_bytes()[-1:] not in (b"\n", b"") else ""
        with ignore.open("a", encoding="utf-8", newline="\n") as file:
            file.write(f"{gap}{STATE}/\n")


def _key(name: str) -> str:
    return name if re.fullmatch(r"[A-Za-z0-9_-]+", name) else json.dumps(name, ensure_ascii=False)


def _write_config(root: Path, repos: dict[str, str], actions: list[str], dry_run: bool) -> None:
    text = "# mush workspace. Models, agents and flows: see SPEC.md.\n"
    if repos:
        text += "\n[repos]\n" + "".join(f"{_key(name)} = {{ url = {json.dumps(url, ensure_ascii=False)} }}\n" for name, url in repos.items())
    actions.append(f"write {root / cfg.FILE}")
    if not dry_run:
        (root / cfg.FILE).write_text(text, encoding="utf-8", newline="\n")


def clone_missing(workspace: Workspace, actions: list[str], dry_run: bool = False) -> None:
    """Clone each missing repo. A repo with `branch` gets it as origin's HEAD, so trails start from it."""
    for name, path in workspace.repos().items():
        spec = workspace.config.data["repos"][name]
        branch = spec.get("branch")
        if not (path / ".git").exists():
            url = clone_url(spec["url"], workspace.root)
            actions.append(f"clone {url} into {path}" + (f" on {branch}" if branch else ""))
            if not dry_run:
                path.parent.mkdir(parents=True, exist_ok=True)
                git(workspace.root, "clone", "--quiet", "--config", "core.autocrlf=false",
                    *(["--branch", branch] if branch else []), url, str(path))
        if branch and not dry_run:
            current = git(path, "symbolic-ref", "--quiet", "--short", "refs/remotes/origin/HEAD", check=False)
            if current.stdout.strip() != f"origin/{branch}":
                git(path, "remote", "set-head", "origin", branch)
                actions.append(f"set {name}'s base branch to {branch}")


def line_endings(workspace: Workspace, actions: list[str], dry_run: bool = False) -> None:
    """Hub clones keep files as committed: `core.autocrlf=false` (Git for Windows sets true system-wide, which turns LF
    into CRLF on checkout, so a Linux gate would test other bytes than the commit). A clone made before this, and
    its trails, get their files rewritten from git when they have no changes; one with changes gets a warning."""
    if not workspace.hub:
        return
    for name, base in workspace.repos().items():
        if not (base / ".git").exists():
            continue
        if git(base, "config", "--local", "--get", "core.autocrlf", check=False).stdout.strip() == "false":
            continue
        actions.append(f"keep {name}'s files as committed (core.autocrlf=false)")
        if dry_run:
            continue
        listed = git(base, "worktree", "list", "--porcelain").stdout
        folders = [Path(line[9:]) for line in listed.splitlines() if line.startswith("worktree ")]
        # before the switch: afterwards every CRLF file would look changed
        changed = {f for f in folders if git(f, "status", "--porcelain", check=False).stdout.strip()}
        git(base, "config", "--local", "core.autocrlf", "false")
        for folder in folders:
            if folder in changed:
                actions.append(f"warning: {folder} has changes; its files keep their line endings until rewritten")
                continue
            git(folder, "rm", "--cached", "-r", "--quiet", ".")
            git(folder, "reset", "--hard", "--quiet")


def _hooks(workspace: Workspace, actions: list[str], dry_run: bool = False) -> list[str]:
    """Install or update the git hooks (WP7) and the clones' line endings; keeps actions empty when both are current."""
    from mush import githooks  # githooks imports this module

    line_endings(workspace, actions, dry_run)
    actions.extend(githooks.install_all(workspace, dry_run))
    return actions


def init(folder: Path, urls: list[str], dry_run: bool = False) -> list[str]:
    """Create or adopt a workspace in folder. Returns what was done (or would be done with dry_run).

    - urls given: a hub with [repos], each repo cloned into .mush/repos/<name>.
    - mush.toml already here: clone the repos it lists that are missing.
    - inside a git repo: mush.toml at the repo root (1 repo).
    - an empty folder: git init and mush.toml (0 repos).
    """
    folder = folder.resolve()
    actions: list[str] = []
    existing = folder / cfg.FILE
    if existing.is_file():
        if urls:
            raise WorkspaceError(f"{existing} exists; add the repos to its [repos] table and run `mush init` again")
        workspace = load(folder)
        if not workspace.hub:
            _ignore_state(folder, actions, dry_run)  # a clone of a repo that has mush.toml: .mush/ is new here
            return _hooks(workspace, actions, dry_run) or [f"{existing} exists; nothing to do"]
        _ignore_state(folder, actions, dry_run)
        clone_missing(workspace, actions, dry_run)
        return _hooks(workspace, actions, dry_run) or ["all repos are cloned; nothing to do"]

    top = _toplevel(folder)
    if top is not None and top.resolve() != folder:
        raise WorkspaceError(f"{folder} is inside the repo {top}; run `mush init` at the repo root or in another folder")
    if urls:
        repos: dict[str, str] = {}
        for url in urls:
            name = repo_name(url)
            if not name or name in repos:
                raise WorkspaceError(f"cannot name a repo from '{url}' (empty or duplicate name '{name}')")
            repos[name] = url
        if top is None:
            actions.append(f"git init {folder}")
            if not dry_run:
                git(folder, "init", "--quiet")
        _write_config(folder, repos, actions, dry_run)
        _ignore_state(folder, actions, dry_run)
        if dry_run:
            actions.append("install the git hooks in each repo")
            actions.extend(f"clone {clone_url(url, folder)} into {folder / STATE / 'repos' / name}"
                           for name, url in repos.items())
        else:
            clone_missing(load(folder), actions)
            _hooks(load(folder), actions)
        return actions

    if top is None:
        if any(folder.iterdir()):
            raise WorkspaceError(f"{folder} is not empty and not a git repo; use an empty folder, a repo, "
                                 "or give repo URLs")
        actions.append(f"git init {folder}")
        if not dry_run:
            git(folder, "init", "--quiet")
    _write_config(folder, {}, actions, dry_run)
    _ignore_state(folder, actions, dry_run)
    if dry_run:
        actions.append(f"install the git hooks in {folder}")
        return actions
    return _hooks(load(folder), actions)
