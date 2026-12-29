"""What an unfinished run was about, for a person who comes back to it later: from the saved state, with no model call.

| Part | From |
|---|---|
| goal | `## Goal` of the plan it wrote, else `## Root cause` of its diagnosis, else the start of the task text |
| so far | the changed files of its turns, and whether a write step ran |
| stopped | the question it waits with, or the last step before the process ended |
| later | newer runs of the same task or trail: the work may be done already |
"""

from __future__ import annotations

import re

from mush import names
from mush.flows import prompts, runs
from mush.workspace import Workspace

OPEN = ("waiting", "interrupted", "blocked", "failed")   # did not end well: these get a recap, and a person can close them
WRITES = ("write", "test-first", "free")       # call roles that change code
CLOSED = "closed by the person: not needed any more"
GOAL_MAX = 420


def clip(text: str, limit: int = GOAL_MAX) -> str:
    """Whole sentences up to the limit, else a cut at a word."""
    text = " ".join(str(text or "").split())
    if len(text) <= limit:
        return text
    ends = [m.end() for m in re.finditer(r"[.!?](?=\s)|[。！？]", text[:limit])]
    if ends and ends[-1] > limit // 3:
        return text[:ends[-1]]
    return text[:limit].rsplit(" ", 1)[0].rstrip(" .:;,(") + "…"


def _key(data: dict) -> str:
    """The work a run belongs to: its trail, else the PR of a review."""
    from mush import tasks
    pr = tasks.pr_ref_of(data)
    return f"trail:{data['trail']}" if data.get("trail") else f"pr:{pr}" if pr else ""


def _replaces(new: runs.RunInfo, old: runs.RunInfo) -> bool:
    """A later run on the same work, that is done, did the work of the old one. A fix is one small thing: it replaces
    only a fix with the same name, so it never hides a run that still needs the person."""
    flow = new.data.get("flow")
    if new.data.get("status") != "done":
        return False
    if flow == "fix":
        return old.data.get("flow") == "fix" and names.of_run(new.folder, new.data) == names.of_run(old.folder, old.data)
    return flow in ("build", "do") or flow == "review" == old.data.get("flow")


def links(all_runs: list[runs.RunInfo]) -> dict[str, dict]:
    """{run id: {to, flow, started, replaced}} for each run that did not end as done and has a later run on the same
    work: the run that did the work (replaced = True), else the next one."""
    later: dict[str, list[runs.RunInfo]] = {}
    out = {}
    for run in sorted(all_runs, key=lambda r: r.id, reverse=True):
        key = _key(run.data)
        if not key or run.data.get("trigger_of"):
            continue
        newer = later.setdefault(key, [])   # the nearest one first
        if newer and run.data.get("status") != "done":
            done = next((r for r in newer if _replaces(r, run)), None)
            to = done or newer[0]
            out[run.id] = {"to": to.id, "flow": to.data.get("flow", ""), "started": to.data.get("started", ""),
                           "replaced": done is not None}
        newer.insert(0, run)
    return out


ENDED = "All its runs are done. Close it if the work is finished, or put it on hold."
STOPPED = "You closed all its runs. Close the task too, or put it on hold."


def group(task, by_id: dict[str, runs.RunInfo], linked: dict[str, dict]) -> tuple[str, str]:
    """(open | hold | review | closed, why) of a task. What the person says (hold, close, drop) always wins; the rest comes from its runs.

    open: a run works or needs the person, or no run started. review: the work ended, well or not: the person goes on, puts it
    on hold or closes it. closed: only when the person said so, or `mush pr` opened its pull request. A run that is done, or a
    terminal that was closed, never closes a task. A display rule: the task file keeps its status."""
    if task.status == "hold":
        return "hold", f"On hold since {task.held or 'an unknown day'}" + (f": {task.hold}" if task.hold else ".")
    if task.status != "open":
        return "closed", "This task is closed." if task.status == "done" else "This task was dropped."
    found = [by_id[i] for i in sorted(task.get("runs")) if i in by_id and by_id[i].data.get("reason") != CLOSED]
    if not found:
        return ("review", STOPPED) if any(i in by_id for i in task.get("runs")) else ("open", "No run started yet.")
    status = {r.id: runs.shown_status(r.folder, r.data)[0] for r in found}
    if "running" in status.values():
        return "open", "A run works on it now."
    left = [i for i, s in status.items() if s in OPEN]
    real = [i for i in left if not linked.get(i, {}).get("replaced")]
    if real:
        return "open", f"{len(real)} run(s) need you: " + ", ".join(sorted({status[i] for i in real})) + "."
    if left:
        return "review", f"The work is done, but {len(left)} older run(s) did not end. Close the task if you agree."
    if status[found[-1].id] != "done":
        return "review", f"Its newest run is {status[found[-1].id]}, and no run works on it. Continue it or close the task."
    return "review", ENDED


