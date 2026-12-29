"""The timeline: every task, the person's own Trello cards and new Slack and Notion topics, by day.

| Item | Its days |
|---|---|
| a task with a card | the start and the due date of the card in Trello, as of the last look (`mush.cards`) |
| a task with no card | `start` and `due` in its task file |
| a card of the person with no task | its dates in Trello |
| an event of the person | its first and its last day (`mush.events`); after its last day it is done |
| a new topic of the inbox | none: with days, it becomes a task, or an event when the check says it is one |

- **A task with no start** starts on the day of its first run. **With no deadline** it goes on until today (`open_end`).
- **Done** work ends on the day it was done, not on its deadline.
- **On hold** is what the person says, so it wins over the runs and the card. The days stay.
- **State**: a run that works or needs the person wins; then the list of the card; then the group of the task (mush.recap).
- Dropped tasks and the general task T000 are not shown.
"""

from __future__ import annotations

import re
from datetime import date
from typing import Any

from mush import cards, events, inbox, recap, tasks
from mush.workspace import Workspace

RUN_DAY = re.compile(r"^(\d{4})(\d\d)(\d\d)-")
STAGES = {"todo": "planned", "doing": "doing", "review": "review", "done": "done"}


def _run_days(task: tasks.Task) -> list[str]:
    return sorted("-".join(m.groups()) for r in task.get("runs") if (m := RUN_DAY.match(r)))


def _card(task: tasks.Task, known: dict[str, dict]) -> str:
    """The card whose dates are the dates of the task."""
    return next((c for c in task.get("cards") if c in known), "")


def dates_of(ws: Workspace, task: tasks.Task) -> dict[str, str]:
    known = cards.load(ws)["dates"].get("cards", {})
    if short := _card(task, known):
        card = known[short]
        return {"start": cards._day(card["start"]), "due": cards._day(card["due"]), "card": short, "card_name": card["name"]}
    return {"start": task.start, "due": task.due, "card": "", "card_name": ""}


def _state(task: tasks.Task, group: dict[str, str], statuses: list[str], stage: str) -> str:
    if task.status == "done":
        return "done"
    if task.status == "hold":
        return "hold"
    if group["group"] == "open" and statuses:
        return "doing" if "running" in statuses else "needs"
    return STAGES.get(stage) or {"open": "planned", "review": "review", "closed": "done"}[group["group"]]


def _source(task: tasks.Task) -> str:
    text = " ".join(task.get("from")).lower()
    return next((app for app in ("slack", "notion", "trello") if app in text), "trello" if task.get("cards") else "you")


def _span(item: dict[str, Any], begun: str, ended: str, today: str) -> dict[str, Any]:
    """`from` and `to`: the days that the bar covers. Both are '' when there is nothing to draw."""
    start, end, open_end = item["start"] or begun, item["due"], False
    if item["state"] == "done":
        end = ended or end or start
        start = min(start or end, end)
    elif not end and start:
        end, open_end = max(start, today), True
    elif end and not item["start"] and start > end:   # only the first run: it came after the deadline
        start = end
    return {**item, "from": start, "to": end, "open_end": open_end}


