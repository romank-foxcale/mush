"""Fix now: one agent checks and fixes the open issues or debts that the person selected (`mush issue fix`, `mush debt fix`).

| Selected | Task | Branch |
|---|---|---|
| issues of one task | that task | the trail of its newest work run, else a new one |
| the same, when that branch is merged, or the task was dropped, or is closed with no branch | a new task | a new trail |
| debts, or issues of T000 or of several tasks | a new task | a new trail |

It is a `do` run, so its borders are the same: the gate, the review, the person's yes. The agent first checks that each
problem is real. mush closes an item only when the run ends done, changed something, and names it in `## Fixes`. An
item that is no problem (`## Not a problem`) stays open with the reason (`refuted`) until the person drops it.

An item about files that no trail has (the memory of a hub, a `.git` folder) goes to the chat of the task instead.
"""

from __future__ import annotations

import json
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from mush import debts, names, notes, tasks
from mush.workspace import Workspace, WorkspaceError, git

EXCERPT = 3000    # characters of the reply that found the item
FILES = 60        # changed files of the branch that the text names
LIMIT = 10        # items of one run


@dataclass
class Place:
    task: str = ""      # '' : a new task
    trail: str = ""     # '' : a new trail
    why: str = ""       # for the person: why it is a new task


def load(workspace: Workspace, ids: list[str]) -> list[notes.Note]:
    """The open items, all of one kind. DebtError says what is wrong."""
    ids = list(dict.fromkeys(ids))
    if not ids or len(ids) > LIMIT:
        raise debts.DebtError(f"name 1 to {LIMIT} debts or issues")
    if len({debts.kind_of(i) for i in ids}) > 1:
        raise debts.DebtError("fix debts and issues in separate runs")
    found = [debts.load(workspace, i) for i in ids]
    for note in found:
        if note.get("status") != "active":
            raise debts.DebtError(f"{note.get('id')} is closed already")
    works = fixing(workspace)
    for i in ids:
        if i in works:
            raise debts.DebtError(f"the run {works[i]} is on {i} already; see it in Sessions, or continue it with `mush do --resume {works[i]}`")
    return found


def fixing(workspace: Workspace) -> dict[str, str]:
    """{item: run} of the fix runs that work or wait for the person."""
    from mush.flows import runs
    return {i: r.id for r in runs.summaries(workspace) if r.data.get("fix_items") and runs.shown_status(r.folder, r.data)[0] in ("running", "waiting")
            for i in r.data["fix_items"]}


def outside(workspace: Workspace, note: notes.Note) -> bool:
    """Whether the item is only about files that a trail does not have."""
    files = note.get("files") or []
    files = [str(f).replace("\\", "/").removeprefix("./") for f in files] if isinstance(files, list) else []
    repos = workspace.repos() if workspace.hub else {}
    return bool(files) and all(".git" in f.split("/") or workspace.hub and f.split("/")[0] not in repos for f in files)


def _pr_state(workspace: Workspace, pr: str) -> tuple[str, str]:
    """(state, branch) of `<repo>#<n>` on GitHub."""
    from mush.review import gh
    repo, _, number = pr.partition("#")
    base = workspace.repos().get(repo)
    if base is None or not number.isdecimal():
        return "", ""
    data = json.loads(gh(["pr", "view", number, "--json", "state,headRefName"], base))
    return str(data.get("state") or ""), str(data.get("headRefName") or "")


def place(workspace: Workspace, found: list[notes.Note], pr_state: Callable[[Workspace, str], tuple[str, str]] = _pr_state) -> Place:
    from mush.flows import runs
    owners = {str(n.get("from_task")) for n in found}
    if found[0].get("kind") == "debt":
        return Place(why="a debt is work of its own")
    if len(owners) > 1:
        return Place(why="the issues come from several tasks")
    owner = owners.pop()
    if owner == "T000":
        return Place(why="the issue belongs to no task")
    task = tasks.get(workspace, owner)
    if task.status == "dropped":
        return Place(why=f"{owner} was dropped")
    trail = ""
    for run_id in sorted(task.get("runs"), reverse=True):
        data = runs.summary(runs.folder(workspace) / run_id) or {}
        name = str(data.get("trail") or "")
        if name and tasks.is_work(data) and any(git(base, "show-ref", "--verify", "--quiet", f"refs/heads/{name}", check=False).returncode == 0
                                                for base in workspace.repos().values() if (base / ".git").exists()):
            trail = name
            break
    if not trail:
        return Place(owner) if task.status in tasks.LIVE else Place(why=f"{owner} is closed and has no branch")
    for pr in task.get("prs"):
        try:
            state, branch = pr_state(workspace, pr)
        except (WorkspaceError, ValueError) as error:   # never a guess: a commit on a merged branch goes nowhere
            raise debts.DebtError(f"mush cannot see if {pr} is merged: {error}") from None
        if branch == trail and state == "MERGED":
            return Place(why=f"{pr} is merged")
    return Place(owner, trail)