def overview(workspace: Workspace, everything: list[runs.RunInfo] | None = None, *, task_list: list | None = None) -> dict:
    """{links, groups: {task id: {group, why, ended}}} for the pages. `everything`: the runs, when the caller has them.
    `ended`: nothing is left in it, only the person did not close it yet."""
    from mush import tasks
    everything = runs.summaries(workspace) if everything is None else everything
    by_id, linked = {r.id: r for r in everything}, links(everything)
    groups = {}
    for t in task_list if task_list is not None else tasks.load_all(workspace):
        name, why = group(t, by_id, linked)
        groups[t.id] = {"group": name, "why": why, "ended": why in (ENDED, STOPPED)}
    return {"links": linked, "groups": groups}


def _latest(data: dict, key: str) -> str:
    nodes = [n for n in (data.get("nodes") or {}).values() if isinstance(n, dict)]
    for node in sorted(nodes, key=lambda n: n.get("seq", 0), reverse=True):
        result = node.get("result")
        if isinstance(result, dict) and isinstance(result.get(key), str) and result[key].strip():
            return result[key]
    return ""


def _files(data: dict) -> list[str]:
    turns = (data.get("free") or {}).get("turns") or []
    return sorted({str(f) for t in turns if isinstance(t, dict) for f in t.get("files") or []})


def _later(workspace: Workspace, run_id: str, data: dict, everything: list[runs.RunInfo]) -> list[dict]:
    from mush import tasks
    task = tasks.task_of_run(workspace, run_id)
    mine, trail = set(task.get("runs")) if task else set(), data.get("trail")
    out = []
    for run in everything:   # newest first
        if run.id <= run_id:
            break
        if run.data.get("trigger_of") or not (run.id in mine or trail and run.data.get("trail") == trail):
            continue
        out.append({"id": run.id, "flow": run.data.get("flow", ""), "started": run.data.get("started", ""),
                    "status": runs.shown_status(run.folder, run.data)[0], "name": names.of_run(run.folder, run.data)})
    return out


def of(workspace: Workspace, run_id: str) -> dict:
    """KeyError: no such run."""
    run = runs.load(workspace, run_id)
    data = run.data
    status, reason = runs.shown_status(run.folder, data)
    plan = _latest(data, "instructions") or _latest(data, "draft")
    goal = prompts.section(plan, "Goal") or prompts.section(_latest(data, "text"), "Root cause")
    files, roles = _files(data), {c.get("role") for c in data.get("calls", [])}
    if files:
        so_far = f"It changed {len(files)} file(s)."
    elif roles & set(WRITES):
        so_far = "An agent worked on the code; the changed files are in its trail."
    elif plan:
        so_far = "It wrote a plan. It changed no code."
    else:
        so_far = "It changed no code."
    if status == "waiting":
        asks = reason.split(" Resume with ")[0].strip()
        stopped = ("It needs your yes to the plan before it starts the work." if asks == "approve and continue?" and plan
                   else f"It asks: {asks}")
    elif status == "interrupted":
        steps = [e.get("step", "") for e in run.events() if re.match(r"\d+ ", str(e.get("step", "")))]
        stopped = "mush ended in the middle of the run" + (f", at the step \"{steps[-1]}\"." if steps else ".")
    else:
        stopped = reason
    everything = runs.summaries(workspace)
    later = _later(workspace, run_id, data, everything)
    link = links(everything).get(run_id) or {}
    done = next((r for r in later if link.get("replaced") and r["id"] == link["to"]), None)
    return {"id": run_id, "flow": data.get("flow", ""), "status": status, "started": data.get("started", ""),
            "name": names.of_run(run.folder, data), "goal": clip(goal or data.get("task", "")), "so_far": so_far,
            "files": files, "stopped": stopped, "plan": plan, "later": later, "done_later": done,
            "resume": f"mush {data.get('flow', '')} --resume {run_id}"}


def close(workspace: Workspace, run_id: str) -> None:
    """The person does not need this run. Its files stay, and `--resume` still continues it."""
    run = runs.load(workspace, run_id)
    status, _ = runs.shown_status(run.folder, run.data)
    if status not in OPEN:
        raise ValueError(f"run {run_id} is {status}; only a run that waits, is blocked or was interrupted can be closed")
    run.finish("stopped", CLOSED)
    run.event("stopped", CLOSED)
