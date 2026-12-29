"""The Knowledge page: the knowledge graph, what waits for the person, the problems, the code-map and every entry.

| Request                                         | What it does                                                          |
|-------------------------------------------------|-----------------------------------------------------------------------|
| GET /api/knowledge                              | every item with its state and use, what waits, your words, the lint   |
| GET /api/knowledge/find?q=                      | the search that the agents use, over everything                       |
| GET /api/knowledge/item?id=                     | the text of one item, what it is linked to, and the runs that got it  |
| GET /api/knowledge/graph                        | the whole graph: every node and every link                            |
| GET /api/knowledge/codemap                      | every code file with its links, the routes, where a process starts    |
| GET /api/knowledge/flow?start=[&small=1]        | the process from a route or a function, as boxes                      |
| GET /api/knowledge/functions?q=, /source?id=    | find a function to start from; the code of one box                    |
| GET /api/knowledge/talk?id=                     | the state or the result of what a model writes                        |
| GET /api/knowledge/run?id=                      | what the steps of one run got                                         |
| GET /api/knowledge/job                          | the state of the update or the rebuild that runs                      |
| POST /api/knowledge/act {action, id, ...}       | confirm, retire, restore, write, task, close, debt                    |
| POST /api/knowledge/answer {ids, action, ...}   | accept or skip proposals, or undo what mush saved by itself           |
| POST /api/knowledge/update, /rebuild            | start one in the background                                           |
| POST /api/knowledge/history                     | read GitHub and Notion now, in the background                         |
| POST /api/knowledge/ask {question, about, before} | a model answers from the graph and names its sources                |
| POST /api/knowledge/summary {id}, /summaries, /explain {start}, /stop {id} | short texts for people and agents          |
"""

from __future__ import annotations

import json
import threading
import time
import uuid
from contextlib import closing
from pathlib import Path
from typing import Any

from mush import debts, explain, flowmap, graph, history, inbox, keep, know, knowledge, notes, recall, tasks

SHOWN = ("rule", "decision", "fact", "lesson", "doc", "debt", "issue")
SAVED_DAYS = 14   # the changes that mush made by itself, on the page
JOB: dict[str, Any] = {"thread": None, "what": "", "say": "", "error": "", "done": "", "started": 0.0}
START = threading.Lock()
PAST: dict[str, Any] = {"thread": None, "say": ""}
TALKS: dict[str, dict[str, Any]] = {}
CODE: dict[str, Any] = {"stamp": "", "code": None}
CODE_LOCK = threading.Lock()


def _workspace(path: Path):
    from mush.ui.storage_api import _workspace as ws
    return ws(path)


def _err(message: str, where: str = "knowledge") -> dict[str, Any]:
    return {"ok": False, "errors": [{"where": where, "message": message}]}


def _brief(row: Any) -> dict[str, Any]:
    return {"id": row["id"], "kind": row["kind"], "title": row["title"], "state": row["state"], "area": row["area"], "date": row["date"], "path": row["path"]}


def job() -> dict[str, Any]:
    running = bool(JOB["thread"] and JOB["thread"].is_alive())
    return {"running": running, "what": JOB["what"], "say": JOB["say"], "error": "" if running else JOB["error"], "done": "" if running else JOB["done"],
            "started": JOB["started"], "now": time.time()}


def waiting(ws, later: bool = False) -> list[dict[str, Any]]:
    """Proposals of the update and of the inbox that need the person, in one shape, the newest first. later: instead those
    that mush saves by itself when no run works or waits."""
    auto = keep.mode(ws.config.data) == "auto"
    out = [{"id": p["id"], "kind": p["kind"], "summary": p["summary"], "body": p["body"], "area": p["area"], "since": p["since"], "why": p["why"],
            "old": p["old"], "old_text": p["old_text"], "from": p["from"]["title"], "link": p["from"]["link"], "ask": p.get("problem") or p.get("ask", "")}
           for p in keep.open_proposals(ws) if (auto and keep.ready(p)) == later]
    for app in inbox.APPS:
        for item in inbox.load(ws, app)["items"]:
            for n, f in enumerate(item.get("facts") or []):
                if f["state"] == "open" and not (auto and knowledge.unjudged(f)) and (auto and knowledge.ready(f)) == later:
                    out.append({"id": f"{item['id']}#{n}", "kind": "changed" if f["replaces"] else "new", "summary": f["summary"], "body": f["body"], "area": f["area"],
                                "since": f["since"], "why": f["why"], "old": f["replaces"], "old_text": f["old"], "from": f"{inbox.APPS[app].title}: {item['title']}",
                                "link": knowledge.links(item, f)[0][1] if knowledge.links(item, f) else "", "ask": f.get("problem") or f.get("ask", "")})
    return sorted(out, key=lambda x: x["since"], reverse=True)


