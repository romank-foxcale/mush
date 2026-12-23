"""Lessons and debts that an agent proposed when nobody could answer. They stay in the run (`proposed_lessons`,
`proposed_debts`) until the person says yes or no, on the Home page or in the task.

| Kind | Yes | No |
|---|---|---|
| lesson | a line in `memory/napkin.md`: later agents read it | removed from the list |
| debt | a debt of the run's task (T042-D1) | removed from the list |
"""

from __future__ import annotations

from mush import debts, napkin
from mush.flows import runs
from mush.workspace import Workspace

KEYS = {"lesson": "proposed_lessons", "debt": "proposed_debts"}


def of_run(run: runs.Run) -> list[tuple[str, str]]:
    """(kind, text), each once. Not of a run that works now: its process writes the state from its own memory."""
    if runs.shown_status(run.folder, run.data)[0] == "running":
        return []
    return [(kind, text) for kind, key in KEYS.items() for text in dict.fromkeys(map(str, run.data.get(key) or []))
            if not (kind == "debt" and debts.repeats(text, "debt"))]


def answer(workspace: Workspace, run_id: str, kind: str, text: str, keep: bool, fix_when: str = "") -> str:
    """Keep or refuse one proposal. Returns the id of the new debt, or ''. KeyError: no such run or proposal."""
    run = runs.load(workspace, run_id)
    if (kind, text) not in of_run(run):
        raise KeyError(f"run {run_id} has no such open {kind}; load the page again")
    made = ""
    if keep and kind == "lesson":
        napkin.add(workspace, [text], "an agent, kept by the person")
    elif keep:
        task_id = str(run.data.get("task_id") or "")
        made = debts.add(workspace, "debt", debts.Item(text, [], " ".join(fix_when.split())), task_id, "agent",
                         (run.data.get("areas") or [""])[0], f"Found by an agent in run {run_id}; the person kept it later.",
                         [f"run:{run_id}"])
        run.data.setdefault("debts", []).append(made)
    run.data[KEYS[kind]] = [x for x in run.data[KEYS[kind]] if str(x) != text]
    # in the state, not as an event: a new line in steps.jsonl makes an old interrupted run look alive (shown_status)
    run.data.setdefault("answered", []).append({"kind": kind, "text": text, "keep": keep, "time": runs.now()})
    run.save(touch=False)
    return made
