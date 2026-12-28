"""The history of a project from GitHub and Notion, kept on this PC for the knowledge graph (mush.graph). Only reads.

| Source                                   | What is kept in `.mush/history/`                                                  |
|------------------------------------------|-----------------------------------------------------------------------------------|
| each repo on GitHub, with the `gh` login | `github-<repo>.json`: pull requests, their files, comments, reviews, line threads |
| each Notion source of the project        | `notion-<source>.json`: the text of the meeting notes and documents               |

The first read takes everything (of Notion also the pages and databases inside a page, at most `PAGES` of a place); a later one only what changed since.
It uses no model. `[memory] history = false` turns it off. Slack and Trello come from the inbox: our summaries, never
the messages. A key or a password in a text is masked before it is saved."""

from __future__ import annotations

import json
import os
import re
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from mush.workspace import Workspace

PAGES = 500         # Notion pages of one place in one read
PRS = 2000
TEXT = 40_000
PAUSE = 60 * 60     # the page and the update read again after this
SHORT = 40          # a comment with fewer characters says nothing later ("LGTM", "done")
FIX = re.compile(r"^\W*(?:bug|hot)?fix(?:es|ed)?\b|\bfix(?:es|ed)?\b|\bbug\b|修正|不具合", re.I)
MEETING = re.compile(r"meeting|\bmtg\b|-mtg-|minutes|議事|会議|定例", re.I)
# Three requests: GitHub answers 504 when one asks for everything of a large repo.
FIELDS = ("number,title,body,state,author,createdAt,mergedAt,updatedAt,url,headRefName,files", "number,comments", "number,reviews")
Say = Callable[[str], None]


def folder(ws: Workspace) -> Path:
    return ws.state / "history"


def on(ws: Workspace) -> bool:
    table = ws.config.data.get("memory")
    return not (isinstance(table, dict) and table.get("history") is False)


def _read(file: Path) -> dict[str, Any]:
    """{} for a file that is not there or is broken. A file that is only locked is waited for: "locked" must never look
    like "empty", or the next write would drop what is in it."""
    for n in range(40):
        try:
            data = json.loads(file.read_text(encoding="utf-8"))
            return data if isinstance(data, dict) else {}
        except (FileNotFoundError, NotADirectoryError, ValueError):
            return {}
        except OSError:   # Windows: a writer or a virus scanner has the file open for a moment
            if n == 39:
                raise
            time.sleep(.05)
    return {}


def _write(file: Path, data: dict[str, Any]) -> None:
    file.parent.mkdir(parents=True, exist_ok=True)
    temp = file.with_suffix(f".{os.getpid()}.tmp")
    temp.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8", newline="\n")
    for n in range(20):
        try:
            os.replace(temp, file)
            return
        except PermissionError:   # Windows: a reader has the file open for a moment
            if n == 19:
                raise
            time.sleep(.05)


def _text(value: Any, limit: int = TEXT) -> str:
    from mush.plugins.sessions import redact
    text = re.sub(r"<!--.*?-->|<details>.*?</details>", "", str(value or ""), flags=re.S).replace("\r\n", "\n").strip()
    return redact(text[:limit])


