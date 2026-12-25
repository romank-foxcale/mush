"""The Timeline of the Work page (mush/timeline.py).

| Request | What it does |
|---|---|
| GET /api/timeline | tasks, cards of the person and new topics with their days; Trello as of the last look |
| POST /api/timeline/look | read the dates of the cards again; reads only |
| POST /api/timeline/dates {id, start, due} | set the days of a task or a card, also in Trello; a topic becomes a task; a key that is not there stays |
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from mush import apps, cards, inbox, timeline


def _workspace(path: Path):
    from mush.ui.storage_api import _workspace as ws
    return ws(path)


def _err(message: str) -> dict[str, Any]:
    return {"ok": False, "errors": [{"where": "timeline", "message": message}]}


def report(path: Path) -> tuple[int, dict[str, Any]]:
    ws = _workspace(path)
    return 200, {"ok": True, "items": timeline.items(ws), "topics": timeline.topics(ws), "at": cards.load(ws)["dates"].get("at", 0),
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
        else:
            return 404, _err(f"no action '{action}'")
    except KeyError as error:
        return 404, _err(str(error).strip("'\""))
    except (ValueError, apps.AppError) as error:   # CardError, InboxError and TaskError too
        return 422, _err(str(error))
    return 200, {**report(path)[1], **more}
