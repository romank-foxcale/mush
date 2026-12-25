"""The Knowledge page: what mush knows now, what waits for the person, the problems, the map and the code map.

| Request                                         | What it does                                                          |
|-------------------------------------------------|-----------------------------------------------------------------------|
| GET /api/knowledge                              | every item with its state and use, what waits, your words, the lint   |
| GET /api/knowledge/find?q=                      | the search that the agents use, over everything                       |
| GET /api/knowledge/item?id=                     | the text of one item, what it is linked to, and the runs that got it  |
| GET /api/knowledge/map[?id=]                    | the neighbours of one item; without an id: the areas and their links  |
| GET /api/knowledge/code?at=<repo>/<folder>      | one folder of the code map                                            |
| GET /api/knowledge/run?id=                      | what the steps of one run got                                         |
| GET /api/knowledge/job                          | the state of the update or the rebuild that runs                      |
| POST /api/knowledge/act {action, id, ...}       | confirm, retire, restore, write, task, close, debt                    |
| POST /api/knowledge/answer {ids, action, ...}   | accept or skip proposals                                              |
| POST /api/knowledge/update, /rebuild            | start one in the background                                           |
"""

from __future__ import annotations

import json
import threading
import time
from collections import Counter
from contextlib import closing
from pathlib import Path
from typing import Any

from mush import debts, graph, inbox, keep, know, knowledge, notes, recall, tasks

SHOWN = ("rule", "decision", "fact", "lesson", "doc", "debt", "issue")
NEAR = 40   # nodes around one item of the map
JOB: dict[str, Any] = {"thread": None, "what": "", "say": "", "error": "", "done": "", "started": 0.0}
START = threading.Lock()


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


def waiting(ws) -> list[dict[str, Any]]:
    """Proposals of the update and of the inbox in one shape, the newest first."""
    out = [{"id": p["id"], "kind": p["kind"], "summary": p["summary"], "body": p["body"], "area": p["area"], "since": p["since"], "why": p["why"],
            "old": p["old"], "old_text": p["old_text"], "from": p["from"]["title"], "link": p["from"]["link"]} for p in keep.open_proposals(ws)]
    for app in inbox.APPS:
        for item in inbox.load(ws, app)["items"]:
            for n, f in enumerate(item.get("facts") or []):
                if f["state"] == "open":
                    out.append({"id": f"{item['id']}#{n}", "kind": "changed" if f["replaces"] else "new", "summary": f["summary"], "body": f["body"], "area": f["area"],
                                "since": f["since"], "why": f["why"], "old": f["replaces"], "old_text": f["old"], "from": f"{inbox.APPS[app].title}: {item['title']}",
                                "link": knowledge.links(item, f)[0][1] if knowledge.links(item, f) else ""})
    return sorted(out, key=lambda x: x["since"], reverse=True)


def report(path: Path) -> tuple[int, dict[str, Any]]:
    from mush.ui import memory_api
    from mush.ui.inbox_api import _waiting
    ws = _workspace(path)
    used = recall.uses(ws.root)
    with closing(graph.refresh(ws)) as db:
        rows = db.execute(f"SELECT * FROM node WHERE kind IN ({','.join('?' * len(SHOWN))}) ORDER BY date DESC, title", SHOWN).fetchall()
    items = [{**_brief(r), "why": r["why"].removeprefix("[mark] "), "text": know._clean(r["text"])[:220], "source": r["source"],
              "number": json.loads(r["extra"]).get("id") or "", "uses": used.get(r["id"], {}).get("count", 0),
              "last_used": used.get(r["id"], {}).get("last", "")} for r in rows]
    memory = memory_api.report(path)[1]
    last = keep.load(ws)["last"]
    return 200, {"ok": True, "items": items, "waiting": waiting(ws), "runs_wait": _waiting(ws), "areas": memory["areas"], "job": job(),
                 "update": {"mode": keep.mode(ws.config.data), "when": last.get("when", ""), "error": last.get("error", ""), "changes": last.get("changes", 0),
                            "can": bool(ws.config.data.get("models"))},
                 "memory": {k: memory[k] for k in ("dictionary", "lint", "problems", "can_migrate", "folder")}}