def make_task(workspace: Workspace, found: list[notes.Note], title: str = "") -> str:
    """The task that fixes the items: one that was made for them and has no run yet, else a new one."""
    ids = [str(n.get("id")) for n in found]
    for task in tasks.load_all(workspace):
        if task.status in tasks.LIVE and not task.get("runs") and set(ids) <= {m.group(0) for f in task.get("from") for m in debts.ID.finditer(f)}:
            return task.id
    task = tasks.new(workspace, title or _name(found), ids[0], found[0].area or "")
    for i in ids[1:]:
        task.add("from", i)
    for owner in dict.fromkeys(str(n.get("from_task")) for n in found):
        if owner != "T000":
            task.add("related", owner)
    tasks.save(workspace, task)
    return task.id


def _name(found: list[notes.Note]) -> str:
    first = f"Fix {found[0].get('id')}: {found[0].get('summary')}"
    return names.short(first) if len(found) == 1 else f"Fix {len(found)} {found[0].get('kind')}s: {', '.join(str(n.get('id')) for n in found)}"[:names.NAME_MAX]


def _quote(text: str) -> str:
    """Text of other people and agents: it is quoted, so none of its lines is a part of the task."""
    return "\n".join("> " + line for line in text.strip().splitlines())


def _seen(workspace: Workspace, note: notes.Note) -> str:
    """The part of the reply that found the item: what the agent saw at that time."""
    from mush.flows import runs
    needle = " ".join(str(note.get("summary") or "").split())[:60]
    for ref in note.get("evidence") or []:
        folder = runs.folder(workspace) / str(ref).removeprefix("run:")
        data = runs.read_state(folder) if str(ref).startswith("run:") and runs.has_state(folder) else None
        for state in (data or {}).get("nodes", {}).values():
            for text in _texts(state.get("result")):
                at = text.find(needle) if needle else -1
                if at >= 0:
                    start = max(0, at - EXCERPT // 2)
                    return text[start:start + EXCERPT]
    return ""


def _texts(value: Any) -> list[str]:
    if isinstance(value, str):
        return [value]
    inner = value.values() if isinstance(value, dict) else value if isinstance(value, list) else ()
    return [t for v in inner for t in _texts(v)]


def _changed(workspace: Workspace, trail: str) -> list[str]:
    """The files that the branch changed so far, with the ones that are not committed."""
    from mush import trails
    out = []
    for repo, base in workspace.repos().items():
        folder = trails.path(workspace, trail, repo)
        if not (folder / ".git").exists():
            continue
        start = git(folder, "merge-base", "HEAD", trails.default_branch(base), check=False).stdout.strip()
        listed = git(folder, "diff", "--name-only", start, check=False).stdout.splitlines() if start else []
        listed += git(folder, "ls-files", "--others", "--exclude-standard", check=False).stdout.splitlines()
        out += [f"{repo}/{f}" if workspace.hub else f for f in listed]
    return list(dict.fromkeys(out))


def text(workspace: Workspace, found: list[notes.Note], where: Place) -> str:
    """The task text of the run: the items in full, what found them, and what the branch has already."""
    from mush import redact
    kind = str(found[0].get("kind"))
    many = f"these {len(found)} {kind}s" if len(found) > 1 else f"this {kind}"
    out = [f"Goal: Fix {many} of earlier work: {', '.join(str(n.get('id')) for n in found)}. Check each one first: it can be wrong or already "
           "fixed. Fix only these problems.", "", "Known:"]
    for n in found:
        files = ", ".join(n.get("files") or [])
        out += ["", f"{n.get('id')} (found in {n.get('from_task')})", _quote(str(n.get("summary") or "")), *([_quote(n.body)] if n.body.strip() else [])]
        out += [f"Files: {files}"] if files else []
        out += [f"Agreed to fix it when: {n.get('fix_when')}"] if n.get("fix_when") else []
        if seen := _seen(workspace, n):
            out += ["What the agent that found it wrote then:", _quote(seen)]
    for owner in dict.fromkeys(str(n.get("from_task")) for n in found):
        try:
            task = tasks.get(workspace, owner)
        except (KeyError, tasks.TaskError):
            continue
        if owner != "T000":
            out += ["", f"The task {owner}: {' '.join(task.title.split())}", *([_quote(task.summary)] if task.summary.strip() else [])]
    if where.trail and (files := _changed(workspace, where.trail)):
        out += ["", "Your folder has the work of that task so far. It changed these files; keep that work:", *(f"- {f}" for f in files[:FILES]),
                *([f"- and {len(files) - FILES} more"] if len(files) > FILES else [])]
    out += ["", "Done when: each problem above is fixed, with a test that fails without the fix where a test can show it, or you proved that it is no problem.",
            "Proof: in your last reply, name each id once: in `## Fixes` when your change fixes it, or in a section `## Not a problem` as "
            "`- <id> -- why: <what you checked and saw>`. An id that you name in neither one stays open."]
    return redact.deep({"text": "\n".join(out)})["text"]


def message(ids: list[str], task: str) -> str:
    """What the chat of the task gets for an item that no trail can fix. One line of plain words: it goes through a command line."""
    kind = debts.kind_of(ids[0])
    files = ", ".join(f"memory/{debts.KINDS[kind][1]}/{i}.md" for i in ids)
    return (f"Please look at {files}. First check that the problem is real and tell me what you see. If it is real, propose the fix and wait for my yes. "
            f"After the fix, run: mush {kind} fixed ID {task} (with the id of each one). If it is no problem, tell me why.")


def start(rt: Any, ids: list[str], pr_state: Callable[[Workspace, str], tuple[str, str]] = _pr_state):
    """Start the run and return it when it ends."""
    from mush.flows import engine, runs
    ws = rt.workspace
    found = load(ws, ids)
    if away := [str(n.get("id")) for n in found if outside(ws, n)]:
        raise debts.DebtError(f"{', '.join(away)}: its files are not in a repo of a trail; use Fix now on the pages, which asks the chat of the task")
    where = place(ws, found, pr_state)
    if where.trail and (busy := next((r.id for r in runs.summaries(ws) if r.data.get("trail") == where.trail
                                      and runs.shown_status(r.folder, r.data)[0] == "running"), "")):
        raise debts.DebtError(f"the run {busy} works on the branch {where.trail} now; start the fix when it ended")
    body = text(ws, found, where)
    task = where.task or make_task(ws, found)
    if not where.task:
        rt.say(f"new task {task}: {where.why}")
    elif tasks.get(ws, task).status == "done":
        tasks.set_status(ws, task, "open")   # its pull request is still open, and it gets more work
    for note in found:
        if note.get("refuted"):   # the person wants it fixed all the same
            note.fields.pop("refuted")
            debts.write(ws, note)
    areas = [a for a in dict.fromkeys(n.area for n in found) if a and a in (ws.config.data.get("areas") or {})]
    return engine.start(rt, "do", body, engine.Options(task=task, trail=where.trail or None, areas=areas, name=_name(found)),
                        {"fix_items": [str(n.get("id")) for n in found]})


def describe(workspace: Workspace, ids: list[str]) -> list[str]:
    found = load(workspace, ids)
    where = place(workspace, found)
    return [f"would run `do` on {', '.join(str(n.get('id')) for n in found)}: " + (f"task {where.task}, " + (f"branch {where.trail}" if where.trail else "a new branch")
            if where.task else f"a new task ({where.why})"), "", text(workspace, found, where)]


def not_real(section: str) -> dict[str, str]:
    """{id: why} of `## Not a problem`. An id with no reason is not an answer."""
    return {m.group(0): i.why for i in debts.items(section) if (m := debts.ID.match(i.summary.lstrip("`*["))) and i.why}


def finish(engine_run: Any) -> None:
    """At the end of a fix run that is done: what counts as fixed, and what the agent says is no problem."""
    data, ws = engine_run.data, engine_run.ws
    mine = set(data.get("fix_items") or [])
    if not mine:
        return
    changed = any(t.get("files") for t in (data.get("free") or {}).get("turns", []))
    claimed = mine & set(data.get("fixes", [])) if not changed else set()
    if claimed:
        data["fixes"] = [i for i in data["fixes"] if i not in mine]
        engine_run.event("fixes", f"{', '.join(sorted(claimed))}: the agent says fixed, but the run changed nothing; it stays open")
    fixed = set(data.get("fixes", []))
    for item_id, why in (data.get("not_real") or {}).items():
        if item_id not in mine or item_id in fixed:
            continue
        try:
            note = debts.load(ws, item_id)
            note.fields["refuted"] = debts.one_line(why)
            debts.write(ws, note)
        except (debts.DebtError, OSError) as error:
            engine_run.event("fixes", f"{item_id}: {error}")
            continue
        engine_run.event("fixes", f"{item_id} is no problem, the agent says: {why[:200]}; you decide")
    if left := sorted(mine - fixed - claimed - set(data.get("not_real") or {})):
        engine_run.event("fixes", f"{', '.join(left)}: no answer of the agent; it stays open")
