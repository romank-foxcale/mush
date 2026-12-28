"""The knowledge graph of a project: one local index over everything mush knows, and the links between the parts.

The files stay the source (`memory/`, `docs/`, `plans/`, `research/`, the tasks, the runs, the inbox, git). This index
is `.mush/graph.db` (SQLite): delete it and it is built again. Each source is a *part* with a stamp; `refresh` reads
only the parts whose stamp changed, and of the code only the files whose git blob changed.

| Node            | Id                          | From                                                       |
|-----------------|-----------------------------|------------------------------------------------------------|
| rule, decision, fact, lesson | note path, `napkin:<id>` | `memory/`                                      |
| debt, issue     | note path                   | `memory/debts`, `memory/issues`                            |
| word            | `word:<word>`               | `memory/dictionary.md`                                     |
| doc, plan, decision (a decision record) | its path, `code:<repo>/<path>` for a repo's document | the workspace, the repos |
| task, run, pr   | `task:T042`, `run:<id>`, `pr:<repo>#<n>` | `.mush/tasks`, `.mush/runs`, `.mush/prs`      |
| topic           | `topic:<inbox id>`          | `.mush/inbox` (our summary, never the message)             |
| pr, talk        | `pr:<repo>#<n>`, `talk:<repo>#<n>/<id>` | `.mush/history`: GitHub, a comment or a thread |
| meeting, doc    | `notion:<page id>`          | `.mush/history`: the Notion places of the project         |
| code            | `code:<repo>/<path>`        | the repo at `origin/<branch>` (mush.codemap)               |
| api             | `api:<path>`                | routes and OpenAPI files                                   |
| area            | `area:<name>`               | `mush.toml`                                                |

States: `current`; `check` (a file or document that it names as evidence changed after it); `replaced` (superseded,
retired, closed: kept as history, never given to an agent as current); `done` (a finished task, plan or run).
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import re
import sqlite3
import subprocess
import time
from collections.abc import Callable, Iterable
from contextlib import closing
from pathlib import Path
from typing import Any

from mush import codemap, debts, dictionary, history, napkin, notes, tasks
from mush.workspace import Workspace

FILE = "graph.db"
SUMMARIES = "summaries.json"
VERSION = 3
KNOWLEDGE = ("rule", "decision", "fact", "lesson", "word")
PROBLEMS = ("debt", "issue")
DOCS = ("docs", "plans", "research")
DOC_MAX = 300_000
CHUNK = 1800
LONG = ("doc", "plan", "decision", "meeting", "pr")   # a text of these kinds can get a summary
LONG_FROM = 700
NEAR = ("decision", "fact", "doc", "plan", "task", "pr", "meeting", "debt", "issue")
SCHEMA = """
CREATE TABLE IF NOT EXISTS meta(key TEXT PRIMARY KEY, value TEXT);
CREATE TABLE IF NOT EXISTS part(name TEXT PRIMARY KEY, stamp TEXT, built TEXT, seconds REAL);
CREATE TABLE IF NOT EXISTS node(id TEXT PRIMARY KEY, part TEXT, kind TEXT, title TEXT, text TEXT, state TEXT, why TEXT,
  area TEXT, date TEXT, source TEXT, path TEXT, extra TEXT);
