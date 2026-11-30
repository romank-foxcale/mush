"""Plans the team agreed on, kept in the workspace: `plans/active/<date>-<task>.md`, committed like `notes/`.

A run keeps its working copy in `.mush/runs/<id>/plan.md`, which is local and git-ignored. When a `mush plan` run
finishes (the leads approved it), mush copies the plan and its risk register here, so the plan is shared with the
team and outlives the local state. Moving a finished plan to `plans/completed/` is a normal git change.
"""

from __future__ import annotations

import time
from pathlib import Path

from mush.workspace import Workspace

FOLDER = "plans"
STATES = ("active", "completed")


def folder(workspace: Workspace, state: str = "active") -> Path:
    assert state in STATES, state
    return workspace.root / FOLDER / state


def save(workspace: Workspace, run_id: str, task: str, plan: Path, register: Path | None) -> Path:
    """Copy an approved plan into plans/active/. Never overwrites: a second plan of the same task gets a suffix."""
    from mush.flows.engine import slug

    target_dir = folder(workspace)
    target_dir.mkdir(parents=True, exist_ok=True)
    stem = f"{time.strftime('%Y-%m-%d')}-{slug(task)}"
    target = target_dir / f"{stem}.md"
    number = 2
    while target.exists():
        target = target_dir / f"{stem}-{number}.md"
        number += 1
    text = plan.read_text(encoding="utf-8").rstrip() + f"\n\nRun: `{run_id}`\n"
    if register is not None and register.is_file():
        text += "\n## Risk register\n\n" + register.read_text(encoding="utf-8").strip() + "\n"
    target.write_text(text, encoding="utf-8", newline="\n")
    return target


def listing(workspace: Workspace) -> list[str]:
    """One line per plan: state and path relative to the workspace."""
    lines = []
    for state in STATES:
        base = folder(workspace, state)
        if base.is_dir():
            lines += [f"{state:<9} {p.relative_to(workspace.root).as_posix()}" for p in sorted(base.glob("*.md"))]
    return lines
