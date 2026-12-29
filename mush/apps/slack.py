"""Read Slack channels with the person's user token (mush.apps). Read-only methods only.

A channel read gets the parent messages of the last THREAD_DAYS days; each one shows the time of its newest reply. A
search finds the new replies in threads that are older than that. Each thread with news is then read in full."""

from __future__ import annotations

import re
import urllib.parse
from datetime import datetime, timedelta

from mush.apps import NOTION_LINK, AppError, Doc, Unit, cut, file_text, key, missing, ready, request
from mush.apps.trello import CARD

API = "https://slack.com/api/"
READ = {"auth.test", "conversations.history", "conversations.replies", "search.messages", "users.info", "usergroups.list", "users.conversations"}
THREAD_DAYS = 30
CONTEXT = 12        # older messages of a thread that the model sees, besides the first one
NOISE = {"channel_join", "channel_leave", "channel_topic", "channel_purpose", "channel_name", "pinned_item"}
USER, GROUP = re.compile(r"<@([UW][A-Z0-9]+)(?:\|[^>]*)?>"), re.compile(r"<!subteam\^([A-Z0-9]+)(?:\|[^>]*)?>")


class Slack:
    def __init__(self, send=request, account: str = ""):
        if not ready("slack", account):
            raise AppError(missing("slack", account))
        self.head, self.send = {"Authorization": f"Bearer {key('slack', account)}"}, send
        self.users: dict[str, str] = {}
        self.groups: dict[str, str] | None = None
        me = self.call("auth.test")
        self.me, self.home = me["user_id"], me["url"].rstrip("/")

    def call(self, method: str, **params):
        if method not in READ:
            raise AppError(f"slack {method}: mush only reads Slack")
        data = self.send("GET", API + method, f"slack {method}", self.head, params)
        if not data.get("ok"):
            raise AppError(f"slack {method}: {data.get('error', 'no answer')}" + (f" (needs the permission {data['needed']})" if data.get("needed") else ""))
        return data

    def pages(self, method: str, field: str, **params):
        cursor = None
        while True:
            data = self.call(method, **params, cursor=cursor)
            yield from data.get(field) or []
            cursor = (data.get("response_metadata") or {}).get("next_cursor")
            if not cursor:
                return

    def user(self, user_id: str) -> str:
        if user_id not in self.users:
            try:
                info = self.call("users.info", user=user_id)["user"]
                self.users[user_id] = (info.get("profile") or {}).get("display_name") or info.get("real_name") or user_id
            except AppError:
                self.users[user_id] = user_id
        return self.users[user_id]

    def group(self, group_id: str) -> str:
        if self.groups is None:
            try:
                self.groups = {g["id"]: g.get("handle") or g["id"] for g in self.call("usergroups.list").get("usergroups", [])}
            except AppError:
                self.groups = {}
        return self.groups.get(group_id, group_id)

    def plain(self, text: str) -> str:
        text = USER.sub(lambda m: "@" + self.user(m.group(1)), text or "")
        text = GROUP.sub(lambda m: "@" + self.group(m.group(1)), text)
        text = re.sub(r"<!(channel|here|everyone)[^>]*>", r"@\1", text)
        text = re.sub(r"<#[CG][A-Z0-9]+\|?([^>]*)>", r"#\1", text)
        text = re.sub(r"<((?:https?|mailto):[^|>]+)\|([^>]+)>", r"\2 (\1)", text)
        text = re.sub(r"<((?:https?|mailto):[^>]+)>", r"\1", text)
        return text.replace("&lt;", "<").replace("&gt;", ">").replace("&amp;", "&")

    def channel_id(self, name: str) -> str:
        name = name.lstrip("#")
        for c in self.pages("users.conversations", "channels", types="public_channel,private_channel", exclude_archived="true", limit=200):
            if c.get("name") == name:
                return c["id"]
        raise AppError(f"slack: you are not in a channel named #{name}")

    def link(self, channel: str, ts: str, parent: str = "") -> str:
        return f"{self.home}/archives/{channel}/p{ts.replace('.', '')}" + (f"?thread_ts={parent}&cid={channel}" if parent and parent != ts else "")

    def threads(self, channel: str, since: float, now: float) -> set[str]:
        """The first message (its ts) of every thread or single message with something later than `since`."""
        found = set()
        for m in self.pages("conversations.history", "messages", channel=channel, oldest=f"{min(since, now - THREAD_DAYS * 86400):.6f}", limit=200):
            if m.get("subtype") not in NOISE and float(m.get("latest_reply") or m["ts"]) > since:
                found.add(m["ts"])
        day = (datetime.fromtimestamp(since) - timedelta(days=2)).date().isoformat()   # the search counts whole days
        page = pages = 1
        while page <= min(pages, 100):
            block = self.call("search.messages", query=f"in:<#{channel}> after:{day}", count=100, page=page, sort="timestamp").get("messages") or {}
            for m in block.get("matches") or []:
                if (m.get("channel") or {}).get("id") == channel and float(m["ts"]) > since:
                    parent = urllib.parse.parse_qs(urllib.parse.urlsplit(m.get("permalink") or "").query).get("thread_ts")
                    if parent:
                        found.add(parent[0])
            pages, page = (block.get("paging") or {}).get("pages") or 1, page + 1
        return found

    def file(self, item: dict, message: str) -> Doc:
        name = item.get("title") if item.get("mode") == "canvas" else item.get("name")
        doc = Doc(str(name or item.get("title") or item.get("id")), item.get("permalink") or message, message)
        kind = str(item.get("mimetype") or "")
        if kind.partition("/")[0] in ("image", "audio", "video"):
            doc.why = f"It is {'an' if kind[0] in 'ai' else 'a'} {kind.partition('/')[0]} file."
        elif not item.get("url_private"):
            doc.why = "Slack gives no file for it."
        elif int(item.get("size") or 0) > 20_000_000:
            doc.why = "It is larger than 20 MB."
        else:
            try:
                content = self.send("GET", item["url_private"], "slack file", self.head, None, None, True)
            except AppError as error:
                content = b"" if "HTTP 403" in str(error) else None
                if content is None:
                    doc.why = str(error)[:160]
                    return doc
            page = content[:200].lstrip().lower().startswith(b"<!doctype html") and b"data-cdn=" in content[:400]   # the login page of Slack
            if not content or page:
                doc.why, doc.retry = "The Slack key may not read files: add the permission files:read.", True
                return doc
            text = file_text(doc.name, content)
            if text is None:
                doc.why = "mush cannot read this file type."
            else:
                cut(doc, text)
        return doc

    def unit(self, channel: str, place: str, ts: str, since: float, notion=None, force: bool = False, trello=None) -> Unit | None:
        """One thread as text: the first message, some context, and every new message, marked NEW."""
        messages = [m for m in self.pages("conversations.replies", "messages", channel=channel, ts=ts, limit=200) if m.get("subtype") not in NOISE]
        new = [m for m in messages if float(m["ts"]) > since]
        if not messages or not force and not any(m.get("user") != self.me for m in new):   # only the person wrote: not news
            return None
        old = [m for m in messages if float(m["ts"]) <= since]
        shown = [*old[:1], *old[1:][-CONTEXT:], *new]
        lines, docs, facts, people = [], [], [], []
        cards: set[str] = set()
        for m in shown:
            fresh = float(m["ts"]) > since
            who = self.user(m["user"]) if m.get("user") else str(m.get("username") or "a bot")
            body = m.get("text") or "\n".join(str(a.get("text") or a.get("fallback") or "") for a in m.get("attachments") or [])
            lines.append(f"[{datetime.fromtimestamp(float(m['ts'])):%Y-%m-%d %H:%M}{' NEW' if fresh else ''}] {who}: {self.plain(body)}")
            if not fresh and not force:
                continue
            if m.get("user") != self.me:
                people.append(who)
                raw = m.get("text") or ""
                if self.me in USER.findall(raw):
                    facts.append(f"{who} mentions the person")
                facts += [f"{who} mentions the group @{self.group(g)}" for g in GROUP.findall(raw)]
            where = self.link(channel, m["ts"], ts)
            docs += [self.file(f, where) for f in m.get("files") or []]
            for found in NOTION_LINK.finditer(m.get("text") or ""):
                if found.group(1) not in {d.link[-32:] for d in docs}:
                    docs.append(notion.doc(found.group(1), where) if notion else
                                Doc("Notion page", found.group(0), where, why="There is no Notion key."))
            for card in dict.fromkeys(CARD.findall(m.get("text") or "")):
                if card not in cards:
                    cards.add(card)
                    docs.append(trello.card(card, where) if trello else
                                Doc("Trello card", f"https://trello.com/c/{card}", where, why="There is no Trello key."))
        if messages[0].get("user") == self.me and people:
            facts.append("The person started this thread")
        first = " ".join(self.plain(messages[0].get("text") or "").split())
        return Unit(f"slack:{channel}/{ts}", place, first[:100] or "Message", self.link(channel, ts), float(messages[-1]["ts"]),
                    "\n".join(lines), list(dict.fromkeys(facts)), list(dict.fromkeys(people)), docs, force)
