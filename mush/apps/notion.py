"""Read Notion pages with the token of the person's integration (mush.apps). Only GET, search and query.

The first read of a place lists every row of its databases and every page below it. A later read asks the search for
the pages that were edited, newest first, and keeps those below the place."""

from __future__ import annotations

import json
import re
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path

from mush.apps import AppError, Doc, Unit, cut, key, missing, ready, request

API, VERSION = "https://api.notion.com/v1/", "2022-06-28"
BLOCKS_MAX, DEPTH = 3000, 20
PREFIX = {"heading_1": "# ", "heading_2": "## ", "heading_3": "### ", "bulleted_list_item": "- ", "numbered_list_item": "1. ", "quote": "> ", "callout": "> "}


def plain(rich) -> str:
    return "".join(r.get("plain_text", "") for r in rich or [])


def bare(value: str) -> str:
    return str(value).replace("-", "").lower()


def epoch(text: str) -> float:
    return datetime.fromisoformat(text.replace("Z", "+00:00")).timestamp()


def root_of(url: str) -> str:
    found = re.search(r"([0-9a-f]{32})", bare(url.partition("?")[0].rpartition("/")[2])[-32:]) or re.search(r"([0-9a-f]{32})", bare(url))
    if not found:
        raise AppError(f"notion: no page id in {url[:80]}")
    return found.group(1)


def title(page: dict) -> str:
    return next((plain(p.get("title")) for p in (page.get("properties") or {}).values() if p.get("type") == "title"), "") or "(no title)"


def value(prop: dict) -> str:
    kind = prop.get("type")
    v = prop.get(kind)
    if v in (None, [], ""):
        return ""
    if kind == "rich_text":
        return plain(v)
    if kind in ("select", "status"):
        return v.get("name", "")
    if kind == "multi_select":
        return ", ".join(o.get("name", "") for o in v)
    if kind == "date":
        return v.get("start", "") + (f" to {v['end']}" if v.get("end") else "")
    if kind == "people":
        return ", ".join(p.get("name") or "" for p in v)
    return str(v) if kind in ("checkbox", "number", "url") else ""