CREATE INDEX IF NOT EXISTS node_part ON node(part);
CREATE TABLE IF NOT EXISTS mention(part TEXT, src TEXT, kind TEXT, dst TEXT);
CREATE INDEX IF NOT EXISTS mention_part ON mention(part);
CREATE TABLE IF NOT EXISTS edge(src TEXT, kind TEXT, dst TEXT, UNIQUE(src, kind, dst));
CREATE INDEX IF NOT EXISTS edge_dst ON edge(dst);
CREATE TABLE IF NOT EXISTS symbol(file TEXT, name TEXT, kind TEXT, line INT, end INT, sig TEXT, doc TEXT);
CREATE INDEX IF NOT EXISTS symbol_file ON symbol(file);
CREATE TABLE IF NOT EXISTS near(src TEXT PRIMARY KEY, sig TEXT, dst TEXT);
CREATE TABLE IF NOT EXISTS blob(sha TEXT PRIMARY KEY, data TEXT);
CREATE VIRTUAL TABLE IF NOT EXISTS find USING fts5(node UNINDEXED, part UNINDEXED, head UNINDEXED, raw UNINDEXED, title, body, tokenize='porter unicode61');
"""
CJK = re.compile(r"[\u3040-\u30ff\u3400-\u9fff々]+")
ISO = re.compile(r"\d{4}-\d{2}-\d{2}")
TOKEN = re.compile(r"[\w./@*-]{4,}", re.A)
FILE_NAME = re.compile(r"[^/].*\.(?:py|java|cs|tsx?|vue|m?js|sql|ya?ml|md|toml|ps1|wxs)", re.A)
PR_URL = re.compile(r"github\.com/([\w.-]+/[\w.-]+)/pull/(\d+)")


class GraphError(ValueError):
    pass


def words(text: str) -> str:
    """The text as the index and a query see it: Japanese in pairs of letters, `KeywordFilter` also as two words."""
    text = CJK.sub(lambda m: " " + " ".join(m[0][i:i + 2] for i in range(max(len(m[0]) - 1, 1))) + " ", text)
    parts = {p for w in re.findall(r"[A-Za-z]+[A-Z_][A-Za-z_]*", text) for p in re.findall(r"[A-Z]?[a-z]+|[A-Z]{2,}(?![a-z])", w)
             if len(p) > 2}
    return text + (" " + " ".join(sorted(parts)) if parts else "")


def path(ws: Workspace) -> Path:
    return ws.state / FILE


def connect(ws: Workspace) -> sqlite3.Connection:
    target = path(ws)
    target.parent.mkdir(parents=True, exist_ok=True)
    for again in (True, False):
        db = sqlite3.connect(target, timeout=30, isolation_level=None)
        try:
            db.execute("PRAGMA journal_mode=WAL")
            db.execute("PRAGMA synchronous=OFF")   # it can always be built again
            version = str(VERSION)

            def current() -> bool:
                return bool(db.execute("SELECT 1 FROM sqlite_master WHERE name='meta'").fetchone()) and \
                    db.execute("SELECT value FROM meta WHERE key='version'").fetchone() == (version,)

            # A reader must not take a write lock or invalidate other connections' snapshots.
            if not current():
                db.executescript(SCHEMA)
                db.execute("BEGIN IMMEDIATE")
                if not current():
                    for table in ("part", "node", "mention", "edge", "symbol", "find", "near"):
                        db.execute(f"DELETE FROM {table}")
                    db.execute("INSERT OR REPLACE INTO meta VALUES ('version', ?)", (version,))
                db.execute("COMMIT")
            db.row_factory = sqlite3.Row
            return db
        except sqlite3.DatabaseError as error:
            db.close()
            if not again or isinstance(error, sqlite3.OperationalError):
                raise GraphError(f"cannot open {target}: {error}") from None
            for name in (target, target.with_name(FILE + "-wal"), target.with_name(FILE + "-shm")):
                name.unlink(missing_ok=True)   # a broken index: only a copy of the files
    raise GraphError(f"cannot open {target}")


# ------------------------------------------------------------------ writing one part

class Part:
    def __init__(self, db: sqlite3.Connection, name: str):
        self.db, self.name = db, name
        self.seen: set[str] = set()
        self.summaries: dict[str, dict] = {}   # what a model wrote about a long text (mush.explain)

    def clear(self) -> None:
        self.db.execute("DELETE FROM symbol WHERE file IN (SELECT id FROM node WHERE part=?)", (self.name,))
        for table in ("node", "mention", "find"):
            self.db.execute(f"DELETE FROM {table} WHERE part=?", (self.name,))

    def node(self, id: str, kind: str, title: str, text: str = "", *, state: str = "current", why: str = "", area: str = "",
             date: str = "", source: str = "", path: str = "", extra: dict | None = None,
             chunks: list[tuple[str, str]] | None = None) -> None:
        """text: the short text people and agents read. chunks: (heading, text) of a long one, for the search."""
        if id in self.seen:
            return
        self.seen.add(id)
        if chunks and kind in LONG and (full := "".join(body[:CHUNK] for _, body in chunks)) and len(full) > LONG_FROM:
            digest = hashlib.sha256(full.encode()).hexdigest()[:12]
            extra = {**(extra or {}), "digest": digest}
            if (made := self.summaries.get(id)) and made.get("digest") == digest:
                text, extra["summary"] = made["text"], True
                chunks = [("", text), *chunks]
        self.db.execute("INSERT OR REPLACE INTO node VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                        (id, self.name, kind, " ".join(title.split())[:300], text[:4000], state, why, area or "", date, source,
                         path, json.dumps(extra or {}, ensure_ascii=False)))
        for head, body in chunks if chunks is not None else [("", text)]:
            self.db.execute("INSERT INTO find VALUES (?,?,?,?,?,?)", (id, self.name, head, body[:CHUNK] if chunks else "",
                                                                     words(f"{title} {head}"), words(body)))

    def more(self, id: str, title: str, chunks: list[tuple[str, str]]) -> None:
        """Text of this part for the search of a node that another part made."""
        for head, body in chunks:
            self.db.execute("INSERT INTO find VALUES (?,?,?,?,?,?)", (id, self.name, head, body[:CHUNK], words(f"{title} {head}"), words(body)))

    def link(self, src: str, kind: str, dst: str) -> None:
        if dst and src != dst:
            self.db.execute("INSERT INTO mention VALUES (?,?,?,?)", (self.name, src, kind, dst))


def _day(value: Any) -> str:
    found = ISO.search(str(value or ""))
    return found[0] if found else ""


def _names(part: Part, src: str, text: str) -> None:
    """The files, tasks, debts and PRs that a text names."""
    for name in dict.fromkeys(t.strip('.') for t in TOKEN.findall(text)):
        if not FILE_NAME.fullmatch(name):
            continue
        part.link(src, "names", f"file?{name}")
    for item in set(debts.ID.findall(text)):
        part.link(src, "names", f"item?T{item[0]}-{item[1]}{item[2]}")
    for task in set(re.findall(r"\bT\d{3,}\b(?!-[DI]\d)", text)):
        part.link(src, "names", f"task:{task}")
    for repo, number in set(PR_URL.findall(text)):
        part.link(src, "names", f"pr?{repo.lower()}#{number}")


# ------------------------------------------------------------------ the parts

def _memory(ws: Workspace, part: Part) -> None:
    for name, table in (ws.config.data.get("areas") or {}).items():
        table = table if isinstance(table, dict) else {}
        part.node(f"area:{name}", "area", name, f"{name} {table.get('repo', '')} {' '.join(table.get('paths') or [])}",
                  extra={"repo": table.get("repo", ""), "lead": table.get("lead", "")})
    kinds = {"company": "fact"}
    folder = notes.notes_dir(ws)
    for note in notes.load(ws):
        kind = kinds.get(str(note.get("kind")), str(note.get("kind") or "fact"))
        file = ws.root / note.path
        date = _day(note.get("checked")) or _day(note.get("since")) or _written(ws, file)
        state = "current" if note.get("status", "active") == "active" else "replaced"
        symbol_evidence = [x for x in note.get("evidence") or [] if isinstance(x,str) and "::" in x and "://" not in x]
        part.node(note.path, kind, str(note.get("summary") or note.path), note.body, state=state, area=note.area or "",
                  date=date, source=str(note.get("source") or ""), path=note.path,
                  why=str(note.get("closed") or (f"replaced by {note.get('superseded_by')}" if note.get("superseded_by") else "")),
                  extra={**({"symbol_evidence":symbol_evidence} if symbol_evidence else {}),
                         **({"confirmed":str(note.get("checked"))} if note.get("checked") else {}),
                         "id": note.get("id") or "", "files": note.get("files") or [], "fix_when": note.get("fix_when") or ""})
        if note.area:
            part.link(note.path, "about", f"area:{note.area}")
        for key, edge in (("from_task", "comes from"), ("fixed_by", "fixed by")):
            if note.get(key):
                part.link(note.path, edge, f"task:{note.get(key)}")
        if note.get("superseded_by"):
            part.link(str(note.get("superseded_by")), "replaces", note.path)
        for other in note.related:
            part.link(note.path, "related", other)
        for item in note.get("evidence") or [] if isinstance(note.get("evidence"), list) else []:
            part.link(note.path, "evidence", _evidence(item.partition("::")[0] if item in symbol_evidence else item))
        for item in note.get("files") or [] if isinstance(note.get("files"), list) else []:
            part.link(note.path, "about", f"file?{item}")
        for number in set(PR_URL.findall(str(note.get("source") or ""))):
            part.link(note.path, "comes from", f"pr?{number[0].lower()}#{number[1]}")
        _names(part, note.path, note.body)
    for x in napkin.load(ws):
        part.node(f"napkin:{x.id}", "lesson", x.text, "", date=x.last, source=x.source,
                  path=(folder / "napkin.md").relative_to(ws.root).as_posix(), extra={"seen": x.seen})
        _names(part, f"napkin:{x.id}", x.text)
    for e in dictionary.load(ws.root):
        part.node(f"word:{e.word}", "word", f"{e.word}: {e.means}", f"not: {e.not_}" if e.not_ else "", area=e.area)
        if e.area:
            part.link(f"word:{e.word}", "about", f"area:{e.area}")


def _written(ws: Workspace, file: Path) -> str:
    try:
        return dt.date.fromtimestamp(file.stat().st_mtime).isoformat()
    except OSError:
        return ""


def _evidence(item: str) -> str:
    item = str(item).strip()
    if m := PR_URL.search(item):
        return f"pr?{m[1].lower()}#{m[2]}"
    if m := re.search(r"github\.com/([\w.-]+/[\w.-]+)/blob/[^/]+/(.+)", item):
        return f"blob?{m[1].lower()}/{m[2].split('#')[0]}"
    if notes.REF.match(item):
        return item
    if notes.URL.match(item):
        return ""
    return f"file?{item.replace(chr(92), '/')}"


def _front(text: str) -> tuple[dict[str, Any], str]:
    """The front matter of a document (also lists with `- `) and its body."""
    lines = text.lstrip("\ufeff").replace("\r\n", "\n").split("\n")
    if not lines or lines[0].strip() != "---" or "---" not in [x.strip() for x in lines[1:]]:
        return {}, "\n".join(lines)
    end = 1 + [x.strip() for x in lines[1:]].index("---")
    out: dict[str, Any] = {}
    key = ""
    for line in lines[1:end]:
        if (m := re.match(r"\s+-\s+(.*)", line)) and key:
            if not isinstance(out[key], list):
                out[key] = []
            out[key].append(m[1].strip().strip("\"'"))
        elif m := re.match(r"([\w-]+):\s*(.*)", line):
            key = m[1]
            raw = m[2].strip()
            out[key] = [x.strip().strip("\"'") for x in raw[1:-1].split(",") if x.strip()] if raw[:1] == "[" and raw[-1:] == "]" \
                else raw.strip("\"'")
    return out, "\n".join(lines[end + 1:])


def _sections(body: str) -> list[tuple[str, str]]:
    out: list[tuple[str, str]] = []
    head, lines, fence = "", [], False
    def flush() -> None:
        text = "\n".join(lines).strip()
        for n in range(0, len(text), CHUNK):
            out.append((head, text[n:n + CHUNK]))
    for line in body.splitlines():
        fence ^= line.lstrip().startswith("```")
        if (m := re.match(r"#{1,3}\s+(.+)", line)) and not fence:
            flush()
            head, lines = m[1].strip().strip("#").strip(), []
        else:
            lines.append(line)
    flush()
    return out


def _document(part: Part, id: str, rel: str, text: str, date: str, area: str = "") -> None:
    front, body = _front(text)
    title = str(front.get("title") or "") or next((m[1].strip() for m in [re.search(r"^#\s+(.+)$", body, re.M)] if m), "") or Path(rel).stem
    title = re.sub(r"^(?:Plan:\s*)+", "", title)
    chunks = _sections(body)
    summary = str(front.get("summary") or "")
    if not summary:
        goal = re.search(r"^## (?:Goal|Summary|目的|概要)\s*\n+(.+?)(?:\n\n|\Z)", body, re.M | re.S)
        summary = " ".join((goal[1] if goal else next((t for _, t in chunks if t and not t.startswith(("|", "<", "!["))), "")).split())[:300]
    status = str(front.get("status") or "").lower()
    folder = rel.split("/")
    kind = "decision" if "decisions" in folder or "adr" in folder else "plan" if folder[0] == "plans" else "doc"
    state = "replaced" if status in ("superseded", "retired", "rejected", "closed", "obsolete", "deprecated") else \
        "done" if folder[0] == "plans" and folder[1:2] in (["completed"], ["archived"]) else "current"
    part.node(id, kind, title, summary, state=state, why=f"the document says: {status}" if state == "replaced" else "", area=area,
              date=_day(front.get("verified_at")) or _day(front.get("date")) or date, path=rel,
              chunks=[("", f"{rel.replace('/', ' ').replace('-', ' ')} {summary}")] + chunks)
    for item in front.get("evidence") or [] if isinstance(front.get("evidence"), list) else []:
        part.link(id, "evidence", _evidence(item))
    for item in front.get("relations") or [] if isinstance(front.get("relations"), list) else []:
        part.link(id, "related", f"file?{item}")
    if front.get("superseded_by"):
        part.link(f"file?{front['superseded_by']}", "replaces", id)
    if area:
        part.link(id, "about", f"area:{area}")
    _names(part, id, body[:60_000])


def _doc_files(ws: Workspace) -> list[Path]:
    out = [f for name in DOCS for f in sorted((ws.root / name).rglob("*.md"))] if ws.hub else []
    return [f for f in out if f.name != "index.md" and f.stat().st_size <= DOC_MAX]


def _docs(ws: Workspace, part: Part) -> None:
    for file in _doc_files(ws):
        rel = file.relative_to(ws.root).as_posix()
        _document(part, rel, rel, file.read_text(encoding="utf-8", errors="replace"), _written(ws, file))


def _tasks(ws: Workspace, part: Part) -> None:
    for t in tasks.load_all(ws):
        id = f"task:{t.id}"
        part.node(id, "task", f"{t.id} {t.name}", "\n".join(x for x in (t.summary, t.prompt or t.title) if x),
                  state="replaced" if t.status == "dropped" else "done" if t.status == "done" else "current",
                  area=t.area, date=t.closed or t.created, extra={"status": t.status, "due": t.due})
        if t.area:
            part.link(id, "about", f"area:{t.area}")
        for run in t.get("runs"):
            part.link(id, "has run", f"run:{run}")
        for pr in t.get("prs"):
            part.link(id, "has PR", f"pr:{pr}")
        for other in t.get("related"):
            part.link(id, "related", f"task:{other}")
        for source in t.get("from"):
            part.link(id, "comes from", f"topic:{source}" if re.match(r"(slack|trello|notion):", source) else source)
        _names(part, id, f"{t.title} {t.prompt}")


def _run_files(ws: Workspace) -> list[Path]:
    from mush.flows import runs
    return [f for f in sorted(runs.folder(ws).glob("*")) if f.is_dir() and runs.has_state(f)] if runs.folder(ws).is_dir() else []


def _runs(ws: Workspace, part: Part) -> None:
    from mush.flows import prompts, runs
    from mush.tasks import title_of
    rounds: dict[str, dict] = {}
    for file in sorted((ws.state / "prs").glob("*.json")) if (ws.state / "prs").is_dir() else []:
        try:
            data = json.loads(file.read_text(encoding="utf-8"))
            rounds[f"{data['repo']}#{data['number']}"] = data
        except (ValueError, KeyError, TypeError):
            continue
    read = {f"{f.stem[7:]}#{n}" for f in history.files(ws, "github") for n in history._read(f).get("prs") or {}}
    for folder in _run_files(ws):
        data = runs.read_state(folder)
        if not data or data.get("flow") in tasks.NOT_WORK:
            continue
        id, texts = f"run:{folder.name}", []
        for name in ("brief.md", "plan.md", "review.md"):
            if (folder / name).is_file():
                with (folder / name).open(encoding="utf-8", errors="replace") as source:
                    texts.append((name[:-3], source.read(20_000)))
        saved = str(data.get("saved_plan") or "")
        verdict = next((str(n.get("result", {}).get("text") or "") for k, n in reversed(list((data.get("nodes") or {}).items()))
                        if "judge" in k and isinstance(n, dict) and isinstance(n.get("result"), dict)), "")
        findings = prompts.section(verdict, "Findings")
        if findings and "review" not in dict(texts):
            texts.append(("findings", findings[:8000]))
        state = "done" if data.get("status") == "done" else "replaced" if data.get("status") in ("stopped", "failed") else "current"
        repos = data.get("repos") or {}
        area = (data.get("areas") or [""])[0]
        pr_text = str(data.get("pr") or "")
        title = (re.search(r"^Title: (.+)$", pr_text, re.M) or [None, title_of(str(data.get("task") or folder.name))])[1]
        part.node(id, "run", f"{data.get('flow')}: {title}", " ".join(str(data.get("task") or "").split())[:600], state=state,
                  why=str(data.get("reason") or "")[:200] if state == "replaced" else "", area=area, date=_day(data.get("started")),
                  extra={"flow": data.get("flow"), "status": data.get("status")}, chunks=[(h, x) for name, t in texts for h, x in
                                                                                         [(h or name, x) for h, x in _sections(t)]] or [("", title)])
        if data.get("task_id"):
            part.link(f"task:{data['task_id']}", "has run", id)
        if saved:
            part.link(id, "wrote", f"file?{saved.replace(chr(92), '/')}")
        changed = re.findall(r"^diff --git a/(\S+)", str(data.get("diff") or ""), re.M)[:200]
        for name in changed:
            for repo in repos if len(repos) == 1 else [""]:
                part.link(id, "changed", f"code:{repo}/{name}" if repo else f"file?{name}")
        ref = str(data.get("pr_ref") or "")
        if ref:
            part.link(id, "about", f"pr:{ref}")
            link = re.search(r"^URL: (\S+)", pr_text, re.M)
            body = pr_text.partition("\n\n")[2] or pr_text
            asked = [f for r in rounds.get(ref, {}).get("rounds", []) for f in r.get("findings", []) if isinstance(f, dict)]
            decided = [("decided", f"{f.get('decision', '')} {f.get('reason', '')} {f.get('text', '')}"[:CHUNK]) for f in asked]
            if ref in read:   # GitHub says more: the history part made this node
                part.more(f"pr:{ref}", title, decided)
            else:
                part.node(f"pr:{ref}", "pr", f"{ref} {title}", " ".join(body.split())[:600], area=area, date=_day(data.get("started")),
                          source=link[1] if link else "", extra={"status": rounds.get(ref, {}).get("status", "")}, chunks=[*_sections(body[:12_000]), *decided])
            for repo in repos if len(repos) == 1 else []:
                for name in changed:
                    part.link(f"pr:{ref}", "changed", f"code:{repo}/{name}")
            if link and (m := PR_URL.search(link[1])):
                part.link(f"pr:{ref}", "is", f"alias?{m[1].lower()}#{m[2]}")


def _inbox(ws: Workspace, part: Part) -> None:
    from mush import inbox
    for app in inbox.APPS:
        for x in inbox.load(ws, app)["items"]:
            id = f"topic:{x['id']}"
            points = [p for d in x.get("docs") or [] for p in d.get("points") or []]
            part.node(id, "topic", x["title"], "\n".join([x["summary"], *points]), area=x.get("area", ""),
                      date=time.strftime("%Y-%m-%d", time.localtime(float(x["latest"]))), source=x.get("link", ""),
                      extra={"app": app, "channel": x.get("channel", ""), "status": x.get("status", ""), "who": x.get("who", "")})
            if x.get("area"):
                part.link(id, "about", f"area:{x['area']}")
            for made in x.get("made") or []:
                target = str(made.get("id") or "")
                part.link(f"task:{target}" if made.get("kind") == "task" else f"item?{target}" if made.get("kind") in PROBLEMS else target,
                          "comes from", id)
            _names(part, id, x["summary"])
            if x["id"].startswith("notion:"):
                part.link(id, "about", x["id"].split("#")[0])


def _history(ws: Workspace, part: Part, file: Path) -> None:
    data = history._read(file)
    name = file.stem.partition("-")[2]
    if file.stem.startswith("github-"):
        area_of = _areas(ws)
        for number, pr in (data.get("prs") or {}).items():
            history.pr_node(part, name, number, pr, area_of, _sections, _names)
    else:
        for id, page in (data.get("pages") or {}).items():
            if not page["text"].strip():   # an empty page is kept only for the pages inside it
                continue
            history.page_node(part, id, page, name, _sections, _names)


# ------------------------------------------------------------------ the code

def _git(repo: Path, *args: str, data: bytes | None = None) -> bytes:
    # never the input of this process: in the app that is an open pipe, and on Windows git then waits for ever
    done = subprocess.run(["git", "-c", "core.quotepath=off", *args], cwd=repo, input=data or b"", capture_output=True)
    if done.returncode:
        raise GraphError(f"git {args[0]} in {repo.name}: {done.stderr.decode('utf-8', 'replace').strip()[:200]}")
    return done.stdout


def ref_of(ws: Workspace, name: str, repo: Path) -> tuple[str, str]:
    """(ref, commit) of what the team has now: `origin/<branch>` of a hub's clone, else HEAD. ('', '') without git."""
    table = (ws.config.data.get("repos") or {}).get(name)
    branch = table.get("branch") if isinstance(table, dict) else ""
    for ref in ([f"origin/{branch}"] if branch else []) + (["origin/HEAD"] if ws.hub else []) + ["HEAD"]:
        try:
            return ref, _git(repo, "rev-parse", "--verify", "--quiet", ref + "^{commit}").decode().strip()
        except (GraphError, OSError):
            continue
    return "", ""


