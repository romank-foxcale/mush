"""Events of the person: a meeting, a release or another thing that happens on a day. The timeline shows them.

An event is not work: it has no state, no run and no card. It lives in `.mush/events.json` (local, never in git), as
`{id, title, day, end, time, note, link, src, area}`. `end` is the last day ('' = one day), `time` is HH:MM or ''.
"""

from __future__ import annotations

import json
import os
import re
import time
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import date
from typing import Any

from mush.workspace import Workspace

ID, CLOCK = re.compile(r"E\d{1,6}"), re.compile(r"([01]\d|2[0-3]):[0-5]\d")
DAY = re.compile(r"\d{4}-\d{2}-\d{2}")
MAX = {"title": 200, "note": 2000, "link": 2000}
FIELDS = ("title", "day", "end", "time", "note", "link", "src", "area")


class EventError(ValueError):
    pass


def is_id(text: str) -> bool:
    return bool(ID.fullmatch(text))


def is_day(text: Any) -> bool:
    try:
        return isinstance(text, str) and bool(DAY.fullmatch(text)) and date.fromisoformat(text).year >= 2000
    except ValueError:
        return False


def when(raw: Any) -> dict[str, str] | None:
    """The day, the last day and the time that a model found; what is not valid is left out, and with no day there is nothing."""
    if not isinstance(raw, dict) or not is_day(raw.get("day")):
        return None
    end, clock = raw.get("end"), raw.get("time")
    return {"day": raw["day"], "end": end if is_day(end) and end > raw["day"] else "", "time": clock if isinstance(clock, str) and CLOCK.fullmatch(clock) else ""}


def _load(ws: Workspace) -> dict[str, Any]:
    path = ws.state / "events.json"
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return {"last": int(data["last"]), "events": [e for e in data["events"] if isinstance(e, dict)]}
    except FileNotFoundError:
        return {"last": 0, "events": []}
    except (ValueError, KeyError, TypeError):   # never write over a file that mush cannot read
        raise EventError(f"{path} is not valid; repair it or delete it") from None


def load_all(ws: Workspace) -> list[dict[str, Any]]:
    return _load(ws)["events"]


@contextmanager
def _change(ws: Workspace) -> Iterator[dict[str, Any]]:
    from mush.inbox import _locked
    with _locked(ws.state / "events.lock", 10):
        data = _load(ws)
        yield data
        path = ws.state / "events.json"
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, indent=1, ensure_ascii=False), encoding="utf-8", newline="\n")
        for attempt in range(40):   # Windows refuses the replace while a reader has the file open
            try:
                os.replace(tmp, path)
                break
            except PermissionError:
                if attempt == 39:
                    raise
                time.sleep(0.05)


def _checked(event: dict[str, Any]) -> dict[str, str]:
    e = {k: str(event.get(k) or "").strip() for k in FIELDS}
    e["title"] = " ".join(e["title"].split())
    if not e["title"]:
        raise EventError("an event needs a title")
    if not e["day"]:
        raise EventError("an event needs a day; open it to delete it")
    if not is_day(e["day"]) or e["end"] and not is_day(e["end"]):
        raise EventError("a day is YYYY-MM-DD")
    if e["end"] and e["end"] < e["day"]:
        raise EventError("the last day is before the first day")
    if e["time"] and not CLOCK.fullmatch(e["time"]):
        raise EventError("the time is HH:MM")
    if e["link"] and not re.match(r"https?://", e["link"]):
        raise EventError("the link starts with https://")
    if long := [k for k, n in MAX.items() if len(e[k]) > n]:
        raise EventError(f"too long: {', '.join(long)}")
    return {**e, "end": "" if e["end"] == e["day"] else e["end"]}


def add(ws: Workspace, **event: Any) -> str:
    new = _checked(event)
    with _change(ws) as data:
        data["last"] += 1
        data["events"].append({"id": f"E{data['last']}", **new})
        return f"E{data['last']}"


def edit(ws: Workspace, event_id: str, **new: Any) -> None:
    """Change the fields that are named; the others stay."""
    with _change(ws) as data:
        for event in data["events"]:
            if event["id"] == event_id:
                event.update(_checked({**event, **new}))
                return
        raise KeyError("this event does not exist any more; load the page again")


def move(ws: Workspace, event_id: str, new: dict[str, str]) -> None:
    """A drag on the timeline: `start` and `due` are its first and its last day."""
    old = next((e for e in load_all(ws) if e["id"] == event_id), {"day": "", "end": ""})
    edit(ws, event_id, day=new.get("start", old["day"]), end=new.get("due", old["end"] or old["day"]))


def remove(ws: Workspace, event_id: str) -> None:
    with _change(ws) as data:
        left = [e for e in data["events"] if e["id"] != event_id]
        if len(left) == len(data["events"]):
            raise KeyError("this event does not exist any more; load the page again")
        data["events"] = left
