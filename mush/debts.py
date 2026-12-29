"""Debts and issues with ids from their task (plans/core.md, B and B2).

| Kind | Id | Means | Saved |
|---|---|---|---|
| debt | `T042-D1` | a gap that we decided to fix later | after the person's yes (or the person adds it) |
| issue | `T042-I1` | a problem that was found and is not decided yet | on its own: it records a fact |

Both are notes in the memory folder (`memory/debts/T042-D1.md`, `memory/issues/T042-I1.md`), so recall, the lint and
the Memory page see them. An open one has `status: active`. A closed one has `status: retired` and `closed`: `fixed`
(with `fixed_by: T050`), `dropped`, or for an issue `debt` (with `debt: T042-D2`; the debt has `from_issue`). Extra
keys: `id`, `from_task`, `files` (globs), `fix_when` (a debt: the condition to fix it), `source` (an issue: gate,
review, bug after push, drift, agent, person), `refuted` (a fix run says it is no problem, and why: mush.fixnow).

An agent reports them in its reply:

```
## Debt
- <what is missing> -- fix when: <condition> -- files: <glob>, <glob>

## Issue
- <the problem> -- files: <glob>
```
A task that fixes one names it: `## Fixes` with the ids, one per line. "None" is no item.
"""

from __future__ import annotations

import re
import time
from dataclasses import dataclass, field
from pathlib import Path

from mush import notes
from mush.workspace import Workspace

KINDS = {"debt": ("D", "debts"), "issue": ("I", "issues")}
ID = re.compile(r"\bT(\d{3,})-([DI])(\d+)\b")
CLOSED = {"debt": ("fixed", "dropped"), "issue": ("fixed", "dropped", "debt")}
SOURCES = ("agent", "person", "gate", "review", "bug after push", "drift", "migrate")
FIELDS = ("id", "from_task", "files", "fix_when", "source", "closed", "fixed_by", "from_issue", "debt", "refuted")


class DebtError(ValueError):
    pass


@dataclass
class Item:
    summary: str
    files: list[str] = field(default_factory=list)
    fix_when: str = ""
    why: str = ""   # `## Left for later`: why this part is left (a part with no reason is refused at `mush pr`)


def today() -> str:
    return time.strftime("%Y-%m-%d")


def kind_of(item_id: str) -> str:
    match = ID.fullmatch(item_id or "")
    if not match:
        raise DebtError(f"'{item_id}' is not a debt or issue id (T042-D1, T042-I1)")
    return "debt" if match.group(2) == "D" else "issue"


def folder(workspace: Workspace, kind: str) -> Path:
    return notes.notes_dir(workspace) / KINDS[kind][1]


def path_of(workspace: Workspace, item_id: str) -> Path:
    return folder(workspace, kind_of(item_id)) / f"{item_id}.md"


def rel(workspace: Workspace, path: Path) -> str:
    return path.relative_to(workspace.root).as_posix()


def next_id(workspace: Workspace, task_id: str, kind: str) -> str:
    letter = KINDS[kind][0]
    high = 0
    base = folder(workspace, kind)
    if base.is_dir():
        for path in base.glob(f"{task_id}-{letter}*.md"):
            match = ID.fullmatch(path.stem)
            if match and f"T{match.group(1)}" == task_id:
                high = max(high, int(match.group(3)))
    return f"{task_id}-{letter}{high + 1}"


def items(section: str) -> list[Item]:
    """The list lines of a `## Debt` or `## Issue` section: `- <summary> -- fix when: <x> -- files: a, b`."""
    out = []
    for line in (section or "").splitlines():
        line = line.strip()
        if not line.startswith(("- ", "* ")):
            continue
        parts = [p.strip() for p in re.split(r"\s+(?:--|—|–)\s+", line[2:].strip())]
        summary = parts[0].strip()
        if not summary or summary.lower().rstrip(".") == "none":
            continue
        item = Item(summary)
        for part in parts[1:]:
            key, sep, value = part.partition(":")
            key = key.strip().lower()
            if not sep:
                item.summary += " " + part
            elif key in ("fix when", "fix_when"):
                item.fix_when = value.strip()
            elif key in ("why", "reason"):
                item.why = value.strip()
            elif key == "files":
                item.files = [name for f in value.split(",") if (name := f.strip().lstrip("`[").rstrip("`]. "))]
            else:
                item.summary += f" -- {part}"
        out.append(item)
    return out


