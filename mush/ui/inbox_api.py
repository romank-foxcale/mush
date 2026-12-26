"""The Inbox page: what the routines `slack-inbox`, `trello-inbox` and `notion-inbox` found (mush/inbox.py).

| Request | What it does |
|---|---|
| GET /api/inbox | for each app: the topics, the last check, and the progress of a check that runs now |
| POST /api/inbox/run {kind} | start one check of `slack`, `trello` or `notion` in the background |
| POST /api/inbox/learn {kind, ids} | propose facts for the memory from these topics, in the background (no ids: all new ones) |
| POST /api/inbox/fact {id, number, action, summary, body} | `save` one proposed fact to the memory, `skip` it, or `keep` a sentence of the person; {kind, action: `save-all`} saves every open one |
| POST /api/inbox/add {ids} or {id, text, as, event, again} | put topics on the timeline: work as a task with its deadline, a meeting as an event |
| POST /api/inbox/undo {ids} | take back what `add` made |
| POST /api/inbox/asked {ids} | do not ask again whether to add these |
| POST /api/inbox/act {id, action, text, task, fix_when} | make a task, lesson, debt or issue of a topic, or mark it done / new |
"""

from __future__ import annotations

import threading
import time
from pathlib import Path
from typing import Any

from mush import inbox, keep, knowledge, tasks

JOBS: dict[str, dict[str, Any]] = {kind: {"thread": None, "say": "", "error": ""} for kind in inbox.APPS}
LEARN: dict[str, Any] = {"thread": None, "say": "", "error": "", "kind": "", "done": 0, "total": 0, "started": 0.0}   # one at a time, for all apps
START = threading.Lock()


def _workspace(path: Path):
    from mush.ui.storage_api import _workspace as ws
    return ws(path)


def _err(message: str) -> dict[str, Any]:
    return {"ok": False, "errors": [{"where": "inbox", "message": message}]}


def _here(kind: str) -> bool:
    return bool(JOBS[kind]["thread"] and JOBS[kind]["thread"].is_alive())


def _app(ws, kind: str) -> dict[str, Any]:
    order, job, here = {who: n for n, who in enumerate(inbox.WHO)}, JOBS[kind], _here(kind)
    out = {"title": inbox.APPS[kind].title, "items": [], "last": {}, "first_days": inbox.APPS[kind].first_days,
           "running": here or inbox.running(ws, kind), "say": job["say"] if here else "", "error": "" if here else job["error"],
           "places": [p for n, s in inbox.sources_of(ws, kind).items() for p in inbox.places_of(kind, n, s)]}
    if out["running"]:
        out["progress"] = inbox.progress(ws, kind)
    try:
        data = inbox.load(ws, kind)
    except inbox.InboxError as error:   # one broken file must not hide the other apps
        return {**out, "error": str(error)}
    for item in data["items"]:
        item["plan"] = inbox.plan(item)
    return {**out, "items": sorted(data["items"], key=lambda x: (order[x["who"]], -float(x["latest"]))), "last": data["last"]}


def _waiting(ws) -> list[str]:
    """The runs that wait for the person: a changed fact stops them from continuing (`runs.inputs`)."""
    from mush.ui import dashboard_api
    return [x["run"] for x in dashboard_api.needs(ws) if x.get("kind") == "run"]


def report(path: Path) -> tuple[int, dict[str, Any]]:
    ws = _workspace(path)
    learning = bool(LEARN["thread"] and LEARN["thread"].is_alive())
    return 200, {"ok": True, "apps": {kind: _app(ws, kind) for kind in inbox.APPS}, "me": inbox.person(ws)[0],
                 "learn": {"running": learning, "kind": LEARN["kind"], "say": LEARN["say"], "error": "" if learning else LEARN["error"],
                           "progress": {k: LEARN[k] for k in ("done", "total", "started")} | {"unit": "topics", "doing": LEARN["say"]}},
                 "now": time.time(),
                 "waiting": _waiting(ws),
                 "tasks": [{"id": t.id, "name": t.name} for t in tasks.load_all(ws) if t.status == "open" and t.id != inbox.GENERAL]}


def start(path: Path, payload: dict[str, Any], call=None) -> tuple[int, dict[str, Any]]:
    ws, kind = _workspace(path), str(payload.get("kind") or "")
    if kind not in inbox.APPS:
        return 422, _err("choose slack, trello or notion")
    job = JOBS[kind]
    with START:
        if _here(kind) or inbox.running(ws, kind):
            return 409, _err(f"a {inbox.APPS[kind].title} check runs already")
        job.update(say="starting", error="")

        def work() -> None:
            try:
                from mush.flows import real_runtime
                say = lambda text: job.update(say=str(text))  # noqa: E731
                ask, before = call or real_runtime(ws, say=say).call, {x["id"]: x["latest"] for x in inbox.load(ws, kind)["items"]}
                inbox.run(ws, kind, ask, say)
                keep.after_inbox(ws, kind, before, ask, say)
            except Exception as error:   # the page shows it
                job["error"] = f"{type(error).__name__}: {error}"[:400] if not isinstance(error, inbox.InboxError) else str(error)

        job["thread"] = threading.Thread(target=work, daemon=True)
        job["thread"].start()
    return report(path)


