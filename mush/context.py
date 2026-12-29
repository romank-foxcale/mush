"""The context pack: what each step gets besides its role text (plans/core.md, D).

mush code builds it, not the agent. The memory recall (rules, decisions, lessons within a budget) stays in
`mush.recall`; this module adds the two parts a step must not miss, by step role:

| Role group | Open debts and issues | Related tasks |
|---|---|---|
| plan (planner, propose, draft, investigate, assess, critique) | yes | 3 |
| write (write, test-first, free) | yes | 3 |
| goals | yes | 0 |
| review (check, review, the judges) | yes | 0 |
| other (note, triage, digest, ...) | no | 0 |

`[context]` in mush.toml: `related` (default 3), and `[context.<role>]` with `debts` (true or false) and `related` (a
number) for one role. The built-in hook `debts-on-done` (on by default; `[hooks.debts-on-done] off = true` turns it
off) makes the plan and the final reply name each open debt and issue of the pack: fixed, or left with a reason.

"Open" debts and issues of a task: those of its areas (and their parents), of the files it changes, and those the
memory search finds for its text, and those it was made to fix (`from`); never the task's own new ones. A pack is saved in the run folder as
`context/<step>-<role>.md`, so the person can see what each step knew.
"""

from __future__ import annotations

import re
from pathlib import Path

from mush import debts, notes, tasks
from mush.workspace import Workspace

PLAN = ("planner", "propose", "draft", "investigate", "assess", "critique", "sceptic")
WRITE = ("write", "test-first", "free")
REVIEW = ("check", "review", "judge", "plan-judge", "review-judge", "check-judge", "assess-judge", "sceptic-judge",
          "goal-judge", "security")
DEFAULTS = {**{r: (True, 3) for r in PLAN}, **{r: (True, 3) for r in WRITE}, "goals": (True, 0),
            **{r: (True, 0) for r in REVIEW}}
KEYS = {"related"}
MATCH = 0.25   # and two related tasks share at least this share of the smaller word set
COMMON = 0.2   # a word in more than this share of the task titles does not make two tasks related
ROLE_KEYS = {"debts", "related"}


def settings(data: dict) -> dict:
    table = data.get("context") if isinstance(data.get("context"), dict) else {}
    related = table.get("related", 3)
    return {"related": related if isinstance(related, int) and not isinstance(related, bool) and related >= 0 else 3,
            "roles": {k: v for k, v in table.items() if isinstance(v, dict)}}


def problems(data: dict) -> list[tuple[str, str]]:
    table = data.get("context")
    if table is None:
        return []
    if not isinstance(table, dict):
        return [("context", "[context] must be a table")]
    out = []
    for key, value in table.items():
        if isinstance(value, dict):
            for k, v in value.items():
                if k not in ROLE_KEYS:
                    out.append((f"context.{key}", f"[context.{key}] unknown key '{k}'; keys: debts, related"))
                elif k == "debts" and not isinstance(v, bool):
                    out.append((f"context.{key}", f"[context.{key}] debts must be true or false"))
                elif k == "related" and (isinstance(v, bool) or not isinstance(v, int) or v < 0):
                    out.append((f"context.{key}", f"[context.{key}] related must be a number, 0 or more"))
        elif key not in KEYS:
            out.append(("context", f"[context] unknown key '{key}'; keys: related, or a [context.<role>] table"))
        elif key == "related" and (isinstance(value, bool) or not isinstance(value, int) or value < 0):
            out.append(("context", "[context] related must be a number, 0 or more"))
    return out


def profile(data: dict, role: str) -> tuple[bool, int]:
    """(open debts and issues, how many related tasks) for a role."""
    s = settings(data)
    want_debts, related = DEFAULTS.get(role, (False, 0))
    if related:
        related = s["related"]
    own = s["roles"].get(role, {})
    if isinstance(own.get("debts"), bool):
        want_debts = own["debts"]
    if isinstance(own.get("related"), int) and not isinstance(own.get("related"), bool):
        related = own["related"]
    return want_debts, related


def open_items(workspace: Workspace, task_id: str, areas: list[str], files: list[str], text: str,
               parents: list[str] | None = None) -> list[notes.Note]:
    """The open debts and issues a task must know (see the module text). Areas include their parents."""
    wanted = list(dict.fromkeys([*areas, *(parents or [])]))
    found = {n.get("id"): n for n in debts.open_for(workspace, files, wanted, task_id)}
    try:
        made_for = " ".join(tasks.get(workspace, task_id).get("from")) if task_id else ""
    except (KeyError, tasks.TaskError):
        made_for = ""
    for note in debts.all_items(workspace, open_only=True) if made_for else ():
        if note.get("from_task") != task_id and re.search(rf"\b{re.escape(str(note.get('id')))}\b", made_for):   # the task was made to fix it
            found[note.get("id")] = note
    want = tasks.words(text)
    if want:
        for note in debts.all_items(workspace, open_only=True):
            if note.get("from_task") == task_id or note.get("id") in found:
                continue
            have = tasks.words(f"{note.get('summary')} {' '.join(note.get('files') or [])}")
            if len(want & have) >= 2:
                found[note.get("id")] = note
    return sorted(found.values(), key=lambda n: debts.sort_key(str(n.get("id"))))