def _areas(ws: Workspace) -> Callable[[str, str], str]:
    from mush.team import Team
    team = Team(ws.config.data)
    return lambda repo, file: team.owner(repo if ws.hub else None, file) or ""


def _blobs(repo: Path, files: list[tuple[str, str, int]], cached: set[str] | None = None):
    """Yield files in tree order. Limit the bytes buffered by git, even on the first import."""
    offset = 0
    while offset < len(files):
        end, size, shas = offset, 0, {}
        while end < len(files) and size < 2_000_000 and end - offset < 512:
            file, sha, length = files[end]
            if (cached is None or _blob_key(sha, file) not in cached) and sha not in shas:
                shas[sha] = length
                size += length
            end += 1
        blobs = {}
        if shas:
            raw = _git(repo, "cat-file", "--batch", data=("\n".join(shas) + "\n").encode())
            at = 0
            for sha, length in shas.items():
                head = raw.index(b"\n", at)
                if raw[at:head] != f"{sha} blob {length}".encode():
                    raise GraphError(f"cannot read {sha} in {repo.name}")
                blobs[sha] = raw[head + 1:head + 1 + length]
                at = head + 2 + length
            del raw
        for file, sha, _ in files[offset:end]:
            yield file, sha, blobs.get(sha)
        offset = end