def unjudged(ws) -> int:
    """Old open facts that the next inbox check judges again."""
    if keep.mode(ws.config.data) != "auto":
        return 0
    return sum(knowledge.unjudged(f) for app in inbox.APPS for x in inbox.load(ws, app)["items"] for f in x.get("facts") or [])


def saved(ws) -> list[dict[str, Any]]:
    """What mush changed by itself in the last days, the newest first: the person can take each one back."""
    out = [{"id": p["id"], "kind": p["kind"], "summary": p["summary"] or p["old_text"], "old_text": p["old_text"] if p["kind"] == "changed" else "", "why": p["why"],
            "area": p["area"], "when": p["answered"], "open": p["made"] or p["old"], "from": p["from"]["title"], "link": p["from"]["link"]}
           for p in keep.load(ws)["proposals"] if p["state"] == "accepted" and p.get("auto")]
    for app in inbox.APPS:
        for item in inbox.load(ws, app)["items"]:
            for n, f in enumerate(item.get("facts") or []):
                if f["state"] == "saved" and f.get("auto") and not f.get("corrected"):
                    where = knowledge.links(item, f)
                    out.append({"id": f"{item['id']}#{n}", "kind": "changed" if f["replaces"] else "new", "summary": f["summary"], "old_text": f["old"], "why": f["why"],
                                "area": f["area"], "when": f["auto"], "open": f["path"], "from": f"{inbox.APPS[app].title}: {item['title']}", "link": where[0][1] if where else ""})
    since = keep._iso(SAVED_DAYS)
    return sorted((x for x in out if x["when"] > since), key=lambda x: x["when"], reverse=True)


def report(path: Path) -> tuple[int, dict[str, Any]]:
    from mush.ui import memory_api
    from mush.ui.inbox_api import _waiting
    ws = _workspace(path)
    used = recall.uses(ws.root)
    with closing(graph.refresh(ws)) as db:
        db.execute("BEGIN")
        revision = graph.revision(db)
        rows = db.execute(f"SELECT * FROM node WHERE kind IN ({','.join('?' * len(SHOWN))}) ORDER BY date DESC, title", SHOWN)
        items = [{**_brief(r), "why": r["why"].removeprefix("[mark] "), "text": know._clean(r["text"])[:220], "source": r["source"],
                  "number": json.loads(r["extra"]).get("id") or "", "uses": used.get(r["id"], {}).get("count", 0),
                  "last_used": used.get(r["id"], {}).get("last", "")} for r in rows]
    memory = memory_api.report(path, details=False)[1]
    last = keep.load(ws)["last"]
    return 200, {"ok": True, "revision": revision, "items": items, "waiting": waiting(ws), "later": waiting(ws, later=True), "unjudged": unjudged(ws), "saved": saved(ws), "runs_wait": _waiting(ws), "areas": memory["areas"], "job": job(),
                 "update": {"mode": keep.mode(ws.config.data), "when": last.get("when", ""), "error": last.get("error", ""), "changes": last.get("changes", 0),
                            "can": bool(ws.config.data.get("models"))},
                 "memory": {k: memory[k] for k in ("dictionary", "lint", "problems", "can_migrate", "folder")}}


def find(path: Path, text: str) -> tuple[int, dict[str, Any]]:
    ws = _workspace(path)
    if not text.strip():
        return 422, _err("write a question or some words")
    from mush import dictionary
    with closing(graph.refresh(ws)) as db:
        from mush.intelligence import policy
        options = policy(ws.root)
        kwargs = {"pilot": options, "areas": set(ws.config.data.get("areas", {}))} if options.get("retrieval") else {}
        found = know.find(db, dictionary.expand(dictionary.load(ws.root), text[:4000], None), top=30, old=True, **kwargs)
    return 200, {"ok": True, "hits": [{"id": h.id, "kind": h.kind, "title": h.title, "state": h.state, "area": h.area, "date": h.date, "path": h.path,
                                       "why": h.why_state.removeprefix("[mark] "), "text": know._clean(h.snippet or h.text)[:260], "uses": 0, "number": h.extra.get("id") or ""} for h in found]}


