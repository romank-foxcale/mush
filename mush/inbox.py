"""The inbox: what is new in Slack, Trello and Notion. One built-in routine per app (`mush run slack-inbox`,
`trello-inbox`, `notion-inbox`), each with its own check, file and lock, so one app never waits for another.

Code reads what changed since the last check, with the person's own API keys (mush.apps). A model only gets that text
and returns topics: a short summary, who it is for (the person, a team of the person, other) and what it could become. It
has no tools, so any model can do it. mush keeps the topics in `.mush/inbox/<app>.json` (local, never in git) and
creates nothing: the person makes a task, an event, a lesson, a debt or an issue out of a topic on the Inbox page. When
that is dropped or deleted later, the topic is open again.

- **Never a message, a card or a page body** is stored: only the title, the summary (secrets masked), the names and the link.
- **A place** is a Slack channel, a Trello board or a Notion page. Its time moves only when every change in it was read
  and summarized, so a failed check loses nothing. A topic that is saved already is not summarized again.
- **Slack**: threads with a new reply, also old ones; files, canvases and linked Notion pages are read too. A file that the
  key may not open is tried again at the next check.
- **Trello**: one topic per changed card. With `labels` in the source, only cards with one of them, cards of the person,
  and comments that mention the person.
- **Notion**: one topic per page that was made or edited. The first check reads every page.
- **Progress**: `<app>.progress.json` says what a running check does, for the page, also when another process runs it.
"""

from __future__ import annotations

import json
import os
import re
import threading
import time
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor, as_completed
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

from mush import apps, pick, sources
from mush.agents import Access, Reply, Request
from mush.apps import Doc, Unit
from mush.team import Team
from mush.workspace import Workspace


@dataclass(frozen=True)
class App:
    title: str
    first_days: int      # the first check of a place reads this far back


APPS = {"slack": App("Slack", 7), "trello": App("Trello", 3), "notion": App("Notion", 7)}   # a busy board has 100s of changes a week
FLOWS = {f"{kind}-inbox": kind for kind in APPS}
KEEP_DAYS = 90     # a handled topic is deleted after this time
SUMMARY_MAX = 1500  # a topic with documents: the summary tells what they say
DAY = 86400
WHO = ("me", "team", "other")
KINDS = ("task", "event", "lesson", "debt", "issue", "info")
GROUP, GROUP_CHARS = 8, 90_000   # topics and characters in one model call
CALLS = 3                        # model calls at the same time
READS = "judge"                  # the job class of the summaries: they are what the person and the knowledge step build on
GENERAL = "T000"   # the task of a debt or an issue that belongs to no other task


class InboxError(ValueError):
    pass


# ---------------------------------------------------------------- the file


def folder(ws: Workspace) -> Path:
    return ws.state / "inbox"


@contextmanager
def _locked(path: Path, wait: float) -> Iterator[None]:
    """Hold an OS lock on a file: it is free again when the process ends, also when it is killed."""
    from mush.sandbox import clean
    path.parent.mkdir(parents=True, exist_ok=True)
    end = time.monotonic() + wait
    with open(path, "a+b") as handle:
        while True:
            try:
                clean._lock(handle)
                break
            except OSError:
                if time.monotonic() >= end:
                    raise InboxError("this inbox is in use by another check; wait until it ends") from None
                time.sleep(0.05)
        try:
            yield
        finally:
            clean._unlock(handle)


def running(ws: Workspace, kind: str) -> bool:
    path = folder(ws) / f"{kind}.run.lock"
    if not path.is_file():
        return False
    try:
        with _locked(path, 0):
            return False
    except InboxError:
        return True


class Progress:
    """What a check does now, for the person. A failed write never stops the check."""

    def __init__(self, ws: Workspace, kind: str, last: float = 0):
        self.path, self.lock = folder(ws) / f"{kind}.progress.json", threading.Lock()
        self.data: dict[str, Any] = {"started": time.time(), "done": 0, "total": 0, "unit": "", "doing": "starting", "last": last}
        self.write()

    def write(self, **new: Any) -> None:
        with self.lock:
            self.data.update(new)
            try:
                tmp = self.path.with_suffix(".tmp")
                tmp.write_text(json.dumps(self.data), encoding="utf-8")
                os.replace(tmp, self.path)
            except OSError:
                pass


