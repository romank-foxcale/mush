"""What mush knows about a piece of work: the search over the knowledge graph (mush.graph), for agents and people.

`find` starts from the words of the work, the files it touches, its task and its areas. It ranks by BM25, adds what one
link away from the best hits says (a decision about a file that the diff changes, the newer fact that replaced an old
one), and weighs by the job:

| Job    | Gets first                                                              |
|--------|-------------------------------------------------------------------------|
| plan   | decisions, earlier plans and tasks, facts, open problems, documents     |
| write  | the code around it, decisions, facts, documents                         |
| debug  | code, earlier problems and runs, workarounds, recent topics             |
| review | decisions, open problems, documents, who uses the changed code          |
| pr     | the task, its decisions, earlier PRs                                    |

`pack` renders the best hits within a budget of tokens. Finished work, messages and meetings are history (`history`): they
rank below what is true now and say so. A message or a PR whose facts were all replaced is left out (`_outdated`).
Knowledge that was replaced is never in it; an item that may be
out of date carries "to check" and the reason. `mush know "<question>"` prints the same for a person or a terminal agent.
"""

from __future__ import annotations

import json
import re
import sqlite3
from contextlib import closing
from dataclasses import dataclass, field
from itertools import islice
from typing import Any

from mush import dictionary, graph, recall
from mush.workspace import Workspace

JOBS = ("plan", "write", "debug", "review", "pr")
WEIGHT = {   # how much a kind counts for a job; 1 when it is not named
    "plan": {"decision": 1.5, "fact": 1.4, "plan": 1.1, "task": 1.0, "debt": 1.3, "issue": 1.2, "code": .45, "api": .5, "run": .6, "topic": .8,
             "pr": .7, "talk": .6, "meeting": .8},
    "write": {"decision": 1.4, "fact": 1.3, "debt": 1.3, "code": .8, "api": .9, "plan": .7, "task": .7, "run": .5, "topic": .7,
              "pr": .6, "talk": .6, "meeting": .6},
    "debug": {"debt": 1.4, "issue": 1.5, "decision": 1.2, "code": .8, "run": .7, "plan": .6, "topic": .9,
              "pr": .9, "talk": .8, "meeting": .6},
    "review": {"decision": 1.6, "fact": 1.4, "debt": 1.5, "issue": 1.4, "code": .5, "plan": .6, "task": .6, "run": .5, "topic": .7,
               "pr": .6, "talk": .9, "meeting": .6},
    "pr": {"decision": 1.4, "pr": 1.0, "task": 1.3, "code": .3, "run": .8, "topic": .7,
           "talk": .6, "meeting": .6}}
SPREAD = {"replaces": .9, "evidence": .5, "about": .45, "changed": .3, "comes from": .5, "names": .25, "related": .3, "uses": .25,
          "serves": .5, "calls": .4, "describes": .4, "has PR": .4, "has run": .2, "fixed by": .4, "wrote": .4, "said in": .3, "similar": .15}
BUDGETS = {"plan": 900, "write": 700, "debug": 700, "review": 700, "pr": 300}
ROLE_JOB = {**{r: "plan" for r in ("planner", "propose", "draft", "assess", "critique", "sceptic", "goals")},
            **{r: "write" for r in ("write", "test-first", "free")}, "investigate": "debug",
            **{r: "review" for r in ("check", "review", "security")}}
FLOW_JOB = {"plan": "plan", "build": "write", "do": "write", "fix": "debug", "review": "review"}
SMALL = 400   # below this many entries BM25 has no rare words to go by: the number of matching words counts too
LABEL = {"fact": "fact", "doc": "document", "pr": "PR", "api": "API", "talk": "PR comment", "meeting": "meeting"}
SNIPPET = 320
PAST = .6             # what a hit from history counts, next to what is true now
PROBLEM_DOC = {"debt": "debt", "hacks": "debt"}   # docs/debt/x.md says what is wrong: it counts like a debt


