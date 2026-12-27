"""`mush memory eval`: how well the memory gives an agent the fact it needs, and at what prompt size.

A question set is a JSONL file, one question per line:

    {"q": "can I put a slash in a trail name?", "areas": ["ai"], "expect": ["notes/trail-names-no-slash.md"]}

`expect` names memory items: a note path (`notes/<name>.md`), a lesson (`napkin:<id>`) or a plan path
(`plans/active/<name>.md`). A question passes a method when one expected item is in what that method gives.

The methods:

| Method   | What the agent gets                                                                    |
|----------|----------------------------------------------------------------------------------------|
| all      | `[memory] recall = "all"`: the active rules, decisions and debts of the areas and the whole napkin |
| history  | `all` plus the history source (plans, memory log, archive index of the areas)          |
| bm25@5   | the summary lines of the 5 best items by BM25 (SQLite FTS5) over note summaries and bodies, lessons, and plan titles and goals; the query gets the meanings of its dictionary words |

| graph    | `recall` plus what the knowledge graph adds for the job (`mush.know`): what a run gets now. A question may name its `job` (plan, write, debug, review, pr) |
| recall   | what a node gets by default (`mush.recall`, recall = "search"): every rule of the areas, and the decisions, debts and lessons that match, within the budget |

Tokens are an estimate: characters / 4. The result goes to `.mush/eval/memory-<time>.json`.
"""

from __future__ import annotations

import json
import re
import time
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from mush import agents, context, dictionary, graph, know, memory, napkin, notes, recall, team
from mush import eval_metrics as metrics
from mush.workspace import Workspace

DEFAULT_FILE = Path(".mush") / "eval" / "memory.jsonl"
TOP = 5
METHODS = ("all", "history", "bm25@5", "recall", "graph")


@dataclass
class Item:
    id: str        # notes/<name>.md, napkin:<id> or plans/<folder>/<name>.md
    text: str      # what the index searches
    line: str      # what the agent reads when it gets this item: one summary line, as today's memory gives


def tokens(text: str) -> int:
    return (len(text) + 3) // 4


def load_questions(path: Path) -> list[dict[str, Any]]:
    out = []
    for n, raw in enumerate(path.read_text(encoding="utf-8-sig").splitlines(), 1):
        if not raw.strip() or raw.lstrip().startswith("#"):
            continue
        try:
            q = json.loads(raw)
        except ValueError as e:
            raise ValueError(f"{path}:{n}: not JSON: {e}") from e
        try:
            out.append(metrics.question(q))
        except ValueError as e:
            raise ValueError(f"{path}:{n}: {e}") from e
    return out


def items(ws: Workspace) -> list[Item]:
    """Every memory item an agent could get: each note (any kind, active), each lesson, each plan."""
    out = []
    for note in notes.load(ws):
        if note.get("status", "active") != "active":
            continue
        summary = str(note.get("summary") or "")
        out.append(Item(note.path, f"{summary}\n{note.body}", f"{summary} ({note.path})"))
    for lesson in napkin.load(ws):
        out.append(Item(f"napkin:{lesson.id}", lesson.text, f"[{lesson.id}] {lesson.text}"))
    for folder in ("active", "completed"):
        for f in sorted((ws.root / "plans" / folder).glob("*.md")):
            text = f.read_text(encoding="utf-8", errors="replace")
            title = next((ln.lstrip("# ").strip() for ln in text.splitlines() if ln.startswith("#")), f.stem)
            goal = re.search(r"^## Goal\s*\n+(.+?)(?:\n\n|\Z)", text, re.M | re.S)
            head = title + (f" — {goal.group(1).strip()[:300]}" if goal else "")
            out.append(Item(f"plans/{folder}/{f.name}", head, f"plan {head} (plans/{folder}/{f.name})"))
    return out


def _same(a: str, b: str) -> bool:
    """One note in `notes/` or `memory/`: a question set made before the migration still works."""
    strip = lambda p: p.split("/", 1)[1] if p.startswith(("notes/", "memory/")) else p
    return strip(a) == strip(b)