def find(path: Path, text: str) -> tuple[int, dict[str, Any]]:
    ws = _workspace(path)
    if not text.strip():
        return 422, _err("write a question or some words")
    from mush import dictionary
    with closing(graph.refresh(ws)) as db:
        found = know.find(db, dictionary.expand(dictionary.load(ws.root), text[:500], None), top=30, old=True)
    return 200, {"ok": True, "hits": [{"id": h.id, "kind": h.kind, "title": h.title, "state": h.state, "area": h.area, "date": h.date, "path": h.path,
                                       "why": h.why_state.removeprefix("[mark] "), "text": know._clean(h.snippet or h.text)[:260], "uses": 0, "number": h.extra.get("id") or ""} for h in found]}


def _uses(root: Path, want: Any) -> list[dict[str, Any]]:
    """The lines of the use log that `want` accepts, newest first."""
    out = []
    try:
        lines = (root / recall.USE_LOG).read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return []
    for raw in reversed(lines):
        try:
            line = json.loads(raw)
        except ValueError:
            continue
        if isinstance(line, dict) and want(line):
            out.append(line)
    return out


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
    text, raw = row["text"], ""
    file = ws.root / row["path"] if row["path"] else None
    if row["kind"] not in ("code", "lesson") and not id.startswith("code:") and file and file.suffix == ".md" and file.is_file():
        raw = file.read_text(encoding="utf-8-sig", errors="replace")
        text = raw.split("\n---", 1)[1].lstrip("-\n") if raw.startswith("---") and "\n---" in raw else raw
    runs = [{"run": x.get("run", ""), "node": x.get("node", ""), "when": x.get("when", "")} for x in _uses(ws.root, lambda x: id in (x.get("ids") or []))[:10]]
    return 200, {"ok": True, **_brief(row), "why": row["why"].removeprefix("[mark] "), "marked": row["why"].startswith("[mark] "), "text": text[:20000], "source": row["source"],
                 "extra": json.loads(row["extra"]), "links": links[:120], "more": max(0, len(links) - 120), "symbols": symbols, "runs": runs,
                 "note": any(n.path == id for n in notes.load(ws)), "raw": raw if len(raw) < 60000 else ""}


def map_of(path: Path, id: str = "") -> tuple[int, dict[str, Any]]:
    ws = _workspace(path)
    with closing(graph.refresh(ws)) as db:
        if id:
            row = db.execute("SELECT * FROM node WHERE id=?", (id,)).fetchone()
            if row is None:
                return 404, _err(f"mush does not know {id}")
            links, seen = [], set()
            for x in _links(db, id):
                if x["id"] not in seen:
                    seen.add(x["id"])
                    links.append(x)
            if row["kind"] == "area":   # an area says little with its files: show what is known about it
                have = {x["id"] for x in links}
                links = [x for x in links if x["kind"] != "code"] + [
                    {**_brief(r), "how": "about", "back": True} for r in db.execute(
                        "SELECT * FROM node WHERE area=? AND state!='replaced' AND kind IN ('rule','decision','fact','debt','issue','doc','task') ORDER BY kind='doc', date DESC LIMIT 60",
                        (id[5:],)) if r["id"] not in have]
            shown = links[:NEAR]
            nodes = [_brief(row), *({k: x[k] for k in ("id", "kind", "title", "state", "area", "date", "path")} for x in shown)]
            ids = [n["id"] for n in nodes]
            marks = ",".join("?" * len(ids))
            between = db.execute(f"SELECT src, kind, dst FROM edge WHERE src IN ({marks}) AND dst IN ({marks})", ids + ids).fetchall()
            edges = [{"a": r[0], "how": r[1], "b": r[2]} for r in between]
            linked = {frozenset((e["a"], e["b"])) for e in edges}
            edges += [{"a": x["id"], "how": x["how"], "b": id} for x in shown if frozenset((x["id"], id)) not in linked]
            return 200, {"ok": True, "center": id, "nodes": nodes, "edges": edges, "more": len(links) - len(shown)}
        counts: dict[str, Counter] = {}
        for r in db.execute("SELECT area, kind, COUNT(*) AS n FROM node WHERE state!='replaced' AND kind!='area' GROUP BY area, kind"):
            counts.setdefault(r["area"] or "", Counter())[r["kind"]] += r["n"]
        titles = {r["id"][5:]: r["title"] for r in db.execute("SELECT id, title FROM node WHERE kind='area'")}
        for area in titles:
            counts.setdefault(area, Counter())
        nodes = [{"id": f"area:{a}" if a in titles else "", "kind": "area", "title": a or "whole project", "state": "current", "area": a, "date": "", "path": "",
                  "counts": dict(c)} for a, c in sorted(counts.items(), key=lambda x: -sum(x[1].values()))]
        edges = [{"a": r["a"] or "whole project", "b": r["b"] or "whole project", "how": f"{r['n']} link(s)", "n": r["n"]} for r in db.execute(
            """SELECT MIN(x.area, y.area) AS a, MAX(x.area, y.area) AS b, COUNT(*) AS n FROM edge e JOIN node x ON x.id=e.src JOIN node y ON y.id=e.dst
               WHERE x.area!=y.area AND x.area!='' AND y.area!='' AND x.kind!='area' AND y.kind!='area' GROUP BY 1, 2 ORDER BY n DESC LIMIT 40""")]
    return 200, {"ok": True, "center": "", "nodes": nodes, "edges": edges, "more": 0}


