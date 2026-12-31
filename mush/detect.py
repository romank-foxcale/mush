"""Detectors: what mush learns from its own records, in code, with no model (plans/core.md, C and E).

Two uses:

1. **At the end of a run** (`on_run_end`), two detectors save an issue on their own, because an issue only records a
   fact (plans/core.md, B2):
   - **gate**: the same gate failure (the same first failing line, see `tasklog.signature`) in 2 or more runs of
     different tasks, or of one task across 2 or more runs: an issue of the newest task, once per failure.
   - **bug after push**: a `fix` run whose changed files were changed by another task that was done in the last 14
     days: an issue of that earlier task.
2. **For calibration** (`findings`): each detector gives findings, each with its evidence (task ids, counts) and what
   it proposes (an issue, a lesson, a word, or a change of a part of mush). The person decides each one.

| Detector | Finding |
|---|---|
| gate | a gate failure that repeats (as above) |
| bug after push | as above |
| asks | a task that asked the person 3 or more times (a misunderstanding: the task, the dictionary or a skill was not clear) |
| drift | a goal the goal judge said is not met, or a change outside the named areas |
| old cases | next to a "make it a check" finding: a task that cleans up the code that breaks the rule now |
| model | a model that failed a job class in 3 or more calls of the last 30 days |
| words | a word in 3 or more task titles that the dictionary and the memory do not know; a word the person was asked to explain |
| skills | a skill of a step that failed in 3 or more runs, or a skill that no step used in 30 days |
| hooks | a hook that ran 10 or more times and never failed (is it needed?), or one that failed 3 or more times |
| debts | an open debt older than 30 days; an open issue that waits for a decision for more than 7 days |
"""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import asdict, dataclass, field
from datetime import datetime, timedelta

from mush.workspace import Workspace

BUG_DAYS = 14
DEBT_DAYS = 30
ISSUE_DAYS = 7
ASKS = 3
MODEL_FAILS = 3
WORD_TASKS = 3
ASK_WORD = re.compile(r"(?:what (?:is|are|does)|what do you mean by|meaning of|mean by)\s+[\"'`“「]?([^\"'`”」?]{2,40}?)[\"'`”」]?(?:\s+mean)?\s*\?",
                      re.I)


@dataclass
class Finding:
    detector: str
    text: str
    propose: str   # issue | lesson | word | change | decide
    task: str = ""
    evidence: list[str] = field(default_factory=list)
    number: dict = field(default_factory=dict)   # the number a change should improve: {"name": ..., "value": ...}
    part: str = ""   # the part of mush a change is about: skill:<name>, hook:<name>, model:<name>, dictionary, ...

    @property
    def id(self) -> str:
        return hashlib.sha256(f"{self.detector}|{self.text}|{self.task}".encode()).hexdigest()[:8]

    def as_dict(self) -> dict:
        return {"id": self.id, **asdict(self)}


def all_logs(workspace: Workspace) -> dict[str, list[dict]]:
    from mush import tasklog
    base = tasklog.folder(workspace)
    out = {}
    if base.is_dir():
        for path in sorted(base.glob("T*.jsonl")):
            out[path.stem] = tasklog.read(workspace, path.stem)
    return out


def when(stamp: object) -> datetime | None:
    """A time of the records as local time with no zone (run times may carry a zone, test data may not)."""
    try:
        value = datetime.fromisoformat(str(stamp))
    except (TypeError, ValueError):
        return None
    return value.astimezone().replace(tzinfo=None) if value.tzinfo else value


def recent(line: dict, days: int) -> bool:
    value = when(line.get("ended") or line.get("started"))
    return value is not None and value >= datetime.now() - timedelta(days=days)


# --- the detectors
def gate_repeats(logs: dict[str, list[dict]]) -> list[Finding]:
    seen: dict[str, list[tuple[str, str]]] = {}
    for task_id, lines in logs.items():
        for line in lines:
            for sig in line.get("gate_signatures") or []:
                seen.setdefault(sig, []).append((task_id, str(line.get("run"))))
    out = []
    for sig, where in seen.items():
        if len(where) < 2 or not sig:
            continue
        newest = max(where, key=lambda w: w[1])
        out.append(Finding("gate", f"The gate fails the same way again: {sig}", "issue", newest[0],
                           [f"run:{r}" for _, r in where], {"name": "gate fails", "value": len(where)}, "gate"))
    return out


