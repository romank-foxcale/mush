"""What a model writes for the person about the graph: an answer to a question, a summary of a long text, and the
steps of a code flow in plain words. Each is one text call; the model has no files and no tools.

- **Answer** (`answer`): the search of the agents finds the texts, the model answers only from them and names them. When
  they do not hold the answer it can give other search words once. Nothing is saved.
- **Summary** (`summarize`): of documents, plans, meetings and pull requests with a long text, kept in
  `.mush/summaries.json` until the text changes. The graph and the agents use it as the short text.
- **Steps** (`steps`): each box of a flow (mush.flowmap) in one or two sentences, and its calculation as a formula. Kept
  in `.mush/steps.json` until the code changes."""

from __future__ import annotations

import hashlib
import json
import threading
from collections.abc import Callable
from contextlib import closing
from typing import Any

from mush import dictionary, flowmap, graph, history, know
from mush.agents import Reply, Request
from mush.workspace import Workspace

Call = Callable[[str, Request], Reply]
Say = Callable[[str], None]
STEPS = "steps.json"
SOURCES = 14
TEXT = 2600          # characters of one source in a question
WHOLE = 14_000       # of the item that the question is about
BATCH, EACH = 6, 9000
BOXES, LINES = 26, 70
_lock = threading.Lock()


class ExplainError(ValueError):
    pass


def _raw(db: Any, ids: list[str]) -> dict[str, list[tuple[str, str]]]:
    """The full text of these nodes in its sections."""
    out: dict[str, list[tuple[str, str]]] = {i: [] for i in ids}
    marks = ",".join("?" * len(ids))
    for r in db.execute(f"SELECT f.node, f.head, f.raw FROM find f JOIN node n ON n.id=f.node AND n.part=f.part WHERE f.node IN ({marks}) ORDER BY f.rowid", ids):
        if r["raw"].strip():
            out[r["node"]].append((r["head"], r["raw"]))
    return out


def full(db: Any, id: str, limit: int = 60_000) -> str:
    row = db.execute("SELECT text, extra FROM node WHERE id=?", (id,)).fetchone()
    parts = _raw(db, [id])[id]
    if row and json.loads(row["extra"]).get("digest"):
        parts = parts[1:] if not json.loads(row["extra"]).get("summary") else parts[2:]   # the first is made for the search
    out, last = [], None
    for head, text in parts:
        out.append((f"## {head}\n\n" if head and head != last else "") + text)
        last = head
    return "\n\n".join(out)[:limit]


# ------------------------------------------------------------------ a question

def _found(db: Any, ws: Workspace, text: str, about: str) -> list[know.Hit]:
    query = dictionary.expand(dictionary.load(ws.root), text[:1500], None)
    hits = [h for h in know.find(db, query, job="plan", top=40, old=True) if h.id != about]
    out, kinds = [], {}
    for h in hits:
        if kinds.get(h.kind, 0) < 4:
            kinds[h.kind] = kinds.get(h.kind, 0) + 1
            out.append(h)
    return out[:SOURCES]


def _source(n: int, h: know.Hit, parts: list[tuple[str, str]], want: set[str], limit: int) -> str:
    state = {"replaced": f"OLD, not true any more: {h.why_state.removeprefix('[mark] ')}", "check": f"may be out of date: {h.why_state}", "done": "done"}.get(h.state, "")
    head = f"[{n}] {know.LABEL.get(h.kind, h.kind)}, {', '.join(x for x in (h.date, h.area, h.path, state) if x)}\nTitle: {h.title}"
    text = h.text
    if parts:   # the sections with the most words of the question, in their order
        ranked = sorted(range(len(parts)), key=lambda i: -len(want & set(graph.words(" ".join(parts[i])).lower().split())))
        keep, room = [], limit - len(text)
        for i in ranked:
            if room <= 0:
                break
            keep.append(i)
            room -= len(parts[i][1])
        text = "\n".join([text, *(f"{parts[i][0]}: {parts[i][1]}" if parts[i][0] else parts[i][1] for i in sorted(keep) if parts[i][1] not in text)])
    return f"{head}\n{text[:limit]}"