def _blob_key(sha: str, file: str) -> str:
    return f"{codemap.VERSION}:{Path(file).suffix}:{'t' if codemap.is_test(file) else ''}:{sha}"


def _code(ws: Workspace, part: Part, name: str, repo: Path, ref: str) -> None:
    db = part.db
    area_of = _areas(ws)
    listed = []
    for line in _git(repo, "ls-tree", "-r", "-l", ref).decode("utf-8", "replace").splitlines():
        head, _, file = line.partition("\t")
        mode, kind, sha, size = head.split()
        if kind == "blob" and mode != "120000" and size.isdigit():
            listed.append((file, sha, int(size)))
    code = [(f, s, n) for f, s, n in listed if codemap.wanted(f) and n <= codemap.MAX_BYTES]
    docs = [(f, s, n) for f, s, n in listed if f.endswith(".md") and n <= DOC_MAX and not codemap.SKIP.search(f)
            and not f.startswith((".claude/", ".github/")) and (ws.hub or f.split("/")[0] not in ("memory", "notes"))]
    known = {r[0] for r in db.execute("SELECT sha FROM blob")}
    changed: dict[str, str] = {}
    day = ""
    for line in _git(repo, "log", "-n", "4000", "--name-only", "--format=%x01%cs", ref).decode("utf-8", "replace").splitlines():
        if line.startswith("\x01"):
            day = line[1:]
        elif line:
            changed.setdefault(line, day)
    for file, sha, raw in _blobs(repo, code, known):
        k = _blob_key(sha, file)
        if k in known:
            data = json.loads(db.execute("SELECT data FROM blob WHERE sha=?", (k,)).fetchone()[0])
        else:
            try:
                data = codemap.read(file, raw)
            except (ValueError, RecursionError, ImportError) as error:   # one strange file must not stop the map
                data = {"lang": "", "lines": 0, "doc": f"not read: {error}"[:200], "symbols": [], "types": [], "imports": [],
                        "serves": [], "mounts": [], "strings": []}
            db.execute("INSERT OR REPLACE INTO blob VALUES (?,?)", (k, json.dumps(data, ensure_ascii=False)))
        known.add(k)
        if not data["lang"] and not data["serves"]:
            continue
        id, symbols = f"code:{name}/{file}", data["symbols"]
        area = area_of(name, file)
        top = [s["name"] for s in symbols if "." not in s["name"]][:12]
        part.node(id, "code", Path(file).name, data["doc"] or ", ".join(top), area=area, date=changed.get(file, ""), path=f"{name}/{file}",
                  extra={"repo": name, "file": file, "blob": k, "lang": data["lang"], "lines": data["lines"], "test": codemap.is_test(file)},
                  chunks=[("", f"{re.sub(r'[/._-]', ' ', file)} {data['doc']} "
                               + " ".join(f"{s['name'].replace('.', ' ')} {s['doc']}" for s in symbols))])
        db.executemany("INSERT INTO symbol VALUES (?,?,?,?,?,?,?)",
                       [(id, s["name"], s["kind"], s["line"], s["end"], s["sig"], s["doc"]) for s in symbols])
    for file, _, raw in _blobs(repo, docs):
        _document(part, f"code:{name}/{file}", f"{name}/{file}", raw.decode("utf-8", "replace"), changed.get(file, ""), area_of(name, file))
    for file, _, _ in listed:   # other files can still be evidence: their day is known
        if f"code:{name}/{file}" not in part.seen and file in changed and Path(file).suffix in (".sql", ".toml", ".yml", ".yaml", ".ps1", ".wxs", ".gradle", ".csproj", ".txt"):
            part.node(f"code:{name}/{file}", "code", Path(file).name, "", area=area_of(name, file), date=changed[file], path=f"{name}/{file}",
                      extra={"repo": name, "file": file, "lang": "", "lines": 0, "test": False},
                      chunks=[("", re.sub(r"[/._-]", " ", file))])