def _links(db: Any, id: str) -> list[dict[str, Any]]:
    rows = db.execute("""SELECT e.kind AS how, 0 AS back, n.* FROM edge e JOIN node n ON n.id=e.dst WHERE e.src=?
                         UNION ALL SELECT e.kind, 1, n.* FROM edge e JOIN node n ON n.id=e.src WHERE e.dst=?""", (id, id)).fetchall()
    order = {k: n for n, k in enumerate(("rule", "decision", "fact", "lesson", "issue", "debt", "doc", "task", "pr", "topic", "plan", "api", "run", "code", "area"))}
    return sorted(({**_brief(r), "how": r["how"], "back": bool(r["back"])} for r in rows), key=lambda x: (order.get(x["kind"], 99), x["how"] == "names", x["title"]))


def item(path: Path, id: str) -> tuple[int, dict[str, Any]]:
    ws = _workspace(path)
    with closing(graph.refresh(ws)) as db:
        row = db.execute("SELECT * FROM node WHERE id=?", (id,)).fetchone()
        if row is None:
            return 404, _err(f"mush does not know {id}")
        links = _links(db, id)
        symbols = [dict(r) for r in db.execute("SELECT name, kind, line, sig, doc FROM symbol WHERE file=? ORDER BY line", (id,))]
        whole = "" if id.startswith("code:") and row["kind"] == "code" else explain.full(db, id)
    text, raw, extra = row["text"], "", json.loads(row["extra"])
    summary = text if extra.get("summary") else ""
    if whole and extra.get("digest"):
        text = whole
    file = ws.root / row["path"] if row["path"] else None
    if row["kind"] not in ("code", "lesson") and not id.startswith("code:") and file and file.suffix == ".md" and file.is_file():
        raw = file.read_text(encoding="utf-8-sig", errors="replace")
        text = raw.split("\n---", 1)[1].lstrip("-\n") if raw.startswith("---") and "\n---" in raw else raw
    runs = recall.recent(ws.root, id)
    return 200, {"ok": True, **_brief(row), "why": row["why"].removeprefix("[mark] "), "marked": row["why"].startswith("[mark] "), "text": text[:20000], "source": row["source"],
                 "extra": extra, "summary": summary, "can_sum": bool(extra.get("digest")) and not summary and row["state"] != "replaced", "links": links[:120], "more": max(0, len(links) - 120), "symbols": symbols, "runs": runs,
                 "note": any(n.path == id for n in notes.load(ws)), "raw": raw if len(raw) < 60000 else ""}


def whole(path: Path) -> tuple[int, dict[str, Any]]:
    """The whole graph, compact: a node is a list, an edge names its nodes by their place in the list."""
    ws = _workspace(path)
    with closing(graph.refresh(ws)) as db:
        db.execute("BEGIN")   # nodes and edges must describe the same refresh
        revision = graph.revision(db)
        at, kinds, states, hows = {}, {}, {}, {}
        nodes, edges = [], []
        areas = {r[0]: i for i, r in enumerate(db.execute("SELECT DISTINCT area FROM node ORDER BY area"))}
        for r in db.execute("SELECT id, kind, title, state, area, date, extra FROM node ORDER BY id"):
            at[r["id"]] = len(nodes)
            nodes.append([r["id"], kinds.setdefault(_shown(r), len(kinds)), r["title"][:120],
                          states.setdefault(r["state"], len(states)), areas[r["area"]], r["date"]])
        for src, kind, dst in db.execute("SELECT src, kind, dst FROM edge"):
            if src in at and dst in at:
                edges.append([at[src], at[dst], hows.setdefault(kind, len(hows))])
        long = db.execute("""SELECT COUNT(*) FROM node WHERE json_extract(extra,'$.digest') IS NOT NULL
                             AND state!='replaced' AND NOT coalesce(json_extract(extra,'$.summary'),0)""").fetchone()[0]
    return 200, {"ok": True, "kinds": list(kinds), "hows": list(hows), "states": list(states), "areas": list(areas),
                 "revision": revision, "nodes": nodes, "edges": edges, "unsummarized": long, "history": past(ws)}


def _shown(row: Any) -> str:
    """A pull request that repairs something is shown as a fix."""
    return "fix" if row["kind"] == "pr" and '"fix": true' in row["extra"] else row["kind"]


# ------------------------------------------------------------------ the history from GitHub and Notion