def bugs_after_push(workspace: Workspace, logs: dict[str, list[dict]]) -> list[Finding]:
    from mush import tasks
    done = {t.id: t for t in tasks.load_all(workspace) if t.status == "done"}
    out = []
    for task_id, lines in logs.items():
        for line in lines:
            if line.get("flow") != "fix" or not line.get("files"):
                continue
            changed = set(line["files"])
            for other, other_lines in logs.items():
                if other == task_id or other not in done:
                    continue
                closed, started = when(done[other].closed), when(str(line.get("started"))[:10])
                if closed is None or started is None or closed < started - timedelta(days=BUG_DAYS):
                    continue
                theirs = {f for x in other_lines for f in x.get("files") or []}
                shared = sorted(changed & theirs)
                if shared:
                    out.append(Finding("bug after push", f"Task {task_id} fixed files that task {other} changed "
                                       f"shortly before: {', '.join(shared[:5])}", "issue", other,
                                       [f"task:{task_id}", f"run:{line.get('run')}"], {"name": "bugs after push", "value": 1},
                                       "review"))
    return out


def many_asks(logs: dict[str, list[dict]]) -> list[Finding]:
    out = []
    for task_id, lines in logs.items():
        person = sum(int(x.get("person") or 0) for x in lines)
        if person >= ASKS:
            asks = [a for x in lines for a in x.get("asks") or []]
            out.append(Finding("asks", f"Task {task_id} asked the person {person} times"
                               + (f"; questions: {' | '.join(asks[:3])}" if asks else ""), "lesson", task_id,
                               [f"run:{x.get('run')}" for x in lines if x.get("person")], {"name": "person per task", "value": person},
                               "dictionary"))
    return out


def drift(logs: dict[str, list[dict]]) -> list[Finding]:
    out = []
    for task_id, lines in logs.items():
        missed = sum(int(x.get("goals_not_met") or 0) for x in lines)
        outside = sorted({f for x in lines for f in x.get("outside") or []})
        if missed:
            out.append(Finding("drift", f"Task {task_id}: the goal judge said {missed} goal(s) not met", "lesson", task_id,
                               [f"run:{x.get('run')}" for x in lines if x.get("goals_not_met")],
                               {"name": "goals not met", "value": missed}, "goals"))
        if outside:
            out.append(Finding("drift", f"Task {task_id} changed files outside its areas: {', '.join(outside[:5])}", "lesson",
                               task_id, [f"run:{x.get('run')}" for x in lines if x.get("outside")],
                               {"name": "files outside the areas", "value": len(outside)}, "areas"))
    return out


def model_limits(logs: dict[str, list[dict]], days: int = 30) -> list[Finding]:
    fails: dict[tuple[str, str], int] = {}
    calls: dict[tuple[str, str], int] = {}
    for lines in logs.values():
        for line in lines:
            if not recent(line, days):
                continue
            for step, data in (line.get("steps") or {}).items():
                for model in data.get("models") or []:
                    calls[(model, step)] = calls.get((model, step), 0) + data.get("calls", 0)
                if data.get("failed") and data.get("models"):
                    key = (data["models"][0], step)
                    fails[key] = fails.get(key, 0) + int(data["failed"])
    return [Finding("model", f"The model {m} failed {n} of {calls.get((m, s), n)} call(s) of the step {s} in {days} days",
                    "change", "", [], {"name": f"failed calls of {s}", "value": n}, f"model:{m}")
            for (m, s), n in sorted(fails.items()) if n >= MODEL_FAILS]


def words(workspace: Workspace, logs: dict[str, list[dict]]) -> list[Finding]:
    from mush import dictionary, notes, tasks
    known = {e.word.lower() for e in dictionary.load(workspace.root)}
    data = workspace.config.data if workspace.config else {}
    known |= {str(k).lower() for k in (data.get("repos") or {})} | {str(k).lower() for k in (data.get("areas") or {})}
    memory_text = " ".join(str(n.get("summary") or "") for n in notes.load(workspace)).lower()
    counts: dict[str, set[str]] = {}
    for task in tasks.load_all(workspace):
        for word in {w for w in re.findall(r"[A-Za-z][A-Za-z0-9_-]{3,}", task.title)}:
            counts.setdefault(word.lower(), set()).add(task.id)
    from mush.recall import STOP
    out = []
    for word, ids in sorted(counts.items()):
        if len(ids) >= WORD_TASKS and word not in known and word not in STOP and word not in memory_text:
            out.append(Finding("words", f"The word '{word}' is in {len(ids)} task titles, but not in the dictionary "
                               "or the memory: what does it mean here?", "word", "", sorted(ids)[:5],
                               {"name": "tasks with the word", "value": len(ids)}, "dictionary"))
    for task_id, lines in logs.items():
        for line in lines:
            for question in line.get("asks") or []:
                match = ASK_WORD.search(question)
                if match and match.group(1).strip().lower() not in known:
                    out.append(Finding("words", f"An agent asked what '{match.group(1).strip()}' means: add it to the "
                                       "dictionary", "word", task_id, [f"run:{line.get('run')}"], {}, "dictionary"))
    return out