# ------------------------------------------------------------------ refresh

def _stamp(files: Iterable[Path]) -> str:
    out = hashlib.sha256()
    for f in files:
        try:
            s = f.stat()
            out.update(f"{f}|{s.st_ino}|{s.st_ctime_ns}|{s.st_mtime_ns}|{s.st_size}\n".encode())
        except OSError:
            continue
    return out.hexdigest()[:16]


def _parts(ws: Workspace, ignore_run: str = "") -> dict[str, tuple[str, Callable[[Part], Any]]]:
    folder = notes.notes_dir(ws)
    runs = ws.state / "runs"
    states = [f for d in sorted(runs.glob("*")) if d.is_dir() and d.name != ignore_run for f in sorted(d.glob("*"))
              if f.name in ("state.json", "state.json.xz", "brief.md", "plan.md", "review.md")]
    prs = sorted((ws.state / "prs").glob("*.json")) if (ws.state / "prs").is_dir() else []
    inbox = sorted(f for f in (ws.state / "inbox").glob("*.json") if "progress" not in f.name) if (ws.state / "inbox").is_dir() else []
    past = history.files(ws)
    areas = hashlib.sha256(json.dumps(ws.config.data.get("areas") or {}, sort_keys=True, default=str).encode()).hexdigest()[:8]
    out: dict[str, tuple[str, Callable[[Part], Any]]] = {
        **{f"history:{f.stem}": (f"{_stamp([f])}:{areas}", lambda p, f=f: _history(ws, p, f)) for f in past},   # before the runs
        "memory": (_stamp([ws.root / "mush.toml", ws.state / "knowledge.json", *sorted(folder.rglob("*.md"))]),
                   lambda p: _memory(ws, p)),
        "docs": (_stamp(_doc_files(ws)), lambda p: _docs(ws, p)),
        "tasks": (_stamp(sorted(tasks.folder(ws).glob("*.md"))) if tasks.folder(ws).is_dir() else "", lambda p: _tasks(ws, p)),
        "runs": (_stamp([*states, *prs, *(f for f in past if f.stem.startswith("github-"))]), lambda p: _runs(ws, p)),
        "inbox": (_stamp(inbox), lambda p: _inbox(ws, p))}
    for name, repo in ws.repos().items():
        if repo.is_dir():
            _, commit = ref_of(ws, name, repo)
            if commit:
                out[f"code:{name}"] = (f"{commit}:{codemap.VERSION}:{areas}",
                                       lambda p, name=name, repo=repo, ref=commit: _code(ws, p, name, repo, ref))
    return out


