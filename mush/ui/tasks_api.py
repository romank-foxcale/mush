"""The Tasks page: every task (T042), its runs, PRs, debts and issues, and the shared/local switch (plans/core.md, A).

| Request                                   | What it does                                                    |
|-------------------------------------------|-----------------------------------------------------------------|
| GET /api/tasks                            | the tasks, the setting and where the files are                  |
| GET /api/tasks/<id>                       | one task with a short line for each of its runs                 |
| POST /api/tasks/new {title}               | a new task                                                      |
| POST /api/tasks/status {id, status, summary} | open, done or dropped; a summary is optional                  |
| POST /api/tasks/move {run, id}            | move a run to another task                                      |
| POST /api/tasks/share {share}             | switch shared/local: moves the files once, writes [tasks] share |
| POST /api/tasks/migrate                   | tasks from the runs that have none                              |
| GET /api/tasks/context/<run>/<file>       | what one step of a run knew (its context pack)                  |
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from mush import tasks


def _workspace(path: Path):
    from mush.ui.storage_api import _workspace as ws
    return ws(path)


def _err(message: str, where: str = "tasks") -> dict[str, Any]:
    return {"ok": False, "errors": [{"where": where, "message": message}]}


def report(path: Path) -> tuple[int, dict[str, Any]]:
    ws = _workspace(path)
    found = tasks.load_all(ws)
    where = tasks.folder(ws)
    rel = where.relative_to(ws.root).as_posix() if where.is_relative_to(ws.root) else str(where)
    return 200, {"ok": True, "tasks": [t.as_dict() for t in found], "settings": tasks.settings(ws), "folder": rel,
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
        tokens = [c.get("tokens") or {} for c in data.get("calls", [])]
        packs = sorted(p.name for p in (folder / "context").glob("*.md")) if (folder / "context").is_dir() else []
        out.append({"id": run_id, "flow": data.get("flow"), "context": packs, "known": data.get("known_before", ""), "status": data.get("status"), "reason": data.get("reason", ""),
                    "started": data.get("started"), "updated": data.get("updated"), "trail": data.get("trail"),
                    "task": (data.get("task") or "")[:300], "calls": len(data.get("calls", [])),
                    "tokens": sum(int(t.get("input", 0)) + int(t.get("output", 0)) for t in tokens)})
    from mush import tasklog
    log = tasklog.read(ws, task_id)
    return 200, {"ok": True, "task": task.as_dict(), "runs": out, "total": tasklog.total(log), "log": log}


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
    except tasks.TaskError as error:
        return 422, _err(str(error))
    except KeyError as error:
        return 404, _err(str(error).strip("'\""))
    return 200, report(path)[1]