@dataclass
class Hit:
    id: str
    kind: str
    title: str
    text: str
    state: str
    why_state: str
    area: str
    date: str
    source: str
    path: str
    extra: dict[str, Any]
    score: float = 0.0
    head: str = ""
    snippet: str = ""
    why: list[str] = field(default_factory=list)

    @property
    def where(self) -> str:
        return self.path or self.source or self.id


def job_of(role: str, flow: str) -> str:
    """The job of a prompt. A role that the person made gets the job of its flow; a judge reads what the others found."""
    from mush.flows import prompts
    if role in ROLE_JOB:
        return ROLE_JOB[role]
    return "" if role.endswith("judge") or (prompts.ROLES / f"{role}.md").is_file() else FLOW_JOB.get(flow, "")


def settings(data: dict[str, Any]) -> dict[str, Any]:
    """`[memory] graph = false` turns the pack off; `graph_budget = 700` sets one budget for every job."""
    table = data.get("memory") if isinstance(data.get("memory"), dict) else {}
    budget = table.get("graph_budget")
    fixed = budget if isinstance(budget, int) and not isinstance(budget, bool) and budget > 0 else 0
    return {"on": table.get("graph") is not False, "budgets": {j: fixed or b for j, b in BUDGETS.items()}}


def _query(text: str) -> str:
    seen = dict.fromkeys(w.lower() for w in re.findall(r"\w{2,}", graph.words(text)))
    useful = (w for w in seen if w not in recall.STOP and not w.isdigit() and w.strip("_"))
    return " OR ".join(f'"{w}"' for w in islice(useful, 160))


def _hit(row: sqlite3.Row) -> Hit:
    return Hit(row["id"], row["kind"], row["title"], row["text"], row["state"], row["why"], row["area"], row["date"], row["source"],
               row["path"], json.loads(row["extra"]))


def history(h: Hit) -> bool:
    """It says what was true or wanted on its day, not what is true now."""
    return h.state == "done" or h.kind in ("topic", "talk", "meeting", "run", "pr")


def _outdated(db: sqlite3.Connection) -> set[str]:
    """Messages and pull requests that gave facts, when a newer fact replaced every one of them."""
    return {r[0] for r in db.execute("""SELECT e.dst FROM edge e JOIN node f ON f.id=e.src JOIN node s ON s.id=e.dst
        WHERE e.kind='comes from' AND f.kind IN ('fact','decision') AND s.kind IN ('topic','pr') GROUP BY e.dst
        HAVING SUM(f.state!='replaced' OR NOT EXISTS (SELECT 1 FROM edge r WHERE r.kind='replaces' AND r.dst=f.id))=0""")}