def refresh(ws: Workspace, say: Callable[[str], None] = lambda text: None, force: bool = False, *, pilot=None) -> sqlite3.Connection:
    """Bring the index up to date and return its open connection. force: read every part again."""
    db = connect(ws)
    from mush.intelligence import ledger, policy
    try:
        if pilot is None:
            pilot = policy(ws.root).get("retrieval")
        bootstrap = False
        if pilot:
            db.executescript(ledger.SCHEMA)
            bootstrap = not db.execute("SELECT 1 FROM meta WHERE key='provenance'").fetchone()
        have = {r["name"]: r["stamp"] for r in db.execute("SELECT name, stamp FROM part")}
        parts = _parts(ws)
        old = [n for n, (stamp, _) in parts.items() if force or have.get(n) != stamp]
        gone = [n for n in have if n not in parts]
        if not old and not gone and not bootstrap:
            if pilot:
                ledger.apply_decisions(ws, db)
            return db
        before = have
        db.execute("BEGIN IMMEDIATE")
        have = {r["name"]: r["stamp"] for r in db.execute("SELECT name, stamp FROM part")}   # another process may have been faster
        # Recheck under the lock. A second refresh may have published newer stamps while we waited.
        if have != before:
            parts = _parts(ws)
            old = [n for n, (stamp, _) in parts.items() if force or have.get(n) != stamp]
            gone = [n for n in have if n not in parts]
        if force:
            db.execute("DELETE FROM blob")
        for name in gone:
            Part(db, name).clear()
            db.execute("DELETE FROM part WHERE name=?", (name,))
        did = bool(gone)
        summaries = history._read(ws.state / SUMMARIES)
        for name in old:
            stamp, build = parts[name]
            if not force and have.get(name) == stamp:
                continue
            say(f"reading {name.replace('code:', 'the code of ').replace('history:github-', 'the pull requests of ').replace('history:notion-', '')}")
            begun, part = time.monotonic(), Part(db, name)
            part.summaries = summaries
            part.clear()
            build(part)
            did = True
            db.execute("INSERT OR REPLACE INTO part VALUES (?,?,?,?)",
                       (name, stamp, time.strftime("%Y-%m-%dT%H:%M:%S"), round(time.monotonic() - begun, 2)))
        if did:
            say("linking")
            _link(ws, db, any(n.startswith("code:") for n in old + gone))
            changed(db)
        if pilot and (did or bootstrap):
            ledger.sync(db, [*(parts if bootstrap else old),"link"],ws)
            db.execute("INSERT OR REPLACE INTO meta VALUES('provenance','1')")
        elif did:
            db.execute("DELETE FROM meta WHERE key='provenance'")
        db.execute("COMMIT")
        if pilot:
            ledger.apply_decisions(ws, db)
        return db
    except BaseException:
        if db.in_transaction:
            db.execute("ROLLBACK")
        db.close()
        raise