def _present(item_id: str, text: str) -> bool:
    if item_id.startswith("napkin:"):
        return f"[{item_id.split(':', 1)[1]}]" in text
    if item_id.startswith(("notes/", "memory/")):
        rest = item_id.split("/", 1)[1]
        return f"notes/{rest}" in text or f"memory/{rest}" in text
    return item_id in text


def recalled(ws: Workspace, the_team: team.Team, all_notes: list, areas: list[str], query: str, budget: int) -> str:
    """What a node gets with recall = "search" (the engine's `recalled`)."""
    scoped = notes.rules_for(the_team, all_notes, set(areas) or {None}, notes.PROMPT_KINDS)
    chosen, lessons = recall.pick(*recall.split(all_notes, scoped), napkin.load(ws), query, budget)
    return notes.render(chosen, the_team) + "\n" + (napkin.render(lessons) or "None that match this task.")


def current(ws: Workspace, the_team: team.Team, all_notes: list, areas: list[str]) -> str:
    rules = notes.render(notes.rules_for(the_team, all_notes, set(areas) or {None}, notes.PROMPT_KINDS), the_team)
    return rules + "\n" + (napkin.render(napkin.load(ws)) or "None yet.")


Index = recall.Index   # the same search the engine uses


def _stages(ws, db, q, query, the_team, all_notes, budget):
    """Offline call fixture, using production retrieval, skill expansion and style. No model dispatch."""
    from mush.config import Config
    from mush.flows import prompts

    areas, files = set(q["areas"]), q["files"]
    if files:
        pairs = [(f.partition("/")[0] if ws.hub else None, f.partition("/")[2]) for f in files]
        scoped = notes.rules_for_files(the_team, all_notes, pairs, notes.PROMPT_KINDS)
    else:
        scoped = notes.rules_for(the_team, all_notes, areas or {None}, notes.PROMPT_KINDS)
    from mush.intelligence import policy
    from mush.intelligence import planner
    options = policy(ws.root)
    if options.get("retrieval"):
        states = dict(db.execute("SELECT * FROM dispositions"))
        scoped = [n for n in scoped if n.get("kind")=="rule" or states.get(n.path,"active") in ("active","check")]
    rules, others = recall.split(scoped if options.get("retrieval") else all_notes, scoped)
    lessons = napkin.load(ws)
    if options.get("retrieval"):
        lessons = [x for x in lessons if states.get("napkin:"+x.id, "active") in ("active", "check")]
        from mush.intelligence.retrieval import filter_memory
        others, lessons = filter_memory(query, others, lessons)
    chosen, picked = recall.pick(rules, others, lessons, query, budget)
    if recall.settings(ws.config.data)[0] == "all":
        chosen, picked = scoped, lessons
    picked = sorted(picked, key=lambda x: (x.seen, x.last), reverse=True)
    note_ids = [n.path for n in chosen]
    lesson_ids = [f"napkin:{x.id}" for x in picked]
    groups = [("Rules", notes.render(chosen, the_team).rstrip(), note_ids),
              ("Lessons (the napkin)", napkin.render(picked) or "None that match this task.", lesson_ids)]
    settings = know.settings(ws.config.data)
    kwargs = dict(job=q["job"], files=files, areas=areas)
    if options.get("retrieval"):
        kwargs["pilot"] = options
    slots = {}
    candidates = [h.id for h in know.find(db, query, **kwargs)] if settings["on"] else []
    # Candidate order starts with the graph's unbudgeted ranking, then recall-only candidates.
    candidates.extend(n.path for n in rules)
    if recall.settings(ws.config.data)[0] == "all":
        candidates.extend(note_ids + lesson_ids)
    index = Index([recall.note_item(n) for n in others] + [recall.lesson_item(x) for x in lessons])
    with closing(index.db):
        candidates.extend(i.id for i in index.search(query))
    if settings["on"]:
        more, hits = know.pack(db, query, budget=settings["budgets"][q["job"]], skip=set(note_ids + lesson_ids), **kwargs)
        if more:
            groups.append((context.KNOWN_TITLE, more, [h.id for h in hits]))
            if options.get("context"):
                import secrets
                slots["[[evidence-" + secrets.token_hex(16) + "]]"] = planner.evidence(more, hits)
    sections = [("Task", q["q"]), *((title, body) for title, body, _ in groups)]
    if files:
        sections.append(("Changed files", "\n".join(files)))
    role = {"plan": "draft", "debug": "investigate", "write": "write", "review": "check", "pr": "draft"}[q["job"]]
    model = {"api": "openai"} if q["access"] == "text" else {"cli": "claude"}
    config = Config(ws.config.path, {"models": {"eval": {**model, "model": "offline"}}})
    if slots:
        sections = [(t, next(iter(slots)) if t == context.KNOWN_TITLE else b) for t,b in sections]
    if options.get("context"):
        import secrets
        for title, candidates_for_slot in [
                ("Rules",planner.note_candidates(chosen,the_team)),
                ("Lessons (the napkin)",[planner.Candidate("napkin:"+x.id,napkin.render([x]),"lesson",.015) for x in picked])]:
            if candidates_for_slot:
                token = "[[context-"+secrets.token_hex(16)+"]]"
                slots[token] = candidates_for_slot
                sections = [(t,token if t==title else b) for t,b in sections]
    prompt = prompts.build(role, sections, config=config)
    req = agents.Request(prompt, access=agents.Access(q["access"]))
    if options.get("context"):
        _, final, _ = planner.prepare(config, "eval", req, role, q["q"], files, options, slots)
    else:
        expanded, _ = agents.with_skills(config, "eval", req)
        final = agents.styled(config, expanded).prompt
    # Only count evidence in the rendered source sections. A filename in the user's question is not a hit.
    present = []
    task = f"## Task\n\n{q['q'].rstrip()}\n"
    _, _, tail = final.partition(task)
    for title, body, ids in groups:
        if not ids:
            continue
        _, heading, rest = tail.partition(f"## {title}\n\n")
        if not heading:
            continue
        section, _, _ = rest.partition("\n## ")
        tail = rest
        if section.rstrip() == body.rstrip() or section.startswith(body.rstrip() + "\n"):
            present.append((body, ids))
            continue
        # When a section is clipped, credit individual complete source bullets that survived.
        bullets = [line for line in body.splitlines() if line.startswith("- ")]
        if len(bullets) == len(ids):
            positions = {line: key for line, key in zip(bullets, ids)}
            present.extend((line, [positions[line]]) for line in section.splitlines() if line in positions)
    selected = metrics.score(q, [i for _, _, ids in groups for i in ids], "\n".join(b for _, b, _ in groups))
    rendered = metrics.score(q, [i for _, ids in present for i in ids], "\n".join(b for b, _ in present))
    rendered["bytes"] = len(final.encode())
    rendered["tokens_estimated"] = tokens(final)
    return {"candidates": metrics.score(q, candidates), "selected": selected, "rendered": rendered}


