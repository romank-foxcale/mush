"""The dictionary: the words the person uses, and the exact terms the agents need (`memory/dictionary.md`).

One Markdown table, one row per word:

    | word | means | area | not |
    |---|---|---|---|
    | zone map | the `zone-map` data set: embeddings per drawing zone | ai | not the UI map |

- A prompt gets a `## Terms` section with only the rows whose word is in the task (never a rewrite of the task).
- A memory search adds the meaning of each matched word to its query, so "zone map" also finds `zone-map`.
- `area` is optional: an empty area matches every task; else the task must be in that area (or have no area).
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

FILE = "dictionary.md"
TEMPLATE = """# Dictionary

The words you use, and the exact terms agents need. mush adds the rows whose word is in a task to the prompt
(a `## Terms` section) and to memory searches. One row per word; `area` and `not` are optional.

| word | means | area | not |
|---|---|---|---|
"""


@dataclass
class Entry:
    word: str
    means: str
    area: str = ""
    not_: str = ""


def location(root: Path) -> Path:
    from mush import notes
    return root / notes.folder_name(root) / FILE


def _cells(line: str) -> list[str]:
    body = line.strip()
    if body.startswith("|"):
        body = body[1:]
    if body.endswith("|") and not body.endswith("\\|"):
        body = body[:-1]
    return [c.replace("\\|", "|").strip() for c in re.split(r"(?<!\\)\|", body)]


def parse(text: str) -> tuple[list[Entry], list[str]]:
    """(entries, problems) of the first table whose header names `word` and `means`."""
    entries: list[Entry] = []
    problems: list[str] = []
    columns: list[str] | None = None
    for n, raw in enumerate(text.splitlines(), 1):
        if not raw.strip().startswith("|"):
            if columns is not None and entries:
                break
            continue
        cells = _cells(raw)
        if columns is None:
            lowered = [c.lower() for c in cells]
            if "word" in lowered and "means" in lowered:
                columns = lowered
            continue
        if all(re.fullmatch(r":?-{3,}:?", c) for c in cells if c):
            continue
        row = dict(zip(columns, cells + [""] * (len(columns) - len(cells))))
        if not row.get("word") or not row.get("means"):
            problems.append(f"line {n}: a row needs a word and its meaning")
            continue
        entries.append(Entry(row["word"], row["means"], row.get("area", ""), row.get("not", "")))
    return entries, problems


def load(root: Path) -> list[Entry]:
    path = location(root)
    if not path.is_file():
        return []
    return parse(path.read_text(encoding="utf-8-sig"))[0]


def check(entries: list[Entry], areas: set[str] | None = None) -> list[str]:
    """A word with two meanings in one area, and an area the workspace does not have."""
    problems, seen = [], {}
    for e in entries:
        key = (e.word.lower(), e.area)
        if key in seen and seen[key] != e.means:
            problems.append(f"'{e.word}' has two meanings{f' in area {e.area}' if e.area else ''}")
        seen[key] = e.means
        if areas is not None and e.area and e.area not in areas:
            problems.append(f"'{e.word}': unknown area '{e.area}'")
    return problems


def _pattern(word: str) -> re.Pattern[str]:
    parts = [re.escape(p) for p in word.split()]
    return re.compile(r"(?<!\w)" + r"\s+".join(parts) + r"(?!\w)", re.I)


def matches(entries: list[Entry], text: str, areas: set[str] | None = None) -> list[Entry]:
    """The rows whose word is in the text, once each, in table order. With areas, a row of another area is out."""
    out, seen = [], set()
    for e in entries:
        if e.area and areas and e.area not in areas:
            continue
        key = (e.word.lower(), e.means)
        if key not in seen and _pattern(e.word).search(text):
            out.append(e)
            seen.add(key)
    return out


def render(found: list[Entry]) -> str:
    return "\n".join(f"- {e.word}: {e.means}" + (f" (area {e.area})" if e.area else "")
                     + (f"; not: {e.not_}" if e.not_ else "") for e in found)


def expand(entries: list[Entry], text: str, areas: set[str] | None = None) -> str:
    """The text with the meaning of each matched word added, for a search query."""
    found = matches(entries, text, areas)
    return text + "".join(f" {e.means}" for e in found)