class Notion:
    def __init__(self, send=request, cache: Path | None = None, account: str = ""):
        """`cache`: a file that keeps the parent of each page and block (ids only), so a later check asks much less."""
        if not ready("notion", account):
            raise AppError(missing("notion", account))
        self.head, self.send = {"Authorization": f"Bearer {key('notion', account)}", "Notion-Version": VERSION}, send
        self.cache, self.parents = cache, {}
        try:
            self.parents = json.loads(cache.read_text(encoding="utf-8")) if cache else {}
        except (OSError, ValueError):
            pass
        self.users: dict[str, str] = {}
        self.slots = threading.Semaphore(3)   # Notion allows about 3 calls a second

    def get(self, path: str, **params) -> dict:
        with self.slots:
            return self.send("GET", API + path, "notion", self.head, params or None)

    def post(self, path: str, **body):
        """All pages of a search or a query."""
        if path != "search" and not re.fullmatch(r"databases/[0-9a-f-]+/query", path):
            raise AppError("notion: mush only reads Notion")
        while True:
            with self.slots:
                data = self.send("POST", API + path, "notion", self.head, None, {**body, "page_size": 100})
            yield from data.get("results", [])
            if not data.get("has_more"):
                return
            body["start_cursor"] = data["next_cursor"]

    def children(self, block: str):
        cursor = None
        while True:
            data = self.get(f"blocks/{block}/children", page_size=100, start_cursor=cursor)
            yield from data.get("results", [])
            cursor = data.get("next_cursor")
            if not data.get("has_more"):
                return

    def user(self, user_id: str) -> str:
        if user_id not in self.users:
            try:
                self.users[user_id] = self.get(f"users/{user_id}").get("name") or ""
            except AppError:
                self.users[user_id] = ""
        return self.users[user_id]

    def _lines(self, block: str, depth: int, out: list[str], below: list[tuple[str, str]], count: list[int]) -> None:
        for b in self.children(block):
            count[0] += 1
            if count[0] > BLOCKS_MAX:
                if count[0] == BLOCKS_MAX + 1:
                    out.append("[the page continues: it was cut here]")
                return
            kind = b.get("type")
            v = b.get(kind) or {}
            if kind in ("child_page", "child_database"):
                below.append((kind, bare(b["id"])))
                text = f"[{kind.replace('_', ' ')}: {v.get('title', '')}]"
            elif kind == "to_do":
                text = ("[x] " if v.get("checked") else "[ ] ") + plain(v.get("rich_text"))
            elif kind == "table_row":
                text = " | ".join(plain(c) for c in v.get("cells", []))
            elif kind in ("image", "file", "pdf", "video", "audio"):
                text = f"[{kind}, not read] {plain(v.get('caption'))}".strip()
            elif kind in ("bookmark", "embed", "link_preview"):
                text = f"[link] {v.get('url', '')} {plain(v.get('caption'))}".strip()
            else:
                text = v.get("expression", "") if kind == "equation" else PREFIX.get(kind, "") + plain(v["rich_text"]) if "rich_text" in v else ""
            if text.strip():
                out.append("  " * depth + text)
            if b.get("has_children") and kind not in ("child_page", "child_database") and depth < DEPTH:
                self._lines(b["id"], depth + 1, out, below, count)

    def text(self, page: dict) -> tuple[str, list[tuple[str, str]]]:
        """The properties, the body and the open comments of a page, and what is below it."""
        out = [f"{n}: {v}" for n, p in sorted((page.get("properties") or {}).items()) if p.get("type") != "title" and (v := value(p))]
        body: list[str] = []
        below: list[tuple[str, str]] = []
        self._lines(page["id"], 0, body, below, [0])
        if not any(x.strip() for x in body):
            return "", below
        try:
            notes = [f"[comment] {self.user(c['created_by']['id'])}: {plain(c.get('rich_text'))}" for c in self.get("comments", block_id=page["id"]).get("results", [])]
        except AppError:   # the integration may not read comments
            notes = []
        return "\n".join([*out, *body, *notes]), below

    def doc(self, page_id: str, message: str) -> Doc:
        doc = Doc("Notion page", f"https://www.notion.so/{page_id}", message)
        try:
            page = self.get(f"pages/{page_id}")
            doc.name, doc.link = title(page)[:120], page.get("url") or doc.link
            return cut(doc, self.text(page)[0])
        except AppError as error:
            doc.why = "The Notion key has no access to it." if "404" in str(error) else str(error)[:160]
            return doc

    def _under(self, page: dict, root: str) -> bool:
        ref, here = page, bare(page["id"])
        for _ in range(DEPTH):
            if here == root:
                return True
            if ref or here not in self.parents:   # the page itself can be moved: its own parent is always new
                parent = (ref or {}).get("parent") or {}
                kind = parent.get("type")
                self.parents[here] = f"{kind}:{bare(parent[kind])}" if kind in ("page_id", "database_id", "block_id") else ""
            kind, _, above = self.parents[here].partition(":")
            if not above:
                return False
            here, ref = above, None
            if here != root and here not in self.parents:
                try:
                    ref = self.get(f"{ {'page_id': 'pages', 'database_id': 'databases', 'block_id': 'blocks'}[kind]}/{here}")
                except AppError:
                    return False
        return False

    def changed(self, url: str, since: float) -> list[dict]:
        """The pages below this place that were edited after `since`. The time in Notion has no seconds, so the
        minute of the last check is read again."""
        root, found = root_of(url), []
        for page in self.post("search", filter={"property": "object", "value": "page"}, sort={"timestamp": "last_edited_time", "direction": "descending"}):
            if epoch(page["last_edited_time"]) < since - 60:
                break
            if not (page.get("archived") or page.get("in_trash")) and bare(page["id"]) != root:
                found.append(page)
        with ThreadPoolExecutor(3) as pool:
            under = list(pool.map(lambda p: self._under(p, root), found))
        if self.cache:
            try:
                self.cache.parent.mkdir(parents=True, exist_ok=True)
                self.cache.write_text(json.dumps(dict(list(self.parents.items())[-20000:])), encoding="utf-8")
            except OSError:   # only slower the next time
                pass
        return [p for p, yes in zip(found, under) if yes]

    def everything(self, url: str) -> list[dict]:
        """Every page below this place (its own text is not a page of it)."""
        root, out, seen = root_of(url), {}, set()
        try:
            self.get(f"databases/{root}")
            todo = [("child_database", root)]
        except AppError:
            todo = []
            self._lines(root, 0, [], todo, [0])
        while todo:
            kind, here = todo.pop()
            if here in seen:
                continue
            seen.add(here)
            if kind == "child_database":
                pages = list(self.post(f"databases/{here}/query"))
            else:
                pages = [self.get(f"pages/{here}")]
            for page in pages:
                if not (page.get("archived") or page.get("in_trash")):
                    out[bare(page["id"])] = page
        return sorted(out.values(), key=lambda p: p["last_edited_time"], reverse=True)

    def unit(self, page: dict, place: str) -> tuple[Unit | None, list[tuple[str, str]]]:
        """One page for the model, with the pages below it. None: the page has no text."""
        body, below = self.text(page)
        link = page.get("url") or f"https://www.notion.so/{bare(page['id'])}"
        if not body.strip():
            return None, below
        who = self.user((page.get("last_edited_by") or {}).get("id") or "")
        doc = cut(Doc(title(page)[:120], link, link), body)
        return Unit(f"notion:{bare(page['id'])}", place, doc.name, link, epoch(page["last_edited_time"]), "The text of the page is in its document.",
                    [], [who] if who else [], [doc]), below
