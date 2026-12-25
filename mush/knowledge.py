"""Update what mush knows from the inbox: a model proposes facts, the person decides on each one.

Text calls get the chosen topics (with the key points of their documents) and every fact that mush has. They return
new facts, and changed facts that name the old fact they replace. The proposals stay in the topic
(`.mush/inbox/<app>.json`) until the person saves or skips them. Only `save` writes to `memory/`: a company fact
(mush/company.py) with its source, and the links to the document, its message and the topic in the text.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from typing import Any

from mush import company, inbox, notes, sources
from mush.agents import Reply, Request
from mush.workspace import Workspace

ROLE = "inbox-knowledge"
KINDS = ("rule", "decision", "company")   # the facts that a new one may replace; debts and issues have their own life
GROUP = 12   # topics in one call
SINCE = re.compile(r"\d{4}-\d{2}-\d{2}")


def known(ws: Workspace) -> dict[str, notes.Note]:
    return {n.path: n for n in notes.load(ws) if n.get("status") == "active" and n.get("kind") in KINDS}


def _topic(ws: Workspace, item: dict[str, Any]) -> str:
    lines = [f"### {item['id']}", f"Title: {item['title']}", f"Date: {inbox._time(float(item['latest'])).split('(')[1][:10]}",
             f"Summary: {item['summary']}"]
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
    prompt = prompts.build(ROLE, [("Topics", prompts.block("TOPICS", "", "\n\n".join(_topic(ws, x) for x in items))),
                                  ("Known facts", "\n".join(lines) or "none"), ("Areas", ", ".join(areas) or "none")],
                           heading="#", config=ws.config)
    body = inbox.ask(ws, ROLE, "light", call, prompt, say=say)
    by_topic: dict[str, list[dict[str, Any]]] = {i: [] for i in asked}
    for raw in body.get("facts") if isinstance(body.get("facts"), list) else []:
        text = inbox._clean(raw.get("summary"), 300) if isinstance(raw, dict) else ""
        if not text or raw.get("topic") not in by_topic:
            continue
        old = facts.get(str(raw.get("replaces") or ""))
        by_topic[raw["topic"]].append({
            "summary": text, "body": inbox._clean(raw.get("body"), 1000), "area": raw.get("area") if raw.get("area") in areas else "",
            "since": raw["since"] if SINCE.fullmatch(str(raw.get("since") or "")) else "", "why": inbox._clean(raw.get("why"), 200),
            "doc": inbox._clean(raw.get("document"), 120), "replaces": old.path if old else "",
            "old": str(old.get("summary")) if old else "", "state": "open"})
    none = {str(n.get("topic")): inbox._clean(n.get("why"), 200) for n in body.get("none") or [] if isinstance(n, dict)}
    with inbox.change(ws, kind) as data:
        for item in data["items"]:
            if item["id"] in by_topic:   # what the person decided stays
                item["facts"] = [f for f in item.get("facts") or [] if f["state"] != "open"] + by_topic[item["id"]]
                item["no_facts"] = "" if by_topic[item["id"]] else none.get(item["id"], "nothing that later work must know")
    return sum(map(len, by_topic.values()))


def save_all(ws: Workspace, kind: str) -> tuple[int, list[str]]:
    """Save every open proposal of one app, the oldest topic first. Returns (saved, problems)."""
    saved, problems = 0, []
    for item in sorted(inbox.load(ws, kind)["items"], key=lambda x: float(x["latest"])):
        for n, fact in enumerate(item.get("facts") or []):
            if fact["state"] == "open":
                try:
                    decide(ws, item["id"], n, "save")
                    saved += 1
                except (ValueError, KeyError) as error:
                    problems.append(f"{fact['summary'][:80]}: {error}")
    return saved, problems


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


def decide(ws: Workspace, item_id: str, number: int, action: str, summary: str = "", text: str = "") -> str:
    """`save` writes the fact to the memory folder and returns its path; `skip` only marks it."""
    kind = item_id.partition(":")[0]
    if kind not in inbox.APPS or action not in ("save", "skip"):
        raise inbox.InboxError("choose save or skip")
    with inbox.change(ws, kind) as data:
        item = next((x for x in data["items"] if x["id"] == item_id), None)
        facts = (item or {}).get("facts") or []
        if not 0 <= number < len(facts) or facts[number]["state"] != "open":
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
        fact.update(state="saved", summary=summary, body=text, path=path)
        item.setdefault("made", []).append({"kind": "knowledge", "id": path})
        return path
