"""Update what mush knows from the inbox: a model finds facts, mush saves the decided ones, and the person corrects them.

Text calls get the chosen topics (with the key points of their documents) and every fact that mush has. They return
new facts, and changed facts that name the old fact they replace. They stay in the topic (`.mush/inbox/<app>.json`)
with a state:

- `open`: decided. `auto_save` writes it to `memory/`, also when it replaces a known fact, but not while a run works or
  waits: a changed memory stops that run from continuing. Only a fact with a reason in `ask` waits for the person: the
  model sees a contradiction or a high risk, or `doubt` finds one (a rule, the person's own words, a newer known fact).
- `waiting`: only proposed, or waits for an answer. It is never saved by itself. A later topic that decides it settles it.
- `saved`, and `wrong` when the person said that it is not right (the note is retired, and the model does not find it again).
- `skipped`: the person did not want it. `settled`: a later fact took its place.

A saved fact is a company fact (mush/company.py) with its source, and the links to the document, its message and the topic.
"""

from __future__ import annotations

import re
import time
from collections.abc import Callable
from typing import Any

from mush import company, inbox, notes, sources
from mush.agents import Reply, Request
from mush.workspace import Workspace

ROLE = "inbox-knowledge"
KINDS = ("rule", "decision", "company")   # the facts that a new one may replace; debts and issues have their own life
GROUP = 12   # topics in one call
REJECTED = 60   # facts that the person did not want, in the prompt
CORRECTED = "The person corrected what a model had read."
SINCE = re.compile(r"\d{4}-\d{2}-\d{2}")


def known(ws: Workspace) -> dict[str, notes.Note]:
    return {n.path: n for n in notes.load(ws) if n.get("status") == "active" and n.get("kind") in KINDS}


def doubt(old: notes.Note | None, since: str) -> str:
    """Why the person must decide before this known fact is replaced or retired, whatever the model says; '' when mush can."""
    if old is None:
        return ""
    if old.get("kind") == "rule":
        return "It changes a rule that every agent must follow."
    if old.get("source") == "the person" or old.body.startswith(CORRECTED):
        return "It changes what you wrote yourself."
    if since and str(old.get("since") or "") > since:
        return "The known fact is newer than this one."
    return ""


def _topic(ws: Workspace, item: dict[str, Any]) -> str:
    lines = [f"### {item['id']}", f"Title: {item['title']}", f"Date: {inbox._time(float(item['latest'])).split('(')[1][:10]}",
             f"Summary: {item['summary']}", *([parts] if (parts := inbox.parts_text(item)) else [])]
    for d in item.get("docs") or []:
        lines += [f"Document {d['name']} ({ {'all': 'read', 'part': 'read in part', 'no': 'not read'}[d['read']]}):", *(f"- {p}" for p in d["points"])]
    return "\n".join(lines) + inbox.who_you(ws, item)


def propose(ws: Workspace, kind: str, ids: list[str], call: Callable[[str, Request], Reply], say: Callable[[str], None] = print,
            tell: Callable[[int, int], None] = lambda done, total: None) -> dict[str, int]:
    """Ask for facts from these topics (none given: every new topic with no proposals yet). Returns {topics, facts}.
    Newest first, one group after the other: each call sees what the earlier ones proposed, so an old page does not
    bring back what a newer one changed."""
    items = [x for x in inbox.load(ws, kind)["items"] if (x["id"] in ids if ids else x["status"] == "new" and "facts" not in x)]
    items.sort(key=lambda x: -float(x["latest"]))
    if not items:
        raise inbox.InboxError("no topic to learn from: every open topic was looked at already")
    count, failed = 0, []
    for n in range(0, len(items), GROUP):
        tell(n, len(items))
        say("comparing the topics with what mush knows")
        try:
            count += _ask(ws, kind, items[n:n + GROUP], call, say)
        except (ValueError, sources.SourceError) as error:   # the other groups still count; these topics stay open for the next time
            failed.append(str(error)[:200])
    tell(len(items), len(items))
    if failed and len(failed) == len(range(0, len(items), GROUP)):
        raise inbox.InboxError(failed[0])
    return {"topics": len(items), "facts": count, "failed": len(failed)}