def answer(ws: Workspace, question: str, call: Call, about: str = "", before: list[dict[str, str]] | None = None, say: Say = lambda text: None) -> dict[str, Any]:
    """{answer, sources: [{id, kind, title, state, date}], enough}. before: the earlier questions of this talk."""
    from mush import inbox
    from mush.flows import prompts
    question = question.strip()
    if not question:
        raise ExplainError("write a question first")
    before = [x for x in before or [] if isinstance(x, dict)][-3:]
    with closing(graph.refresh(ws, say)) as db:
        row = db.execute("SELECT * FROM node WHERE id=?", (about,)).fetchone() if about else None
        topic = know._hit(row) if row else None
        search = " ".join([question, topic.title if topic else "", before[-1].get("question", "") if before else ""])
        hits: list[know.Hit] = []
        for again in (False, True):
            say("searching the graph" if not again else "searching once more")
            for h in _found(db, ws, search, about):
                if h.id not in {x.id for x in hits}:
                    hits.append(h)
            shown = ([topic] if topic else []) + hits
            if topic:
                near = {r[0] for r in db.execute("SELECT dst FROM edge WHERE src=? UNION SELECT src FROM edge WHERE dst=?", (about, about))}
                shown[1:] = sorted(hits, key=lambda h: h.id not in near)
            shown = shown[:SOURCES + 6 * again]
            if not shown:
                return {"answer": "", "sources": [], "enough": False}
            parts = _raw(db, [h.id for h in shown])
            want = {w for w in graph.words(search).lower().split() if len(w) > 2}
            texts = [_source(n, h, parts[h.id], want, WHOLE if topic and n == 1 else TEXT) for n, h in enumerate(shown, 1)]
            sections = [("Question", prompts.block("QUESTION", "", question))]
            if topic:
                sections.append(("The item", "The question is about source [1]."))
            if before:
                sections.append(("Earlier", prompts.block("EARLIER", "", "\n\n".join(f"Q: {x.get('question', '')[:500]}\nA: {x.get('answer', '')[:1500]}" for x in before))))
            sections += [("Sources", prompts.block("SOURCES", "", "\n\n".join(texts))), ("Second try", "yes" if again else "no")]
            say(f"reading {len(shown)} sources")
            body = inbox.ask(ws, "knowledge-ask", "light", call, prompts.build("knowledge-ask", sections, heading="#", config=ws.config), say=say)
            more = str(body.get("search") or "").strip()
            if again or body.get("enough") is not False or not more:
                break
            search = more
    used = [n for n in body.get("sources") or [] if isinstance(n, int) and 0 < n <= len(shown)]
    text = str(body.get("answer") or "").strip()
    if not text:
        raise ExplainError("the model gave no answer; ask again")
    used = list(dict.fromkeys(used))
    return {"answer": text[:8000], "enough": body.get("enough") is not False,
            "sources": [{"n": n, "id": (h := shown[n - 1]).id, "kind": h.kind, "title": h.title, "state": h.state, "date": h.date} for n in used]}


# ------------------------------------------------------------------ summaries

def missing(db: Any, ids: list[str] | None = None) -> list[str]:
    """The long texts without a summary, the newest first."""
    rows = db.execute("SELECT id, extra FROM node WHERE json_extract(extra,'$.digest') IS NOT NULL AND state!='replaced' ORDER BY date DESC").fetchall()
    return [r["id"] for r in rows if not json.loads(r["extra"]).get("summary") and (ids is None or r["id"] in ids)]


def summarize(ws: Workspace, ids: list[str] | None, call: Call, say: Say = lambda text: None, stop: Callable[[], bool] = lambda: False) -> int:
    """Write the summaries that are missing. Each batch is saved, so a stop loses nothing."""
    from mush import inbox
    from mush.flows import prompts
    made, problems = 0, []
    with closing(graph.refresh(ws, say)) as db:
        todo = missing(db, ids)
        for at in range(0, len(todo), BATCH):
            if stop():
                break
            batch = todo[at:at + BATCH]
            say(f"summary {at + 1} of {len(todo)}" if len(todo) > 1 else "writing the summary")
            # Never hold the read transaction during a model call.
            with db:
                db.execute("BEGIN")
                rows = [r for i in batch if (r := db.execute("""SELECT * FROM node WHERE id=? AND state!='replaced'
                                    AND json_extract(extra,'$.digest') IS NOT NULL AND json_extract(extra,'$.summary') IS NULL""", (i,)).fetchone())]
                texts = [f"[{n}] {know.LABEL.get(r['kind'], r['kind'])}, {r['date']}\nTitle: {r['title']}\n{full(db, r['id'], EACH)}" for n, r in enumerate(rows, 1)]
            if not rows:
                continue
            try:
                body = inbox.ask(ws, "knowledge-summary", "light", call, prompts.build("knowledge-summary", [("Texts", prompts.block("TEXTS", "", "\n\n".join(texts)))], heading="#", config=ws.config), say=say)
            except ValueError as error:
                problems.append(str(error)[:200])
                if len(problems) > 1:   # the model does not answer: do not ask for all the others
                    break
                continue
            new = {}
            for x in body.get("summaries") if isinstance(body.get("summaries"), list) else []:
                if isinstance(x, dict) and isinstance(x.get("n"), int) and 0 < x["n"] <= len(rows) and str(x.get("summary") or "").strip():
                    r = rows[x["n"] - 1]
                    new[r["id"]] = {"digest": json.loads(r["extra"])["digest"], "text": " ".join(str(x["summary"]).split())[:900]}
            if not new:
                continue
            # The document may have changed, been retired or acquired another summary in the meantime.
            with db:
                db.execute("BEGIN IMMEDIATE")
                accepted = {}
                for id, x in new.items():
                    row = db.execute("""UPDATE node SET text=?, extra=json_set(extra, '$.summary', json('true'))
                                        WHERE id=? AND state!='replaced' AND json_extract(extra,'$.digest')=?
                                        AND json_extract(extra,'$.summary') IS NULL RETURNING title, part""",
                                     (x["text"], id, x["digest"])).fetchone()
                    if row:
                        db.execute("INSERT INTO find VALUES (?,?,?,?,?,?)",
                                   (id, row["part"], "", "", graph.words(row["title"]), graph.words(x["text"])))
                        accepted[id] = x
                if accepted:
                    _save(ws, graph.SUMMARIES, accepted)
                    graph.changed(db)
                    made += len(accepted)
    if problems and not made:
        raise ExplainError(problems[0])
    return made