def find(db: sqlite3.Connection, text: str, *, job: str = "plan", areas: set[str] | None = None, files: list[str] | None = None,
         skip: set[str] | None = None, top: int = 30, old: bool = False, pilot=None, scoped=False) -> list[Hit]:
    if not old:
        skip = (skip or set()) | _outdated(db)
    if pilot:
        from mush.intelligence.retrieval import fused
        return fused(db, text, find, pilot, files or [], top, job=job, areas=areas, skip=skip, old=old)
    """The best hits, best first. files: `<repo>/<path>` that the work touches. old: also what was replaced."""
    weight, skip, areas = WEIGHT.get(job, {}), skip or set(), areas or set()
    hits: dict[str, Hit] = {}

    def get(id: str) -> Hit | None:
        if id not in hits:
            row = db.execute("SELECT * FROM node WHERE id=?", (id,)).fetchone()
            if row is None:
                return None
            if scoped and (id in skip or row["area"] and row["area"] not in areas
                           or row["state"] not in ("current", "check") and not old):
                return None
            hits[id] = _hit(row)
        return hits[id]

    match = _query(text)
    if match:
        best: dict[str, float] = {}
        extra: dict[str, float] = {}
        # FTS5 can stop the rank scan early. Keep space for decisions and problems even when
        # hundreds of similar files or sections would fill the entire first page.
        limit = max(120, min(top * 4, 600))
        ranked = """SELECT rowid, node, head, raw, -rank AS s FROM find
                    WHERE find MATCH ? AND rank MATCH 'bm25(0,0,0,0,3.0,1.0)'"""
        args = [match]
        if scoped:
            ranked += """ AND EXISTS (SELECT 1 FROM node AS eligible WHERE eligible.id=find.node AND (area='' OR area IN (SELECT value FROM json_each(?)))
                       AND (? OR state IN ('current','check')) AND id NOT IN (SELECT value FROM json_each(?)))"""
            args.extend([json.dumps(sorted(areas)), old, json.dumps(sorted(skip))])
        rows = list(db.execute(ranked + " ORDER BY rank LIMIT ?", (*args, limit)))
        if len(rows) == limit:
            seen = {r["rowid"] for r in rows}
            important = ranked + """ AND node IN (SELECT id FROM node WHERE kind IN
                         ('rule','decision','fact','issue','debt','lesson') AND state!='replaced')
                         ORDER BY rank LIMIT 60"""
            rows.extend(r for r in db.execute(important, args) if r["rowid"] not in seen)
        for r in rows:
            hit = get(r["node"])
            if hit is None or hit.kind == "area":
                continue
            if r["node"] not in best:
                best[r["node"]] = r["s"]
                hit.head, hit.snippet = r["head"], r["raw"]
                hit.why.append("the words match")
            else:
                extra[r["node"]] = min(extra.get(r["node"], 0) + r["s"] * .1, best[r["node"]] * .25)   # more sections match: a little
        if db.execute("SELECT 1 FROM find LIMIT 1 OFFSET ?", (SMALL - 1,)).fetchone() is None:
            want = {w[1:-1][:5] for w in match.split(" OR ")}
            for id in best:
                have = {w[:5] for w in re.findall(r"\w{2,}", graph.words(f"{hits[id].title} {hits[id].text} {hits[id].snippet}").lower())}
                best[id] += 1.5 * len(want & have) / max(len(want), 1)
        for id, score in best.items():
            hits[id].score = score + extra.get(id, 0)
    strongest = max((h.score for h in hits.values()), default=1.0) or 1.0
    for name in files or []:
        hit = get(f"code:{name}")
        if hit is not None:
            hit.score = max(hit.score, strongest * .8)
            hit.why.insert(0, "the work touches it")
    for h in hits.values():
        h.score *= weight.get(PROBLEM_DOC.get(h.path.split("/")[1], h.kind) if h.path.startswith("docs/") else h.kind, 1.0) * \
            (1.35 if h.kind == "doc" and h.path.startswith("docs/") else .85 if h.id.startswith("code:") and h.kind == "doc" else 1.0) * (1.2 if h.area and h.area in areas else 1.0) * \
            (PAST if not old and history(h) else 1.0) * (.55 if h.kind == "code" and h.extra.get("test") else 1.0) * (.8 if h.path.startswith("research/") else 1.0)
    seeds = sorted((h for h in hits.values() if h.score > 0), key=lambda h: -h.score)[:14]
    for seed in [(s.id, s.title, s.score, s.kind) for s in seeds]:
        for r in db.execute("SELECT kind, dst AS other, 0 AS back FROM edge WHERE src=? UNION ALL "
                            "SELECT kind, src, 1 FROM edge WHERE dst=? LIMIT 80", (seed[0], seed[0])).fetchall():
            if r["other"].startswith("area:") or r["kind"] in ("replaces",) and not r["back"]:
                continue
            other = get(r["other"])
            if other is None:
                continue
            gain = seed[2] * SPREAD.get(r["kind"], .2) * weight.get(other.kind, 1.0) * (.4 if seed[3] == "topic" else 1)
            if gain > other.score * .5:
                name = seed[1] if len(seed[1]) < 60 else seed[1][:57] + "…"
                other.why.append({"evidence": f"it is about {name}" if r["back"] else f"{name} relies on it", "uses": f"it uses {name}" if r["back"] else f"{name} uses it",
                                  "replaces": f"it replaced {name}"}.get(r["kind"], f"linked to {name}"))
            other.score = max(other.score, gain) + min(other.score, gain) * .3
    out = [h for h in hits.values() if h.score > 0 and h.id not in skip and h.kind != "area" and (old or h.state != "replaced")]
    out.sort(key=lambda h: (-h.score, h.id))
    return out[:top]