def _iso(epoch: float) -> str:
    return datetime.fromtimestamp(epoch, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def files(ws: Workspace, kind: str = "") -> list[Path]:
    return sorted(f for f in folder(ws).glob(f"{kind or '*'}-*.json")) if folder(ws).is_dir() else []


def state(ws: Workspace) -> dict[str, Any]:
    """{when, errors}: the last read that ended."""
    return _read(folder(ws) / "state.json")


def due(ws: Workspace, now: float | None = None) -> bool:
    if not on(ws) or not (slugs(ws) or _places(ws)):
        return False
    when = state(ws).get("when")
    return not when or (now or time.time()) - float(when) > PAUSE


# ------------------------------------------------------------------ GitHub

def slugs(ws: Workspace) -> dict[str, str]:
    """repo -> `owner/name` on GitHub."""
    out = {}
    for name, table in (ws.config.data.get("repos") or {}).items():
        url = str(table.get("url", "") if isinstance(table, dict) else table)
        if m := re.search(r"github\.com[:/]([\w.-]+/[\w.-]+?)(?:\.git)?/?$", url):
            out[name] = m[1]
    return out


def _who(person: Any) -> str:
    return str((person or {}).get("login") or "") if isinstance(person, dict) else ""


def _bot(name: str) -> bool:
    return name.endswith("[bot]") or name in ("github-actions", "dependabot", "vercel", "codecov", "sonarqubecloud")


def _json(text: str) -> list[dict[str, Any]]:
    """`gh api --paginate` prints one list for each page."""
    out, at, decoder = [], 0, json.JSONDecoder()
    text = text.strip()
    while at < len(text):
        rows, at = decoder.raw_decode(text, at)
        out += rows if isinstance(rows, list) else [rows]
        while at < len(text) and text[at].isspace():
            at += 1
    return [r for r in out if isinstance(r, dict)]


def _again(gh: Callable[[list[str], Path], str], args: list[str], cwd: Path) -> str:
    """A large answer fails now and then at GitHub (502, 504): ask again. A missing login or access is said at once."""
    for n in range(3):
        try:
            return gh(args, cwd)
        except Exception as error:  # noqa: BLE001 - WorkspaceError
            if n == 2 or re.search(r"not found|auth|login|HTTP 40[134]|Could not resolve", str(error), re.I):
                raise
            time.sleep(2 * (n + 1))
    return ""


def github(ws: Workspace, name: str, slug: str, gh: Callable[[list[str], Path], str]) -> int:
    """Read what changed in one repo. Returns the number of pull requests that were read."""
    file = folder(ws) / f"github-{name}.json"
    data = _read(file)
    if data.get("slug") != slug:
        data = {"slug": slug, "since": "", "prs": {}}
    since, prs, begun = data["since"], data["prs"], time.time()
    found: dict[int, dict[str, Any]] = {}
    for fields in FIELDS:
        args = ["pr", "list", "--repo", slug, "--state", "all", "--limit", str(PRS), "--json", fields]
        for r in json.loads(_again(gh, [*args, *(["--search", f"updated:>={since}"] if since else [])], ws.root) or "[]"):
            found.setdefault(r["number"], {}).update(r)
    rows = [r for r in found.values() if "title" in r]
    lines = _json(_again(gh, ["api", f"repos/{slug}/pulls/comments?per_page=100&sort=updated&direction=desc" + (f"&since={since}" if since else ""),
                              "--paginate"], ws.root)) if rows or since else []
    for r in rows:
        old = prs.get(str(r["number"]), {})
        talks = [{"id": str(c.get("url") or "").rsplit("-", 1)[-1], "who": _who(c.get("author")), "text": _text(c.get("body"), 6000), "when": c.get("createdAt") or c.get("submittedAt") or "",
                  "url": c.get("url") or r.get("url") or ""}
                 for c in [*(r.get("comments") or []), *(r.get("reviews") or [])] if len(str(c.get("body") or "").strip()) >= SHORT and not _bot(_who(c.get("author")))]
        for n, talk in enumerate(talks):   # a review has no link of its own in this answer
            talk["id"] = talk["id"] if talk["id"].isdigit() else f"r{n}-{talk['when']}"
        prs[str(r["number"])] = {
            "title": r.get("title") or "", "body": _text(r.get("body"), 12_000), "state": str(r.get("state") or "").lower(), "who": _who(r.get("author")),
            "created": r.get("createdAt") or "", "merged": r.get("mergedAt") or "", "updated": r.get("updatedAt") or "", "url": r.get("url") or "",
            "branch": r.get("headRefName") or "", "files": [f["path"] for f in r.get("files") or [] if f.get("path")][:300], "talks": talks,
            "lines": old.get("lines", {})}
    for c in lines:   # a comment on a line, with its thread
        pr = prs.get(str(c.get("pull_request_url") or "").rsplit("/", 1)[-1])
        if pr is not None:
            pr["lines"][str(c["id"])] = {"to": str(c.get("in_reply_to_id") or ""), "who": _who(c.get("user")), "text": _text(c.get("body"), 6000),
                                         "when": c.get("created_at") or "", "url": c.get("html_url") or "", "file": c.get("path") or "",
                                         "line": c.get("line") or c.get("original_line") or 0}
    # An hour back: GitHub's search is a little behind.
    data["since"] = _iso(begun - 3600)
    _write(file, data)
    return len(rows)


def threads(pr: dict[str, Any]) -> list[dict[str, Any]]:
    """What people said about a pull request: one entry for a comment, a review or a thread on a line."""
    out = [{"id": t["id"], "says": [t], "file": "", "line": 0} for t in pr.get("talks") or []]
    lines, groups = pr.get("lines") or {}, {}
    for id, c in lines.items():
        root = c["to"] if c["to"] in lines else id
        groups.setdefault(root, []).append(c)
    for root, says in groups.items():
        says.sort(key=lambda c: c["when"])
        if sum(len(c["text"]) for c in says) >= SHORT:
            out.append({"id": root, "says": says, "file": lines[root]["file"], "line": lines[root]["line"]})
    return out


# ------------------------------------------------------------------ Notion

def _places(ws: Workspace) -> dict[str, dict[str, Any]]:
    from mush import inbox
    from mush.apps import ready
    return {n: s for n, s in inbox.sources_of(ws, "notion").items() if s.get("meetings") and ready("notion", str(s.get("account") or ""))}


def _day(page: dict[str, Any], title: str) -> str:
    """The day of a meeting: from its title or a date property, else the day the page was made."""
    if m := re.search(r"(20\d\d)[-/.年]?(\d{1,2})[-/.月]?(\d{1,2})", title):
        try:
            return datetime(int(m[1]), int(m[2]), int(m[3])).date().isoformat()
        except ValueError:
            pass
    for p in (page.get("properties") or {}).values():
        if p.get("type") == "date" and p.get("date"):
            return str(p["date"].get("start") or "")[:10]
    return str(page.get("created_time") or "")[:10]


def notion(ws: Workspace, name: str, spec: dict[str, Any], client: Any, say: Say) -> int:
    from mush.apps import AppError
    from mush.apps.notion import bare, title
    file, url = folder(ws) / f"notion-{name}.json", str(spec["meetings"])
    data = _read(file)
    if data.get("url") != url:
        data = {"url": url, "since": 0, "more": 0, "pages": {}}
    # `deep`: the pages inside the pages were read too. A file of an older mush does not have it, and is read in full once more.
    begun, first = time.time(), not (data["since"] and data.get("deep"))
    did, tried, failed, again = [0], 0, [], False

    def one(page: dict[str, Any]) -> tuple[str, dict[str, Any]] | str:
        try:
            body, below = client.text(page)
        except AppError as error:
            return str(error)[:160]
        did[0] += 1
        if did[0] % 10 == 0:
            say(f"{name}: {did[0]} pages read")
        head = title(page)
        return bare(page["id"]), {"title": head, "text": _text(body), "url": page.get("url") or "", "edited": str(page.get("last_edited_time") or ""),
                                  "date": _day(page, head), "meeting": bool(MEETING.search(f"{name} {url} {head}")), "below": [list(x) for x in below]}

    todo = client.everything(url) if first else client.changed(url, float(data["since"]))
    seen, taken, left = {bare(p["id"]) for p in todo}, 0, 0
    with ThreadPoolExecutor(3) as pool:
        while todo:   # one level of pages, then the pages inside them
            left += max(0, len(todo) - (PAGES - taken))
            todo = todo[:PAGES - taken]
            taken += len(todo)
            # A read that was stopped goes on: what is saved and was not edited since is not read again.
            saved = lambda p: data["pages"].get(bare(p["id"])) or {}  # noqa: E731
            pages = [p for p in todo if saved(p).get("edited") != str(p.get("last_edited_time") or "") or "below" not in saved(p)]
            tried += len(pages)
            for n, found in enumerate(pool.map(one, pages), 1):
                if isinstance(found, str):
                    failed.append(found)
                    again = again or not _closed(found)
                else:
                    data["pages"][found[0]] = found[1]
                if n % 10 == 0:
                    _write(file, data)
            inside = list(dict.fromkeys(tuple(x) for p in todo for x in saved(p).get("below") or []))
            todo = []
            for kind, here in inside:
                if here in seen:
                    continue
                seen.add(here)
                try:
                    rows = list(client.post(f"databases/{here}/query")) if kind == "child_database" else [client.get(f"pages/{here}")]
                except AppError as error:
                    again = again or not _closed(str(error))
                    continue
                for page in rows:
                    id = bare(page["id"])
                    if (id not in seen or kind == "child_page") and not (page.get("archived") or page.get("in_trash")):
                        seen.add(id)
                        todo.append(page)
    if tried and len(failed) == tried:
        _write(file, data)
        raise AppError(failed[0])
    if first:
        data["more"] = left
    if not again:   # else the next read tries the same time again, and reads only what is missing
        data["since"], data["deep"] = begun, True
    _write(file, data)
    return tried - len(failed)


def _closed(error: str) -> bool:
    """The key has no access to this page or database, or it is only a link to one: a new try does not help."""
    return any(code in error for code in ("400", "403", "404"))


# ------------------------------------------------------------------ one read

def update(ws: Workspace, say: Say = lambda text: None, gh: Callable[[list[str], Path], str] | None = None, client: Callable[[str], Any] | None = None) -> dict[str, Any]:
    """Read every source. One that fails is named and the others go on. Returns {prs, pages, errors}."""
    from mush import inbox, review
    out: dict[str, Any] = {"prs": 0, "pages": 0, "errors": {}}
    if not on(ws):
        return out
    repos, places = slugs(ws), _places(ws)
    if not repos and not places:
        return out
    folder(ws).mkdir(parents=True, exist_ok=True)
    with inbox._locked(folder(ws) / "read.lock", 1):   # raises when another process reads now
        def repo(item: tuple[str, str]) -> tuple[str, int, str]:
            try:
                say(f"reading the pull requests of {item[0]}")
                return item[0], github(ws, *item, gh or review.gh), ""
            except (ValueError, KeyError, TypeError, OSError) as error:
                return item[0], 0, str(error)[:300]
            except Exception as error:  # noqa: BLE001 - WorkspaceError: gh is missing, has no login or no access
                return item[0], 0, str(error)[:300]
        with ThreadPoolExecutor(2) as pool:
            for name, n, error in pool.map(repo, repos.items()):
                out["prs"] += n
                if error:
                    out["errors"][name] = error
        for name, spec in places.items():
            say(f"reading {name} in Notion")
            try:
                if client is None:
                    from mush.apps.notion import Notion
                    api = Notion(cache=folder(ws) / "parents.json", account=str(spec.get("account") or ""))
                else:
                    api = client(name)
                out["pages"] += notion(ws, name, spec, api, say)
            except Exception as error:  # noqa: BLE001 - one place must not stop the others
                out["errors"][name] = str(error)[:300]
        for file in files(ws):   # a repo or a source that the project no longer has
            kind, _, name = file.stem.partition("-")
            if name not in (repos if kind == "github" else inbox.sources_of(ws, "notion")):
                file.unlink(missing_ok=True)
        _write(folder(ws) / "state.json", {"when": time.time(), "errors": out["errors"], "prs": out["prs"], "pages": out["pages"]})
    return out


def since_days(days: int) -> str:
    return (datetime.now(timezone.utc) - timedelta(days=days)).date().isoformat()


# ------------------------------------------------------------------ into the graph

def pr_node(part: Any, repo: str, number: str, pr: dict[str, Any], area_of: Callable[[str, str], str], sections: Callable[[str], list], names: Callable[..., None]) -> None:
    from collections import Counter
    id, body = f"pr:{repo}#{number}", pr["body"]
    owners = Counter(a for f in pr["files"] if (a := area_of(repo, f)))
    area = owners.most_common(1)[0][0] if owners else ""
    status = "merged" if pr["merged"] else pr["state"]
    fix = bool(FIX.search(pr["title"]) or re.match(r"(?:bug|hot)?fix(?:es)?[/-]", pr["branch"], re.I))
    part.node(id, "pr", f"{repo}#{number} {pr['title']}", " ".join(body.split())[:600], area=area, date=(pr["merged"] or pr["updated"] or pr["created"])[:10],
              state="replaced" if status == "closed" else "done" if status == "merged" else "current", why="closed without a merge" if status == "closed" else "",
              source=pr["url"], extra={"status": status, "who": pr["who"], "fix": fix, "repo": repo},
              chunks=[("", f"{pr['branch'].replace('/', ' ').replace('-', ' ')}"), *sections(body)])
    names(part, id, body)
    if area:
        part.link(id, "about", f"area:{area}")
    for file in pr["files"][:200]:
        part.link(id, "changed", f"code:{repo}/{file}")
    for t in threads(pr):
        says, key = t["says"], f"talk:{repo}#{number}/{t['id']}"
        text = "\n\n".join(f"{c['who'] or 'someone'}: {c['text']}" for c in says)
        first = re.sub(r"```.*?(?:```|\Z)|!\[[^\]]*\]\([^)]*\)|<[^>]+>|[*`#>]+", " ", says[0]["text"], flags=re.S)
        title = next((" ".join(x.split()) for x in first.splitlines() if len(x.strip()) > 3), "") or " ".join(says[0]["text"].split())
        part.node(key, "talk", title[:160], text, area=area_of(repo, t["file"]) if t["file"] else area, date=max(c["when"] for c in says)[:10], source=says[0]["url"],
                  state="replaced" if status == "closed" else "current", why="its pull request was closed without a merge" if status == "closed" else "",
                  extra={"pr": id, "file": t["file"], "line": t["line"], "who": sorted({c["who"] for c in says if c["who"]})}, chunks=[("", text[:1800]), *([("", text[1800:3600])] if len(text) > 1800 else [])])
        part.link(key, "said in", id)
        if t["file"]:
            part.link(key, "about", f"code:{repo}/{t['file']}")


def page_node(part: Any, id: str, page: dict[str, Any], source: str, sections: Callable[[str], list], names: Callable[..., None]) -> None:
    key = f"notion:{id}"
    text = page["text"]
    part.node(key, "meeting" if page["meeting"] else "doc", page["title"], " ".join(text.split())[:300], date=page["date"] if page["meeting"] else page["edited"][:10] or page["date"],
              source=page["url"], extra={"app": "notion", "place": source}, chunks=[("", ""), *sections(text)])
    names(part, key, text)
    for other in set(re.findall(r"notion\.(?:so|com)/\S*?([0-9a-f]{32})", text)):
        part.link(key, "related", f"notion:{other}")
