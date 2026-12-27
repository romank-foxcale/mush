"""Recall: which memory a node's prompt gets ([memory] recall, default "search").

| Mode   | Rules of the areas | Decisions and debts, notes of other areas | Lessons (napkin)        |
|--------|--------------------|-------------------------------------------|-------------------------|
| search | all                | the best by BM25, within budget           | the best, within budget |
| all    | all                | the decisions and debts of the areas      | all                     |

A rule is a constraint, so it is never left out. The rest is searched with the task (and the chat brief) as the query,
plus the meanings of its dictionary words; only items that match go in, best first, until `[memory] budget` tokens
(default 300, estimated as characters / 4). The search is SQLite FTS5 (BM25, porter stemming), built in memory per
prompt: a workspace has hundreds of facts, not millions.

Each recall writes one line to `.mush/memory/use.jsonl` (local): the run, the node and the ids it gave, so the memory
lint finds facts no prompt used.
"""

from __future__ import annotations

import json
import re
import sqlite3
import time
from collections import deque
from collections.abc import Iterator
from contextlib import closing
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any

MODES = ("search", "all")
# common English words: they match every fact, so they only add noise to the ranking
STOP = set("""a an and are as at be been but by can could did do does for from had has have he her his how i if in into
is it its me my no not of on or our she so than that the their them then there these they this those to too us was we
were what when where which who why will with would you your am also any all each just only own same some such very
should must may might shall about after again before being below between both during few further here more most off
once other out over under until up while""".split())
BUDGET = 300
USE_LOG = Path(".mush") / "memory" / "use.jsonl"


@dataclass
class Item:
    id: str        # a note path, or napkin:<id>
    text: str      # what the index searches
    line: str      # what the prompt gets


def tokens(text: str) -> int:
    return (len(text) + 3) // 4


def settings(config_data: dict[str, Any]) -> tuple[str, int]:
    table = config_data.get("memory", {})
    table = table if isinstance(table, dict) else {}
    mode = table.get("recall", "search")
    budget = table.get("budget", BUDGET)
    return (mode if mode in MODES else "search",
            budget if isinstance(budget, int) and not isinstance(budget, bool) and budget > 0 else BUDGET)


def problems(config_data: dict[str, Any]) -> list[tuple[str, str]]:
    """(where, message) for a bad [memory] table."""
    table = config_data.get("memory")
    if table is None or not isinstance(table, dict):
        return []
    out = []
    if "recall" in table and table["recall"] not in MODES:
        out.append(("memory.recall", f"one of {', '.join(MODES)}"))
    if "graph" in table and not isinstance(table["graph"], bool):
        out.append(("memory.graph", "true or false"))
    if "update" in table and table["update"] not in ("auto", "ask", "off"):
        out.append(("memory.update", "one of auto, ask, off"))
    for key in ("budget", "lint_every", "lint_min", "graph_budget"):
        if key in table and not (isinstance(table[key], int) and not isinstance(table[key], bool) and table[key] > 0):
            out.append((f"memory.{key}", "a whole number above 0"))
    return out


class Index:
    """BM25 over items (SQLite FTS5)."""

    def __init__(self, items: list[Item]):
        self.items = {i.id: i for i in items}
        self.db = sqlite3.connect(":memory:")
        self.db.execute("CREATE VIRTUAL TABLE m USING fts5(id UNINDEXED, text, tokenize='porter unicode61')")
        self.db.executemany("INSERT INTO m VALUES (?, ?)", ((i.id, i.text) for i in items))

    def search(self, query: str, top: int | None = None) -> list[Item]:
        words = {w.lower() for w in re.findall(r"\w{2,}", query)} - STOP
        if not words:
            return []
        match = " OR ".join(f'"{w}"' for w in sorted(words))
        sql = "SELECT id FROM m WHERE m MATCH ? ORDER BY bm25(m)" + (" LIMIT ?" if top else "")
        rows = self.db.execute(sql, (match, top) if top else (match,)).fetchall()
        return [self.items[r[0]] for r in rows]


