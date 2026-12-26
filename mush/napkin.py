"""The napkin: short lessons that mush learned the hard way, so the team does not make the same mistake again.

It is one committed file, `notes/napkin.md`, in the workspace (the hub for N repos). mush adds lines on its own:
confirmed review findings that needed a fix, gate failures that a later attempt fixed, and accepted human review
comments (`mush learn`). Every planner, critic, writer and reviewer prompt gets the napkin. A lesson that comes back
gets a higher count; at 2 mush suggests `mush note`, which makes it a rule after the person's yes. The file has a
size cap: the lessons seen least and longest ago drop out first. People may edit or delete any line.

A line: `- [<id>] <lesson> (seen <n>, last <YYYY-MM-DD>, from <source>)`. The id is a hash of the lesson's words,
so the same lesson written again gets the same id. Not a note: `mush notes` and `mush check` skip the file, and a
run can resume after the napkin changed.
"""

from __future__ import annotations

import hashlib
import re
import threading
import time
from dataclasses import dataclass

from pathlib import Path

from mush.workspace import Workspace

PATH = "notes/napkin.md"  # before `mush memory migrate`; see path()


def location(workspace: Workspace) -> Path:
    """The napkin of the workspace: `memory/napkin.md`, or `notes/napkin.md` before the migration."""
    from mush import notes
    return notes.notes_dir(workspace) / "napkin.md"
MAX_LINES = 40
MAX_CHARS = 240  # one lesson; a longer one is cut
PROMOTE_AT = 2
HEAD = ("# Napkin\n\nShort lessons mush learned from review findings, gate failures and review comments. mush adds "
        "and counts the lines; edit or delete any line. A lesson seen twice can become a rule: `mush note`.\n\n")
LINE = re.compile(r"^- \[(?P<id>[0-9a-f]{6})\] (?P<text>.+?) \(seen (?P<seen>\d+), last (?P<last>\d{4}-\d\d-\d\d)"
                  r"(?:, from (?P<source>[^)]*))?\)\s*$")
ID = re.compile(r"\[([0-9a-f]{6})\]")
FINDING = re.compile(r"^[*`\s]*F\d+\s*(?:[:·.)-]|\*\*)+\s*")   # "F2: ...": the number means nothing after its review
# what agents write below their lessons: the next step, what they skipped, the answers about open items. Not lessons.
REPORT = re.compile(r"^[*`_\s]*(?:next(?: steps?)?|skipped|not (?:run|done|checked|tested|verified)|to ?do|blocked|status|"
                    r"open (?:debts?|issues?|items?|questions?)[\w ]*|left(?: open| as is)?|done|handoff|verdict|summary)[*`_\s]*:", re.I)
_lock = threading.Lock()


@dataclass
class Lesson:
    id: str
    text: str
    seen: int
    last: str
    source: str

    def line(self) -> str:
        return f"- [{self.id}] {self.text} (seen {self.seen}, last {self.last}, from {self.source})"


def normal(text: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[^\w\s]", "", text.lower())).strip()


def lesson_id(text: str) -> str:
    return hashlib.sha256(normal(text).encode("utf-8")).hexdigest()[:6]


def clean(text: str) -> str:
    """One line, no list marker, no id, at most MAX_CHARS."""
    text = FINDING.sub("", re.sub(r"\s+", " ", ID.sub("", text)).strip().lstrip("-*• ")).strip()
    return text if len(text) <= MAX_CHARS else text[:MAX_CHARS - 3].rstrip() + "..."


def is_lesson(text: str) -> bool:
    """False for a line about this one run (the next step, what was skipped, an answer about an open item)."""
    from mush import debts
    text = FINDING.sub("", text.strip().lstrip("-*• ").strip())
    return not REPORT.match(text) and not debts.repeats(text)


def load(workspace: Workspace) -> list[Lesson]:
    path = location(workspace)
    if not path.is_file():
        return []
    found = []
    for raw in path.read_text(encoding="utf-8-sig").splitlines():
        match = LINE.match(raw.strip())
        if match:
            found.append(Lesson(match["id"], match["text"].strip(), int(match["seen"]), match["last"],
                                (match["source"] or "").strip()))
    return found


def limit(workspace: Workspace) -> int:
    value = workspace.config.data.get("napkin", {}).get("max_lines", MAX_LINES)
    return value if isinstance(value, int) and value > 0 else MAX_LINES


def save(workspace: Workspace, lessons: list[Lesson]) -> None:
    keep = sorted(lessons, key=lambda x: (x.seen, x.last), reverse=True)[:limit(workspace)]
    order = {x.id: n for n, x in enumerate(lessons)}
    keep.sort(key=lambda x: order[x.id])  # the file keeps its order; only the dropped lines go
    path = location(workspace)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(HEAD + "\n".join(x.line() for x in keep) + "\n", encoding="utf-8", newline="\n")


def add(workspace: Workspace, items: list[str], source: str) -> list[Lesson]:
    """Add each lesson, or count it again when it is already there: an item that names an `[id]` of the napkin, or
    has the same words. Returns the lessons that reached PROMOTE_AT in this call."""
    today = time.strftime("%Y-%m-%d", time.gmtime())
    reached = []
    with _lock:
        lessons = load(workspace)
        by_id = {x.id: x for x in lessons}
        by_text = {normal(clean(x.text)): x.id for x in lessons}   # an older line may still start with "F2:"
        for item in items:
            named = ID.search(item)
            text = clean(item)
            if named and named.group(1) in by_id:
                key = named.group(1)
            elif normal(text) in ("", "none"):  # an unknown id alone, or no lesson
                continue
            else:
                key = by_text.get(normal(text)) or lesson_id(text)
            if key in by_id:
                lesson = by_id[key]
                lesson.seen += 1
                lesson.last = today
                if lesson.seen == PROMOTE_AT:
                    reached.append(lesson)
            else:
                lesson = Lesson(key, text, 1, today, source)
                lessons.append(lesson)
                by_id[key] = lesson
        if items:
            save(workspace, lessons)
    return reached


def drop(workspace: Workspace, key: str) -> bool:
    with _lock:
        lessons = load(workspace)
        kept = [x for x in lessons if x.id != key]
        if len(kept) == len(lessons):
            return False
        save(workspace, kept)
        return True


def render(lessons: list[Lesson]) -> str:
    """The napkin as a prompt section: the lessons seen most first."""
    ordered = sorted(lessons, key=lambda x: (x.seen, x.last), reverse=True)
    return "\n".join(f"- [{x.id}] {x.text}" for x in ordered)


def items(text: str) -> list[str]:
    """The list lines of a `## Lessons` or `## Lesson` section; 'None' is no lesson."""
    out = []
    for raw in text.splitlines():
        line = raw.strip().lstrip("-*• ").strip()
        if line and line.lower().rstrip(".") != "none":
            out.append(line)
    return out


def suggestion(lesson: Lesson) -> str:
    return (f"napkin: \"{lesson.text}\" came back {lesson.seen} times; to make it a rule: "
            f"mush note \"{lesson.text}\"")