def _save(ws: Workspace, name: str, new: dict[str, Any]) -> None:
    if new:
        with _lock:
            history._write(ws.state / name, {**history._read(ws.state / name), **new})


# ------------------------------------------------------------------ the steps of a flow

def _code(ws: Workspace, boxes: list[dict[str, Any]]) -> dict[str, str]:
    """The source of each function, as the team has it now."""
    out: dict[str, str] = {}
    for box in boxes:
        repo, _, path = box["file"].partition("/")
        ref = graph.ref_of(ws, repo, ws.repos()[repo])[0]
        lines = graph._git(ws.repos()[repo], "show", f"{ref}:{path}").decode("utf-8", "replace").splitlines()[box["line"] - 1:box["end"]]
        out[box["id"]] = "\n".join(lines[:LINES] + (["[cut]"] if len(lines) > LINES else []))
    return out


def known_steps(ws: Workspace, code: flowmap.Code, made: dict[str, Any]) -> dict[str, dict[str, str]]:
    """What was written about the boxes of this flow and is still about the same code."""
    saved = history._read(ws.state / STEPS)
    return {n["id"]: x for n in made["nodes"] if (x := saved.get(n["id"])) and x.get("sig") == _sig(code, n["id"])}


def _sig(code: flowmap.Code, id: str) -> str:
    s = code.symbol(id) or {}
    return hashlib.sha256(json.dumps([s.get("sig"), s.get("doc"), s.get("end", 0) - s.get("line", 0), s.get("calls")]).encode()).hexdigest()[:12]


def steps(ws: Workspace, code: flowmap.Code, made: dict[str, Any], call: Call, say: Say = lambda text: None) -> dict[str, dict[str, str]]:
    from mush import inbox
    from mush.flows import prompts
    have = known_steps(ws, code, made)
    boxes = [n for n in made["nodes"] if n["kind"] == "code"][:BOXES]
    todo = [b for b in boxes if b["id"] not in have]
    if not todo:
        return have
    say(f"reading the code of {len(todo)} steps")
    source = _code(ws, todo)
    number = {b["id"]: n for n, b in enumerate(boxes, 1)}
    after: dict[str, list[str]] = {}
    for e in made["edges"]:
        if e["a"] in number and e["b"] in number:
            after.setdefault(e["a"], []).append(f"[{number[e['b']]}]")
    texts = [f"[{number[b['id']]}] {b['name']}{b['sig']} in {b['file']}\nCalls: {', '.join(after.get(b['id'], [])) or 'no other step'}\n```\n{source[b['id']]}\n```" for b in todo]
    say(f"explaining {len(todo)} steps")
    body = inbox.ask(ws, "code-explain", "light", call, prompts.build("code-explain", [("Start", made["start"]), ("Steps", prompts.block("STEPS", "", "\n\n".join(texts)))], heading="#", config=ws.config), say=say)
    new = {}
    for x in body.get("steps") if isinstance(body.get("steps"), list) else []:
        box = next((b for b in todo if isinstance(x, dict) and number[b["id"]] == x.get("n")), None)
        if box and str(x.get("say") or "").strip():
            new[box["id"]] = {"sig": _sig(code, box["id"]), **{k: " ".join(str(x.get(k) or "").split())[:limit] for k, limit in (("say", 400), ("formula", 160), ("takes", 120), ("gives", 120))}}
    if not new:
        raise ExplainError("the model explained no step; try again")
    _save(ws, STEPS, new)
    return {**have, **new}
