"""The Sessions page: every task (T042), its runs, PRs, debts and issues, and the shared/local switch (plans/core.md, A).

| Request                                   | What it does                                                    |
|-------------------------------------------|-----------------------------------------------------------------|
| GET /api/tasks                            | the tasks, the setting and where the files are                  |
| GET /api/tasks/<id>                       | one task, a short line for each of its runs, its debts and issues |
| POST /api/tasks/new {title}               | a new task                                                      |
| POST /api/tasks/status {id, status, summary, why} | open, hold (why: what it waits for), done or dropped; a summary is optional |
| POST /api/tasks/close-ended {ids}         | close finished tasks, each on the day of its newest run          |
| POST /api/tasks/move {run, id}            | move a run to another task                                      |
| POST /api/tasks/rename {id, name}         | name a task or a run; '' brings the automatic name back         |
| POST /api/tasks/share {share}             | switch shared/local: moves the files once, writes [tasks] share |
| POST /api/tasks/migrate                   | tasks from the runs that have none                              |
| GET /api/tasks/recap/<run>                | what an unfinished run was about, and later runs (mush.recap)    |
| POST /api/tasks/close-run {run}           | the person does not need an unfinished run: it is stopped       |
| POST /api/tasks/chat {id, app}            | open the agent chat of the task again (mush.chat); app: the app opens the terminal |
| POST /api/tasks/continue {id}             | the newest run, when it did not end, goes on in a terminal      |
| GET /api/tasks/context/<run>/<file>       | what one step of a run knew (its context pack)                  |
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from mush import names, recap, tasks, timeline


def _workspace(path: Path):
    from mush.ui.storage_api import _workspace as ws
    return ws(path)


def _err(message: str, where: str = "tasks") -> dict[str, Any]:
    return {"ok": False, "errors": [{"where": where, "message": message}]}


def report(path: Path) -> tuple[int, dict[str, Any]]:
    ws = _workspace(path)
    found = tasks.load_all(ws)
    from mush.flows import runs
    from mush.ui import dashboard_api as home
    all_runs = runs.summaries(ws)
    seen = recap.overview(ws, all_runs, task_list=found)   # which runs a later run replaced, and the group of each task: open, review, closed
    asked = [*home.not_held(home.needs(ws, all_runs), seen["groups"]), *home.stuck(all_runs, found, seen)]   # what needs the person: the same count as on Home
    needs = {row["id"]: {k: row[k] for k in ("runs", "lessons", "debts", "issues")} for row in home.by_task(asked, home.items(ws), found, seen["groups"])}
    where = tasks.folder(ws)
    rel = where.relative_to(ws.root).as_posix() if where.is_relative_to(ws.root) else str(where)
    return 200, {"ok": True, "tasks": [{**t.as_dict(), **seen["groups"].get(t.id, {}), "needs": needs.get(t.id)} for t in found],
                 "asked": sorted({x["run"] for x in asked}), "links": seen["links"],
                 "settings": tasks.settings(ws), "folder": rel,
                 "counts": {s: sum(1 for t in found if t.status == s) for s in tasks.STATUSES}}


def one(path: Path, task_id: str) -> tuple[int, dict[str, Any]]:
    from mush.flows import runs
    ws = _workspace(path)
    try:
        task = tasks.get(ws, task_id)
    except tasks.TaskError as error:
        return 404, _err(str(error))
    from mush import chatmap, flowsteps, outcome
    out, above = [], chatmap.parents({r.id: r.data for r in runs.summaries(ws)})
    for run_id in task.get("runs"):
        folder = runs.folder(ws) / run_id
        data = runs.read_state(folder) if runs.has_state(folder) else None
        if data is None:
            out.append({"id": run_id, "missing": True})
            continue
        status, reason = runs.shown_status(folder, data)
        result, why = outcome.of(folder, data)
        tokens = [c.get("tokens") or {} for c in data.get("calls", [])]
        packs = sorted(p.name for p in (folder / "context").glob("*.md")) if (folder / "context").is_dir() else []
        out.append({"id": run_id, "result": result, "why": why[:300], "flow": data.get("flow"), "context": packs, "known": data.get("known_before", ""), "status": status, "reason": reason,
                    "started": data.get("started"), "updated": data.get("updated"), "trail": data.get("trail"), "parent": above.get(run_id), "steps": flowsteps.of(folder),
                    "task": (data.get("task") or "")[:300], "name": names.of_run(folder, data), "calls": len(data.get("calls", [])),
                    "tokens": sum(int(t.get(k) or 0) for t in tokens for k in ("input", "cached", "output"))})
    from mush import debts, fixnow, tasklog, tasksummary
    log = tasklog.read(ws, task_id)
    named = {*task.get("debts"), *task.get("issues")}
    works = fixnow.fixing(ws)
    items = [{"id": n.get("id"), "refuted": n.get("refuted") or "", "fixing": works.get(str(n.get("id")), ""), "kind": n.get("kind"), "summary": n.get("summary") or "", "fix_when": n.get("fix_when") or "",
              "open": n.get("status") == "active", "repeats": debts.repeats(str(n.get("summary") or ""))} for n in debts.all_items(ws) if n.get("id") in named]
    from mush.ui.dashboard_api import needs
    asked = [n for n in needs(ws) if n["kind"] != "run" and n["task"] == task_id]
    return 200, {"ok": True, "items": items, "asked": asked, "dates": timeline.dates_of(ws, task), "task": {**task.as_dict(), "by_mush": tasksummary.by_mush(ws, task), **recap.overview(ws)["groups"].get(task_id, {})}, "runs": out, "total": tasklog.total(log), "log": log}


def run_recap(path: Path, run_id: str) -> tuple[int, dict[str, Any]]:
    try:
        from mush import proposals
        from mush.flows import runs
        ws = _workspace(path)
        run = runs.load(ws, run_id)
        asked = [{"kind": kind, "run": run_id, "text": text, "flow": run.data.get("flow"), "started": run.data.get("started", "")}
                 for kind, text in proposals.of_run(run)]
        return 200, {"ok": True, "recap": recap.of(ws, run_id), "asked": asked}
    except KeyError as error:
        return 404, _err(str(error).strip("'\""))


def pack(path: Path, run_id: str, name: str) -> tuple[int, dict[str, Any]]:
    """What one step of a run knew: its saved context pack (context/<step>-<role>.md)."""
    import re
    from mush.flows import runs
    ws = _workspace(path)
    if not re.fullmatch(r"[\w.-]+", run_id or "") or not re.fullmatch(r"[\w.-]+\.md", name or ""):
        return 404, _err("no such pack")
    file = runs.folder(ws) / run_id / "context" / name
    if not file.is_file():
        return 404, _err("no such pack")
    return 200, {"ok": True, "run": run_id, "name": name, "text": file.read_text(encoding="utf-8", errors="replace")}


def terminal(ws: Any, command: str) -> str:
    """Run `mush ...` in a new PowerShell window, where the person can answer its questions. Returns why it cannot. The
    command must be made of checked words only."""
    import shutil
    import subprocess
    import sys
    if sys.platform != "win32":
        return f"open a terminal and run: {command}"
    shell = shutil.which("pwsh") or shutil.which("powershell") or "powershell"
    line = f"Set-Location -LiteralPath '{str(ws.root).replace(chr(39), chr(39) * 2)}'; & '{sys.executable}' -m {command}"
    subprocess.Popen([shell, "-NoExit", "-Command", line], creationflags=subprocess.CREATE_NEW_CONSOLE)
    return ""


def continue_task(path: Path, task_id: str) -> tuple[int, dict[str, Any]]:
    """Open PowerShell with `mush <flow> --resume <run>` for the newest run of the task, when it did not end well.
    The person sees the run and answers its questions there. After a run that ended, the chat goes on (`open_chat`)."""
    import re
    from mush.flows import runs
    ws = _workspace(path)
    task = tasks.get(ws, task_id)
    run_id = max((r for r in task.get("runs") if f"-{runs.CHAT}-" not in r), default="")
    if not run_id:
        return 422, _err(f"{task_id} has no run to continue")
    run = runs.load(ws, run_id)
    status, _ = runs.shown_status(run.folder, run.data)
    if status == "running":
        return 422, _err(f"run {run_id} works now")
    if status in ("done", "rejected"):
        return 422, _err(f"run {run_id} is {status}; continue the task in its chat")
    words = [str(run.data.get("flow", "")), "--resume", run_id]
    if not all(re.fullmatch(r"[\w-]+", w) for w in words):
        return 422, _err(f"run {run_id} has a name that is not safe for a command")
    command = "mush " + " ".join(words)
    if refused := terminal(ws, command):
        return 422, _err(refused)
    if task.status != "open":
        tasks.set_status(ws, task_id, "open")
    return 200, {"command": command, **report(path)[1]}


def open_chat(path: Path, task_id: str, app: bool, fix: list[str] | None = None) -> tuple[int, dict[str, Any]]:
    """The agent chat of the task, in a new window. In the app (`app`) the app itself opens it, as one of its
    terminals. Each Continue is a run of the task (`chat.new_run`)."""
    import shutil
    import subprocess
    import sys
    from mush import chat
    ws = _workspace(path)
    found = chat.of_task(ws, task_id)
    if fix:   # debts or issues for the chat (mush.fixnow); the app gives them to its own terminal
        from mush import fixnow
        found.say(fixnow.message([str(n.get("id")) for n in fixnow.load(ws, fix)], task_id))
    run_id = ""
    if app:
        run_id = chat.new_run(ws, task_id, found)
    else:
        if sys.platform != "win32":
            command = f"claude --resume {found.session}" if found.resumed else "claude"
            return 422, _err(f"open a terminal in {found.folder} and run: {command}")
        if chat.process(found.session):
            return 422, _err(f"the chat of {task_id} is open already, in another terminal")
        from mush.app.terms import environment
        env = environment()
        if not shutil.which("claude", path=next((v for k, v in env.items() if k.upper() == "PATH"), None)):
            return 422, _err("Claude Code is not installed on this computer")
        subprocess.Popen(found.argv, cwd=found.folder, env=env, creationflags=subprocess.CREATE_NEW_CONSOLE)
        run_id = chat.new_run(ws, task_id, found)
    from mush import tasksummary
    tasksummary.went_on(ws, task_id)
    if tasks.get(ws, task_id).status not in tasks.LIVE:   # a look into the chat does not end a hold
        tasks.set_status(ws, task_id, "open")
    return 200, {"resumed": found.resumed, "run": run_id, **report(path)[1]}


def act(path: Path, action: str, payload: dict[str, Any]) -> tuple[int, dict[str, Any]]:
    ws = _workspace(path)
    try:
        if action == "chat":
            return open_chat(path, str(payload.get("id") or ""), payload.get("app") is True,
                             [str(i) for i in payload["fix"]] if isinstance(payload.get("fix"), list) else None)
        if action == "continue":
            return continue_task(path, str(payload.get("id") or ""))
        if action == "new":
            title = str(payload.get("title") or "").strip()
            if not title:
                return 422, _err("a task needs a title", "title")
            task = tasks.new(ws, title, "ui", str(payload.get("area") or ""))
            return 200, {"ok": True, "id": task.id, **report(path)[1]}
        if action == "status":
            summary = payload.get("summary")
            tasks.set_status(ws, str(payload.get("id") or ""), str(payload.get("status") or ""),
                             summary if isinstance(summary, str) else None, str(payload.get("why") or ""))
        elif action == "close-ended":
            from mush.flows import runs
            groups, by_id = recap.overview(ws)["groups"], {r.id: r.data for r in runs.summaries(ws)}
            for task_id in payload.get("ids") if isinstance(payload.get("ids"), list) else []:
                if groups.get(task_id, {}).get("ended"):   # it can have changed since the page was drawn
                    last = max((str(by_id[i].get("started") or "")[:10] for i in tasks.get(ws, task_id).get("runs") if i in by_id), default="")
                    tasks.set_status(ws, task_id, "done", day=last)
        elif action == "move":
            tasks.move_run(ws, str(payload.get("run") or ""), str(payload.get("id") or ""))
        elif action == "close-run":
            recap.close(ws, str(payload.get("run") or ""))
        elif action == "rename":   # a task or a run; an empty name brings the automatic one back
            tasks.rename(ws, str(payload.get("id") or ""), str(payload.get("name") or ""))
        elif action == "share":
            if not isinstance(payload.get("share"), bool):
                return 422, _err("share must be true or false", "share")
            moved, _ = tasks.set_share(ws, payload["share"])
            return 200, {"ok": True, "moved": moved, **report(path)[1]}
        elif action == "migrate":
            made = tasks.migrate(ws)
            return 200, {"ok": True, "made": [{"id": i, "title": t, "runs": r} for i, t, r in made], **report(path)[1]}
        else:
            return 404, _err(f"no action '{action}'")
    except ValueError as error:   # a TaskError too
        return 422, _err(str(error))
    except KeyError as error:
        return 404, _err(str(error).strip("'\""))
    return 200, report(path)[1]