def render_items(items: list[notes.Note]) -> str:
    lines = []
    for n in items:
        extra = [f"fix when: {n.get('fix_when')}" if n.get("fix_when") else "",
                 f"files: {', '.join(n.get('files'))}" if n.get("files") else "",
                 f"area: {n.area}" if n.area else ""]
        extra = "; ".join(x for x in extra if x)
        lines.append(f"- {n.get('id')} ({n.get('kind')}): {n.get('summary')}" + (f" ({extra})" if extra else "")
                     + f" `{n.path}`")
    return "\n".join(lines)


def related(workspace: Workspace, task_id: str, text: str, n: int) -> list[tasks.Task]:
    """The n tasks (not this one) whose title and summary share the most words with the text; at least 2 words."""
    if n <= 0:
        return []
    others = [t for t in tasks.load_all(workspace) if t.id not in (task_id, "T000")]
    bags = {t.id: tasks.words(f"{t.title} {t.prompt} {t.summary}") for t in others}
    seen: dict[str, int] = {}
    for bag in bags.values():
        for word in bag:
            seen[word] = seen.get(word, 0) + 1
    common = {w for w, k in seen.items() if k > max(2, len(others) * COMMON)}   # "review", a repo name: no signal
    want = tasks.words(text) - common
    scored = []
    for task in others:
        shared = len(want & bags[task.id])
        if shared >= 2 and shared >= MATCH * min(len(want), len(bags[task.id]) or 1):
            scored.append((shared, task.number, task))
    scored.sort(key=lambda x: (-x[0], -x[1]))
    return [t for _, _, t in scored[:n]]


def render_related(found: list[tasks.Task]) -> str:
    out = []
    for t in found:
        line = f"- {t.id} ({t.status}): {t.title}"
        if t.get("prs"):
            line += f"; PRs {', '.join(t.get('prs'))}"
        if t.get("debts"):
            line += f"; debts {', '.join(t.get('debts'))}"
        if t.summary:
            line += f"\n  {' '.join(t.summary.split())[:300]}"
        out.append(line)
    return "\n".join(out)


DEBT_TITLE = ("Open debts and issues (answer each one by its id: fixed, with the id in `## Fixes`, or left, with the "
              "reason)")
KNOWN_TITLE = ("What mush knows about this (decisions, documents, earlier work and code that match the task; follow a "
               "decision, and look at the code before you rely on an item marked To check; an item marked history says "
               "what was done or said on its day: when it differs from a fact, a decision or the code, it is old)")
RELATED_TITLE = "Related tasks (earlier work like this one: reuse it, and do not repeat its mistakes)"


def check_on(data: dict) -> bool:
    from mush import triggers
    return "debts-on-done" not in triggers.turned_off(data)


def unanswered(items: list[notes.Note], text: str) -> list[str]:
    """The ids of the pack that a plan or a reply does not name."""
    named = set(re.findall(r"\bT\d{3,}-[DI]\d+\b", text or ""))
    return [str(n.get("id")) for n in items if n.get("id") not in named]


def save(run_folder: Path, step: str, role: str, sections: list[tuple[str, str]]) -> Path:
    folder = run_folder / "context"
    folder.mkdir(exist_ok=True)
    safe = re.sub(r"[^\w.-]+", "-", f"{step}-{role}").strip("-") or "step"
    path = folder / f"{safe}.md"
    path.write_text("\n\n".join(f"## {title}\n\n{body}" for title, body in sections) + "\n", encoding="utf-8",
                    newline="\n")
    return path


def summary(workspace: Workspace, task_id: str, areas: list[str], text: str, parents: list[str]) -> str:
    """One line for the start of a run: what mush knows before the work starts."""
    items = open_items(workspace, task_id, areas, [], text, parents)
    found = related(workspace, task_id, text, settings(workspace.config.data)["related"])
    count = lambda kind: sum(1 for n in items if n.get("kind") == kind)  # noqa: E731
    parts = [f"{count('debt')} open debt(s)", f"{count('issue')} open issue(s)", f"{len(found)} related task(s)"]
    ids = ", ".join(str(n.get("id")) for n in items[:6]) + (" ..." if len(items) > 6 else "")
    return "Known before the start: " + ", ".join(parts) + (f" ({ids})" if ids else "")