def past(ws) -> dict[str, Any]:
    now = history.state(ws)
    return {"on": history.on(ws), "when": now.get("when") or 0, "errors": now.get("errors") or {}, "running": bool(PAST["thread"] and PAST["thread"].is_alive()), "say": PAST["say"],
            "due": history.due(ws)}


def collect(path: Path, force: bool = True) -> tuple[int, dict[str, Any]]:
    """Read GitHub and Notion in the background. It uses no model."""
    ws = _workspace(path)
    with START:
        if not past(ws)["running"] and (force or history.due(ws)):
            def work() -> None:
                try:
                    from contextlib import nullcontext
                    from mush.intelligence import policy, resources
                    opts = policy(ws.root)
                    with resources.reserve(ws.root, opts["resources"], "background") if opts else nullcontext():
                        history.update(ws, lambda text: PAST.update(say=str(text)))
                        graph.refresh(ws).close()
                except Exception as error:  # noqa: BLE001 - the page shows it
                    PAST["say"] = str(error)[:300]
            PAST.update(say="starting", thread=threading.Thread(target=work, daemon=True))
            PAST["thread"].start()
    return 200, {"ok": True, "history": past(ws)}


# ------------------------------------------------------------------ the code-map

def _code_of(ws, db: Any) -> flowmap.Code:
    """The code of the project, read once for each commit of its repos."""
    stamp = json.dumps([str(ws.root), *(tuple(r) for r in db.execute("SELECT name, stamp FROM part WHERE name LIKE 'code:%' ORDER BY name"))])
    with CODE_LOCK:
        if CODE["stamp"] != stamp:
            CODE.update(stamp=stamp, code=flowmap.Code(ws, db))
        return CODE["code"]


def codemap(path: Path) -> tuple[int, dict[str, Any]]:
    """Every file with its links, the routes, and where a process can start. The page opens and closes the folders."""
    ws = _workspace(path)
    with closing(graph.refresh(ws)) as db:
        rows = db.execute("SELECT id, text, path, date, area, extra FROM node WHERE kind='code' ORDER BY path").fetchall()
        known = dict(db.execute("""SELECT e.dst, COUNT(DISTINCT e.src) FROM edge e JOIN node n ON n.id=e.src
                                   WHERE n.kind IN ('rule','decision','fact','lesson','debt','issue','doc') AND n.state!='replaced' GROUP BY e.dst""").fetchall())
        edges = db.execute("SELECT src, kind, dst FROM edge WHERE kind IN ('uses','serves','calls')").fetchall()
        begin = flowmap.starts(_code_of(ws, db))
    files, extra = [], []
    for r in rows:
        value = json.loads(r["extra"])
        if value.get("lang"):
            files.append(r)
            extra.append(value)
    at = {r["id"]: n for n, r in enumerate(files)}
    apis: dict[str, dict[str, list[int]]] = {}
    for e in edges:
        if e["kind"] != "uses" and e["src"] in at:
            apis.setdefault(e["dst"], {"serves": [], "calls": []})[e["kind"]].append(at[e["src"]])
    return 200, {"ok": True, "files": [[r["path"], x.get("lines") or 0, int(bool(x.get("test"))), r["text"][:140], known.get(r["id"], 0), r["date"]] for r, x in zip(files, extra)],
                 "uses": [[at[e["src"]], at[e["dst"]]] for e in edges if e["kind"] == "uses" and e["src"] in at and e["dst"] in at],
                 "apis": [{"id": k, **v} for k, v in sorted(apis.items()) if v["serves"]], "starts": begin}


def flow(path: Path, start: str, small: bool = False) -> tuple[int, dict[str, Any]]:
    """The process from one start: its boxes, their order, and what a model wrote about them before."""
    ws = _workspace(path)
    with closing(graph.refresh(ws)) as db:
        code = _code_of(ws, db)
    try:
        made = flowmap.flow(code, start, small)
    except KeyError as error:
        return 404, _err(str(error.args[0]))
    return 200, {"ok": True, **made, "steps": explain.known_steps(ws, code, made)}


def functions(path: Path, text: str) -> tuple[int, dict[str, Any]]:
    ws = _workspace(path)
    with closing(graph.refresh(ws)) as db:
        return 200, {"ok": True, "found": flowmap.find(_code_of(ws, db), text[:200])}