def repeats(summary: str, section: str = "") -> str:
    """The id an item starts with ("T000-D2 left: not in this task"): an agent's note about an item that exists, not a
    new one. An issue id under `## Debt` (section "debt") is new: the agent asks to carry the issue as a debt."""
    match = ID.match((summary or "").lstrip(" `*[("))
    if not match or section == "debt" and "-I" in match.group(0):
        return ""
    return match.group(0)


def fixes(section: str) -> list[str]:
    return sorted(set(m.group(0) for m in ID.finditer(section or "")))


def text_of(fields: dict[str, object], body: str) -> str:
    lines = ["---"]
    for key in ("kind", "id", "area", "status", "summary", *FIELDS[1:], "evidence", "related"):
        value = fields.get(key)
        if key == "evidence" and not isinstance(value, list):
            value = []   # the note check wants a list, even an empty one
        elif value in (None, "", []):
            continue
        if isinstance(value, list):
            lines.append(f"{key}: [{', '.join(str(v) for v in value)}]")
        else:
            lines.append(f"{key}: {' '.join(str(value).split())}")
    return "\n".join(lines) + "\n---\n\n" + (body.strip() or "Why: see the task.") + "\n"


def add(workspace: Workspace, kind: str, item: Item, task_id: str, source: str = "agent", area: str = "",
        body: str = "", evidence: list[str] | None = None, from_issue: str = "") -> str:
    """Write one debt or issue, link it to its task, write index.md and log.md. Returns its id."""
    from mush import memory_files, tasks
    if kind not in KINDS:
        raise DebtError(f"kind must be debt or issue, not {kind}")
    task = tasks.get(workspace, task_id)
    item_id = next_id(workspace, task_id, kind)
    fields: dict[str, object] = {"kind": kind, "id": item_id, "area": area or task.area, "status": "active",
                                 "summary": one_line(item.summary), "from_task": task_id, "files": item.files,
                                 "fix_when": item.fix_when, "source": source if kind == "issue" else "",
                                 "from_issue": from_issue, "evidence": evidence or []}
    path = folder(workspace, kind) / f"{item_id}.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text_of(fields, body), encoding="utf-8", newline="\n")
    task.add(KINDS[kind][1], item_id)
    tasks.save(workspace, task)
    memory_files.write_index(workspace)
    memory_files.log(workspace.root, kind, [rel(workspace, path)])
    return item_id


def one_line(text: str) -> str:
    return " ".join(str(text).split())[:300]


def load(workspace: Workspace, item_id: str) -> notes.Note:
    path = path_of(workspace, item_id)
    if not path.is_file():
        raise DebtError(f"no {kind_of(item_id)} {item_id}")
    return notes.parse(rel(workspace, path), path.read_text(encoding="utf-8"))


def write(workspace: Workspace, note: notes.Note) -> None:
    (workspace.root / note.path).write_text(text_of(note.fields, note.body), encoding="utf-8", newline="\n")


def close(workspace: Workspace, item_id: str, how: str, by: str = "", reason: str = "") -> notes.Note:
    """Close a debt or an issue: fixed (by a task), dropped, or (an issue) made a debt."""
    from mush import memory_files
    kind = kind_of(item_id)
    if how not in CLOSED[kind]:
        raise DebtError(f"a {kind} is closed as {' or '.join(CLOSED[kind])}")
    note = load(workspace, item_id)
    if note.get("status") != "active":
        raise DebtError(f"{item_id} is closed already ({note.get('closed') or note.get('status')})")
    note.fields.update({"status": "retired", "closed": f"{how} {today()}"})
    if how == "fixed" and by:
        note.fields["fixed_by"] = by
    if how == "debt" and by:
        note.fields["debt"] = by
    if reason:
        note.body = (note.body.rstrip() + f"\n\nClosed ({how}, {today()}): {reason.strip()}").strip()
    write(workspace, note)
    memory_files.write_index(workspace)
    memory_files.log(workspace.root, f"{kind} {how}", [note.path])
    return note


def to_debt(workspace: Workspace, issue_id: str, fix_when: str = "", reason: str = "") -> str:
    """The person decides an issue: carry it as a debt. The debt keeps `from_issue`."""
    if kind_of(issue_id) != "issue":
        raise DebtError(f"{issue_id} is not an issue")
    issue = load(workspace, issue_id)
    if issue.get("status") != "active":
        raise DebtError(f"{issue_id} is closed already")
    files = issue.get("files") or []
    debt = add(workspace, "debt", Item(str(issue.get("summary") or ""), files if isinstance(files, list) else [],
                                       fix_when), str(issue.get("from_task")), "person", issue.area or "",
               issue.body, from_issue=issue_id)
    close(workspace, issue_id, "debt", debt, reason)
    return debt


