"""Slack, Trello and Notion through their own APIs, with the person's keys: code reads, a model only gets text.

| App | Key (the first one that is set) | What mush may do with it |
|---|---|---|
| Slack | `MUSH_SLACK_TOKEN`, `NEWS_SLACK_TOKEN` | read only (`slack.READ`); a file needs the permission `files:read` |
| Notion | `MUSH_NOTION_TOKEN`, `NEWS_NOTION_TOKEN` | read only: GET, and the two POST calls that search and query |
| Trello | `MUSH_TRELLO_KEY`, `NEWS_TRELLO_KEY` with `MUSH_TRELLO_TOKEN`, `NEWS_TRELLO_TOKEN` | read only |
| Trello, to write | the same key with `MUSH_TRELLO_WRITE_TOKEN` | only `trello.Writer`, which only `mush.cards` and a confirmed `mush next --add` use |

These are the keys of the default account of each app. A person can have more accounts (mush.connections).

A key comes from the environment or from the password store (`mush key set <NAME>`, mush.keys). It goes only into a
request header: never into a URL, a log, an error text or a file.
"""

from __future__ import annotations

import io
import json
import re
import time
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from dataclasses import dataclass, field
from html.parser import HTMLParser
from typing import Any

NAMES = {
    "slack": ("MUSH_SLACK_TOKEN", "NEWS_SLACK_TOKEN"),
    "notion": ("MUSH_NOTION_TOKEN", "NEWS_NOTION_TOKEN"),
    "trello_key": ("MUSH_TRELLO_KEY", "NEWS_TRELLO_KEY"),
    "trello": ("MUSH_TRELLO_TOKEN", "NEWS_TRELLO_TOKEN"),
    "trello_write": ("MUSH_TRELLO_WRITE_TOKEN",),
}
DOC_MAX = 60_000    # characters of one document that go to the model
FILE_MAX = 20_000_000
TRIES = 4


class AppError(Exception):
    pass


@dataclass
class Doc:
    name: str
    link: str
    message: str = ""
    text: str = ""
    read: str = "no"    # all, part, no
    why: str = ""
    retry: bool = False   # not read because a permission is missing: the next check tries again


@dataclass
class Unit:
    """One thing that changed: a Slack thread, a Trello card or a Notion page, as text for the model."""
    id: str
    place: str
    title: str
    link: str
    latest: float
    text: str
    facts: list[str] = field(default_factory=list)   # what code knows, for example "a card of the person"
    people: list[str] = field(default_factory=list)
    docs: list[Doc] = field(default_factory=list)
    force: bool = False   # read again although nothing is newer
    first: bool = False   # an old page of the first full read


def key(name: str, account: str = "") -> str | None:
    """The key of an account (mush.connections); '' is the default account of the app."""
    from mush import connections, keys
    return next((v for v in (keys.value(n) for n in connections.key_names(name, account)) if v), None)


def key_name(name: str, account: str = "") -> str:
    """The variable that gives the key now, or ''."""
    from mush import connections, keys
    return next((n for n in connections.key_names(name, account) if keys.value(n)), "")


def ready(kind: str, account: str = "") -> bool:
    try:
        return bool(key(kind, account) and (kind != "trello" or key("trello_key", account)))
    except AppError:   # no such account; the client of the app says it
        return False


def missing(kind: str, account: str = "") -> str:
    from mush import connections
    names = [connections.key_names(k, account)[0] for k in (kind, *(["trello_key"] if kind == "trello" else []))]
    return f"no {kind.title()} key" + (f" for the account '{account}'" if account else "") + ": run " + " and ".join(f"`mush key set {n}`" for n in names)


