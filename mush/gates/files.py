"""The gate's own files for a writer (the flows eval, 2026-12-21: an agent could not read the gate's lock file).

A gate whose image is `hub:<path>` builds from a folder of the hub, outside the repo. A writer's container sees only
the trail, so it could not match the versions or the checks the gate uses. mush copies the small text files of that
folder into one folder per repo, which a writer's call mounts read-only at /mush/gate/<repo>."""

from __future__ import annotations

import shutil
from pathlib import Path

from mush.gates import targets
from mush.gates.runner import HUB

MAX_FILE = 256 * 1024   # a lock file fits; a source snapshot (src.tar) or a cache does not


def _text(path: Path) -> bool:
    try:
        with path.open("rb") as handle:
            return b"\0" not in handle.read(8192)
    except OSError:
        return False


def folders(workspace, repos: list[str]) -> dict[str, Path]:
    """{repo: the hub folder its gate image builds from}, for each repo with a `hub:` docker image."""
    found = {}
    for repo in repos:
        for target in targets(workspace.config, repo):
            if target.env == "docker" and target.image and target.image.startswith(HUB):
                folder = (workspace.root / target.image[len(HUB):]).parent
                if folder.is_dir():
                    found.setdefault(repo, folder)
    return found


def stage(workspace, repos: list[str], into: Path) -> dict[str, list[str]]:
    """Copy the gate files of each repo into `into/<repo>`. Returns {repo: the files copied}; large or binary files
    stay out (named in the prompt is enough: the agent cannot use a snapshot)."""
    copied: dict[str, list[str]] = {}
    for repo, folder in folders(workspace, repos).items():
        names = []
        for path in sorted(p for p in folder.rglob("*") if p.is_file()):
            if path.stat().st_size > MAX_FILE or not _text(path):
                continue
            target = into / repo / path.relative_to(folder)
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(path, target)
            names.append(path.relative_to(folder).as_posix())
        if names:
            copied[repo] = names
    return copied


def section(workspace, repos: list[str], copied: dict[str, list[str]]) -> str:
    """The prompt section: what each repo's gate runs, and where its files are."""
    lines = []
    for repo in repos:
        for target in targets(workspace.config, repo):
            checks = "; ".join(f"`{c}`" for c in target.checks)
            lines.append(f"- {repo} ({target.name}, {target.env}): {checks}")
        if repo in copied:
            lines.append(f"  Its files are read-only in /mush/gate/{repo}: {', '.join(copied[repo])}. Use the "
                         "versions and the settings there; do not copy them into the repo unless the task says so.")
    return "\n".join(lines)