def all_items(workspace: Workspace, kind: str | None = None, open_only: bool = False) -> list[notes.Note]:
    out = []
    for k in ([kind] if kind else list(KINDS)):
        base = folder(workspace, k)
        if not base.is_dir():
            continue
        for path in sorted(base.glob("T*.md")):
            note = notes.parse(rel(workspace, path), path.read_text(encoding="utf-8"))
            if note.get("kind") == k and (not open_only or note.get("status") == "active"):
                out.append(note)
    return sorted(out, key=lambda n: sort_key(str(n.get("id") or "")))


def sort_key(item_id: str) -> tuple[int, str, int]:
    match = ID.fullmatch(item_id)
    return (int(match.group(1)), match.group(2), int(match.group(3))) if match else (0, "", 0)


def touches(note: notes.Note, files: list[str], areas: list[str]) -> bool:
    """An open item that a task touches: its area is one of the task's areas (or their parents), or a changed file
    matches one of its globs."""
    import fnmatch
    globs = note.get("files") or []
    globs = globs if isinstance(globs, list) else []
    if globs and any(fnmatch.fnmatch(f, g) or f.startswith(g.rstrip("/*") + "/") for f in files for g in globs):
        return True
    return bool(note.area) and note.area in areas


def open_for(workspace: Workspace, files: list[str], areas: list[str], task_id: str = "") -> list[notes.Note]:
    """The open debts and issues a task must know: of its areas or files; never the task's own new ones."""
    return [n for n in all_items(workspace, open_only=True)
            if n.get("from_task") != task_id and touches(n, files, areas)]


def migrate(workspace: Workspace, dry_run: bool = False) -> list[tuple[str, str]]:
    """Old debt notes (no id) become `T000-D<n>` in memory/debts/; task T000 holds them. Returns (old path, new id)."""
    from mush import memory_files, tasks
    old = [n for n in notes.load(workspace) if n.get("kind") == "debt" and not n.get("id")]
    if not old:
        return []
    out = []
    if not dry_run:
        try:
            tasks.get(workspace, "T000")
        except tasks.TaskError:
            tasks.save(workspace, tasks.Task("T000", "Debts from before tasks", "open", "", {"from": ["migrate"]},
                                             tasks.today()))
    n = 0
    for note in old:
        n += 1
        new_id = f"T000-D{n}"
        while (folder(workspace, "debt") / f"{new_id}.md").exists():
            n += 1
            new_id = f"T000-D{n}"
        out.append((note.path, new_id))
        if dry_run:
            continue
        fields = dict(note.fields)
        fields.update({"id": new_id, "from_task": "T000"})
        target = folder(workspace, "debt") / f"{new_id}.md"
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text_of(fields, note.body), encoding="utf-8", newline="\n")
        (workspace.root / note.path).unlink()
        task = tasks.get(workspace, "T000")
        task.add("debts", new_id)
        tasks.save(workspace, task, index=False)
    if not dry_run:
        relink(workspace, {p: f"{notes.folder_name(workspace.root)}/debts/{i}.md" for p, i in out})
        tasks.write_index(workspace)
        memory_files.write_index(workspace)
        memory_files.log(workspace.root, "migrate debts", [p for p, _ in out])
    return out


def relink(workspace: Workspace, moved: dict[str, str]) -> None:
    """Rewrite `related` and `superseded_by` links to moved notes."""
    for note in notes.load(workspace):
        changed = False
        for key in ("related", "superseded_by"):
            value = note.fields.get(key)
            if isinstance(value, list) and any(v in moved for v in value):
                note.fields[key] = [moved.get(v, v) for v in value]
                changed = True
            elif isinstance(value, str) and value in moved:
                note.fields[key] = moved[value]
                changed = True
        if changed:
            path = workspace.root / note.path
            text = path.read_text(encoding="utf-8")
            for old, new in moved.items():
                text = text.replace(old, new)
            path.write_text(text, encoding="utf-8", newline="\n")


def lines(found: list[notes.Note]) -> list[str]:
    if not found:
        return ["none"]
    return [f"{n.get('id')}  {'open' if n.get('status') == 'active' else n.get('closed') or n.get('status')}  "
            f"{n.get('summary')}" + (f"  [{n.area}]" if n.area else "")
            + (f"  fix when: {n.get('fix_when')}" if n.get("fix_when") else "") for n in found]