def source(path: Path, id: str) -> tuple[int, dict[str, Any]]:
    """The code of one box."""
    ws = _workspace(path)
    with closing(graph.refresh(ws)) as db:
        code = _code_of(ws, db)
    if code.symbol(id) is None:
        return 404, _err(f"no code found for {id}")
    box = code.box(id)
    repo, _, file = box["file"].partition("/")
    url = history.slugs(ws).get(repo, "")
    ref = graph.ref_of(ws, repo, ws.repos()[repo])[1]
    return 200, {"ok": True, **box, "code": explain._code(ws, [box])[id], "url": f"https://github.com/{url}/blob/{ref}/{file}#L{box['line']}-L{box['end']}" if url else ""}


# ------------------------------------------------------------------ what a model writes

def talk(path: Path, what: str, payload: dict[str, Any], call: Any = None) -> tuple[int, dict[str, Any]]:
    """Start an answer, a summary, all summaries or the steps of a flow. The page asks for it by its id."""
    ws = _workspace(path)
    if call is None and not ws.config.data.get("models"):
        return 422, _err("add a model first (Settings, Models)")
    if what == "summaries" and any(t["what"] == what and t["running"] and t["root"] == str(ws.root) for t in TALKS.values()):
        return 409, _err("mush writes the summaries already")
    if what == "ask" and not str(payload.get("question") or "").strip():
        return 422, _err("write a question first", "question")
    id = uuid.uuid4().hex[:12]
    mine: dict[str, Any] = {"what": what, "root": str(ws.root), "running": True, "say": "starting", "error": "", "result": None, "stop": False}
    with START:
        for old in [k for k, t in TALKS.items() if not t["running"]][:-30]:
            del TALKS[old]
        TALKS[id] = mine

    def work() -> None:
        from mush.flows import real_runtime
        say = lambda text: mine.update(say=str(text))   # noqa: E731
        try:
            ask = call or real_runtime(ws, say=say).call
            if what == "ask":
                mine["result"] = found = explain.answer(ws, str(payload["question"])[:4000], ask, str(payload.get("about") or ""), payload.get("before") if isinstance(payload.get("before"), list) else None, say)
                mine["running"] = False   # the answer is there; the summaries of its sources can come later
                explain.summarize(ws, [s["id"] for s in found["sources"]], ask)
            elif what == "summary":
                explain.summarize(ws, [str(payload.get("id") or "")], ask, say)
                mine["result"] = {"id": payload.get("id")}
            elif what == "summaries":
                mine["result"] = {"made": explain.summarize(ws, None, ask, say, lambda: mine["stop"])}
            else:
                with closing(graph.refresh(ws)) as db:
                    code = _code_of(ws, db)
                mine["result"] = {"steps": explain.steps(ws, code, flowmap.flow(code, str(payload.get("start") or "")), ask, say)}
        except Exception as error:  # noqa: BLE001 - the page shows it
            if mine["running"]:
                mine["error"] = str(error)[:400] if isinstance(error, ValueError) else f"{type(error).__name__}: {error}"[:400]
        finally:
            mine["running"] = False

    threading.Thread(target=work, daemon=True).start()
    return 200, {"ok": True, "id": id}


def talked(id: str, stop: bool = False) -> tuple[int, dict[str, Any]]:
    mine = TALKS.get(id)
    if mine is None:
        return 404, _err("this answer is gone; ask again")
    if stop:
        mine["stop"] = True
    return 200, {"ok": True, **{k: mine[k] for k in ("running", "say", "error", "result")}}


def run(path: Path, id: str) -> tuple[int, dict[str, Any]]:
    """What the steps of one run got, from the use log."""
    ws = _workspace(path)
    steps: dict[str, list[str]] = {}
    for x in recall.usage_lines(ws.root):
        if x.get("run") != id:
            continue
        have = steps.setdefault(str(x.get("node") or ""), [])
        have += [i for i in x.get("ids") or [] if i not in have]
    with closing(graph.refresh(ws)) as db:
        rows = {i: db.execute("SELECT * FROM node WHERE id=?", (i,)).fetchone() for ids in steps.values() for i in ids}
    return 200, {"ok": True, "steps": [{"step": s, "items": [_brief(rows[i]) if rows[i] else {"id": "", "kind": "", "title": i, "state": "gone", "area": "", "date": "", "path": ""}
                                                             for i in ids]} for s, ids in steps.items()]}