def learn(path: Path, payload: dict[str, Any], call=None) -> tuple[int, dict[str, Any]]:
    ws, kind, ids = _workspace(path), str(payload.get("kind") or ""), payload.get("ids") or []
    if kind not in inbox.APPS or not isinstance(ids, list):
        return 422, _err("choose slack, trello or notion")
    with START:
        if LEARN["thread"] and LEARN["thread"].is_alive():
            return 409, _err("mush looks for knowledge already; wait until it ends")
        LEARN.update(say="starting", error="", kind=kind, done=0, total=0, started=time.time())

        def work() -> None:
            try:
                from mush.flows import real_runtime
                say = lambda text: LEARN.update(say=str(text))  # noqa: E731
                done = knowledge.propose(ws, kind, [str(i) for i in ids], call or real_runtime(ws, say=say).call, say,
                                         lambda done, total: LEARN.update(done=done, total=total))
                LEARN["say"] = f"{done['facts']} proposal(s) from {done['topics']} topic(s)"
                if done["failed"]:
                    LEARN["error"] = f"{done['failed']} group(s) of topics failed; click again to do only those"
            except Exception as error:   # the page shows it
                LEARN["error"] = str(error) if isinstance(error, inbox.InboxError) else f"{type(error).__name__}: {error}"[:400]

        LEARN["thread"] = threading.Thread(target=work, daemon=True)
        LEARN["thread"].start()
    return report(path)


def fact(path: Path, payload: dict[str, Any]) -> tuple[int, dict[str, Any]]:
    if payload.get("action") == "save-all":
        if payload.get("kind") not in inbox.APPS:
            return 422, _err("choose slack, trello or notion")
        saved, problems = knowledge.save_all(_workspace(path), payload["kind"])
        status, body = report(path)
        return status, {**body, "saved": saved, "problems": problems}
    try:
        if payload.get("action") == "keep":
            made = knowledge.keep(_workspace(path), str(payload.get("id") or ""), str(payload.get("summary") or ""))
            status, body = report(path)
            return status, {**body, "made": made}
        number = int(payload.get("number", -1))
        made = knowledge.decide(_workspace(path), str(payload.get("id") or ""), number, str(payload.get("action") or ""),
                                str(payload.get("summary") or ""), str(payload.get("body") or ""))
    except (ValueError, TypeError) as error:   # InboxError and CompanyError too
        return 422, _err(str(error))
    except KeyError as error:
        return 404, _err(str(error).strip("'\""))
    status, body = report(path)
    return status, {**body, "made": made}


def act(path: Path, payload: dict[str, Any]) -> tuple[int, dict[str, Any]]:
    try:
        made = inbox.act(_workspace(path), str(payload.get("id") or ""), str(payload.get("action") or ""), str(payload.get("text") or ""),
                         str(payload.get("task") or "").strip(), str(payload.get("fix_when") or ""), payload.get("event") if isinstance(payload.get("event"), dict) else None)
    except ValueError as error:   # InboxError, TaskError and DebtError too
        return 422, _err(str(error))
    except KeyError as error:
        return 404, _err(str(error).strip("'\""))
    status, body = report(path)
    return status, {**body, "made": made}


def plan(path: Path, action: str, payload: dict[str, Any]) -> tuple[int, dict[str, Any]]:
    """`add`, `undo` and `asked`. With several ids, one that fails does not stop the others."""
    ws, ids, added, problems = _workspace(path), payload.get("ids"), [], []
    many = isinstance(ids, list)
    ids = [str(i) for i in ids] if many else [str(payload.get("id") or "")]
    if action == "asked":
        inbox.asked(ws, ids)
    for item_id in ids if action != "asked" else []:
        try:
            if action == "undo":
                inbox.undo(ws, item_id)
            elif many:
                added.append({"topic": item_id, **inbox.add(ws, item_id)})
            else:
                event = payload.get("event")
                added.append({"topic": item_id, **inbox.add(ws, item_id, str(payload.get("text") or ""), str(payload.get("as") or ""),
                                                            event if isinstance(event, dict) else None, bool(payload.get("again")))})
        except KeyError as error:
            problems.append(str(error).strip("'\""))
        except ValueError as error:   # InboxError, EventError and TaskError
            problems.append(str(error))
    if problems and (not many or len(problems) == len(ids)):
        return 422, {"ok": False, "errors": [{"where": "inbox", "message": m} for m in dict.fromkeys(problems)]}
    status, body = report(path)
    return status, {**body, "added": added, "problems": problems}