def items(ws: Workspace, today: str = "") -> list[dict[str, Any]]:
    from mush.flows import runs
    today = today or date.today().isoformat()
    everything = runs.all_runs(ws)
    by_id = {r.folder.name: r for r in everything}
    groups, known = recap.overview(ws, everything)["groups"], cards.load(ws)["dates"].get("cards", {})
    out, used = [], set()
    for task in tasks.load_all(ws):
        used |= set(task.get("cards"))
        if task.status == "dropped" or task.id == inbox.GENERAL:
            continue
        found = [runs.shown_status(r.folder, r.data) for i in task.get("runs") if (r := by_id.get(i))]
        days, dates = _run_days(task), dates_of(ws, task)
        state = _state(task, groups.get(task.id, {"group": "open"}), [s for s, _ in found], known.get(dates["card"], {}).get("stage", ""))
        out.append(_span({"id": task.id, "kind": "task", "title": task.name, "why": task.hold, "src": _source(task), "area": task.area, "state": state, **dates},
                         days[0] if days else "", task.closed or (days[-1] if days else ""), today))
    for short, card in known.items():
        if short in used or not card["mine"]:
            continue
        state = "done" if card["done"] else STAGES.get(card["stage"], "planned")
        out.append(_span({"id": short, "kind": "card", "title": card["name"], "src": "trello", "area": "", "state": state, "list": card["list"],
                          "start": cards._day(card["start"]), "due": cards._day(card["due"]), "card": short, "card_name": card["name"]},
                         "", cards._day(card["due"] or card["last"]), today))
    for e in events.load_all(ws):
        last = e["end"] or e["day"]
        out.append({**e, "kind": "event", "src": e["src"] or "you", "state": "done" if last < today else "event", "card": "", "card_name": "",
                    "start": e["day"], "due": last, "from": e["day"], "to": last, "open_end": False})
    return out


def topics(ws: Workspace) -> list[dict[str, Any]]:
    """New topics that can become a task or an event: those for the person, and those for their team where one is suggested."""
    out = []
    for kind in ("slack", "notion"):
        try:
            found = inbox.load(ws, kind)["items"]
        except inbox.InboxError:   # the Inbox page shows the problem
            continue
        out += [{"id": x["id"], "kind": "topic", "title": x["title"], "src": kind, "area": x.get("area", ""), "state": "planned", "latest": float(x["latest"]),
                 "event": inbox.plan(x)["as"] == "event"}
                for x in found if x["status"] == "new" and not x.get("first") and (x["who"] == "me" or x["who"] == "team" and x["suggest"] in ("task", "event"))]
    return sorted(out, key=lambda x: -x["latest"])


def _check(new: dict[str, str], old: dict[str, str]) -> None:
    for key, value in new.items():
        try:
            if value and (not tasks.DAY.fullmatch(value) or date.fromisoformat(value).year < 2000):
                raise ValueError
        except ValueError:
            raise tasks.TaskError(f"{key} must be a day: YYYY-MM-DD") from None
    both = {**old, **new}
    if both["start"] and both["due"] and both["start"] > both["due"]:
        raise tasks.TaskError("the start is after the deadline")


def set_dates(ws: Workspace, item_id: str, new: dict[str, str], client: cards.Writer | None = None) -> str:
    """Set `start`, `due` or both; '' removes one. The card goes first: when Trello refuses, the task does not change.
    A topic becomes a task or an event. Returns the id of the item."""
    from mush.tomledit import LOCK
    if events.is_id(item_id):
        events.move(ws, item_id, new)
        return item_id
    if ":" in item_id:
        _check(new, {"start": "", "due": ""})
        topic = next((x for x in topics(ws) if x["id"] == item_id), None)
        if topic is None:
            raise KeyError("this topic is not in the inbox any more; load the page again")
        if topic["event"]:
            return inbox.act(ws, item_id, "event", topic["title"], when={"day": new.get("start") or new.get("due"), "end": new.get("due")})
        with LOCK:
            item_id = inbox.act(ws, item_id, "task", topic["title"])
    if not tasks.is_id(item_id):
        card = cards.load(ws)["dates"].get("cards", {}).get(item_id)
        if card is None:
            raise KeyError("no such card; refresh the timeline")
        _check(new, {k: cards._day(card[k]) for k in ("start", "due")})
        cards.set_dates(ws, item_id, new, client)
        return item_id
    now = dates_of(ws, tasks.get(ws, item_id))
    _check(new, now)
    if now["card"]:
        cards.set_dates(ws, now["card"], new, client)
    with LOCK:
        task = tasks.get(ws, item_id)   # read again: a run may have changed the file meanwhile
        task.start, task.due = new.get("start", now["start"]), new.get("due", now["due"])
        tasks.save(ws, task, index=False)
    return item_id