def skills(logs: dict[str, list[dict]], workspace: Workspace, days: int = 30) -> list[Finding]:
    failed: dict[str, set[str]] = {}
    used: set[str] = set()
    for task_id, lines in logs.items():
        for line in lines:
            for step in (line.get("steps") or {}).values():
                for skill in step.get("skills") or []:
                    if recent(line, days):
                        used.add(skill)
                    if step.get("failed"):
                        failed.setdefault(skill, set()).add(str(line.get("run")))
            if line.get("status") == "failed":
                for step in (line.get("steps") or {}).values():
                    for skill in step.get("skills") or []:
                        failed.setdefault(skill, set()).add(str(line.get("run")))
    out = [Finding("skills", f"Steps with the skill {s} failed in {len(r)} runs", "change", "", sorted(r)[:5],
                   {"name": f"failed runs with {s}", "value": len(r)}, f"skill:{s}")
           for s, r in sorted(failed.items()) if len(r) >= 3]
    # only the workspace's own skills: a built-in skill serves flows this workspace may never run
    use = (workspace.config.data.get("skills") or {}).get("use") if workspace.config else None
    listed = [u for u in use or [] if isinstance(u, str)]
    if logs and used:
        for name in sorted(set(listed) - used):
            out.append(Finding("skills", f"No step used the skill {name} in {days} days", "change", "", [],
                               {"name": f"uses of {name}", "value": 0}, f"skill:{name}"))
    return out


def hooks(logs: dict[str, list[dict]]) -> list[Finding]:
    runs_: dict[str, int] = {}
    fails: dict[str, int] = {}
    for lines in logs.values():
        for line in lines:
            for hook in line.get("hooks") or []:
                name = str(hook.get("flow"))
                runs_[name] = runs_.get(name, 0) + 1
                if hook.get("status") not in ("done", "skipped", "off"):
                    fails[name] = fails.get(name, 0) + 1
    out = []
    for name, n in sorted(runs_.items()):
        if n >= 10 and not fails.get(name):
            out.append(Finding("hooks", f"The hook {name} ran {n} times and never failed: is it still needed, or is its "
                               "check too weak?", "change", "", [], {"name": f"runs of {name}", "value": n}, f"hook:{name}"))
        elif fails.get(name, 0) >= 3:
            out.append(Finding("hooks", f"The hook {name} failed {fails[name]} of {n} times", "change", "", [],
                               {"name": f"fails of {name}", "value": fails[name]}, f"hook:{name}"))
    return out


def old_debts(workspace: Workspace) -> list[Finding]:
    from mush import debts
    out = []
    today = datetime.now()
    for note in debts.all_items(workspace, open_only=True):
        try:
            since = datetime.fromtimestamp((workspace.root / note.path).stat().st_mtime)
        except OSError:
            continue
        age = (today - since).days
        if note.get("kind") == "debt" and age > DEBT_DAYS:
            out.append(Finding("debts", f"The debt {note.get('id')} is open for {age} days: {note.get('summary')}", "decide",
                               str(note.get("from_task")), [note.path], {"name": "open debt days", "value": age}, "debt"))
        if note.get("kind") == "issue" and age > ISSUE_DAYS:
            out.append(Finding("debts", f"The issue {note.get('id')} waits for a decision for {age} days: "
                               f"{note.get('summary')}", "decide", str(note.get("from_task")), [note.path],
                               {"name": "issue days", "value": age}, "issue"))
    return out


REPEAT_TASKS = 2   # plans/flows.md finding 12: the same correction twice becomes a rule; a rule broken twice, a check
PRECISION_MIN, PRECISION_FINDINGS = 0.5, 10   # reviewers whose findings the judge keeps less than half the time


def title_words(text: str) -> set[str]:
    return {w for w in re.findall(r"[a-z0-9_]{3,}", text.lower())}


