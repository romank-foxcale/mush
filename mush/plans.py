"""Plans the team agreed on, kept in the workspace: `plans/active/<date>-<task>.md`, committed like `notes/`.

A run keeps its working copy in `.mush/runs/<id>/plan.md`, which is local and git-ignored. When a `mush plan` run
finishes (the leads approved it), mush copies the plan and its risk register here, so the plan is shared with the
team and outlives the local state. Moving a finished plan to `plans/completed/` is a normal git change.
"""

from __future__ import annotations

import re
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


# --- tickets (plans/flows.md step 5): an approved plan's `## Tickets` become tasks, so `mush build --task T043`
# starts from the plan and its ticket, with no draft call

TICKET = re.compile(r"^(\d{2})\s+(.+?)(?:\s+\[([a-z]+)\])?\s*$")


def tickets(text: str) -> list[dict]:
    """The tickets of the `## Tickets` section (the plan#tickets shape): number, title, kind and the block."""
    found: list[dict] = []
    inside = False
    for line in text.splitlines():
        if line.startswith("## "):
            inside = line.strip().lower() == "## tickets"
            continue
        if not inside:
            continue
        head = TICKET.match(line)
        if head:
            found.append({"n": head.group(1), "title": head.group(2).strip(), "kind": head.group(3) or "task",
                          "block": line.strip()})
        elif found and line.strip():
            found[-1]["block"] += "\n" + line.rstrip()
    return found


def make_tasks(workspace: Workspace, plan: Path, area: str = "") -> list[tuple[str, str]]:
    """One task per ticket that is work (a question stays in the plan). Returns (ticket number, task id)."""
    from mush import tasks

    relative = plan.relative_to(workspace.root).as_posix() if plan.is_relative_to(workspace.root) else str(plan)
    made = []
    for ticket in tickets(plan.read_text(encoding="utf-8")):
        if ticket["kind"] == "question":
            continue
        task = tasks.new(workspace, ticket["title"], source=f"plan:{relative}#{ticket['n']}", area=area)
        made.append((ticket["n"], task.id))
    if made:
        with plan.open("a", encoding="utf-8", newline="\n") as file:
            file.write("\n## Tasks\n\n" + "".join(f"- {n}: {task_id}\n" for n, task_id in made))
    return made


def for_task(workspace: Workspace, task_id: str) -> str | None:
    """The plan and the ticket a task was made from, as the build instructions; None when it has none."""
    from mush import tasks

    try:
        task = tasks.get(workspace, task_id)
    except Exception:
        return None
    for source in task.get("from"):
        if not source.startswith("plan:"):
            continue
        path, _, number = source[len("plan:"):].partition("#")
        plan = workspace.root / path
        if not plan.is_file():
            return None
        text = plan.read_text(encoding="utf-8")
        ticket = next((t["block"] for t in tickets(text) if t["n"] == number), "")
        return text + (f"\n\n## Your ticket (build only this one)\n\n{ticket}\n" if ticket else "")
    return None