def act(path: Path, payload: dict[str, Any]) -> tuple[int, dict[str, Any]]:
    """One action of the person. The answer is the new report, with `made`: the id of what was written."""
    ws, action, id, made = _workspace(path), payload.get("action"), str(payload.get("id") or ""), ""
    text = lambda key: " ".join(str(payload.get(key) or "").split())   # noqa: E731
    try:
        if action == "confirm":
            keep.confirm(ws, id)
        elif action == "retire" and id.startswith("napkin:"):
            from mush import napkin
            if not napkin.drop(ws, id[7:]):
                return 404, _err("this lesson is not there any more; load the page again")
        elif action == "retire":
            keep.retire(ws, id, text("why"))
        elif action == "restore":
            keep.restore(ws, id)
        elif action == "write":
            if not text("summary"):
                return 422, _err("write one sentence first", "summary")
            area = text("area")
            if area and area not in (ws.config.data.get("areas") or {}):
                return 422, _err(f"there is no area '{area}'", "area")
            lesson = id if id.startswith("napkin:") else ""
            made = keep.write(ws, text("summary"), str(payload.get("body") or ""), area, text("source"), tasks.today(), "" if lesson else id)
            if lesson:
                from mush import napkin
                napkin.drop(ws, lesson[7:])
        elif action == "task":
            title = text("title")
            if not title:
                return 422, _err("a task needs a title", "title")
            made = tasks.new(ws, title, id, text("area")).id
        elif action == "close":
            debts.close(ws, text("number"), text("how"), reason=text("why"))
        elif action == "debt":
            made = debts.to_debt(ws, text("number"), text("fix_when"), text("why"))
        else:
            return 422, _err("unknown action")
    except KeyError as error:
        return 404, _err(str(error.args[0]))
    except (ValueError, OSError) as error:
        return 422, _err(str(error))
    status, body = report(path)
    return status, {**body, "made": made}


def answer(path: Path, payload: dict[str, Any]) -> tuple[int, dict[str, Any]]:
    """Accept or skip proposals, or undo what mush saved by itself. One id can bring the person's own text. What fails is named; the others are done."""
    ws, ids, action = _workspace(path), payload.get("ids"), payload.get("action")
    if not isinstance(ids, list) or not ids or not all(isinstance(i, str) for i in ids) or action not in ("accept", "skip", "undo"):
        return 422, _err("choose proposals, and accept, skip or undo")
    own = (str(payload.get("summary") or ""), str(payload.get("body") or "")) if len(ids) == 1 else ("", "")
    done, problems = 0, []
    order = {w["id"]: w["since"] for w in [*waiting(ws), *waiting(ws, later=True)]}
    for id in sorted(ids, key=lambda i: order.get(i, "")):   # the oldest first: a newer fact can replace it
        try:
            topic, sep, number = id.rpartition("#")
            if action == "undo":
                knowledge.wrong(ws, topic, int(number)) if sep else keep.undo(ws, id)
            elif sep:
                knowledge.decide(ws, topic, int(number), "save" if action == "accept" else "skip", *own)
            else:
                keep.decide(ws, id, action, *own)
            done += 1
        except (KeyError, ValueError, OSError) as error:
            problems.append(str(error.args[0] if error.args else error)[:200])
    if not done:
        return 422, {"ok": False, "errors": [{"where": "knowledge", "message": p} for p in problems]}
    status, body = report(path)
    return status, {**body, "answered": done, "failed": problems}


def start(path: Path, what: str, call: Any = None) -> tuple[int, dict[str, Any]]:
    ws = _workspace(path)
    with START:
        if job()["running"]:
            return 409, _err("mush does that already; wait until it ends")
        if what == "update" and call is None and not ws.config.data.get("models"):
            return 422, _err("add a model first (Settings, Models): a model compares the changes with what mush knows")
        JOB.update(what=what, say="starting", error="", done="", started=time.time())
        say = lambda text: JOB.update(say=str(text))   # noqa: E731

        def work() -> None:
            try:
                if what == "rebuild":
                    graph.rebuild(ws, say)
                    JOB["done"] = "The graph and the code map are built again."
                    return
                from mush.flows import real_runtime
                done = keep.look(ws, call or real_runtime(ws, say=say).call, say)
                JOB["done"] = f"{done['changes']} change(s) read, {done['saved']} update(s) saved, {len(waiting(ws))} need your answer." + (f" {done['failed']} part(s) failed." if done["failed"] else "")
            except Exception as error:  # noqa: BLE001 - the page shows it
                JOB["error"] = str(error)[:400] if isinstance(error, ValueError) else f"{type(error).__name__}: {error}"[:400]

        JOB["thread"] = threading.Thread(target=work, daemon=True)
        JOB["thread"].start()
    return 200, {"ok": True, "job": job()}