def run(ws: Workspace, questions: list[dict[str, Any]]) -> dict[str, Any]:
    questions = [metrics.question(q) for q in questions]
    all_items = items(ws)
    index = Index(all_items)
    with closing(index.db), closing(graph.refresh(ws)) as db:
        db.execute("BEGIN")
        return _run(ws, db, questions, all_items, index)


def _run(ws, db, questions, all_items, index):
    the_team = team.Team(ws.config.data)
    all_notes = notes.load(ws)
    known = {i.id for i in all_items}
    words = dictionary.load(ws.root)
    budget = recall.settings(ws.config.data)[1]
    rows = []
    budgets = know.settings(ws.config.data)["budgets"]
    for q in questions:
        unknown = [e for e in q["expect"] if not any(_same(e, k) for k in known)
                   and not db.execute("SELECT 1 FROM node WHERE id=?", (e,)).fetchone()]
        base = current(ws, the_team, all_notes, q["areas"])
        hist = base + "\n" + memory.history(ws.root, set(q["areas"]))
        query = dictionary.expand(words, "\n".join([q["q"], *q["files"]]), set(q["areas"]) or None)
        found = index.search(query, TOP)
        got = recalled(ws, the_team, all_notes, q["areas"], query, budget)
        job = q.get("job") if q.get("job") in know.JOBS else "plan"
        more, hits = know.pack(db, query, job=job, budget=budgets[job], areas=set(q["areas"]))
        graph_hit = any(_present(e, got) for e in q["expect"]) or any(_same(h.id, e) for h in hits for e in q["expect"])
        bm25_text = "\n".join(f"- {i.line}" for i in found)
        rank = next((n for n, i in enumerate(found, 1) if any(_same(i.id, e) for e in q["expect"])), None)
        rows.append({
            "id": q.get("id", metrics.digest(q)[:16]), "job": job, "language": q["language"], "access": q["access"],
            "stages": _stages(ws, db, q, query, the_team, all_notes, budget),
            "q": q["q"], "areas": q["areas"], "expect": q["expect"], "unknown": unknown,
            "all": {"hit": any(_present(e, base) for e in q["expect"]), "tokens": tokens(base)},
            "history": {"hit": any(_present(e, hist) for e in q["expect"]), "tokens": tokens(hist)},
            "recall": {"hit": any(_present(e, got) for e in q["expect"]), "tokens": tokens(got)},
            "graph": {"hit": graph_hit, "tokens": tokens(got) + tokens(more)},
            "bm25@5": {"hit": rank is not None, "rank": rank, "tokens": tokens(bm25_text), "got": [i.id for i in found]},
        })
    total = {m: {"hit": sum(r[m]["hit"] for r in rows), "tokens_mean": round(sum(r[m]["tokens"] for r in rows) / max(len(rows), 1))}
             for m in METHODS}
    return {"when": time.strftime("%Y-%m-%dT%H:%M:%S"), "questions": len(rows), "items": len(all_items),
            "total": total, "rows": rows, "stages": metrics.aggregate(rows),
            "schema": 2, "fixture": metrics.digest(questions), "tools": metrics.tools()}


