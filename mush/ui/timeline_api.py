"""The Timeline of the Work page (mush/timeline.py).

| Request | What it does |
|---|---|
| GET /api/timeline | tasks, cards of the person and new topics with their days; Trello as of the last look |
| POST /api/timeline/look | read the dates of the cards again; reads only |
| POST /api/timeline/dates {id, start, due} | set the days of a task or a card, also in Trello; a topic becomes a task or an event; a key that is not there stays |
| POST /api/timeline/event {id, title, day, end, time, note, link} | add an event, or with an id change it |
| POST /api/timeline/event-delete {id} | delete an event |
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from mush import apps, cards, events, inbox, timeline


def _workspace(path: Path):
    from mush.ui.storage_api import _workspace as ws
    return ws(path)


def _err(message: str) -> dict[str, Any]:
    return {"ok": False, "errors": [{"where": "timeline", "message": message}]}


def report(path: Path) -> tuple[int, dict[str, Any]]:
    ws = _workspace(path)
    try:
        items = timeline.items(ws)
    except events.EventError as error:
        return 422, _err(str(error))
    return 200, {"ok": True, "items": items, "topics": timeline.topics(ws), "at": cards.load(ws)["dates"].get("at", 0),
                 "can_read": apps.ready("trello", cards.account(ws)) and any(s.get("board") for s in inbox.sources_of(ws, "trello").values()),
                 "can_write": cards.can_write(ws)}


def act(path: Path, action: str, payload: dict[str, Any]) -> tuple[int, dict[str, Any]]:
    ws, more = _workspace(path), {}
    try:
        if action == "look":
            cards.look_dates(ws)
        elif action == "dates":
            new = {k: payload[k] for k in ("start", "due") if isinstance(payload.get(k), str)}
            if not new:
                return 422, _err("give a start or a due day")
            more = {"id": timeline.set_dates(ws, str(payload.get("id") or ""), new)}
        elif action == "event":
            given = {k: str(payload[k] or "") for k in ("title", "day", "end", "time", "note", "link") if k in payload}
            event_id = str(payload.get("id") or "")
            if event_id:
                events.edit(ws, event_id, **given)
            else:
                event_id = events.add(ws, **given)
            more = {"id": event_id}
        elif action == "event-delete":
            events.remove(ws, str(payload.get("id") or ""))
        else:
            return 404, _err(f"no action '{action}'")
    except KeyError as error:
        return 404, _err(str(error).strip("'\""))
    except (ValueError, apps.AppError) as error:   # CardError, InboxError and TaskError too
        return 422, _err(str(error))
    return 200, {**report(path)[1], **more}
