"""Short names of runs and tasks, for the person's eyes only: the agents always get the whole task text.

| Source, the first one that is there | From |
|---|---|
| the file `name` in the run folder | a rename (`mush tasks rename`, the Sessions page). Its own file: the process of a running run writes `state.json` from its memory |
| `name` in the run state | `--name "..."` when the run started |
| the task text | its first sentence, cut at NAME_MAX |
"""

from __future__ import annotations

import re
from pathlib import Path

NAME_MAX = 80    # a name a person or an agent gives
SHORT_MAX = 70   # a name made from the task text
SENTENCE_MIN, COLON_MIN = 20, 30   # "Plan:" or "Fix this." alone says nothing: the next sentence is added
FILE = "name"


def clean(name: str) -> str:
    return " ".join(str(name or "").split())[:NAME_MAX].strip()


def first_line(text: str) -> str:
    """The first line with words of the goal of a task text."""
    from mush.flows import tasktemplate
    try:
        goal = tasktemplate.parse(text).get("Goal") or text
    except Exception:   # an odd task text still gets a name
        goal = text
    return " ".join(next((l.strip(" #-*") for l in str(goal).splitlines() if l.strip(" #-*")), "").split())


def short(text: str) -> str:
    """The first sentence of a task text, without a remark in brackets at its end, at most SHORT_MAX characters."""
    line = first_line(str(text or ""))
    out = line
    for end in re.finditer(r"[.!?:](?=\s)|[。！？]", line):
        if end.end() >= (COLON_MIN if end.group() == ":" else SENTENCE_MIN):
            out = line[:end.end()]
            break
    remark = re.search(r"\s*[(（]", out[SENTENCE_MIN:])
    if remark:
        out = out[:SENTENCE_MIN + remark.start()]
    out = out.rstrip(" .:;,。")
    if len(out) <= SHORT_MAX:
        return out
    cut = out[:SHORT_MAX - 1]
    space = cut.rfind(" ")
    return (cut[:space] if space > SHORT_MAX // 2 else cut).rstrip(" .:;,(") + "…"


def given(folder: Path, data: dict) -> str:
    """The name a person or an agent gave to a run, or ''."""
    try:
        name = clean((folder / FILE).read_text(encoding="utf-8"))
    except OSError:
        name = ""
    return name or clean(data.get("name", ""))


def of_run(folder: Path, data: dict) -> str:
    return given(folder, data) or short(data.get("task", "")) or str(data.get("id", folder.name))


def rename_run(folder: Path, name: str) -> None:
    """An empty name removes the rename."""
    path = folder / FILE
    if clean(name):
        path.write_text(clean(name) + "\n", encoding="utf-8", newline="\n")
    else:
        path.unlink(missing_ok=True)