def changed(db: sqlite3.Connection) -> None:
    """Publish a new revision in the same transaction as the changed graph."""
    db.execute("INSERT OR REPLACE INTO meta VALUES ('revision', hex(randomblob(12)))")


def revision(db: sqlite3.Connection) -> str:
    row = db.execute("SELECT value FROM meta WHERE key='revision'").fetchone()
    return row[0] if row else ""


def _repo_urls(ws: Workspace) -> dict[str, str]:
    out = {}
    for name, table in (ws.config.data.get("repos") or {}).items():
        url = table.get("url", "") if isinstance(table, dict) else str(table)
        if m := re.search(r"([\w.-]+/[\w.-]+?)(?:\.git)?/?$", url):
            out[m[1].lower()] = name
    return out


def _link(ws: Workspace, db: sqlite3.Connection, code_changed: bool) -> None:
    """Resolve mentions again, reusing the code-to-code links when only non-code parts changed."""
    if code_changed:
        _routes(db)
    db.execute("DELETE FROM edge")
    db.execute("DELETE FROM node WHERE part='link'")
    db.execute("DELETE FROM find WHERE part='link'")
    ids = {r[0]: r[1] for r in db.execute("SELECT id, kind FROM node")}
    stub = Part(db, "link")
    for row in db.execute("""SELECT m.dst, n.title, n.area, n.date FROM mention m JOIN node n ON n.id=m.src
                             WHERE m.kind='has PR' AND m.dst NOT IN (SELECT id FROM node)""").fetchall():
        stub.node(row["dst"], "pr", f"{row['dst'][3:]} {row['title'].partition(' ')[2]}", area=row["area"], date=row["date"])
        ids[row["dst"]] = "pr"
    urls = _repo_urls(ws)
    items = {json.loads(r["extra"]).get("id"): r["id"] for r in db.execute("SELECT id, extra FROM node WHERE kind IN ('debt','issue')")}
    by_tail: dict[str, list[str]] = {}
    for id in ids:
        if id.startswith("code:"):
            by_tail.setdefault(id.rsplit("/", 1)[-1], []).append(id)
    repos = set(ws.repos())

    def files(name: str) -> list[str]:
        name = name.strip("./")
        if name in ids:
            return [name]
        name = re.sub(r"^\.?mush/(?:repos|trails/[^/]+)/", "", name)
        if f"code:{name}" in ids:
            return [f"code:{name}"]
        if "*" in name:
            pattern = re.compile("code:(?:[^/]+/)?" + re.escape(name).replace(r"\*", "[^/]*") + "$")
            return [i for i in ids if i.startswith("code:") and pattern.match(i)][:20]
        found = [i for i in by_tail.get(name.rsplit("/", 1)[-1], []) if i.endswith("/" + name)]
        if len(found) > 1 and not ws.hub:
            found = [i for i in found if i == f"code:{next(iter(repos))}/{name}"] or found
        return found if len(found) == 1 else []

    def resolve(dst: str) -> list[str]:
        head, sep, rest = dst.partition("?")
        if not sep:
            return [dst] if dst in ids else []
        if head == "file":
            return files(rest)
        if head == "item":
            return [items[rest]] if rest in items else []
        if head == "pr":
            repo, _, number = rest.partition("#")
            id = f"pr:{urls.get(repo, '')}#{number}"
            return [id] if id in ids else []
        if head == "blob":
            repo = next((u for u in urls if rest.startswith(u + "/")), "")
            return files(f"{urls[repo]}/{rest[len(repo) + 1:]}") if repo else []
        return []

    rows = set()
    memo: dict[str, list[str]] = {}
    for src, kind, dst in db.execute("SELECT src, kind, dst FROM mention"):
        for a in memo.get(src) or memo.setdefault(src, resolve(src)):
            for b in memo.get(dst) or memo.setdefault(dst, resolve(dst)):
                if a != b:
                    rows.add((a, kind, b))
    strong = {(a, b) for a, kind, b in rows if kind != "names"}
    rows = {r for r in rows if r[1] != "names" or (r[0], r[2]) not in strong}
    db.executemany("INSERT OR IGNORE INTO edge VALUES (?,?,?)", sorted(rows))
    _near(db)
    _check(ws, db)


def _near(db: sqlite3.Connection) -> None:
    """A meeting, a message or a Notion page that names nothing gets a link `similar` to the two texts with the most
    words in common, so it is not alone. A text that did not change keeps its answer."""
    from mush import know
    linked = {r[0] for r in db.execute("SELECT src FROM edge WHERE kind!='about' OR dst NOT LIKE 'area:%' UNION SELECT dst FROM edge")}
    alone = [r for r in db.execute("SELECT id, title, text FROM node WHERE kind IN ('meeting','topic') OR id LIKE 'notion:%'").fetchall() if r["id"] not in linked]
    db.execute("DELETE FROM near WHERE src NOT IN (SELECT id FROM node)")
    have = {r["src"]: (r["sig"], r["dst"]) for r in db.execute("SELECT src, sig, dst FROM near")}
    if not alone:
        return
    kinds = {r["id"]: r["kind"] for r in db.execute("SELECT id, kind FROM node")}
    for r in alone:
        sig = hashlib.sha256(f"{r['title']}\n{r['text']}".encode()).hexdigest()[:12]
        old = have.get(r["id"])
        if old and old[0] == sig and all(d in kinds for d in json.loads(old[1])):
            found = json.loads(old[1])
        else:
            match, found = know._query(f"{r['title']} {r['text'][:500]}"), []
            for hit in db.execute("SELECT node FROM find WHERE find MATCH ? ORDER BY bm25(find, 0, 0, 0, 0, 3.0, 1.0) LIMIT 60", (match,)) if match else []:
                if hit["node"] != r["id"] and hit["node"] not in found and kinds.get(hit["node"]) in NEAR:
                    found.append(hit["node"])
                    if len(found) == 2:
                        break
            db.execute("INSERT OR REPLACE INTO near VALUES (?,?,?)", (r["id"], sig, json.dumps(found)))
        db.executemany("INSERT OR IGNORE INTO edge VALUES (?,'similar',?)", [(r["id"], d) for d in found])