def request(method: str, url: str, label: str, headers: dict[str, str], params: dict[str, Any] | None = None,
            body: Any = None, raw: bool = False) -> Any:
    """One API call. A limit (429) waits as long as the app says; a read is tried again after a server error, a write
    never is: it may have worked."""
    if params:
        url += ("&" if "?" in url else "?") + urllib.parse.urlencode({k: v for k, v in params.items() if v is not None})
    data = json.dumps(body).encode() if body is not None else None
    head = {"User-Agent": "mush", **headers, **({"Content-Type": "application/json"} if data else {})}
    for attempt in range(TRIES):
        last = attempt == TRIES - 1
        try:
            with urllib.request.urlopen(urllib.request.Request(url, data=data, headers=head, method=method), timeout=60) as reply:
                content = reply.read(FILE_MAX + 1)
            if raw:
                return content
            return json.loads(content) if content else {}
        except urllib.error.HTTPError as error:
            text = error.read(400).decode("utf-8", "replace")
            if error.code == 429 and not last:
                wait = error.headers.get("Retry-After") or ""
                time.sleep(min(float(wait) if re.fullmatch(r"\d+(\.\d+)?", wait) else 5 * (attempt + 1), 60))
                continue
            if error.code >= 500 and method == "GET" and not last:
                time.sleep(2 * (attempt + 1))
                continue
            try:
                found = json.loads(text)
                text = str(found.get("message") or found.get("error") or "") if isinstance(found, dict) else ""
            except ValueError:
                text = "" if "<" in text else text
            raise AppError(f"{label}: HTTP {error.code} {' '.join(text.split())[:160]}".strip()) from None
        except (urllib.error.URLError, TimeoutError, OSError, ValueError) as error:
            if last or method != "GET":
                raise AppError(f"{label}: no answer ({type(error).__name__})") from None
            time.sleep(2 * (attempt + 1))
    raise AppError(f"{label}: too many tries")


# ---------------------------------------------------------------- text of a document


class _Html(HTMLParser):
    SKIP = ("script", "style", "noscript", "template", "head")
    BREAK = ("p", "div", "li", "tr", "br", "h1", "h2", "h3", "h4", "h5", "h6", "section", "table", "text", "pre", "dt", "dd")

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.out: list[str] = []
        self.deep = 0

    def handle_starttag(self, tag, attrs):
        if tag in self.SKIP:
            self.deep += 1
        elif tag in self.BREAK:
            self.out.append("\n" + ("- " if tag == "li" else "#" * int(tag[1]) + " " if re.fullmatch(r"h[1-6]", tag) else ""))
        elif tag in ("td", "th"):
            self.out.append(" | ")

    def handle_endtag(self, tag):
        if tag in self.SKIP and self.deep:
            self.deep -= 1

    def handle_data(self, data):
        if not self.deep:
            self.out.append(data)


def html_text(text: str) -> str:
    parser = _Html()
    parser.feed(re.sub(r"(?is)<head\b.*?</head\s*>", " ", text, count=1))
    parser.close()
    lines = [" ".join(x.split()) for x in "".join(parser.out).splitlines()]
    return "\n".join(x for x in lines if x.strip("-| "))


OFFICE = {"docx": r"word/document\.xml", "pptx": r"ppt/slides/slide\d+\.xml", "xlsx": r"xl/(sharedStrings|worksheets/sheet\d+)\.xml"}


def file_text(name: str, content: bytes) -> str | None:
    """The text of a file, or None when mush cannot read this type."""
    end = name.rpartition(".")[2].lower()
    if end in OFFICE:
        try:
            with zipfile.ZipFile(io.BytesIO(content)) as pack:
                parts = sorted((n for n in pack.namelist() if re.fullmatch(OFFICE[end], n)), key=lambda n: (len(n), n))
                if sum(pack.getinfo(n).file_size for n in parts) > 5 * FILE_MAX:
                    return None
                xml = "\n".join(pack.read(n).decode("utf-8", "replace") for n in parts)
        except (zipfile.BadZipFile, KeyError):
            return None
        return html_text(re.sub(r"</(w:p|a:p|si|row)>", "<br>", xml))
    if b"\0" in content[:4000]:
        return None
    text = content.decode("utf-8", "replace")
    return html_text(text) if end in ("html", "htm") or re.match(r"\s*<(!doctype html|html)", text, re.I) else text


def cut(doc: Doc, text: str) -> Doc:
    from mush.plugins.sessions import redact
    text = redact(text.strip())
    doc.text, doc.read = text[:DOC_MAX], "all" if len(text) <= DOC_MAX else "part"
    if not text:
        doc.read, doc.why = "no", "It has no text."
    elif doc.read == "part":
        doc.why = f"Only the first {DOC_MAX} of {len(text)} characters were read."
    return doc


NOTION_LINK = re.compile(r"https://(?:[a-z0-9-]+\.)?notion\.(?:so|com|site)/[^\s|>)\]]*?([0-9a-f]{32})[^\s|>)\]]*")
