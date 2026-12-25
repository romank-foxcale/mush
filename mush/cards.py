"""Trello cards that follow the work: `mush cards`, the Cards view of the Inbox, and the moves after a run or a pull request.

| When | On the card | Asks first |
|---|---|---|
| a run of a task with a card changes code | To Do -> In progress, the person as member when nobody is, the start date | no |
| a pull request is open, not a draft | the PR attached, -> In review | no |
| all its pull requests are merged | -> Done, marked complete, its item in the parent's checklist ticked | no |
| the person's own PR is on a card with no member | the person as member | no |
| the person drags its task on the timeline | the start and the due date (`set_dates`) | the person did it |
| own work has no card; a parent has only finished children; parts were left for later | a new card, Done, a comment | yes |

Code decides, no model: `plan` compares the board with GitHub and the tasks and returns the changes. A model only drafts
the text of a card or a comment, and the person changes and confirms it.

- **Scope**: cards with one of the `labels` of the Trello source, cards of the person, and cards of their own PRs.
- **Proof**: a PR belongs to a card when it is attached to it, or when a task has both. A link in the text of a PR, or a
  similar title, is only a guess: the person confirms it once.
- **Only forward**, and each move once: a person who moves a card back wins (`applied`).
- **Never a comment by itself**: Trello shows the moves and the PR already, so the team gets no spam.
- **Automatic moves are off** until the person turns them on, on this computer (`.mush/cards.json`, not in mush.toml:
  that file is shared). They also need the write token (mush.apps). Without them mush only shows the changes.
"""

from __future__ import annotations

import json
import os
import re
import threading
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass, field
from datetime import datetime, timedelta
from typing import Any

from mush import apps, inbox, sources, tasks
from mush.apps.trello import CARD, Board, Trello, Writer, in_scope, no_write
from mush.workspace import Workspace

LISTS = {"todo": "To Do", "doing": "In progress", "review": "In review", "done": "Done"}   # `card_lists` of the source changes a name
RANK = {name: n for n, name in enumerate(LISTS)}
RECENT = 30          # days: older work without a card is not named
PRS = 60             # the newest pull requests of each repo
EVERY = 300          # seconds between two looks while `mush ui` is open
LOG = 200
WORK = ("do", "build", "fix", "free")
PR_URL = re.compile(r"https://github\.com/([\w.-]+/[\w.-]+)/pull/(\d+)")


class CardError(ValueError):
    pass


@dataclass
class Pr:
    ref: str          # ai#32
    url: str
    title: str
    state: str        # open, draft, merged, closed
    body: str = ""
    author: str = ""
    branch: str = ""
    at: str = ""      # when it was merged, else opened


@dataclass
class Change:
    """One automatic change: what it does in words, why, and the calls that do it."""
    key: str
    card: str
    title: str
    text: str
    why: str
    calls: list[tuple[str, str, dict[str, Any]]] = field(default_factory=list)
    was: str = ""     # the list of the card when the change was planned: another one now means that a person moved it


@dataclass
class Ask:
    """Something that only the person decides."""
    key: str
    kind: str         # create, parent, comment, done
    title: str
    why: str
    card: str = ""
    ref: str = ""     # the PR or the task
    calls: list[tuple[str, str, dict[str, Any]]] = field(default_factory=list)


# ---------------------------------------------------------------- the state file


def _path(ws: Workspace):
    return ws.state / "cards.json"


