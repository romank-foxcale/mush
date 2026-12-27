"""The Sessions page: every task (T042), its runs, PRs, debts and issues, and the shared/local switch (plans/core.md, A).

| Request                                   | What it does                                                    |
|-------------------------------------------|-----------------------------------------------------------------|
| GET /api/tasks                            | the tasks, the setting and where the files are                  |
| GET /api/tasks/<id>                       | one task, a short line for each of its runs, its debts and issues |
| POST /api/tasks/new {title}               | a new task                                                      |
| POST /api/tasks/status {id, status, summary} | open, done or dropped; a summary is optional                  |
| POST /api/tasks/move {run, id}            | move a run to another task                                      |
| POST /api/tasks/rename {id, name}         | name a task or a run; '' brings the automatic name back         |
| POST /api/tasks/share {share}             | switch shared/local: moves the files once, writes [tasks] share |
| POST /api/tasks/migrate                   | tasks from the runs that have none                              |
| GET /api/tasks/recap/<run>                | what an unfinished run was about, and later runs (mush.recap)    |
| POST /api/tasks/close-run {run}           | the person does not need an unfinished run: it is stopped       |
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
    seen = recap.overview(ws, task_list=found)   # which runs a later run replaced, and the group of each task: open, review, closed
    where = tasks.folder(ws)
    rel = where.relative_to(ws.root).as_posix() if where.is_relative_to(ws.root) else str(where)
    return 200, {"ok": True, "tasks": [{**t.as_dict(), **seen["groups"].get(t.id, {})} for t in found], "links": seen["links"],
                 "settings": tasks.settings(ws), "folder": rel,
                 "counts": {s: sum(1 for t in found if t.status == s) for s in tasks.STATUSES}}


def one(path: Path, task_id: str) -> tuple[int, dict[str, Any]]:
    from mush.flows import runs
    ws = _workspace(path)
    try:
        task = tasks.get(ws, task_id)
    except tasks.TaskError as error:
        return 404, _err(str(error))
    out = []
    for run_id in task.get("runs"):
        folder = runs.folder(ws) / run_id
        data = runs.read_state(folder) if runs.has_state(folder) else None
        if data is None:
            out.append({"id": run_id, "missing": True})
            continue
        status, reason = runs.shown_status(folder, data)
        tokens = [c.get("tokens") or {} for c in data.get("calls", [])]
        packs = sorted(p.name for p in (folder / "context").glob("*.md")) if (folder / "context").is_dir() else []
        out.append({"id": run_id, "flow": data.get("flow"), "context": packs, "known": data.get("known_before", ""), "status": status, "reason": reason,
                    "started": data.get("started"), "updated": data.get("updated"), "trail": data.get("trail"),
                    "task": (data.get("task") or "")[:300], "name": names.of_run(folder, data), "calls": len(data.get("calls", [])),
                    "tokens": sum(int(t.get(k) or 0) for t in tokens for k in ("input", "cached", "output"))})
    from mush import debts, tasklog
    log = tasklog.read(ws, task_id)
    named = {*task.get("debts"), *task.get("issues")}
    items = [{"id": n.get("id"), "kind": n.get("kind"), "summary": n.get("summary") or "", "fix_when": n.get("fix_when") or "",
              "open": n.get("status") == "active", "repeats": debts.repeats(str(n.get("summary") or ""))} for n in debts.all_items(ws) if n.get("id") in named]
    from mush.ui.dashboard_api import needs
    asked = [n for n in needs(ws) if n["kind"] != "run" and n["task"] == task_id]
    return 200, {"ok": True, "items": items, "asked": asked, "dates": timeline.dates_of(ws, task), "task": {**task.as_dict(), **recap.overview(ws)["groups"].get(task_id, {})}, "runs": out, "total": tasklog.total(log), "log": log}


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


def act(path: Path, action: str, payload: dict[str, Any]) -> tuple[int, dict[str, Any]]:
    ws = _workspace(path)
    try:
        if action == "new":
            title = str(payload.get("title") or "").strip()
            if not title:
                return 422, _err("a task needs a title", "title")
            task = tasks.new(ws, title, "ui", str(payload.get("area") or ""))
            return 200, {"ok": True, "id": task.id, **report(path)[1]}
        if action == "status":
            summary = payload.get("summary")
            tasks.set_status(ws, str(payload.get("id") or ""), str(payload.get("status") or ""),
                             summary if isinstance(summary, str) else None)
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