def code(path: Path, at: str = "") -> tuple[int, dict[str, Any]]:
    """One folder: its folders with counts, its files with what they are for."""
    ws, at = _workspace(path), at.strip("/")
    with closing(graph.refresh(ws)) as db:
        rows = db.execute("SELECT id, title, text, path, date, area, extra FROM node WHERE kind='code' ORDER BY path").fetchall()
        known = dict(db.execute("""SELECT e.dst, COUNT(DISTINCT e.src) FROM edge e JOIN node n ON n.id=e.src
                                   WHERE n.kind IN ('rule','decision','fact','lesson','debt','issue','doc') AND n.state!='replaced' GROUP BY e.dst""").fetchall())
        users = dict(db.execute("SELECT dst, COUNT(DISTINCT src) FROM edge WHERE kind='uses' GROUP BY dst").fetchall())
    folders: dict[str, dict[str, Any]] = {}
    files = []
    for r in rows:
        if at and not r["path"].startswith(at + "/"):
            continue
        rest = r["path"][len(at) + 1 if at else 0:]
        head, sep, _ = rest.partition("/")
        extra = json.loads(r["extra"])
        if sep:
            f = folders.setdefault(head, {"name": head, "at": f"{at}/{head}".strip("/"), "files": 0, "lines": 0, "known": 0, "date": ""})
            f["files"] += 1
            f["lines"] += extra.get("lines") or 0
            f["known"] += known.get(r["id"], 0)
            f["date"] = max(f["date"], r["date"])
        else:
            files.append({"id": r["id"], "name": rest, "text": r["text"][:200], "lang": extra.get("lang", ""), "lines": extra.get("lines", 0), "date": r["date"],
                          "test": bool(extra.get("test")), "known": known.get(r["id"], 0), "users": users.get(r["id"], 0)})
    if at and not folders and not files:
        return 404, _err(f"no code in {at}")
    return 200, {"ok": True, "at": at, "folders": list(folders.values()), "files": files}


def run(path: Path, id: str) -> tuple[int, dict[str, Any]]:
    """What the steps of one run got, from the use log."""
    ws = _workspace(path)
    steps: dict[str, list[str]] = {}
    for x in reversed(_uses(ws.root, lambda x: x.get("run") == id)):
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
    """Accept or skip proposals. One id can bring the person's own text. What fails is named; the others are done."""
    ws, ids, action = _workspace(path), payload.get("ids"), payload.get("action")
    if not isinstance(ids, list) or not ids or not all(isinstance(i, str) for i in ids) or action not in ("accept", "skip"):
        return 422, _err("choose proposals, and accept or skip")
    own = (str(payload.get("summary") or ""), str(payload.get("body") or "")) if len(ids) == 1 else ("", "")
    done, problems = 0, []
    order = {w["id"]: w["since"] for w in waiting(ws)}
    for id in sorted(ids, key=lambda i: order.get(i, "")):   # the oldest first: a newer fact can replace it
        try:
            topic, sep, number = id.rpartition("#")
            if sep:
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
                JOB["done"] = f"{done['changes']} change(s) read, {done['proposals']} new proposal(s)." + (f" {done['failed']} part(s) failed." if done["failed"] else "")
            except Exception as error:  # noqa: BLE001 - the page shows it
                JOB["error"] = str(error)[:400] if isinstance(error, ValueError) else f"{type(error).__name__}: {error}"[:400]

        JOB["thread"] = threading.Thread(target=work, daemon=True)
        JOB["thread"].start()
    return 200, {"ok": True, "job": job()}