def repeated_findings(workspace: Workspace, logs: dict[str, list[dict]]) -> list[Finding]:
    """The same kept review finding in `REPEAT_TASKS` tasks or more: a lesson to make a rule of. When a rule or a
    lesson already says it, the rule is broken twice: propose a check (a hook) instead."""
    from mush import notes
    seen: dict[str, set[str]] = {}
    for task_id, lines in logs.items():
        for line in lines:
            for title in line.get("finding_titles") or []:
                seen.setdefault(title, set()).add(task_id)
    try:
        rules = [str(n.get("summary") or "") + " " + n.body for n in notes.load(workspace)
                 if n.get("kind") in ("rule", "decision", "lesson")]
    except Exception:
        rules = []
    napkin_file = workspace.root / "memory" / "napkin.md"
    if napkin_file.is_file():
        rules += napkin_file.read_text(encoding="utf-8", errors="replace").splitlines()
    out = []
    for title, task_ids in seen.items():
        if len(task_ids) < REPEAT_TASKS:
            continue
        words = title_words(title)
        known = bool(words) and any(len(words & title_words(r)) >= max(2, int(len(words) * 0.6)) for r in rules)
        evidence = [f"task:{t}" for t in sorted(task_ids)]
        if known:
            out.append(Finding("rule broken", f'a rule says it, and reviews still found "{title}" in {len(task_ids)} '
                               "tasks: make it a check (a hook or a gate step)", "change", "", evidence,
                               {"name": "repeated findings", "value": len(task_ids)}, "hooks"))
            # a check stops new cases; an agent still copies the old ones, so they go too
            out.append(Finding("old cases", f'the code still has old cases of "{title}": clean them up in a task of its own', "task", "",
                               evidence, {}, "code"))
        else:
            out.append(Finding("repeated finding", f'reviews found "{title}" in {len(task_ids)} tasks: make it a '
                               "rule", "lesson", "", evidence, {"name": "repeated findings", "value": len(task_ids)},
                               "memory"))
    return out


def reviewer_precision(logs: dict[str, list[dict]]) -> list[Finding]:
    """Reviewers whose reported findings the judge mostly drops: noise that costs the writer rounds."""
    lines = [x for ls in logs.values() for x in ls]
    raw = sum(int(x.get("review_raw") or 0) for x in lines)
    kept = sum(int(x.get("review_kept") or 0) for x in lines)
    if raw < PRECISION_FINDINGS or kept / raw >= PRECISION_MIN:
        return []
    return [Finding("reviewer precision", f"the judge kept {kept} of {raw} review findings ({kept / raw:.0%}): the "
                    "reviewers report noise", "change", "", [], {"name": "reviewer precision", "value": round(kept / raw, 3)},
                    "skill:review")]


def findings(workspace: Workspace) -> list[Finding]:
    logs = all_logs(workspace)
    out = [*gate_repeats(logs), *bugs_after_push(workspace, logs), *many_asks(logs), *drift(logs),
           *repeated_findings(workspace, logs), *reviewer_precision(logs),
           *model_limits(logs), *words(workspace, logs), *skills(logs, workspace), *hooks(logs), *old_debts(workspace)]
    seen, unique = set(), []
    for f in out:
        if f.id not in seen:
            seen.add(f.id)
            unique.append(f)
    return unique


# --- at the end of a run
def on_run_end(workspace: Workspace, run_data: dict) -> list[str]:
    """Save the issues the gate and bug-after-push detectors find for this run, once each. Returns their ids."""
    from mush import debts
    task_id = run_data.get("task_id")
    if not task_id:
        return []
    logs = all_logs(workspace)
    found = [f for f in [*gate_repeats(logs), *bugs_after_push(workspace, logs)]
             if f"run:{run_data.get('id')}" in f.evidence or f"task:{task_id}" in f.evidence]
    existing = {str(n.get("summary")) for n in debts.all_items(workspace, "issue")}
    made = []
    for f in found:
        if f.text in existing or not f.task:
            continue
        try:
            made.append(debts.add(workspace, "issue", debts.Item(f.text), f.task, f.detector, "",
                                  "Found by mush in its records: " + ", ".join(f.evidence[:6]), []))
            existing.add(f.text)
        except (ValueError, OSError):
            continue
    return made


def lessons_of_run(workspace: Workspace, run_data: dict) -> list[str]:
    """lessons-on-end: the findings of this run that were already found in another task. Each becomes a proposal
    in `mush calibrate` (a rule, or a check when a rule already says it); nothing changes without the person."""
    titles = {t for r in run_data.get("reviews") or [] if isinstance(r, dict) for t in r.get("titles") or []}
    if not titles:
        return []
    found = [f for f in repeated_findings(workspace, all_logs(workspace))
             if any(f'"{t}"' in f.text for t in titles)]
    return [f"{f.text}; `mush calibrate` proposes it" for f in found if f.detector != "old cases"]


def lines(found: list[Finding]) -> list[str]:
    if not found:
        return ["nothing found"]
    return [f"[{f.id}] {f.detector}: {f.text}" + (f" ({f.task})" if f.task else "") for f in found]


def as_json(found: list[Finding]) -> str:
    return json.dumps([f.as_dict() for f in found], indent=2, ensure_ascii=False)