def _ask(ws: Workspace, kind: str, items: list[dict[str, Any]], call: Callable[[str, Request], Reply], say: Callable[[str], None]) -> int:
    from mush.flows import prompts
    from mush.team import Team
    facts, areas, asked = known(ws), sorted(Team(ws.config.data).areas), {x["id"] for x in items}
    lines = [f"- {n.path} ({n.get('kind')}, {n.area or 'workspace'}{', since ' + str(n.get('since')) if n.get('since') else ''}): {n.get('summary')}"
             + (f"\n  {' '.join(n.body.partition('Sources:')[0].split())[:400]}" if n.get("kind") == "company" else "") for n in facts.values()]
    lines += [f"- proposed ({f['since'] or 'no date'}): {f['summary']}" for app in inbox.APPS for x in inbox.load(ws, app)["items"] if x["id"] not in asked
              for f in x.get("facts") or [] if f["state"] == "open"]
    every = sorted((x for app in inbox.APPS for x in inbox.load(ws, app)["items"]), key=lambda x: -float(x["latest"]))
    undecided = {f"u{n}": (x["id"], f["summary"]) for n, (x, f) in enumerate(((x, f) for x in every if x["id"] not in asked
                                                                             for f in x.get("facts") or [] if f["state"] == "waiting"), 1)}
    lines += [f"- not decided yet, {number}: {summary}" for number, (_, summary) in undecided.items()]
    lines += [f"- rejected by the person: {f['summary']}" for x in every for f in x.get("facts") or [] if f["state"] in ("wrong", "skipped")][:REJECTED]
    prompt = prompts.build(ROLE, [("Topics", prompts.block("TOPICS", "", "\n\n".join(_topic(ws, x) for x in items))),
                                  ("Known facts", "\n".join(lines) or "none"), ("Areas", ", ".join(areas) or "none")],
                           heading="#", config=ws.config)
    body = inbox.ask(ws, ROLE, "light", call, prompt, say=say)
    by_topic: dict[str, list[dict[str, Any]]] = {i: [] for i in asked}
    settled: set[tuple[str, str]] = set()
    for raw in body.get("facts") if isinstance(body.get("facts"), list) else []:
        text = inbox._clean(raw.get("summary"), 300) if isinstance(raw, dict) else ""
        if not text or raw.get("topic") not in by_topic:
            continue
        old = facts.get(str(raw.get("replaces") or ""))
        since = raw["since"] if SINCE.fullmatch(str(raw.get("since") or "")) else ""
        ask = doubt(old, since) or inbox._clean(raw.get("ask"), 200) or ("" if "ask" in raw or not old else "The model did not say if this change is safe.")
        by_topic[raw["topic"]].append({
            "summary": text, "body": inbox._clean(raw.get("body"), 1000), "area": raw.get("area") if raw.get("area") in areas else "",
            "since": since, "ask": ask, "why": inbox._clean(raw.get("why"), 200),
            "doc": inbox._clean(raw.get("document"), 120), "replaces": old.path if old else "",
            "old": str(old.get("summary")) if old else "", "state": "open" if raw.get("decided") is True else "waiting",
            **({"decided": True} if raw.get("decided") is True else {})})
        if raw.get("decided") is True and raw.get("settles") in undecided:
            settled.add(undecided[raw["settles"]])
    none = {str(n.get("topic")): inbox._clean(n.get("why"), 200) for n in body.get("none") or [] if isinstance(n, dict)}
    with inbox.change(ws, kind) as data:
        for item in data["items"]:
            if item["id"] in by_topic:   # what the person decided stays
                item["facts"] = [f for f in item.get("facts") or [] if f["state"] not in ("open", "waiting")] + by_topic[item["id"]]
                item["no_facts"] = "" if by_topic[item["id"]] else none.get(item["id"], "nothing that later work must know")
    for app in {i.partition(":")[0] for i, _ in settled}:
        with inbox.change(ws, app) as data:
            for item in data["items"]:
                for f in item.get("facts") or []:
                    if f["state"] == "waiting" and (item["id"], f["summary"]) in settled:
                        f["state"] = "settled"
    return sum(map(len, by_topic.values()))