def progress(ws: Workspace, kind: str) -> dict[str, Any]:
    try:
        return json.loads((folder(ws) / f"{kind}.progress.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


THIRD = {"is": "are", "was": "were", "has": "have", "does": "do", **{v + "s": v for v in ("need", "want", "ask", "own", "lead", "plan", "get", "give", "say", "agree", "approve", "work", "review")}}


def to_you(text: str) -> str:
    """"the person" -> "you", in a topic that was written before the check spoke to the person."""
    def one(m: re.Match[str]) -> str:
        word = ("Your" if m[1] else "You") if m[0][0] == "T" else "your" if m[1] else "you"
        return word + (" " + THIRD.get(m[2], m[2]) if m[2] else "")
    return re.sub(r"\b[Tt]he person\b(?! (?:who|whose|that|from|in charge)\b)(['’]s)?(?: ([a-z]+)\b)?", one, text)


def _old_words(item: dict[str, Any]) -> None:
    if item.get("you"):
        return
    item.update({k: to_you(item[k]) for k in ("title", "summary", "who_why", "why") if isinstance(item.get(k), str)}, you=True)
    for d in item.get("docs") or []:
        d["points"] = [to_you(p) for p in d.get("points") or []]


def who_you(ws: Workspace, item: dict[str, Any]) -> str:
    """For an agent that reads the text of a topic later: "you" is the person, not the agent."""
    text = " ".join([item["title"], item["summary"], *(p for d in item.get("docs") or [] for p in d["points"])])
    return f'\n\nIn this text, "you" is {person(ws)[0] or "the person who runs mush"}, not an agent.' if re.search(r"\byou(r|rs)?\b", text, re.I) else ""


_DATE = re.compile(r"\b(\d{4}-\d{2}-\d{2})\b(?:[ ,]+(?:at |from )?((?:[01]?\d|2[0-3]):[0-5]\d)\b)?")
_BY = re.compile(r"\b(by|before|until|deadline|due)\b[^.;]{0,20}$", re.I)


def plan(item: dict[str, Any]) -> dict[str, str]:
    """What "Add to timeline" makes of a topic: `as` a task (work; `day` is its deadline) or an event, with the days that are known.
    The check gives the days. In a topic from before it did (no `due` key), code takes a date of the text after the day of the message."""
    from mush import events
    when, suggest = item.get("event") or {}, item["suggest"]
    work = suggest in ("task", "issue", "debt")
    if "due" in item:
        if work or item["due"] and suggest != "event":
            return {"as": "task", "day": item["due"], "end": "", "time": ""}
        return {"as": "event" if when or suggest == "event" else "task", "day": "", "end": "", "time": "", **when}
    if not when:
        sent = datetime.fromtimestamp(float(item["latest"])).date().isoformat()
        for text in (item["title"], item["summary"]):
            found = [(m[1], m[2] or "", bool(_BY.search(text[:m.start()]))) for m in _DATE.finditer(text) if events.is_day(m[1]) and m[1] > sent]
            found = [f for f in found if f[2]] or found
            if len({f[0] for f in found}) == 1:   # two different days: the person must say which one
                when = {"day": found[0][0], "end": "", "time": next((f[1].zfill(5) for f in found if f[1]), "")}
                break
    if work:
        return {"as": "task", "day": when.get("day", ""), "end": "", "time": ""}
    return {"as": "event" if when or suggest == "event" else "task", "day": "", "end": "", "time": "", **when}


def _unmake(ws: Workspace, item: dict[str, Any]) -> None:
    """Take back the last task or event of a topic. A task with a run stays: work was done on it."""
    from mush import events, tasks
    made = next((m for m in reversed(item.get("made") or []) if m["kind"] in ("task", "event")), None)
    if made is None:
        raise InboxError("nothing was added from this topic")
    if not _gone(ws, made):
        if made["kind"] == "event":
            events.remove(ws, made["id"])
        else:
            task = tasks.get(ws, made["id"])
            if task.get("runs"):
                raise InboxError(f"{task.id} has a run already; change it in Tasks")
            task.status, task.closed = "dropped", tasks.today()
            tasks.save(ws, task)
    item["made"].remove(made)
    item["status"] = "new"
    item.pop("back", None)


def add(ws: Workspace, item_id: str, text: str = "", kind: str = "", when: dict[str, Any] | None = None, again: bool = False) -> dict[str, str]:
    """"Add to timeline": one task or one event of a topic, from `plan` or from what the person says. `again` replaces what was
    added before. Returns {id, as, day, end, time}."""
    from mush import events, tasks
    item = next((x for x in load(ws, item_id.partition(":")[0])["items"] if x["id"] == item_id), None) if item_id.partition(":")[0] in APPS else None
    if item is None:
        raise KeyError("this topic is not in the inbox any more; load the page again")
    if item["status"] != "new" and not again:
        raise InboxError("this topic is handled already; load the page again")
    p = plan(item)
    if when is not None:
        p.update({k: str(when.get(k) or "") for k in ("day", "end", "time")})
    p["as"] = kind if kind in ("task", "event") else p["as"]
    text = " ".join(text.split()) or item["title"]
    if p["as"] == "task":
        p.update(end="", time="")
        if p["day"] and not events.is_day(p["day"]):
            raise InboxError("a day is YYYY-MM-DD")
    note = item["summary"] if when is None or when.get("note") is None else str(when["note"])
    if p["as"] == "event":
        events._checked({"title": text, "link": item["link"], "note": note, **{k: p[k] for k in ("day", "end", "time")}})   # before the old one goes
    last = next((m for m in reversed(item.get("made") or []) if m["kind"] in ("task", "event")), None)
    if again and last and last["kind"] == p["as"] and not _gone(ws, last):   # the same kind: change it in place
        if p["as"] == "event":
            events.edit(ws, last["id"], title=text, note=note, **{k: p[k] for k in ("day", "end", "time")})
        else:
            task = tasks.get(ws, last["id"])
            task.title, task.due = tasks.one_line(text), p["day"]
            if task.start and task.due and task.start > task.due:
                task.start = ""
            tasks.save(ws, task)
        return {"id": last["id"], **p}
    if again:
        with change(ws, item_id.partition(":")[0]) as data:
            _unmake(ws, next(x for x in data["items"] if x["id"] == item_id))
    made = act(ws, item_id, p["as"], text, when={**p, "note": note})
    if p["as"] == "task" and p["day"]:
        task = tasks.get(ws, made)
        task.due = p["day"]
        tasks.save(ws, task)
    return {"id": made, **p}


def undo(ws: Workspace, item_id: str) -> None:
    kind = item_id.partition(":")[0]
    if kind not in APPS:
        raise KeyError("this topic is not in the inbox any more; load the page again")
    with change(ws, kind) as data:
        item = next((x for x in data["items"] if x["id"] == item_id), None)
        if item is None:
            raise KeyError("this topic is not in the inbox any more; load the page again")
        _unmake(ws, item)


def asked(ws: Workspace, ids: list[str]) -> None:
    """The person saw the question "Add them all?" for these topics: do not ask again."""
    for kind in {i.partition(":")[0] for i in ids} & APPS.keys():
        with change(ws, kind) as data:
            for item in data["items"]:
                if item["id"] in ids:
                    item["asked"] = True


def _gone(ws: Workspace, made: dict[str, Any]) -> bool:
    """The task, event, debt or issue that was made from a topic was dropped or deleted."""
    from mush import debts, events, notes, tasks
    kind, made_id = made["kind"], made["id"]
    try:
        if kind == "task":
            return tasks.get(ws, made_id).status == "dropped"
        if kind == "event":
            return all(e["id"] != made_id for e in events.load_all(ws))
        if kind in ("debt", "issue"):
            path = debts.path_of(ws, made_id)
            return str(notes.parse(debts.rel(ws, path), path.read_text(encoding="utf-8")).get("closed") or "").startswith("dropped")
    except (tasks.TaskError, FileNotFoundError):
        return True
    except (OSError, ValueError):   # it cannot be read now: that does not mean that it is gone
        pass
    return False


def _settle(ws: Workspace, item: dict[str, Any]) -> None:
    """A topic is handled only while something that was made from it exists, or when the person clicked Done (`closed`).
    `back`: it is open again because all of that is gone; it closes again when, for example, the task is opened again."""
    made = [m for m in item.get("made") or [] if m["kind"] != "knowledge"]
    if made and item["status"] == "done" and not item.get("closed") and all(_gone(ws, m) for m in made):
        item.update(status="new", back=True)
    elif item.get("back") and item["status"] == "new" and not all(_gone(ws, m) for m in made):
        item["status"] = "done"
        del item["back"]


def load(ws: Workspace, kind: str) -> dict[str, Any]:
    path = folder(ws) / f"{kind}.json"
    data: Any = {}
    if path.is_file():
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except ValueError:
            raise InboxError(f"{path} is not valid JSON; repair it or delete it") from None
    if not isinstance(data, dict):
        data = {}
    data = {"channels": {}, "items": [], "last": {}, **data}
    for item in data["items"]:
        _old_words(item)
        _settle(ws, item)
    return data


@contextmanager
def change(ws: Workspace, kind: str) -> Iterator[dict[str, Any]]:
    """Read, change and write the inbox as one step: the page and a check can work at the same time."""
    with _locked(folder(ws) / f"{kind}.file.lock", 10):
        data = load(ws, kind)
        yield data
        path = folder(ws) / f"{kind}.json"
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


def counts(ws: Workspace, *kinds: str) -> dict[str, int]:
    """The new topics of these apps (none given: all), by who they are for. Old pages of the first Notion check do not count."""
    new = [x for kind in kinds or APPS for x in load(ws, kind)["items"] if x.get("status") == "new" and not x.get("first")]
    return {who: sum(1 for x in new if x.get("who") == who) for who in WHO}


# ---------------------------------------------------------------- the check


def sources_of(ws: Workspace, kind: str) -> dict[str, dict[str, Any]]:
    return {n: s for n, s in ws.config.sources.items() if isinstance(s, dict) and sources.kind_of(n, s) == kind}


def places_of(kind: str, name: str, spec: dict[str, Any]) -> dict[str, str]:
    """Place -> its area ('' = none): the channels of a Slack source (a table or a list), the board or the page of another."""
    if kind != "slack":
        return {str(spec.get("label") or name): ""} if spec.get("board" if kind == "trello" else "meetings") else {}
    value = spec.get("channels") or {}
    return {str(k): str(v or "") for k, v in value.items()} if isinstance(value, dict) else {str(k): "" for k in value}


def notion_account(ws: Workspace) -> str:
    """The account for a Notion page that a message links to: the one of the first Notion source."""
    return next((str(s.get("account") or "") for s in sources_of(ws, "notion").values()), "")


def person(ws: Workspace) -> tuple[str, list[str]]:
    """The person's name and teams. They are set once, in the Slack source, and every app uses them."""
    found = list(sources_of(ws, "slack").values())
    return (next((str(s["me"]).strip() for s in found if str(s.get("me") or "").strip()), ""),
            list(dict.fromkeys(str(t) for s in found for t in s.get("teams") or [])))


def _time(epoch: float) -> str:
    return f"{int(epoch)} ({datetime.fromtimestamp(epoch).astimezone().isoformat(timespec='minutes')})"


def since_of(data: dict[str, Any], kind: str, name: str, place: str, now: float) -> float:
    return float(data["channels"].get(f"{name}/{place}", {}).get("read") or now - APPS[kind].first_days * DAY)


def _prompt(ws: Workspace, kind: str, units: list[Unit], now: float) -> str:
    from mush import tasks
    from mush.flows import prompts, system
    from mush.plugins.sessions import redact
    me, teams = person(ws)
    blocks = []
    for number, u in enumerate(units, 1):   # a short number: a model makes mistakes when it copies a long id
        lines = [f"### {number}", f"Place: {u.place}", f"Title: {u.title}", f"Known: {'; '.join(u.facts) or 'nothing'}", "", redact(u.text)]
        for n, d in enumerate(u.docs, 1):
            lines += ["", f"--- Document {n}: {d.name} ({ {'all': 'complete', 'part': 'cut: ' + d.why, 'no': 'not read: ' + d.why}[d.read]})", d.text]
        blocks.append("\n".join(lines))
    known = [f"- {t.id}: {t.name}" for t in tasks.load_all(ws) if t.status == "open" and t.id != GENERAL]
    return system.prompt(ws.config, f"{kind}-inbox", [
        ("Me", me or "not set"), ("My teams", "\n".join(f"- {t}" for t in teams) or "none"), ("Now", _time(now)),
        ("Open tasks", "\n".join(known[:60]) or "none"), ("Areas", ", ".join(sorted(Team(ws.config.data).areas)) or "none"),
        ("Items", prompts.block("ITEMS", "", "\n\n".join(blocks))),
    ], heading="#")


def _clean(value: Any, limit: int) -> str:
    from mush.plugins.sessions import redact
    return redact(" ".join(str(value or "").split()))[:limit]


def check(reply: dict[str, Any], units: list[Unit], source: str, spec_areas: dict[str, str], areas: set[str]) -> tuple[list[dict], set[str], list[str]]:
    """The topics of one reply, the ids that it handled, and its problems. Code sets the id, the link, the time and the
    names; the model only says what it means. A bad topic is named by its position, never by its content."""
    from mush import events
    by_id = {**{u.id: u for u in units}, **{str(n): u for n, u in enumerate(units, 1)}}   # the prompt gives the number
    out, done, errors = [], set(), []
    if not isinstance(reply.get("topics"), list):
        return [], set(), [f"{source}: the reply has no `topics` list"]
    for n, raw in enumerate(reply["topics"], 1):
        raw = raw if isinstance(raw, dict) else {}
        u = by_id.get(str(raw.get("id") or ""))
        bad = [k for k, ok in (("id", u and u.id not in done), ("title", _clean(raw.get("title"), 100)), ("summary", _clean(raw.get("summary"), SUMMARY_MAX)),
                               ("who", raw.get("who") in WHO), ("suggest", raw.get("suggest") in KINDS)) if not ok]
        if bad:
            errors.append(f"{source}: topic {n} dropped: bad {', '.join(bad)}")
            continue
        done.add(u.id)
        points = {str(d.get("number")): d.get("points") for d in raw.get("docs") or [] if isinstance(d, dict)} if isinstance(raw.get("docs"), list) else {}
        area = raw.get("area") if raw.get("area") in areas else spec_areas.get(u.place, "")
        out.append({"id": u.id, "source": source, "channel": u.place, "title": _clean(raw["title"], 100), "summary": _clean(raw["summary"], SUMMARY_MAX),
                    "people": [_clean(p, 60) for p in u.people[:8]], "link": u.link, "latest": f"{u.latest:.6f}", "who": raw["who"],
                    "suggest": raw["suggest"], "you": True, "why": _clean(raw.get("why"), 200), "due": raw["due"] if events.is_day(raw.get("due")) else "", "who_why": _clean(raw.get("who_why"), 200),
                    "area": area if area in areas else "", "docs": [_doc(d, points.get(str(i))) for i, d in enumerate(u.docs[:10], 1)],
                    **({"event": when} if (when := events.when(raw.get("event"))) else {}),
                    **({"first": True} if u.first else {}), **({"force": True} if u.force else {})})
    skipped = {by_id[str(x)].id for x in reply.get("skipped") or [] if str(x) in by_id} if isinstance(reply.get("skipped"), list) else set()
    return out, done | skipped, errors


def _doc(d: Doc, points: Any) -> dict[str, Any]:
    found = [t for t in (_clean(x, 300) for x in (points if isinstance(points, list) else [])[:12]) if t] if d.read != "no" else []
    return {"name": _clean(d.name, 120), "link": d.link, "message": d.message, "read": d.read, "points": found, "why": _clean(d.why, 200),
            **({"retry": True} if d.retry else {})}


def docs_text(item: dict[str, Any]) -> str:
    """The documents of a topic, for the task, the debt or the issue that the person makes of it."""
    return "".join(f"\n\nDocument: {d['name']}" + {"all": "", "part": " (read in part)", "no": " (not read)"}[d["read"]]
                   + f" {d['link']}" + "".join(f"\n- {x}" for x in d["points"]) for d in item.get("docs") or [])


def merge(data: dict[str, Any], topics: list[dict], since: Callable[[str], float]) -> tuple[int, int]:
    """Add new topics, and bring a known one back when it has a newer message. Returns (new, updated)."""
    by_id = {x["id"]: x for x in data["items"]}
    new = updated = 0
    for topic in topics:
        old, force = by_id.get(topic["id"]), topic.pop("force", False)
        if not force and float(topic["latest"]) <= (float(old["latest"]) if old else since(topic["channel"])):
            continue   # nothing after the last check
        if old:
            was_mine = old["status"] == "new" and WHO.index(old["who"]) < WHO.index(topic["who"])
            keep = {"who": old["who"], "who_why": old.get("who_why", "")} if was_mine else {}
            names = {d["name"] for d in topic["docs"]}   # a newer reply does not repeat the documents of an earlier check
            docs = [*topic["docs"], *(d for d in old.get("docs") or [] if d["name"] not in names)]
            old.update({**topic, **keep, "docs": docs, "status": "new", "updated": True})
            for key in ("back", "asked"):
                old.pop(key, None)
            if not topic.get("event"):
                old.pop("event", None)
            updated += 1
        else:
            by_id[topic["id"]] = item = {**topic, "status": "new", "made": []}
            data["items"].append(item)
            new += 1
    return new, updated


def ask(ws: Workspace, flow: str, cls: str, call: Callable[[str, Request], Reply], prompt: str, spec: dict[str, Any] | None = None,
        say: Callable[[str], None] = lambda text: None) -> dict[str, Any]:
    """One text call that must return JSON. A reply that is not JSON is asked for once more."""
    from mush.flows import system
    models, spec = ws.config.data.get("models", {}), spec or {}
    pinned = next((m for m in (spec.get("via"), system.agent_node(ws.config, flow).get("model") if flow in system.SYSTEM else None) if m in models), "")
    if pinned and not sources.allowed(spec, pinned):
        raise InboxError(f"the model '{pinned}' is not in `allow_agents` of this source")
    timeout, cap = ws.config.limits(flow)
    for last in (False, True):
        _, reply = pick.ask(ws.config, cls, call, Request(prompt, None, Access.TEXT, timeout=timeout, tool_cap=cap, style=system.style(ws.config, flow)
                            if flow in system.SYSTEM else "to_agents"), lambda n: sources.allowed(spec, n), pinned, say)
        if not reply.ok:
            raise InboxError(reply.error[:300])
        try:
            return sources.parse_json(reply.text)
        except sources.SourceError:
            if last:
                raise
    raise AssertionError("unreachable")


def summaries(units: list[Unit], ask_for: Callable[[list[Unit]], dict[str, Any]], source: str, spec_areas: dict[str, str],
              areas: set[str]) -> tuple[list[dict], set[str], str]:
    """The topics of one group, the ids that are handled, and one problem or ''. Items that are missing or bad in the first
    reply are asked for once more, alone."""
    topics, handled, bad = check(ask_for(units), units, source, spec_areas, areas)
    left = [u for u in units if u.id not in handled]
    if left:
        try:
            more, also, bad = check(ask_for(left), left, source, spec_areas, areas)
            topics, handled = topics + more, handled | also
        except Exception as error:   # the first reply is still good
            bad = [f"{type(error).__name__}: {error}"[:200]]
        left = [u for u in left if u.id not in handled]
    if not left:
        return topics, handled, ""
    # the title of a Slack thread is the text of its message, and that is never stored
    names = "; ".join(u.link if u.id.startswith("slack:") else f'"{_clean(u.title, 80)}"' for u in left)
    why = "; ".join(b.removeprefix(f"{source}: ") for b in bad) or "missing in the reply"
    return topics, handled, f"{source}: no summary for {len(left)} item(s) after two tries, the next check tries again: {names} ({why})"[:900]


def groups_of(units: list[Unit]) -> list[list[Unit]]:
    out: list[list[Unit]] = []
    size = 0
    for u in units:
        n = len(u.text) + sum(len(d.text) for d in u.docs)
        if not out or len(out[-1]) >= GROUP or size + n > GROUP_CHARS:
            out.append([])
            size = 0
        out[-1].append(u)
        size += n
    return out


def run(ws: Workspace, kind: str, call: Callable[[str, Request], Reply], say: Callable[[str], None] = print,
        now: float | None = None, gather: Any = None) -> dict[str, Any]:
    """One check of every source of this app. Returns {new, updated, errors, counts}."""
    from mush.apps.gather import Gather
    from mush.flows import system
    found, flow, app = sources_of(ws, kind), f"{kind}-inbox", APPS[kind]
    if not any(places_of(kind, n, s) for n, s in found.items()):
        raise InboxError(f"no {app.title} source is set: add one in `mush ui`, Sources, {app.title}")
    with _locked(folder(ws) / f"{kind}.run.lock", 1):
        now, began = time.time() if now is None else now, time.time()
        new, updated, errors, titles = 0, 0, [], []
        areas, before = set(Team(ws.config.data).areas), load(ws, kind)
        bar = Progress(ws, kind, before["last"].get("seconds", 0))
        fresh = list(dict.fromkeys(p for n, s in found.items() for p in places_of(kind, n, s) if f"{n}/{p}" not in before["channels"]))   # never checked
        bar.write(first=fresh)
        by_place: dict[str, int] = {}
        gathers: dict[str, Any] = {}   # account -> its clients, or the text of its problem
        for spec in found.values():
            account = str(spec.get("account") or "")
            if account not in gathers:
                try:
                    gathers[account] = gather or Gather(kind, folder(ws), account, notion_account(ws))
                except apps.AppError as error:   # one account with no key must not stop the others
                    gathers[account] = str(error)
        errors += [g for g in gathers.values() if isinstance(g, str)]
        if len(errors) == len(gathers):
            raise InboxError("; ".join(errors))
        known = {x["id"]: x for x in before["items"]}
        work: list[tuple[str, dict[str, Any], list[Unit]]] = []
        open_ids: dict[tuple[str, str], set[str]] = {}   # (source, place) -> the units that have no summary yet
        ids: dict[tuple[str, str], str] = {}
        for name, spec in found.items():
            reader = gathers[str(spec.get("account") or "")]
            for place in places_of(kind, name, spec) if not isinstance(reader, str) else ():
                key, since = f"{name}/{place}", since_of(before, kind, name, place, now)
                first = kind == "notion" and key not in before["channels"]
                say(f"{name}: reading {place}")
                tell = lambda done, total, unit, p=place: bar.write(done=done, total=total, unit=unit, doing=f"reading {p}")  # noqa: E731
                try:
                    units, place_id, problems = reader.place(spec, place, before["channels"].get(key, {}).get("id", ""), since, now, known, first, tell)
                except apps.AppError as error:   # one place that fails must not stop the others
                    errors.append(f"{place}: {error}")
                    continue
                errors += [f"{place}: {p}; the next check reads it again" for p in dict.fromkeys(problems)]
                for u in units:
                    u.first = first and u.latest < now - app.first_days * DAY   # old: it is for the knowledge, not news
                    if first:
                        known[u.id] = {"id": u.id, "latest": u.latest}   # two places can hold the same page
                ids[name, place], open_ids[name, place] = place_id, {u.id for u in units} | ({"?"} if problems else set())
                work += [(name, spec, g) for g in groups_of(units)]
        total = sum(len(g) for _, _, g in work)
        bar.write(done=0, total=total, unit="topics", doing="writing the summaries")
        if total:
            say(f"{total} item(s) with news; a model writes the summaries")
        done = 0
        with ThreadPoolExecutor(CALLS) as pool:
            jobs = {pool.submit(summaries, g, lambda some, s=spec: ask(ws, flow, READS, call, _prompt(ws, kind, some, now), s, say),
                                name, places_of(kind, name, spec), areas): (name, spec, g) for name, spec, g in work}
            for job in as_completed(jobs):
                name, spec, units = jobs[job]
                done += len(units)
                bar.write(done=done)
                try:
                    topics, handled, problem = job.result()
                except Exception as error:
                    errors.append(f"{name}: {len(units)} item(s) have no summary; the next check tries again: {type(error).__name__}: {error}"[:400])
                    continue
                errors += [problem] if problem else []
                for u in units:
                    if u.id in handled:
                        open_ids[name, u.place].discard(u.id)
                with change(ws, kind) as data:   # each group is saved at once: a check that is stopped continues later
                    a, b = merge(data, topics, lambda c: -1.0)
                new, updated = new + a, updated + b
                by_place[units[0].place] = by_place.get(units[0].place, 0) + a + b   # a group is of one place
                titles += [t["title"] for t in topics]
        with change(ws, kind) as data:
            for (name, place), rest in open_ids.items():
                if not rest:
                    data["channels"][f"{name}/{place}"] = {**({"id": ids[name, place]} if ids[name, place] else {}), "read": int(now)}
            data.pop("queue", None)
            data["items"] = [x for x in data["items"] if x["status"] == "new" or float(x["latest"]) > now - KEEP_DAYS * DAY]
            data["last"] = {"when": int(now), "new": new, "updated": updated, "errors": errors, "seconds": round(time.time() - began),
                            "places": {p: n for p, n in by_place.items() if n}, "first": fresh}
        if new + updated and "memory log" in system.steps(ws.config, flow, "memory"):
            system.remember(ws.root, flow, f"{new} new and {updated} updated {app.title} topic(s): " + "; ".join(titles[:20]))
        return {"new": new, "updated": updated, "errors": errors, "counts": counts(ws, kind)}


# ---------------------------------------------------------------- the person's answer


def act(ws: Workspace, item_id: str, action: str, text: str = "", task_id: str = "", fix_when: str = "", when: dict[str, Any] | None = None) -> str:
    """`task`, `event` (`when`: its day, end, time and note), `lesson`, `debt` or `issue` makes that thing and marks the topic as handled; `done` and `new` only mark it.
    Returns the id of what was made, or ''."""
    from mush import debts, events, napkin, tasks
    if action not in ("task", "event", "lesson", "debt", "issue", "done", "new"):
        raise InboxError(f"no action '{action}'")
    kind = item_id.partition(":")[0]
    if kind not in APPS:
        raise KeyError("this topic is not in the inbox any more; load the page again")
    app = APPS[kind].title
    with change(ws, kind) as data:
        item = next((x for x in data["items"] if x["id"] == item_id), None)
        if item is None:
            raise KeyError("this topic is not in the inbox any more; load the page again")
        text, made = " ".join(text.split()), ""
        if action not in ("done", "new") and not text:
            raise InboxError("write a text first")
        if action == "task":
            task = tasks.new(ws, text, item["link"], item.get("area", ""))
            task.summary = f"{item['summary']}\n\nFrom {app}, {item['channel']}: {item['link']}{docs_text(item)}{who_you(ws, item)}"
            tasks.save(ws, task)
            made = task.id
        elif action == "event":
            asked = {k: (when or {}).get(k) for k in ("day", "end", "time", "note")}
            made = events.add(ws, title=text, link=item["link"], src=kind, area=item.get("area", ""), **asked)
        elif action == "lesson":
            napkin.add(ws, [text], f"{app} {item['channel']}, kept by the person")
            made = "lesson"
        elif action in ("debt", "issue"):
            task_id = task_id or GENERAL
            if task_id == GENERAL:
                try:
                    tasks.get(ws, GENERAL)
                except tasks.TaskError:
                    tasks.save(ws, tasks.Task(GENERAL, "General: debts and issues of no task", "open", "", {}, tasks.today()))
            made = debts.add(ws, action, debts.Item(text, [], " ".join(fix_when.split())), task_id, "person", item.get("area", ""),
                             f"{item['summary']}\n\nFrom {app}, {item['channel']}.{docs_text(item)}{who_you(ws, item)}", [item["link"]])
        item["status"] = "new" if action == "new" else "done"
        item.pop("back", None)
        item["closed"] = action == "done"
        if made:
            item.setdefault("made", []).append({"kind": action, "id": made})
        item.pop("updated", None)
        return made