def report(result: dict[str, Any]) -> list[str]:
    n = result["questions"]
    lines = [f"{n} questions, {result['items']} memory items", "",
             f"{'method':9} {'found':>9} {'tokens/prompt':>14}"]
    for m in METHODS:
        t = result["total"][m]
        lines.append(f"{m:9} {t['hit']:>4}/{n:<4} {t['tokens_mean']:>14}")
    if "stages" in result:
        lines += ["", "Stage        Coverage  Recall@5   MRR   Forbidden cases   False positive"]
        for name, stage in result["stages"].items():
            def fmt(key):
                return f"{stage[key]:.1%}" if stage[key] is not None else "n/a"
            lines.append(f"{name:12} {fmt('coverage'):>7} {fmt('recall@5'):>9} {fmt('mrr'):>7}"
                         f" {stage['forbidden_cases']:>11} {fmt('false_positive'):>17}")
    lines.append("")
    for r in result["rows"]:
        marks = " ".join(("+" if r[m]["hit"] else "-") for m in METHODS)
        extra = f"  (unknown ids: {', '.join(r['unknown'])})" if r["unknown"] else ""
        lines.append(f"{marks}  {r['q'][:90]}{extra}")
    lines.append("")
    lines.append(f"Columns: {' '.join(METHODS)}; + found, - missed.")
    return lines


def save(ws: Workspace, result: dict[str, Any]) -> Path:
    target = ws.root / ".mush" / "eval" / f"memory-{result['when'].replace(':', '').replace('-', '')}.json"
    target.parent.mkdir(parents=True, exist_ok=True)
    # Persist scores and linkable identifiers, never private question bodies, constraints or raw paths.
    safe = []
    for row in result["rows"]:
        stages = {name: {**score, "ids": [metrics.digest(x) for x in score["ids"]],
                         "forbidden_hits": [metrics.digest(x) for x in score["forbidden_hits"]]}
                  for name, score in row["stages"].items()}
        safe.append({"id": metrics.digest(row["id"]), "job": row["job"], "access": row["access"],
                     "language": row["language"] if row["language"] in ("en", "ja", "mixed") else "other",
                     "stages": stages, **{m: {k: v for k, v in row[m].items() if k != "got"} for m in METHODS}})
    target.write_text(json.dumps({**result, "rows": safe}, indent=1, ensure_ascii=False) + "\n",
                      encoding="utf-8", newline="\n")
    return target