def within(found: list[Item], budget: int) -> list[Item]:
    out, used = [], 0
    for item in found:
        cost = tokens(item.line) + 1
        if used + cost > budget:
            continue   # a long item is skipped; a shorter, lower one may still fit
        out.append(item)
        used += cost
    return out


def note_item(note) -> Item:
    summary = str(note.get("summary") or "")
    return Item(note.path, f"{summary}\n{note.body}", summary)


def lesson_item(lesson) -> Item:
    return Item(f"napkin:{lesson.id}", lesson.text, f"- [{lesson.id}] {lesson.text}")


def pick(rules: list, others: list, lessons: list, query: str, budget: int) -> tuple[list, list]:
    """(notes, lessons) for a prompt: every rule in `rules` (those of the task's areas), then the notes in `others`
    (decisions and debts of the areas, and any note of another area: a task may name no area or the wrong one) and
    the lessons that match the query, best first, within the budget together."""
    candidates = [note_item(n) for n in others] + [lesson_item(x) for x in lessons]
    chosen = set()
    if candidates:
        index = Index(candidates)
        with closing(index.db):
            chosen = {i.id for i in within(index.search(query), budget)}
    picked = [*rules, *(n for n in others if n.path in chosen)]
    picked.sort(key=lambda n: (n.area is not None, n.area or "", n.get("kind") != "rule", n.path))
    return picked, [x for x in lessons if f"napkin:{x.id}" in chosen]


def split(all_notes: list, scoped: list) -> tuple[list, list]:
    """(the rules of the scope, every other active note) of a prompt."""
    rules = [n for n in scoped if n.get("kind") == "rule"]
    taken = {n.path for n in rules}
    others = [n for n in all_notes if n.path not in taken and n.get("status") == "active"
              and n.get("kind") in ("rule", "decision", "debt", "company")]
    return rules, others


def record(root: Path, run_id: str, node: str, ids: list[str]) -> None:
    """One line of the use log; never raises (a prompt must not fail on it)."""
    try:
        path = root / USE_LOG
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8", newline="\n") as out:
            out.write(json.dumps({"when": time.strftime("%Y-%m-%dT%H:%M:%S"), "run": run_id, "node": node,
                                  "ids": ids}, ensure_ascii=False) + "\n")
    except OSError:
        pass


def usage_lines(root: Path) -> Iterator[dict[str, Any]]:
    """Read one line at a time. Ignore incomplete writes and damaged records."""
    try:
        with (root / USE_LOG).open(encoding="utf-8", errors="replace") as lines:
            for raw in lines:
                try:
                    line = json.loads(raw)
                except ValueError:
                    continue
                if isinstance(line, dict) and isinstance(line.get("ids"), list) and all(isinstance(i, str) for i in line["ids"]):
                    yield line
    except OSError:
        return


def recent(root: Path, item: str) -> list[dict[str, str]]:
    found = deque(maxlen=10)
    for line in usage_lines(root):
        if item in line["ids"]:
            found.append({key: line.get(key, "") for key in ("run", "node", "when")})
    return list(reversed(found))


@lru_cache(maxsize=1)
def _counts(root: Path, stamp: tuple) -> dict[str, dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {}
    for line in usage_lines(root):
        for item in line["ids"]:
            entry = out.setdefault(item, {"count": 0, "last": ""})
            entry["count"] += 1
            entry["last"] = max(entry["last"], str(line.get("when", "")))
    return out


def uses(root: Path) -> dict[str, dict[str, Any]]:
    """Reuse only the last log's counts. Neither the raw log nor caller mutations are retained."""
    try:
        st = (root / USE_LOG).stat()
    except OSError:
        return {}
    counts = _counts(root, (st.st_ino, st.st_size, st.st_mtime_ns, st.st_ctime_ns))
    return {k: v.copy() for k, v in counts.items()}