def _clean(text: str) -> str:
    text = re.sub(r"```.*?(?:```|\Z)|<!--.*?-->|!\[[^\]]*\]\([^)]*\)", " ", text, flags=re.S)
    return " ".join(re.sub(r"\[([^\]]+)\]\([^)]*\)|[*`#>|]+|-{3,}|\{#[^}]*\}", lambda m: m[1] or " ", text).split())


def line(h: Hit, symbols: list[sqlite3.Row] | None = None) -> str:
    """One hit for a prompt: what it is, what it says, where it is, and the doubt when there is one."""
    kind = ("OLD, replaced: " if h.state == "replaced" else "history, " if history(h) else "") + LABEL.get(h.kind, h.kind)
    doubt = f" **To check:** {h.why_state}." if h.state == "check" else ""
    when = f", {h.date}" if h.date and h.kind not in ("code", "api") else ""
    if h.kind == "code":
        rows = symbols or []
        text = "; ".join(f"{s['name']}{s['sig']}:{s['line']}" for s in rows)[:SNIPPET]
        body = " ".join(x for x in (h.text if not rows or h.text not in ", ".join(s["name"] for s in rows) else "", text) if x)
        return f"- code `{h.path}`: {body or h.title}"
    said = _clean(h.text)[:SNIPPET]
    more = _clean(h.snippet)[:SNIPPET] if h.head and h.snippet else ""
    if h.kind in ("doc", "plan", "decision") and more and more[:60] not in said:
        said = f"{said[:220]} … {h.head}: {more[:SNIPPET - 60]}" if said else f"{h.head}: {more}"
    return f"- {kind}: {h.title}" + (f" — {said}" if said and said != h.title else "") + f" (`{h.where}`{when}){doubt}"


def _symbols(db: sqlite3.Connection, h: Hit, text: str) -> list[sqlite3.Row]:
    want = {w.lower() for w in re.findall(r"\w{3,}", graph.words(text))} - recall.STOP
    rows = db.execute("SELECT * FROM symbol WHERE file=? ORDER BY line", (h.id,)).fetchall()
    scored = [(len(want & {w.lower() for w in re.findall(r"\w{3,}", graph.words(r["name"] + " " + r["doc"]))}), -n, r) for n, r in enumerate(rows)]
    return [r for s, _, r in sorted(scored, key=lambda x: (-x[0], -x[1]))[:5] if s or len(rows) <= 5]


def pack(db: sqlite3.Connection, text: str, *, job: str, budget: int, **kw: Any) -> tuple[str, list[Hit]]:
    """(the lines, the hits they show) within the budget. A weak hit is left out: an empty pack beats noise."""
    found = find(db, text, job=job, **kw)
    lines, used, spent, kinds = [], [], 0, {}
    floor = found[0].score * .28 if found else 0
    for h in found:
        if h.score < floor:
            break
        if kinds.get(h.kind, 0) >= (3 if h.kind in ("code", "run", "topic", "pr", "talk", "meeting") else 5):
            continue
        entry = line(h, _symbols(db, h, text) if h.kind == "code" else None)
        cost = recall.tokens(entry) + 1
        if spent + cost > budget:
            continue
        lines.append(entry)
        used.append(h)
        spent += cost
        kinds[h.kind] = kinds.get(h.kind, 0) + 1
    return "\n".join(lines), used


def ask(ws: Workspace, question: str, *, job: str = "plan", areas: set[str] | None = None, budget: int = 1200) -> tuple[str, list[Hit]]:
    """`mush know`: refresh the graph, then search it."""
    query = dictionary.expand(dictionary.load(ws.root), question, areas)
    with closing(graph.refresh(ws)) as db:
        from mush.intelligence import policy
        options = policy(ws.root)
        return pack(db, query, job=job, budget=budget, areas=areas, pilot=options if options.get("retrieval") else None)
