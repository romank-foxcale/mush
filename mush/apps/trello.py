"""Trello boards with the person's key (mush.apps). `Trello` only reads. `Writer` needs the second token, and only
mush.cards and a confirmed `mush next --add` use it."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from mush.apps import AppError, Doc, Unit, cut, key, missing, request

API = "https://api.trello.com/1/"
TYPES = ("createCard,copyCard,convertToCardFromCheckItem,commentCard,addMemberToCard,removeMemberFromCard,updateCheckItemStateOnCard,"
         "addAttachmentToCard,updateCard:idList,updateCard:closed,updateCard:due,updateCard:dueComplete,updateCard:desc,updateCard:name")
COMMENTS = 30   # of a card that a message links to
FIELDS = "name,desc,idList,idMembers,labels,closed,due,start,dueComplete,shortLink,shortUrl,dateLastActivity"
CARD = re.compile(r"https://trello\.com/c/([0-9a-f]{24}|[A-Za-z0-9]{8})(?![A-Za-z0-9])")   # the long form is the full id


def when(text: str) -> float:
    return datetime.fromisoformat(text.replace("Z", "+00:00")).timestamp()


@dataclass
class Board:
    id: str
    name: str
    url: str
    lists: dict[str, str]              # id -> name, in board order
    members: dict[str, dict]           # id -> {fullName, username}
    labels: dict[str, str]             # id -> name
    cards: dict[str, dict] = field(default_factory=dict)   # short id -> card

    def named(self, text: str) -> list[str]:
        """The short ids of the cards of this board that a text links to."""
        by_id = {c["id"]: s for s, c in self.cards.items()}
        return list(dict.fromkeys(s for m in CARD.findall(text or "") if (s := by_id.get(m, m)) in self.cards))

    def list_id(self, name: str) -> str:
        return next((i for i, n in self.lists.items() if n.strip().lower() == name.strip().lower()), "")


def no_write(account: str = "") -> str:
    from mush.connections import key_names
    names = key_names("trello_write", account)
    return f"no write token: run `mush key set {names[0]}`" if names else f"the Trello account '{account}' has no `write_token`, so mush may not change its cards"


class Trello:
    token = "trello"

    def __init__(self, send=request, account: str = ""):
        app_key, token = key("trello_key", account), key(self.token, account)
        if not (app_key and token):
            raise AppError(missing("trello", account) if self.token == "trello" else no_write(account))
        self.head = {"Authorization": f'OAuth oauth_consumer_key="{app_key}", oauth_token="{token}"'}
        self.send = send

    def get(self, path: str, **params) -> Any:
        return self.send("GET", API + path, "trello", self.head, params or None)

    def me(self) -> dict:
        return self.get("members/me", fields="id,username,fullName")

    def board(self, url: str, cards: str = "all", full: bool = False) -> Board:
        """The board with its cards. `full`: also the attachments and checklists of each card."""
        found = re.search(r"trello\.com/b/([A-Za-z0-9]{8})", url) or re.fullmatch(r"\s*([A-Za-z0-9]{8}|[0-9a-f]{24})\s*", url)
        if not found:
            raise AppError("trello: `board` must be the URL of a board")
        b = self.get(f"boards/{found.group(1)}", fields="id,name,url", lists="open", list_fields="name", members="all", member_fields="fullName,username",
                     labels="all", labels_limit=1000)
        more = {"attachments": "true", "attachment_fields": "name,url", "checklists": "all"} if full else {}
        rows = self.get(f"boards/{b['id']}/cards/{cards}", fields=FIELDS, **more)
        return Board(b["id"], b["name"], b["url"], {x["id"]: x["name"] for x in b["lists"]}, {m["id"]: m for m in b["members"]},
                     {x["id"]: x["name"] for x in b["labels"]}, {c["shortLink"]: c for c in rows})

    def card(self, card_id: str, message: str = "") -> Doc:
        """One card as a document: what a message that links to it is about. Only the last comments are read."""
        doc = Doc("Trello card", f"https://trello.com/c/{card_id}", message)
        try:
            c = self.get(f"cards/{card_id}", fields="name,desc,due,closed,labels,shortUrl", list="true", list_fields="name", members="true", member_fields="fullName",
                         checklists="all", attachments="true", attachment_fields="name,url", actions="commentCard", actions_limit=COMMENTS,
                         action_memberCreator_fields="fullName")
        except AppError as error:
            doc.why = "The Trello key has no access to it." if any(f"HTTP {n}" in str(error) for n in (401, 403, 404)) else str(error)[:160]
            return doc
        doc.name, doc.link = f"Trello card: {c['name']}"[:120], c.get("shortUrl") or doc.link
        lines = [f"Card: {c['name']}", f"List: {(c.get('list') or {}).get('name') or 'not known'}" + (" (archived)" if c.get("closed") else ""),
                 f"Labels: {', '.join(x['name'] for x in c.get('labels') or [] if x.get('name')) or 'none'}",
                 f"Members: {', '.join(m['fullName'] for m in c.get('members') or []) or 'none'}", f"Due: {c.get('due') or 'none'}",
                 f"Description:\n{c.get('desc') or 'none'}"]
        for found in c.get("checklists") or []:
            lines += [f"Checklist {found['name']}:", *(f"- [{'x' if i.get('state') == 'complete' else ' '}] {i['name']}" for i in found.get("checkItems") or [])]
        if c.get("attachments"):
            lines += ["Attachments (not read):", *(f"- {a.get('name')}" for a in c["attachments"])]
        if c.get("actions"):   # Trello gives the newest first
            lines += ["Comments, the oldest first:", *(f"[{a['date'][:16]}] {(a.get('memberCreator') or {}).get('fullName') or 'someone'}: {(a.get('data') or {}).get('text') or ''}"
                                                       for a in reversed(c["actions"]))]
        return cut(doc, "\n".join(lines))

    def actions(self, board: str, since: float) -> list[dict]:
        out: list[dict] = []
        before = None
        for _ in range(20):
            page = self.get(f"boards/{board}/actions", filter=TYPES, limit=1000, before=before,
                            since=datetime.fromtimestamp(since).astimezone().isoformat(timespec="milliseconds"), memberCreator_fields="fullName,username")
            out += page
            if len(page) < 1000:
                return out
            before = page[-1]["id"]
        raise AppError("trello: more than 20000 changes since the last check")


def event(a: dict) -> str:
    """One change in words. A comment keeps its text: the model needs it."""
    d, kind = a.get("data") or {}, a["type"]
    old, card = d.get("old") or {}, d.get("card") or {}
    if kind == "commentCard":
        return f"commented: {str(d.get('text') or '')[:4000]}"
    if kind in ("createCard", "copyCard", "convertToCardFromCheckItem"):
        return f"created the card in {(d.get('list') or {}).get('name', '')}"
    if kind in ("addMemberToCard", "removeMemberFromCard"):
        return f"{'added' if kind[0] == 'a' else 'removed'} {(d.get('member') or a.get('member') or {}).get('name') or 'a member'}"
    if kind == "updateCheckItemStateOnCard":
        item = d.get("checkItem") or {}
        return f"set the checklist item '{str(item.get('name'))[:100]}' to {item.get('state')}"
    if kind == "addAttachmentToCard":
        return f"attached {(d.get('attachment') or {}).get('name', '')}"
    if "listAfter" in d:
        return f"moved it from {d['listBefore'].get('name')} to {d['listAfter'].get('name')}"
    if "closed" in old:
        return "archived it" if card.get("closed") else "opened it again"
    if "due" in old:
        return f"set the due date to {card.get('due')}"
    if "dueComplete" in old:
        return "marked it complete" if card.get("dueComplete") else "marked it not complete"
    return "changed the description" if "desc" in old else "renamed it"


def in_scope(card: dict, labels: list[str], me: str) -> bool:
    """A card that matters to the person: it has one of the labels, or the person is a member. No labels: every card."""
    want = {x.strip().lower() for x in labels}
    return not want or me in card.get("idMembers", []) or any(str(x.get("name") or "").lower() in want for x in card.get("labels", []))


def units(client: Trello, board: Board, place: str, since: float, labels: list[str]) -> list[Unit]:
    """One unit per changed card in scope, and per card where a comment mentions the person. With no labels set, the
    moves of other people's cards become one unit with counts, so a busy board does not fill the inbox."""
    me = client.me()
    cards = {c["id"]: c for c in board.cards.values()}
    changes: dict[str, list[dict]] = {}
    for a in client.actions(board.id, since):
        if when(a["date"]) > since and a.get("idMemberCreator") != me["id"] and ((a.get("data") or {}).get("card") or {}).get("id") in cards:
            changes.setdefault(a["data"]["card"]["id"], []).append(a)
    out, rest = [], []
    for card_id, found in changes.items():
        card, found = cards[card_id], sorted(found, key=lambda a: a["date"])
        mine = me["id"] in card.get("idMembers", [])
        comments = [a for a in found if a["type"] == "commentCard"]
        asked = [a for a in comments if f"@{me['username']}".lower() in str(a["data"].get("text")).lower()]
        if not asked and not in_scope(card, labels, me["id"]):
            continue
        if not labels and not (mine or comments):
            rest += found
            continue
        name = lambda a: (a.get("memberCreator") or {}).get("fullName") or "someone"  # noqa: E731
        facts = [*(["It is a card of the person"] if mine else []), *(f"{name(a)} mentions the person in a comment" for a in asked)]
        text = [f"Card: {card['name']}", f"List now: {board.lists.get(card['idList'], 'an archived list')}" + (" (archived)" if card.get("closed") else ""),
                f"Labels: {', '.join(x['name'] for x in card['labels']) or 'none'}",
                f"Members: {', '.join(board.members[m]['fullName'] for m in card['idMembers'] if m in board.members) or 'none'}",
                f"Due: {card.get('due') or 'none'}", f"Description:\n{card.get('desc', '')[:5000] or 'none'}", "", "New changes:",
                *(f"[{a['date'][:16]} NEW] {name(a)} {event(a)}" for a in found)]
        out.append(Unit(f"trello:{card['shortLink']}", place, card["name"][:100], f"https://trello.com/c/{card['shortLink']}", when(found[-1]["date"]),
                        "\n".join(text), facts, list(dict.fromkeys(name(a) for a in found))))
    if rest:
        moved = [event(a) for a in rest]
        done = {x: moved.count(x) for x in dict.fromkeys(moved) if x.startswith(("moved", "created"))}
        names = list(dict.fromkeys(cards[a["data"]["card"]["id"]]["name"] for a in rest))
        out.append(Unit(f"trello:{re.search(r'/b/([A-Za-z0-9]{8})', board.url).group(1)}/progress", place, "Board progress", board.url,
                        max(when(a["date"]) for a in rest), "Changes of all other cards:\n" + "\n".join(f"- {n} times: {x}" for x, n in done.items())
                        + "\nCards: " + "; ".join(names[:60]), ["This is the summary of the board, for other"]))
    return out


class Writer(Trello):
    """The only code that changes Trello."""
    token = "trello_write"

    def put(self, path: str, **params) -> dict:
        return self.send("PUT", API + path, "trello", self.head, params)

    def post(self, path: str, **params) -> dict:
        # the text goes in the body: a card description can be longer than a URL may be
        return self.send("POST", API + path, "trello", self.head, None, params)

    def delete(self, path: str) -> dict:
        return self.send("DELETE", API + path, "trello", self.head)