def load(ws: Workspace) -> dict[str, Any]:
    try:
        data = json.loads(_path(ws).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        data = {}
    return {"auto": False, "applied": [], "ignored": [], "log": [], "plan": {}, "dates": {}, **(data if isinstance(data, dict) else {})}


def change(ws: Workspace, fn: Callable[[dict[str, Any]], Any]) -> Any:
    with inbox._locked(ws.state / "cards.file.lock", 10):
        data = load(ws)
        out = fn(data)
        data["log"], data["applied"] = data["log"][-LOG:], data["applied"][-2000:]
        tmp = _path(ws).with_suffix(".tmp")
        tmp.write_text(json.dumps(data, indent=1, ensure_ascii=False), encoding="utf-8", newline="\n")
        os.replace(tmp, _path(ws))
        return out


def source(ws: Workspace) -> tuple[str, dict[str, Any]]:
    found = [(n, s) for n, s in inbox.sources_of(ws, "trello").items() if s.get("board")]
    if not found:
        raise CardError("no Trello board is set: add one in `mush ui`, Sources, Trello")
    return found[0]


def account(ws: Workspace) -> str:
    """The Trello account of the board (mush.connections); '' is the default one."""
    return next((str(s.get("account") or "") for s in inbox.sources_of(ws, "trello").values() if s.get("board")), "")


def can_write(ws: Workspace) -> bool:
    try:
        return bool(apps.key("trello_write", account(ws)))
    except apps.AppError:
        return False


# ---------------------------------------------------------------- what is true now


def pull_requests(ws: Workspace, gh: Callable[[list[str], Any], str] | None = None) -> tuple[list[Pr], list[str]]:
    from mush import review
    gh = gh or review.gh
    fields = "number,title,url,state,isDraft,mergedAt,createdAt,body,author,headRefName"

    def one(item):
        name, spec = item
        slug = re.search(r"github\.com[/:]([\w.-]+/[\w.-]+?)(?:\.git)?$", str((spec or {}).get("url") or ""))
        if not slug:
            return [], ""
        try:
            rows = json.loads(gh(["pr", "list", "--repo", slug.group(1), "--state", "all", "--limit", str(PRS), "--json", fields], ws.root))
        except (ValueError, RuntimeError, OSError) as error:
            return [], f"{name}: {error}"[:300]
        except Exception as error:   # WorkspaceError: gh is missing or has no login
            return [], f"{name}: {error}"[:300]
        return [Pr(f"{name}#{r['number']}", r["url"], r["title"], {"MERGED": "merged", "CLOSED": "closed"}.get(r["state"], "draft" if r["isDraft"] else "open"),
                   r.get("body") or "", (r.get("author") or {}).get("login") or "", r.get("headRefName") or "", r.get("mergedAt") or r["createdAt"]) for r in rows], ""
    with ThreadPoolExecutor(4) as pool:
        found = list(pool.map(one, (ws.config.data.get("repos") or {}).items()))
    return [p for rows, _ in found for p in rows], [e for _, e in found if e]


@dataclass
class Job:
    """What the plan needs of one task."""
    id: str
    name: str
    cards: list[str]
    prs: list[str]
    trails: set[str]
    started: bool     # a run of it changed code
    open: bool
    last: str         # the day of its newest run
    left: list[str] = field(default_factory=list)   # what was left for later (its open debts)


def jobs(ws: Workspace) -> list[Job]:
    from mush import debts
    from mush.flows import runs
    left: dict[str, list[str]] = {}
    for note in debts.all_items(ws, "debt", True):
        if note.get("source") == "pr" or "Left for later" in note.body:
            left.setdefault(str(note.get("from_task")), []).append(f"{note.get('id')}: {note.get('summary')}")
    out = []
    for t in tasks.load_all(ws):
        if t.id == inbox.GENERAL:
            continue
        data = [d for r in t.get("runs") if runs.has_state(p := runs.folder(ws) / r) and (d := runs.read_state(p))]
        work = [d for d in data if d.get("flow") in WORK and d.get("trail")]
        last = max((str(d.get("id"))[:8] for d in work), default="")
        out.append(Job(t.id, t.name, t.get("cards"), t.get("prs"), {d["trail"] for d in work}, bool(work), t.status == "open",
                       f"{last[:4]}-{last[4:6]}-{last[6:]}" if last else "", left.get(t.id, [])))
    return out


# ---------------------------------------------------------------- the plan


def links_of(card: dict) -> set[str]:
    """The cards that this card names in its checklists."""
    return {m for c in card.get("checklists") or [] for i in c.get("checkItems") or [] for m in CARD.findall(i.get("name") or "")}


def _same(a: str, b: str) -> float:
    """The share of the shorter title that is one piece of the other."""
    from difflib import SequenceMatcher
    a, b = " ".join(a.lower().split()), " ".join(b.lower().split())
    return SequenceMatcher(None, a, b, False).find_longest_match().size / max(min(len(a), len(b)), 12)


def is_parent(card: dict) -> bool:
    return "親" in card["name"] or bool(links_of(card))


def plan(board: Board, prs: list[Pr], work: list[Job], me: str, login: str, spec: dict[str, Any], applied: set[str], ignored: set[str],
         now: datetime) -> tuple[list[Change], list[Ask]]:
    names = {**LISTS, **(spec.get("card_lists") or {})}
    lists = {k: board.list_id(v) for k, v in names.items()}
    if missing := [names[k] for k, v in lists.items() if not v]:
        raise CardError(f"the board has no list {', '.join(missing)}: set `card_lists` in the Trello source")
    stage = {v: k for k, v in lists.items()}
    by_url = {p.url.lower(): p for p in prs}
    by_ref = {p.ref: p for p in prs}
    for j in work:   # a task knows its trail, and the trail is the branch of its PR
        j.prs = list(dict.fromkeys([*j.prs, *(p.ref for p in prs if p.branch and p.branch in j.trails)]))
    of_card: dict[str, dict[str, Pr]] = {s: {} for s in board.cards}
    attached: dict[str, set[str]] = {}
    for short, card in board.cards.items():
        urls = {m.group(0).lower() for a in card.get("attachments") or [] if (m := PR_URL.match(a.get("url") or ""))}
        attached[short] = urls
        of_card[short].update({by_url[u].ref: by_url[u] for u in urls if u in by_url})
    for j in work:
        for short in j.cards:
            if short in of_card:
                of_card[short].update({r: by_ref[r] for r in j.prs if r in by_ref})
    labels = spec.get("labels") or []
    mine = lambda c: bool(labels) and in_scope(c, labels, me) or me in c["idMembers"] or any(p.author.lower() == login.lower() != "" for p in of_card[c["shortLink"]].values())  # noqa: E731
    changes: list[Change] = []
    asks: list[Ask] = []
    limit = (now - timedelta(days=RECENT)).date().isoformat()
    finished = {s for s, c in board.cards.items() if c["idList"] == lists["done"]}

    def add(card, target, why, sign, calls):
        key = f"{card['shortLink']}:{target}:{sign}"
        if key not in applied | ignored:
            changes.append(Change(key, card["shortLink"], card["name"], f"{board.lists.get(card['idList'], '?')} -> {names[target]}", why, calls, card["idList"]))
            return True
        return False

    for short, card in board.cards.items():
        if card.get("closed") or is_parent(card) or not mine(card):
            continue
        here = stage.get(card["idList"])
        found = [p for p in of_card[short].values() if p.state != "closed"]
        sign = ",".join(sorted(p.ref for p in found))
        for p in found:
            key = f"{short}:attach:{p.ref}"
            if p.url.lower() not in attached[short] and here != "done" and key not in applied | ignored:
                changes.append(Change(key, short, card["name"], f"attach {p.ref}", "the PR belongs to this card",
                                      [("POST", f"cards/{card['id']}/attachments", {"url": p.url, "name": f"PR#{p.ref.partition('#')[2]}"})], card["idList"]))
        put = lambda target, **more: ("PUT", f"cards/{card['id']}", {"idList": lists[target], **more})  # noqa: E731, B023
        if found and all(p.state == "merged" for p in found):
            if here == "done":
                continue
            what = f"{', '.join(p.ref for p in found)} {'is' if len(found) == 1 else 'are'} merged"
            todo = [i["name"] for c in card.get("checklists") or [] for i in c.get("checkItems") or [] if i.get("state") != "complete"]
            if todo or here is None and card["idList"] in board.lists and "block" not in board.lists[card["idList"]].lower():
                key = f"done:{short}:{sign}"
                if key not in ignored | applied:
                    asks.append(Ask(key, "done", card["name"], what + (f", but {len(todo)} checklist item(s) are open" if todo else f", but the card is in {board.lists[card['idList']]}"),
                                    short, "", [put("done", dueComplete="true")]))
            elif add(card, "done", what, sign, [put("done", dueComplete="true")]):
                finished.add(short)
        elif any(p.state == "open" for p in found):
            if here in ("todo", "doing"):
                add(card, "review", f"{', '.join(p.ref for p in found if p.state == 'open')} is open", sign, [put("review")])
        elif here == "todo":
            job = next((j for j in work if short in j.cards and j.started and j.open), None)
            if job or found:
                extra = {} if card.get("start") else {"start": now.astimezone().isoformat(timespec="seconds")}
                calls = [put("doing", **extra)] + ([] if card["idMembers"] else [("POST", f"cards/{card['id']}/idMembers", {"value": me})])
                add(card, "doing", f"work on {job.id} started" if job else f"{found[0].ref} is a draft", sign or job.id, calls)

    for short, card in board.cards.items():
        found, key = [p for p in of_card[short].values() if p.state != "closed"], f"{short}:member"
        if card.get("closed") or card["idMembers"] or is_parent(card) or key in applied | ignored or not found \
                or not all(p.author.lower() == login.lower() != "" for p in found) or max(p.at for p in found)[:10] < limit:
            continue
        if not any(path.endswith("/idMembers") for c in changes if c.card == short for _, path, _ in c.calls):   # the start of work adds the person already
            changes.append(Change(key, short, card["name"], "add you as member", f"{', '.join(sorted(p.ref for p in found))} is yours and the card has no member",
                                  [("POST", f"cards/{card['id']}/idMembers", {"value": me})]))

    for short, card in board.cards.items():   # the parents
        if card.get("closed") or not is_parent(card):
            continue
        items = [(i, c) for c in card.get("checklists") or [] for i in c.get("checkItems") or []]
        ticked = 0
        for item, _ in items:
            child = next((s for s in CARD.findall(item["name"]) if s in finished), None)
            key = f"{short}:tick:{item['id']}"
            if item["state"] != "complete" and child and mine(board.cards[child]) and key not in applied | ignored:
                changes.append(Change(key, short, card["name"], f"tick \"{board.cards[child]['name'][:60]}\"", "this child card is done",
                                      [("PUT", f"cards/{card['id']}/checkItem/{item['id']}", {"state": "complete"})]))
                ticked += 1
        text = " ".join(i["name"] for i, _ in items) or " ".join(a.get("url") or "" for a in card.get("attachments") or [])
        kids, gone = set(board.named(text)), sum(1 for m in set(CARD.findall(text)) if not board.named(f"https://trello.com/c/{m}"))
        still = [i for i, _ in items if i["state"] != "complete"]
        key = f"parent:{short}:{len(kids)}"
        if mine(card) and card["idList"] != lists["done"] and kids and kids <= finished and len(still) <= ticked and key not in ignored | applied:
            asks.append(Ask(key, "parent", card["name"], f"all {len(kids)} linked cards on the board are done" + (f"; {gone} more linked card(s) are archived or on another board, look at them first" if gone else ""), short, "",
                            [("PUT", f"cards/{card['id']}", {"idList": lists["done"], "dueComplete": "true"})]))

    def guess(title: str, body: str) -> str:
        """The card that this work probably has: a nearly equal title, else the only card that its text links to."""
        best = max(((_same(title, c["name"]), s) for s, c in board.cards.items() if mine(c) and not is_parent(c)), default=(0, ""))
        named = [s for s in board.named(body) if not is_parent(board.cards[s])]
        return best[1] if best[0] >= 0.7 else named[0] if len(named) == 1 else ""

    carded = {r for found in of_card.values() for r in found}
    for p in prs:
        key = f"create:{p.ref}"
        if p.author.lower() == login.lower() != "" and p.state != "closed" and p.at[:10] >= limit and p.ref not in carded and key not in ignored:
            asks.append(Ask(key, "create", p.title, f"your PR {p.ref} ({p.state}) has no card", guess(p.title, p.body), p.ref))
    for j in work:
        live = [c for c in j.cards if c in board.cards]
        key = f"create:{j.id}"
        if j.open and j.started and not live and not j.prs and not re.search(r"\bPR #?\d", j.name) and j.last >= limit and key not in ignored:   # work on a PR belongs to the card of that PR
            asks.append(Ask(key, "create", j.name, f"your task {j.id} has no card and no PR", guess(j.name, ""), j.id))
        key = f"comment:{j.id}:{len(j.left)}"
        if live and j.left and key not in ignored | applied:
            asks.append(Ask(key, "comment", board.cards[live[0]]["name"], f"{len(j.left)} part(s) of {j.id} were left for later: tell the team?", live[0], j.id))
    return changes, asks


# ---------------------------------------------------------------- look and apply


def _read(ws: Workspace, client: Trello | None = None, gh=None) -> dict[str, Any]:
    from mush import team
    name, spec = source(ws)
    client = client or Trello(account=account(ws))
    with ThreadPoolExecutor(3) as pool:
        board, prs, me = pool.submit(client.board, spec["board"], "visible", True), pool.submit(pull_requests, ws, gh), pool.submit(client.me)
        found, problems = prs.result()
        who = team.whoami(ws.config.data).name
        login = str((ws.config.data.get("mushers") or {}).get(who or "", {}).get("github") or "")
        return {"spec": spec, "board": board.result(), "prs": found, "problems": problems, "me": me.result()["id"], "login": login, "jobs": jobs(ws)}


def look(ws: Workspace, client: Trello | None = None, gh=None, now: datetime | None = None) -> tuple[dict[str, Any], list[Change], list[Ask]]:
    """Compare now and keep the result for the page. Changes nothing in Trello."""
    seen, state = _read(ws, client, gh), load(ws)
    changes, asks = plan(seen["board"], seen["prs"], seen["jobs"], seen["me"], seen["login"], seen["spec"], set(state["applied"]), set(state["ignored"]),
                         now or datetime.now())
    shown = {"at": int(time.time()), "changes": [asdict(c) for c in changes], "asks": [asdict(a) for a in asks], "problems": seen["problems"],
             "labels": seen["spec"].get("labels") or [], "board": seen["board"].url, "parents": _parents(seen), "cards": _open_cards(seen)}
    change(ws, lambda d: d.update(plan=shown, dates=_dates(ws, seen["board"], seen["me"], seen["spec"])))
    return seen, changes, asks


def _day(text: str | None) -> str:
    """The local day of a Trello time."""
    return datetime.fromisoformat(text.replace("Z", "+00:00")).astimezone().date().isoformat() if text else ""


def _dated(card: dict, stage: str, list_name: str, me: str) -> dict[str, Any]:
    return {"name": card["name"], "list": list_name, "stage": stage, "start": card.get("start") or "", "due": card.get("due") or "", "done": bool(card.get("dueComplete")) or stage == "done",
            "last": card.get("dateLastActivity") or "", "mine": me in card["idMembers"]}


def _dates(ws: Workspace, board: Board, me: str, spec: dict[str, Any]) -> dict[str, Any]:
    """The dates of the person's own cards, and of the cards of their tasks (mush.timeline)."""
    stage = {board.list_id(name): key for key, name in {**LISTS, **(spec.get("card_lists") or {})}.items()}
    named = {c for t in tasks.load_all(ws) for c in t.get("cards")}
    return {"at": int(time.time()), "cards": {s: _dated(c, stage.get(c["idList"], ""), board.lists.get(c["idList"], ""), me) for s, c in board.cards.items()
                                              if not c.get("closed") and (me in c["idMembers"] or s in named)}}


def look_dates(ws: Workspace, client: Trello | None = None) -> dict[str, Any]:
    """Read only the dates: two requests to Trello, nothing from GitHub."""
    _, spec = source(ws)
    client = client or Trello(account=account(ws))
    found = _dates(ws, client.board(spec["board"], "visible"), client.me()["id"], spec)
    change(ws, lambda d: d.update(dates=found))
    return found


def set_dates(ws: Workspace, short: str, new: dict[str, str], client: Writer | None = None) -> None:
    """Write the start or the due day that the person chose on the timeline; '' removes it. The time of day stays. When
    the dates changed in Trello since the last look, nothing is written."""
    known = load(ws)["dates"].get("cards", {}).get(short)
    if known is None:
        raise CardError("mush does not know this card yet: refresh the timeline")
    client = client or Writer(account=account(ws))
    now = client.get(f"cards/{short}", fields="start,due,closed")
    if now.get("closed"):
        raise CardError(f"{known['name']}: the card is archived in Trello")
    if any(_day(now.get(k)) != _day(known[k]) for k in ("start", "due")):
        change(ws, lambda d: d["dates"]["cards"][short].update(start=now.get("start") or "", due=now.get("due") or ""))
        raise CardError(f"{known['name']}: the dates were changed in Trello just now, so mush left them")

    def moment(key: str) -> str:
        if not new[key]:
            return ""
        old = datetime.fromisoformat(now[key].replace("Z", "+00:00")).astimezone() if now.get(key) else None
        return datetime.fromisoformat(f"{new[key]}T{old.strftime('%H:%M') if old else '18:00' if key == 'due' else '09:00'}").astimezone().isoformat()
    sent = {k: moment(k) for k in ("start", "due") if k in new and new[k] != _day(now.get(k))}
    if not sent:
        return
    client.put(f"cards/{short}", **{k: v or "null" for k, v in sent.items()})
    words = ", ".join(f"{k} {_day(now.get(k)) or 'none'} -> {new[k] or 'none'}" for k in sent)
    change(ws, lambda d: (d["dates"]["cards"][short].update(sent),
                          d["log"].append({"at": int(time.time()), "card": short, "title": known["name"], "text": words, "why": "you changed it on the timeline"})))


def _scope(seen: dict[str, Any]) -> list[dict]:
    labels = seen["spec"].get("labels") or []
    return [c for c in seen["board"].cards.values() if (labels and in_scope(c, labels, seen["me"])) or seen["me"] in c["idMembers"]]


def _parents(seen: dict[str, Any]) -> list[dict[str, str]]:
    done = seen["board"].list_id({**LISTS, **(seen["spec"].get("card_lists") or {})}["done"])
    return [{"id": c["shortLink"], "name": c["name"]} for c in _scope(seen) if is_parent(c) and c["idList"] != done]


def _open_cards(seen: dict[str, Any]) -> list[dict[str, str]]:
    return [{"id": c["shortLink"], "name": c["name"], "list": seen["board"].lists.get(c["idList"], "")} for c in _scope(seen) if not is_parent(c)]


def _send(client: Writer, calls: list) -> None:
    for method, path, params in calls:
        if method == "PUT":
            client.put(path, **params)
        else:
            client.post(path, **params)


def apply(ws: Workspace, changes: list[Change], client: Writer | None = None) -> tuple[list[str], list[str]]:
    """Do these changes. Each card is looked at again first: when a person moved it since the plan, it is left alone."""
    client = client or Writer(account=account(ws))
    done, problems = [], []
    for c in changes:
        try:
            if c.was:
                card = client.get(f"cards/{c.card}", fields="idList,closed")
                if card["closed"] or card["idList"] != c.was and ":attach:" not in c.key:
                    problems.append(f"{c.title}: a person moved this card just now, so mush left it")
                    continue
            _send(client, c.calls)
        except apps.AppError as error:
            problems.append(f"{c.title}: {error}")
            continue
        done.append(f"{c.title}: {c.text}")
        change(ws, lambda d, c=c: (d["applied"].append(c.key), d["log"].append({"at": int(time.time()), "card": c.card, "title": c.title, "text": c.text, "why": c.why})))
        if c.was and ":attach:" not in c.key:   # the next change of this card in this list sees its new list
            new = next((p["idList"] for m, _, p in c.calls if "idList" in p), c.was)
            for later in changes:
                if later.card == c.card and later.was:
                    later.was = new
    return done, problems


def sync(ws: Workspace, say: Callable[[str], None] = lambda text: None, client: Writer | None = None, gh=None) -> dict[str, Any]:
    """One look; with automatic moves on and a write token, also the changes. The person's questions stay open."""
    with inbox._locked(ws.state / "cards.run.lock", 60):
        _, changes, asks = look(ws, client, gh)
        done, problems = [], []
        if changes and load(ws)["auto"] and (client or can_write(ws)):
            done, problems = apply(ws, changes, client)
            change(ws, lambda d: d["plan"].update(changes=[c for c in d["plan"]["changes"] if c["key"] not in d["applied"]]))
        for text in [*done, *problems]:
            say(f"Trello: {text}")
        return {"done": done, "problems": problems, "changes": len(changes) - len(done), "asks": len(asks)}


def nudge(ws: Workspace, say: Callable[[str], None] = lambda text: None, wait: bool = False) -> None:
    """After a run started or a PR opened. It does nothing while automatic moves are off, and it never stops the work."""
    if not load(ws)["auto"] or not can_write(ws):
        return

    def work() -> None:
        try:
            sync(ws, say)
        except Exception as error:
            say(f"warning: the Trello cards are not updated: {error}")
    if wait:
        work()
    else:
        threading.Thread(target=work, daemon=True).start()


# ---------------------------------------------------------------- what the person confirms


def _stored(ws: Workspace, key: str) -> dict[str, Any]:
    plan_ = load(ws)["plan"]
    found = next((x for x in [*plan_.get("asks", []), *plan_.get("changes", [])] if x["key"] == key), None)
    if found is None:
        raise KeyError("this is not in the list any more; load the page again")
    return found


def _drop(ws: Workspace, key: str, where: str, log: dict[str, Any] | None = None) -> None:
    def work(d):
        d[where].append(key)
        for part in ("asks", "changes"):
            d["plan"][part] = [x for x in d["plan"].get(part, []) if x["key"] != key]
        if log:
            d["log"].append({"at": int(time.time()), **log})
    change(ws, work)


def ignore(ws: Workspace, key: str) -> None:
    _stored(ws, key)
    _drop(ws, key, "ignored")


def confirm(ws: Workspace, key: str, client: Writer | None = None) -> str:
    """Do one listed change, or close a card or a parent that the list asks about."""
    item = _stored(ws, key)
    if not item.get("calls"):
        raise CardError("this needs a text first")
    done, problems = apply(ws, [Change(item["key"], item["card"], item["title"], item.get("text") or "-> Done", item["why"],
                                       [tuple(c) for c in item["calls"]], item.get("was", ""))], client)
    if problems:
        raise CardError(problems[0])
    _drop(ws, key, "applied")
    return done[0]


def _work_text(ws: Workspace, seen: dict[str, Any], ref: str) -> str:
    pr = next((p for p in seen["prs"] if p.ref == ref), None)
    if pr:
        return f"Pull request {pr.ref} ({pr.state}): {pr.title}\n\n{pr.body[:8000]}"
    task = tasks.get(ws, ref)
    return f"Task: {task.title}\n\n{task.summary[:4000]}"


def draft(ws: Workspace, key: str, call, note: str = "", client: Trello | None = None) -> dict[str, Any]:
    """The text of a new card, or of a comment, for the person to change. Nothing is written to Trello."""
    from mush.flows import prompts
    from mush.plugins.sessions import redact
    item, seen = _stored(ws, key), _read(ws, client)
    cards = seen["board"].cards
    if item["kind"] == "comment":
        job = next((j for j in seen["jobs"] if j.id == item["ref"]), None)
        card = cards[item["card"]]
        body = inbox.ask(ws, "card-comment", "write", call, prompts.build("card-comment", [
            ("Card", prompts.block("CARD", "", f"{card['name']}\n\n{card.get('desc', '')[:4000]}")),
            ("What to tell", prompts.block("NOTE", "", redact(note or "Left for later:\n" + "\n".join(f"- {x}" for x in (job.left if job else [])))))], heading="#", config=ws.config))
        return {"kind": "comment", "text": str(body.get("comment") or "").strip()[:2000]}
    sample = [c for c in _scope(seen) if len(c.get("desc") or "") > 80 and not is_parent(c)][-4:]
    body = inbox.ask(ws, "card-draft", "write", call, prompts.build("card-draft", [
        ("Work", prompts.block("WORK", "", redact(_work_text(ws, seen, item["ref"])))),
        ("Examples", prompts.block("EXAMPLES", "", "\n\n".join(f"### {c['name']}\n{c['desc'][:1500]}" for c in sample)) or "none"),
        ("Open cards", "\n".join(f"- {c['id']}: {c['name']} ({c['list']})" for c in _open_cards(seen)) or "none"),
        ("Parent cards", "\n".join(f"- {c['id']}: {c['name']}" for c in _parents(seen)) or "none")], heading="#", config=ws.config))
    pick = lambda name, rows: body.get(name) if body.get(name) in {r["id"] for r in rows} else ""  # noqa: E731
    pr = next((p for p in seen["prs"] if p.ref == item["ref"]), None)
    return {"kind": "create", "title": " ".join(str(body.get("title") or item["title"]).split())[:200], "text": str(body.get("description") or "").strip()[:8000],
            "parent": pick("parent", _parents(seen)), "existing": pick("existing", _open_cards(seen)),
            "stage": {"open": "review", "merged": "done"}.get(pr.state if pr else "", "doing"), "due": ""}


def link(ws: Workspace, key: str, short: str, client: Writer | None = None) -> str:
    """The work has a card already: keep the link in the task, and attach the PR to the card."""
    item, seen = _stored(ws, key), _read(ws, client or Trello(account=account(ws)))
    if short not in seen["board"].cards:
        raise CardError("no such card on this board")
    card, pr = seen["board"].cards[short], next((p for p in seen["prs"] if p.ref == item["ref"]), None)
    if pr:
        (client or Writer(account=account(ws))).post(f"cards/{card['id']}/attachments", url=pr.url, name=f"PR#{pr.ref.partition('#')[2]}")
        if not card["idMembers"] and pr.author.lower() == seen["login"].lower() != "":
            (client or Writer(account=account(ws))).post(f"cards/{card['id']}/idMembers", value=seen["me"])
    _keep(ws, seen, item["ref"], short)
    _drop(ws, key, "ignored", {"card": short, "title": card["name"], "text": f"linked to {item['ref']}", "why": "you chose it"})
    return card["name"]


def _keep(ws: Workspace, seen: dict[str, Any], ref: str, short: str) -> None:
    """Write the card into the task of this work."""
    pr = next((p for p in seen["prs"] if p.ref == ref), None)
    job = next((j for j in seen["jobs"] if j.id == ref or ref in j.prs or pr and pr.branch in j.trails), None)
    if job:
        task = tasks.get(ws, job.id)
        if task.add("cards", short):
            tasks.save(ws, task)


def create(ws: Workspace, key: str, title: str, text: str, stage: str, due: str = "", parent: str = "", client: Writer | None = None) -> tuple[str, list[str]]:
    """Make the card that the person confirmed. Returns its URL and what did not work after the card was made."""
    item = _stored(ws, key)
    title = " ".join(title.split())
    if item["kind"] != "create" or not title or stage not in LISTS:
        raise CardError("a card needs a title and a list")
    if due and not re.fullmatch(r"\d{4}-\d{2}-\d{2}", due):
        raise CardError("the due date is YYYY-MM-DD")
    client = client or Writer(account=account(ws))
    seen = _read(ws, client)
    board, spec = seen["board"], seen["spec"]
    want = {x.strip().lower() for x in spec.get("labels") or []}
    pr = next((p for p in seen["prs"] if p.ref == item["ref"]), None)
    made = client.post("cards", idList=board.list_id({**LISTS, **(spec.get("card_lists") or {})}[stage]), name=title, desc=text.strip(),
                       idLabels=[i for i, n in board.labels.items() if n.strip().lower() in want], idMembers=[seen["me"]],
                       start=datetime.now().astimezone().isoformat(timespec="seconds"),
                       **({"due": datetime.fromisoformat(f"{due}T18:00").astimezone().isoformat()} if due else {}), **({"dueComplete": True} if stage == "done" else {}))
    short, url, problems = made["shortLink"], f"https://trello.com/c/{made['shortLink']}", []
    _drop(ws, key, "ignored", {"card": short, "title": title, "text": f"created in {({**LISTS, **(spec.get('card_lists') or {})})[stage]}", "why": item["why"]})   # first: a second click must not make a second card
    _keep(ws, seen, item["ref"], short)

    def step(what, *args, **params):
        try:
            return client.post(*args, **params)
        except apps.AppError as error:
            problems.append(f"{what}: {error}")
            return None
    if pr:
        step("the PR is not attached", f"cards/{made['id']}/attachments", url=pr.url, name=f"PR#{pr.ref.partition('#')[2]}")
    if parent in board.cards:
        above = board.cards[parent]
        step("the parent is not attached", f"cards/{made['id']}/attachments", url=f"https://trello.com/c/{parent}")
        lists_ = above.get("checklists") or []
        target = next((c for c in lists_ if any(CARD.search(i["name"]) for i in c["checkItems"])), None) or (lists_[0] if lists_ else None) \
            or step("the parent has no checklist", f"cards/{above['id']}/checklists", name="チェックリスト")
        if target:
            step("the card is not in the parent's checklist", f"checklists/{target['id']}/checkItems", name=url, checked=stage == "done")
    return url, problems


def comment(ws: Workspace, key: str, text: str, client: Writer | None = None) -> str:
    item = _stored(ws, key)
    if item["kind"] != "comment" or not text.strip():
        raise CardError("write the comment first")
    (client or Writer(account=account(ws))).post(f"cards/{item['card']}/actions/comments", text=text.strip())
    _drop(ws, key, "applied", {"card": item["card"], "title": item["title"], "text": "commented", "why": item["why"]})
    return item["title"]


def command(ws: Workspace, args: list[str]) -> int:
    """`mush cards` shows the changes; `sync` does them when automatic moves are on; `auto on|off`."""
    if args[:1] == ["auto"] and args[1:] in (["on"], ["off"]):
        if args[1] == "on" and not can_write(ws):
            raise CardError(no_write(account(ws)))
        change(ws, lambda d: d.update(auto=args[1] == "on"))
        print(f"automatic moves are {args[1]} on this computer")
        return 0
    if args not in ([], ["sync"]):
        raise CardError("usage: mush cards | mush cards sync | mush cards auto on|off")
    if args:
        found = sync(ws, print)
        print(f"{len(found['done'])} change(s) done, {found['changes']} left, {found['asks']} question(s): open Inbox, Trello, Cards in `mush ui`")
        return 1 if found["problems"] else 0
    seen, changes, asks = look(ws)
    for c in changes:
        print(f"{c.title[:70]}: {c.text}   ({c.why})")
    for a in asks:
        print(f"? {a.title[:70]}: {a.why}")
    for p in seen["problems"]:
        print(f"problem: {p}")
    print(f"{len(changes)} change(s), {len(asks)} question(s). Nothing was changed. Automatic moves are {'on' if load(ws)['auto'] else 'off'}.")
    return 0