def held(ws: Workspace) -> list[str]:
    """The runs that a changed memory would stop: they work now, or wait for the person (`runs.inputs`)."""
    from mush import recap
    from mush.flows import runs, system
    found = runs.summaries(ws)
    linked = recap.links(found)
    return [r.id for r in found if r.data.get("status") in ("running", "waiting") and r.data.get("flow") not in (runs.CHAT, *system.SYSTEM)
            and not linked.get(r.id, {}).get("replaced") and runs.shown_status(r.folder, r.data)[0] in ("running", "waiting")]


def ready(fact: dict[str, Any]) -> bool:
    """mush saves this fact by itself. A replacement from before `ask` was not judged: it waits for the person."""
    return bool(fact["state"] == "open" and fact.get("decided") and not fact.get("problem") and not fact.get("ask")
                and ("ask" in fact or not fact["replaces"]))


def unjudged(fact: dict[str, Any]) -> bool:
    """An open fact from before `decided` and `ask`: nobody said if it is decided or risky. The next inbox check asks the
    model again (keep.after_inbox), not the person."""
    return fact["state"] == "open" and "ask" not in fact and not ready(fact)


def auto_save(ws: Workspace, force: bool = False, topic: str = "") -> int:
    """Save the decided facts that need no answer (`ready`), the oldest topic first. `force`: the person says so, although a
    run waits. `topic`: only this one, also facts from before `decided`. A fact that cannot be saved keeps its `problem`."""
    ok = lambda x, f: x["id"] == topic and f["state"] == "open" and not f["replaces"] and not f.get("ask") if topic else ready(f)  # noqa: E731
    todo = [(x, n) for app in inbox.APPS for x in inbox.load(ws, app)["items"] for n, f in enumerate(x.get("facts") or []) if ok(x, f)]
    if not todo or not force and held(ws):
        return 0
    saved = 0
    for item, n in sorted(todo, key=lambda t: float(t[0]["latest"])):
        try:
            decide(ws, item["id"], n, "save", auto=not topic)
            saved += 1
        except KeyError:   # the person was faster
            continue
        except (ValueError, OSError) as error:
            with inbox.change(ws, item["id"].partition(":")[0]) as data:
                next(x for x in data["items"] if x["id"] == item["id"])["facts"][n]["problem"] = str(error)[:200]
    return saved


def links(item: dict[str, Any], fact: dict[str, Any]) -> list[tuple[str, str]]:
    """(name, URL) of where the fact comes from, the best source first."""
    doc = next((d for d in item.get("docs") or [] if d["name"] == fact.get("doc")), None)
    out = [(doc["name"], doc["link"]), ("the message with the document", doc["message"])] if doc else []
    out.append((f"{inbox.APPS[item['id'].partition(':')[0]].title}, {item['channel']}", item["link"]))
    seen: set[str] = set()
    return [(n, u) for n, u in out if u and not (u in seen or seen.add(u))]


def keep(ws: Workspace, item_id: str, text: str) -> str:
    """The person writes the fact themself. Returns its path."""
    text = inbox._clean(text, 300)
    if not text:
        raise inbox.InboxError("write a text first")
    kind = item_id.partition(":")[0]
    item = next((x for x in inbox.load(ws, kind)["items"] if x["id"] == item_id), None) if kind in inbox.APPS else None
    if item is None:
        raise KeyError("this topic is not in the inbox any more; load the page again")
    from mush.tasks import today
    fact = {"summary": text, "body": "", "area": item.get("area", ""), "since": today(), "why": "", "doc": "", "replaces": "", "old": "", "state": "open"}
    with inbox.change(ws, kind) as data:
        facts = next(x for x in data["items"] if x["id"] == item_id).setdefault("facts", [])
        facts.append(fact)
        number = len(facts) - 1
    return decide(ws, item_id, number, "save")