def _code_data(db: sqlite3.Connection) -> dict[str, dict[str, dict]]:
    """Read the exact indexed snapshot. A code-map reader never prunes blobs or reads a newer git ref."""
    out: dict[str, dict[str, dict]] = {}
    for repo, file, data in db.execute("""SELECT json_extract(n.extra,'$.repo'), json_extract(n.extra,'$.file'), b.data
                                          FROM node n JOIN blob b ON b.sha=json_extract(n.extra,'$.blob')
                                          WHERE n.kind='code' ORDER BY n.id"""):
        out.setdefault(repo, {})[file] = json.loads(data)
    return out


def _routes(db: sqlite3.Connection) -> None:
    routes = Part(db, "routes")
    routes.clear()
    db.execute("""DELETE FROM blob WHERE sha NOT IN
                  (SELECT json_extract(extra,'$.blob') FROM node WHERE kind='code' AND json_extract(extra,'$.blob') IS NOT NULL)""")
    stored = _code_data(db)
    edges, served = codemap.link(stored)
    for key, entry in served.items():
        docs_only = all(stored[f.split("/", 1)[0]][f.split("/", 1)[1]]["lang"] == "" for f in entry["files"])
        routes.node(f"api:{key}", "api", f"{'/'.join(sorted(entry['methods']))} {key}", "only in an API document, no code found" if docs_only else "",
                    extra={"methods": sorted(entry["methods"]), "files": entry["files"]}, chunks=[("", re.sub(r"[/{}_-]", " ", key))])
    for a, kind, b in edges:
        routes.link(a if a.startswith("api:") else f"code:{a}", kind, b if b.startswith("api:") else f"code:{b}")


def _check(ws: Workspace, db: sqlite3.Connection) -> None:
    """`check`: an item whose evidence file changed on a later day. A `checked:` day in the note ends it, or a mark of
    the person (mush.keep) for a document, which can also say that it was replaced."""
    from mush import keep
    try:
        marks = keep.load(ws)["marks"]
    except keep.KeepError:
        marks = {}
    db.execute("UPDATE node SET state='current', why='' WHERE state='replaced' AND why LIKE '[mark]%'")
    for id, mark in marks.items():
        if mark.get("replaced"):
            db.execute("UPDATE node SET state='replaced', why=? WHERE id=?", ("[mark] " + mark["replaced"], id))
            if mark.get("by"):
                db.execute("INSERT OR IGNORE INTO edge SELECT id, 'replaces', ? FROM node WHERE id=?", (id, mark["by"]))
    checked = {id: mark["checked"] for id, mark in marks.items() if mark.get("checked")}
    db.execute("UPDATE node SET state='current', why='' WHERE state='check'")
    found: dict[str, list[str]] = {}
    for r in db.execute("""SELECT a.id, a.date AS since, b.id AS other, b.path, b.date FROM edge e JOIN node a ON a.id=e.src JOIN node b ON b.id=e.dst
                           WHERE e.kind='evidence' AND a.state='current' AND a.kind IN ('rule','decision','fact','doc','debt','issue')
                           AND a.date != '' AND b.date > a.date AND b.kind IN ('code','doc','decision') ORDER BY b.date DESC"""):
        if checked.get(r["id"], "") >= r["date"]:
            continue
        repo = r["path"].split("/")[0] if r["other"].startswith("code:") else ""
        found.setdefault(r["id"], []).append(f"{r['path'].rsplit('/', 1)[-1]}{f' in {repo}' if repo else ''} changed on {r['date']}")
    for r in db.execute("""SELECT a.id, b.id AS other FROM edge e JOIN node a ON a.id=e.src JOIN node b ON b.id=e.dst
                           WHERE e.kind='evidence' AND a.state='current' AND b.state='replaced'
                           AND a.kind IN ('rule','decision','fact') AND b.kind IN ('rule','decision','fact')
                           AND NOT EXISTS (SELECT 1 FROM edge x WHERE x.src=a.id AND x.dst=b.id AND x.kind='replaces')"""):
        found.setdefault(r["id"], []).append(f"{r['other'].rsplit('/', 1)[-1]} was replaced")
    db.executemany("UPDATE node SET state='check', why=? WHERE id=?",
                   [("; ".join(x[:3]) + (f" and {len(x) - 3} more" if len(x) > 3 else ""), id) for id, x in found.items()])


def status(ws: Workspace) -> dict[str, Any]:
    """What the Storage page shows, without a refresh."""
    target = path(ws)
    if not target.is_file():
        return {"exists": False, "size": 0, "parts": [], "kinds": {}, "edges": 0}
    with closing(connect(ws)) as db:
        return {"exists": True, "size": sum(f.stat().st_size for f in target.parent.glob(FILE + "*")),
                "parts": [dict(r) for r in db.execute("SELECT name, built, seconds FROM part ORDER BY name")],
                "kinds": {r[0]: r[1] for r in db.execute("SELECT kind, COUNT(*) FROM node GROUP BY kind")},
                "edges": db.execute("SELECT COUNT(*) FROM edge").fetchone()[0],
                "symbols": db.execute("SELECT COUNT(*) FROM symbol").fetchone()[0]}


def rebuild(ws: Workspace, say: Callable[[str], None] = lambda text: None) -> dict[str, Any]:
    refresh(ws, say, force=True).close()
    return status(ws)
