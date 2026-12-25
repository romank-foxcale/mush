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
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from mush import dictionary, graph, know, memory, napkin, notes, recall, team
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
        if not isinstance(q.get("q"), str) or not isinstance(q.get("expect"), list) or not q["expect"]:
            raise ValueError(f"{path}:{n}: a question needs \"q\" (text) and \"expect\" (a list of item ids)")
        q.setdefault("areas", [])
        out.append(q)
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


def run(ws: Workspace, questions: list[dict[str, Any]]) -> dict[str, Any]:
    the_team = team.Team(ws.config.data)
    all_notes = notes.load(ws)
    all_items = items(ws)
    known = {i.id for i in all_items}
    index = Index(all_items)
    words = dictionary.load(ws.root)
    budget = recall.settings(ws.config.data)[1]
    rows = []
    db = graph.refresh(ws)
    budgets = know.settings(ws.config.data)["budgets"]
    for q in questions:
        unknown = [e for e in q["expect"] if not any(_same(e, k) for k in known)]
        base = current(ws, the_team, all_notes, q["areas"])
        hist = base + "\n" + memory.history(ws.root, set(q["areas"]))
        query = dictionary.expand(words, q["q"], set(q["areas"]) or None)
        found = index.search(query, TOP)
        got = recalled(ws, the_team, all_notes, q["areas"], query, budget)
        job = q.get("job") if q.get("job") in know.JOBS else "plan"
        more, hits = know.pack(db, query, job=job, budget=budgets[job], areas=set(q["areas"]))
        graph_hit = any(_present(e, got) for e in q["expect"]) or any(_same(h.id, e) for h in hits for e in q["expect"])
        bm25_text = "\n".join(f"- {i.line}" for i in found)
        rank = next((n for n, i in enumerate(found, 1) if any(_same(i.id, e) for e in q["expect"])), None)
        rows.append({
            "q": q["q"], "areas": q["areas"], "expect": q["expect"], "unknown": unknown,
            "all": {"hit": any(_present(e, base) for e in q["expect"]), "tokens": tokens(base)},
            "history": {"hit": any(_present(e, hist) for e in q["expect"]), "tokens": tokens(hist)},
            "recall": {"hit": any(_present(e, got) for e in q["expect"]), "tokens": tokens(got)},
            "graph": {"hit": graph_hit, "tokens": tokens(got) + tokens(more)},
            "bm25@5": {"hit": rank is not None, "rank": rank, "tokens": tokens(bm25_text), "got": [i.id for i in found]},
        })
    db.close()
    total = {m: {"hit": sum(r[m]["hit"] for r in rows), "tokens_mean": round(sum(r[m]["tokens"] for r in rows) / max(len(rows), 1))}
             for m in METHODS}
    return {"when": time.strftime("%Y-%m-%dT%H:%M:%S"), "questions": len(rows), "items": len(all_items),
            "total": total, "rows": rows}


def report(result: dict[str, Any]) -> list[str]:
    n = result["questions"]
    lines = [f"{n} questions, {result['items']} memory items", "",
             f"{'method':9} {'found':>9} {'tokens/prompt':>14}"]
    for m in METHODS:
        t = result["total"][m]
        lines.append(f"{m:9} {t['hit']:>4}/{n:<4} {t['tokens_mean']:>14}")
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
    target.write_text(json.dumps(result, indent=1, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")
    return target