def decide(ws: Workspace, item_id: str, number: int, action: str, summary: str = "", text: str = "", auto: bool = False) -> str:
    """`save` writes the fact to the memory folder and returns its path; `skip` only marks it. auto: mush does it, not the person."""
    kind = item_id.partition(":")[0]
    if kind not in inbox.APPS or action not in ("save", "skip"):
        raise inbox.InboxError("choose save or skip")
    with inbox.change(ws, kind) as data:
        item = next((x for x in data["items"] if x["id"] == item_id), None)
        facts = (item or {}).get("facts") or []
        if not 0 <= number < len(facts) or facts[number]["state"] not in ("open", "waiting"):
            raise KeyError("this proposal is not open any more; load the page again")
        fact = facts[number]
        if action == "skip":
            fact["state"] = "skipped"
            return ""
        summary, text = " ".join((summary or fact["summary"]).split()), (text or fact["body"]).strip()
        if fact["replaces"] and fact["replaces"] not in known(ws):
            raise inbox.InboxError(f"{fact['replaces']} is not an active fact any more; propose again")
        where = links(item, fact)
        body = text + "\n\nSources:\n" + "\n".join(f"- {name}: {url}" for name, url in where)
        path = company.save(ws, summary, where[0][1], fact["since"], fact["area"], body, fact["replaces"])
        fact.update(state="saved", summary=summary, body=text, path=path, **({"auto": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())} if auto else {}))
        fact.pop("problem", None)
        item.setdefault("made", []).append({"kind": "knowledge", "id": path})
        return path


def _status(ws: Workspace, path: str, status: str, by: str = "") -> None:
    """Change the state of a note. `by`: what replaced it."""
    from mush import memory_files
    file = ws.root / path
    lines = file.read_text(encoding="utf-8-sig").replace("\r\n", "\n").split("\n")
    end = lines.index("---", 1)
    head = [x for x in lines[1:end] if x.partition(":")[0].strip() not in ("status", "superseded_by")]
    file.write_text("\n".join(["---", *head, f"status: {status}", *([f"superseded_by: {by}"] if by else []), *lines[end:]]), encoding="utf-8", newline="\n")
    memory_files.write_index(ws)


def wrong(ws: Workspace, item_id: str, number: int, correct: str = "") -> str:
    """The person says that a fact is not right. With no `correct` text agents stop getting it, and a fact that it had
    replaced counts again. With one, that text takes its place. Returns the path of the new fact, or ''."""
    from mush.tasks import today
    kind, correct = item_id.partition(":")[0], inbox._clean(correct, 300)
    with inbox.change(ws, kind) as data:
        item = next((x for x in data["items"] if x["id"] == item_id), None)
        facts = (item or {}).get("facts") or []
        if not 0 <= number < len(facts) or facts[number]["state"] not in ("open", "waiting", "saved"):
            raise KeyError("this fact changed meanwhile; load the page again")
        fact = facts[number]
        path = fact.get("path", "") if fact["state"] == "saved" else ""
        if path and path not in known(ws):
            raise inbox.InboxError(f"{path} is not an active fact any more; see the Knowledge page")
        if correct:
            where = links(item, fact)
            body = f"{CORRECTED}\n\nSources:\n" + "\n".join(f"- {name}: {url}" for name, url in where)
            old = path or (fact["replaces"] if fact["replaces"] in known(ws) else "")
            new = company.save(ws, correct, where[0][1], today(), fact["area"], body, old)
            fact.update(state="saved", summary=correct, body="", path=new, corrected=True)
            item.setdefault("made", []).append({"kind": "knowledge", "id": new})
            return new
        if path:
            _status(ws, path, "retired")
            if fact["replaces"] and (ws.root / fact["replaces"]).is_file():
                _status(ws, fact["replaces"], "active")
        fact["state"] = "wrong" if path else "skipped"
        return ""


def right(ws: Workspace, item_id: str, number: int) -> None:
    """Undo `wrong` with no correction."""
    with inbox.change(ws, item_id.partition(":")[0]) as data:
        item = next((x for x in data["items"] if x["id"] == item_id), None)
        facts = (item or {}).get("facts") or []
        if not 0 <= number < len(facts) or facts[number]["state"] not in ("wrong", "skipped"):
            raise KeyError("this fact changed meanwhile; load the page again")
        fact = facts[number]
        if fact["state"] == "skipped":
            fact["state"] = "open"
            fact.pop("decided", None)   # it must not be saved before the person says so
            return
        if fact["replaces"] and (ws.root / fact["replaces"]).is_file():
            _status(ws, fact["replaces"], "superseded", fact["path"])
        _status(ws, fact["path"], "active")
        fact["state"] = "saved"
