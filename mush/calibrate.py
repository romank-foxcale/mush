"""Calibration: mush proposes changes to itself from its records; the person says yes or no to each one
(plans/core.md, E). It never changes mush on its own.

1. **Detect** (`mush.detect`, code, no model): findings from the task logs and the memory.
2. **Propose** (the system flow `calibrate`, one model call, role `calibrate`): one proposal per finding, each about
   one part (a skill, a prompt, a flow, a hook, a setting, the dictionary, a lesson), with its evidence, the number
   it should improve, and when it can, an exact edit. `--script` skips the model: each finding is its own proposal.
3. **Decide**: `mush calibrate yes <id>` / `no <id> [why]`, the Calibration page, or the chat agent with the same
   commands. A yes applies the edit:
   - `word <word> | <meaning>`: a row in `memory/dictionary.md`;
   - `lesson <text>`: a lesson in the napkin;
   - `toml <dotted.key> = <TOML value>`: a setting in `mush.toml` (the old value is kept for undo);
   - `replace <path>` with the old and the new text: an exact, unique replace in a workspace file (kept for undo).
   An edit of a built-in part of mush (a file outside the workspace) is never made: mush writes it to
   `.mush/calibration/upstream/<id>.md`, as the text of a mush pull request. A proposal with no edit is a note for
   the person; a yes records it as done by hand.
4. **Check the effect**: each applied change keeps its number before; after 10 more tasks with an ended run, mush
   computes the number again. A change that made it worse is marked; `mush calibrate undo <id>` puts the old value or
   text back.

Local state, in `.mush/calibration/`: `pending.json` (the proposals that wait), `changes.jsonl` (each decision and
each applied change, with its number before and after), `upstream/` and the reports.
"""

from __future__ import annotations

import json
import re
import time
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Callable

from mush import detect
from mush.workspace import Workspace

AFTER_TASKS = 10
LOWER_IS_BETTER = True   # every number a detector names counts something bad (fails, asks, days)


class CalibrationError(ValueError):
    pass


@dataclass
class Proposal:
    id: str
    finding: str
    title: str
    part: str = ""
    change: str = ""
    edit: str = ""
    number: str = ""
    why: str = ""
    task: str = ""
    evidence: list[str] = field(default_factory=list)
    revision: str = ""
    target: str = ""
    trial: dict = field(default_factory=dict)


def folder(workspace: Workspace) -> Path:
    return workspace.state / "calibration"


def pending(workspace: Workspace) -> list[Proposal]:
    path = folder(workspace) / "pending.json"
    try:
        return [Proposal(**p) for p in json.loads(path.read_text(encoding="utf-8"))]
    except (OSError, ValueError, TypeError):
        return []


def save_pending(workspace: Workspace, items: list[Proposal]) -> None:
    path = folder(workspace) / "pending.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    from mush.intelligence import approval, save
    for p in items:
        approval.bind(workspace,p)
    save(path,[asdict(p) for p in items])


def changes(workspace: Workspace) -> list[dict]:
    path = folder(workspace) / "changes.jsonl"
    if not path.is_file():
        return []
    out = []
    for line in path.read_text(encoding="utf-8").splitlines():
        try:
            out.append(json.loads(line))
        except ValueError:
            continue
    return out


def write_changes(workspace: Workspace, items: list[dict]) -> None:
    path = folder(workspace) / "changes.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    from mush.tomledit import atomic_write
    atomic_write(path, "".join(json.dumps(x, ensure_ascii=False) + "\n" for x in items).encode())


# --- numbers
def metric(logs: dict[str, list[dict]], name: str) -> float | None:
    """The value of a number over the task logs given, per task. None when it cannot be computed."""
    if not logs or not name:
        return None
    n = len(logs)
    lines = [x for ls in logs.values() for x in ls]
    total: float
    if name == "person per task":
        total = sum(int(x.get("person") or 0) for x in lines)
    elif name == "gate fails":
        total = sum(int(x.get("gate_fails") or 0) for x in lines)
    elif name == "goals not met":
        total = sum(int(x.get("goals_not_met") or 0) for x in lines)
    elif name == "bugs after push":
        total = sum(1 for x in lines if x.get("flow") == "fix")
    elif name == "reviewer precision":   # the share of reported review findings that the judge kept (not per task)
        raw = sum(int(x.get("review_raw") or 0) for x in lines)
        return round(sum(int(x.get("review_kept") or 0) for x in lines) / raw, 3) if raw else None
    elif name == "files outside the areas":
        total = sum(len(x.get("outside") or []) for x in lines)
    elif m := re.fullmatch(r"failed calls of (.+)", name):
        total = sum(int(((x.get("steps") or {}).get(m.group(1)) or {}).get("failed") or 0) for x in lines)
    elif m := re.fullmatch(r"fails of (.+)", name):
        total = sum(1 for x in lines for h in x.get("hooks") or [] if h.get("flow") == m.group(1)
                    and h.get("status") not in ("done", "skipped", "off"))
    elif m := re.fullmatch(r"failed runs with (.+)", name):
        total = sum(1 for x in lines if any(m.group(1) in (s.get("skills") or []) and (s.get("failed") or x.get("status") == "failed")
                                            for s in (x.get("steps") or {}).values()))
    else:
        return None
    return round(total / n, 3)


def logs_after(workspace: Workspace, since: str) -> dict[str, list[dict]]:
    out = {}
    for task_id, lines in detect.all_logs(workspace).items():
        later = [x for x in lines if str(x.get("ended") or x.get("started") or "") >= since]
        if later:
            out[task_id] = later
    return out


def check_effects(workspace: Workspace, save: bool = True) -> list[dict]:
    """Fill in the number after each applied change that has 10 tasks since; mark a worse one. Returns the changes.
    `save=False` only computes: for a reader that holds no lock."""
    items = changes(workspace)
    touched = False
    for c in items:
        if c.get("status") != "applied" or c.get("before") is None or c.get("monitor_complete"):
            continue   # a number mush cannot compute (a word, a skill's uses) is not measured
        later = logs_after(workspace, str(c.get("time")))
        c["tasks_after"] = len(later)
        c["monitor_complete"] = len(later)>=3*AFTER_TASKS
        if len(later) >= AFTER_TASKS:
            c["after"] = metric(later, c["number"])
            if c["after"] is not None and c.get("before") is not None and c["after"] > c["before"]:
                c["worse"] = True
                c["rollout_suspended"] = True
        touched = True
    if touched and save:
        write_changes(workspace, items)
    return items


# --- propose
BLOCK = re.compile(r"^###\s+P\d+\s+\[([0-9a-f]{8})\]\s*(.+)$", re.M)


def parse(reply: str) -> list[dict]:
    """The proposals of the model's reply: `### P<k> [<finding id>] <title>`, then `Part:`, `Change:`, `Edit:`,
    `Number:`, `Why:` lines (an Edit may go on over more lines)."""
    out = []
    marks = list(BLOCK.finditer(reply))
    for i, mark in enumerate(marks):
        body = reply[mark.end(): marks[i + 1].start() if i + 1 < len(marks) else len(reply)]
        item = {"finding": mark.group(1), "title": mark.group(2).strip()}
        key = None
        for line in body.splitlines():
            head = re.match(r"^(Part|Change|Edit|Number|Why):\s*(.*)$", line)
            if head:
                key = head.group(1).lower()
                item[key] = head.group(2)
            elif key in ("edit", "change", "why") and (line.strip() or key == "edit"):
                item[key] = item.get(key, "") + "\n" + line
        out.append({k: v.strip("\n") if isinstance(v, str) else v for k, v in item.items()})
    return out


def part_text(workspace: Workspace, part: str) -> str:
    """A short text of the part a finding is about, so the model can write an exact edit."""
    from mush import triggers
    kind, _, name = part.partition(":")
    if kind == "skill":
        from mush.agents import skills as skill_files
        path = skill_files.locate(name, workspace.config.root)
        file = path / "SKILL.md" if path and path.is_dir() else path
        if file and file.is_file():
            return f"{file}:\n" + file.read_text(encoding="utf-8", errors="replace")[:3000]
    if kind == "hook":
        hook = (workspace.config.data.get("hooks") or {}).get(name)
        what = triggers.BUILTIN_HOOKS.get(name, ("", ""))[1]
        return f"[hooks.{name}] = {json.dumps(hook)}" if hook else f"built-in hook {name}: {what}"
    if kind == "model":
        return json.dumps((workspace.config.data.get("rank") or {}), ensure_ascii=False)[:2000]
    if part == "dictionary":
        path = workspace.root / "memory" / "dictionary.md"
        return path.read_text(encoding="utf-8", errors="replace")[:2000] if path.is_file() else "(no dictionary yet)"
    return ""


def propose(workspace: Workspace, found: list[detect.Finding], call: Callable[[str], str] | None) -> list[Proposal]:
    """One proposal per finding: from the model when `call` is given, else the finding as it is."""
    by_id = {f.id: f for f in found}
    made: dict[str, Proposal] = {}
    if call is not None and any(f.propose != "task" for f in found):
        from mush.flows import prompts, system
        asked = [f for f in found if f.propose != "task"]   # its edit is fixed: a new task
        listing = "\n\n".join(f"[{f.id}] {f.detector}: {f.text}\nPart: {f.part}\nEvidence: {', '.join(f.evidence[:6])}\n"
                              f"Number: {f.number.get('name', '')} = {f.number.get('value', '')}\n"
                              + (f"The part now:\n{part_text(workspace, f.part)}" if part_text(workspace, f.part) else "")
                              for f in asked)
        reply = call(system.prompt(workspace.config, "calibrate", [("Findings", listing)]))
        reply = prompts.from_header("calibrate", reply) or reply
        for item in parse(reply):
            f = by_id.get(item["finding"])
            if f is None or f.propose == "task":
                continue
            # the number keeps mush's own name, so the effect can be computed; the model's text stays in `why`
            made[f.id] = Proposal(f.id, f.id, item.get("title", f.text)[:200], item.get("part") or f.part,
                                  item.get("change", ""), item.get("edit") or default_edit(f),
                                  f.number.get("name", "") or item.get("number", ""), item.get("why", ""), f.task,
                                  f.evidence)
    for f in found:
        if f.id not in made:
            made[f.id] = Proposal(f.id, f.id, f.text[:200], f.part, default_change(f), default_edit(f),
                                  f.number.get("name", ""), "", f.task, f.evidence)
    return list(made.values())


def default_change(f: detect.Finding) -> str:
    return {"issue": "Record it as an issue of its task.", "word": "Add the word to the dictionary with its meaning.",
            "lesson": "Keep a lesson in the napkin.", "task": "Make a task that cleans them up. It starts only when you start it.", "decide": "Decide it: fix it in a task, or drop it.",
            "change": f"Look at {f.part} and change it."}.get(f.propose, "")


def default_edit(f: detect.Finding) -> str:
    if f.propose == "word":
        word = re.search(r"'([^']+)'", f.text)
        return f"word {word.group(1)} | " if word else ""
    if f.propose == "task":
        title = re.search(r'"(.+)"', f.text)
        return f"task Clean up the old cases of: {title.group(1)}" if title else ""
    return ""


def run(workspace: Workspace, call: Callable[[str], str] | None) -> tuple[list[Proposal], Path]:
    """Detect, propose and keep the proposals that wait. Findings already decided or waiting are skipped."""
    check_effects(workspace)
    decided = {c.get("id") for c in changes(workspace)}
    waiting = pending(workspace)
    known = decided | {p.id for p in waiting}
    found = [f for f in detect.findings(workspace) if f.id not in known and f.propose != "issue"]
    new = propose(workspace, found, call) if found else []
    from mush.intelligence import dependencies, policy
    if policy(workspace.root):
        new.extend(p for p in dependencies.proposals(workspace,detect.all_logs(workspace)) if p.id not in known)
    save_pending(workspace, [*waiting, *new])
    stamp = time.strftime("%Y%m%d-%H%M%S")
    report = folder(workspace) / f"{stamp}.md"
    report.write_text("\n".join([f"# Calibration {stamp}", "", f"{len(found)} new finding(s), {len(new)} proposal(s).",
                                 "", *[f"- [{p.id}] {p.title}" for p in new]]) + "\n", encoding="utf-8", newline="\n")
    state = folder(workspace) / "last.json"
    state.write_text(json.dumps({"when": time.strftime("%Y-%m-%dT%H:%M:%S"), "report": report.name}), encoding="utf-8")
    return new, report


def real_call(workspace: Workspace) -> Callable[[str], str] | None:
    """The model call of the calibrate flow's step; None when no model is set."""
    from mush.agents import Access, Request
    from mush.flows import real_runtime, system
    agent = system.model(workspace.config, "calibrate", "helper", "judge")
    if agent is None:
        return None
    runtime = real_runtime(workspace, say=lambda s: None)

    def call(prompt: str) -> str:
        reply = runtime.call(agent, Request(prompt, None, Access.TEXT, timeout=workspace.config.limits("calibrate")[0],
                                            style=system.style(workspace.config, "calibrate")))
        if not reply.ok:
            raise CalibrationError(reply.error[:300])
        return reply.text
    return call


# --- decide and apply
def find(workspace: Workspace, proposal_id: str) -> Proposal:
    for p in pending(workspace):
        if p.id == proposal_id:
            return p
    raise CalibrationError(f"no proposal {proposal_id} waits; `mush calibrate list` shows them")


def apply_edit(workspace: Workspace, p: Proposal, meaning: str = "") -> dict:
    """Make the edit of a proposal. Returns what undo needs."""
    edit = p.edit.strip()
    if not edit:
        return {"kind": "none"}
    head, _, rest = edit.partition(" ")
    if head == "dependency":
        from mush.intelligence import dependencies
        dependencies.apply(workspace,p)
        return {"kind":"file"}
    if head == "word":
        from mush import dictionary
        word, _, means = rest.partition("|")
        word, means = word.strip(), (meaning or means).strip()
        if not word or not means:
            raise CalibrationError("a word needs its meaning: `mush calibrate yes <id> --means \"...\"`")
        path = dictionary.location(workspace.root)
        old = path.read_text(encoding="utf-8") if path.is_file() else ""
        if not old:
            old_text = dictionary.TEMPLATE
        else:
            old_text = old
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(old_text.rstrip("\n") + f"\n| {word} | {means} | | |\n", encoding="utf-8", newline="\n")
        return {"kind": "file", "path": str(path), "old": old}
    if head == "task":
        from mush import tasks
        task = tasks.new(workspace, rest.strip())
        case = rest.partition(": ")[2].strip() or rest.strip()
        tasks.set_goal(workspace, task.id, f"Each place in the code with this problem is fixed: {case}. Not part of it: other changes, and a new "
                                           "behaviour. Done when: the gate passes, and the reply lists each place that was found.")
        return {"kind": "task", "task": task.id}
    if head == "lesson":
        from mush import napkin
        napkin.add(workspace, [rest.strip()], "calibration")
        return {"kind": "lesson", "text": rest.strip()}
    if head == "toml":
        key, sep, value = rest.partition("=")
        if not sep:
            raise CalibrationError("a toml edit is `toml <dotted.key> = <TOML value>`")
        import tomllib
        try:
            parsed = tomllib.loads(f"v = {value.strip()}")["v"]
        except tomllib.TOMLDecodeError as error:
            raise CalibrationError(f"the value is not TOML: {error}") from None
        path = tuple(k.strip() for k in key.strip().split("."))
        old = set_toml(workspace.config.path, path, parsed)
        return {"kind": "toml", "path": list(path), "old": old}
    if head == "replace":
        first, _, body = rest.partition("\n")
        target = (workspace.root / first.strip()).resolve()
        if not target.is_relative_to(workspace.root.resolve()):
            return upstream(workspace, p)
        match = re.search(r"<<<\n(.*?)\n===\n(.*?)\n>>>", body, re.S)
        if not match:
            raise CalibrationError("a replace edit has the old text between <<< and ===, the new between === and >>>")
        text = target.read_text(encoding="utf-8") if target.is_file() else ""
        if text.count(match.group(1)) != 1:
            raise CalibrationError(f"the old text is not once in {first.strip()}; change it by hand")
        target.write_text(text.replace(match.group(1), match.group(2)), encoding="utf-8", newline="\n")
        return {"kind": "file", "path": str(target), "old": text}
    raise CalibrationError(f"unknown edit '{head}'; edits: word, lesson, task, toml, replace")


def upstream(workspace: Workspace, p: Proposal) -> dict:
    path = folder(workspace) / "upstream" / f"{p.id}.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f"# {p.title}\n\nPart: {p.part}\n\n{p.change}\n\nEdit:\n{p.edit}\n\nWhy: {p.why}\n", encoding="utf-8",
                    newline="\n")
    return {"kind": "upstream", "path": str(path)}


def set_toml(path: Path, key: tuple[str, ...], value: object) -> object:
    """Set one value in mush.toml (its table is rewritten, the rest stays). Returns the old value (None: none)."""
    from mush.tomledit import new_block, parse as parse_doc, parse_text, read_file, save, spaced
    if len(key) < 2:
        raise CalibrationError("a toml edit names a table and a key, e.g. memory.budget")
    raw, bom, text = read_file(path)
    parsed = parse_text(text)
    if parsed.problem:
        raise CalibrationError(parsed.problem)
    table_path, name = key[:-1], key[-1]
    table = parsed.data
    for k in table_path:
        table = table.get(k) if isinstance(table, dict) else None
    table = dict(table) if isinstance(table, dict) else {}
    old = table.get(name)
    if value is None:
        table.pop(name, None)
    else:
        table[name] = value
    doc = parse_doc(text)
    plain = [(k, v) for k, v in table.items() if not isinstance(v, dict)]
    doc.blocks = spaced([b for b in doc.blocks if b.path != table_path] + ([new_block(table_path, plain)] if plain else []))
    save(path, raw, bom, doc.render())
    from mush import config as cfg
    problems = cfg.validate(parse_text(path.read_text(encoding="utf-8")).data)
    if problems:
        save(path, path.read_bytes(), bom, text)   # put the file back
        raise CalibrationError("the change makes mush.toml invalid: " + "; ".join(str(p) for p in problems[:3]))
    return old


def decide(workspace: Workspace, proposal_id: str, yes: bool, reason: str = "", meaning: str = "") -> dict:
    """The person's yes or no. A yes applies the edit and records the number before."""
    from mush.intelligence import approval
    with approval.locked(workspace):
        return _decide(workspace, proposal_id, yes, reason, meaning)


def _decide(workspace, proposal_id, yes, reason, meaning):
    from mush.intelligence import approval
    p = find(workspace, proposal_id)
    record = {"id": p.id, "title": p.title, "part": p.part, "number": p.number, "time": time.strftime("%Y-%m-%dT%H:%M:%S"),
              "reason": reason, "task": p.task}
    if yes:
        if approval.target(workspace,p):
            return approval.approve(workspace,p,record,meaning)
        undo = apply_edit(workspace, p, meaning)
        record.update(status="applied" if undo["kind"] in ("toml", "file", "lesson") else
                      "upstream" if undo["kind"] == "upstream" else "noted", undo=undo,
                      before=metric(detect.all_logs(workspace), p.number), after=None)
    else:
        record.update(status="rejected")
    items = changes(workspace)
    items.append(record)
    write_changes(workspace, items)
    save_pending(workspace, [x for x in pending(workspace) if x.id != p.id])
    return record


def undo(workspace: Workspace, change_id: str) -> dict:
    from mush.intelligence import approval
    with approval.locked(workspace):
        return _undo(workspace,change_id)


def _undo(workspace,change_id):
    items = changes(workspace)
    c = next((x for x in reversed(items) if x.get("id") == change_id and x.get("status") == "applied"), None)
    if c is None:
        raise CalibrationError(f"no applied change {change_id}")
    u = c.get("undo") or {}
    if u.get("kind") == "revision":
        from mush.intelligence import approval
        return approval.undo(workspace,c)
    if u.get("kind") == "file":
        Path(u["path"]).write_text(u.get("old", ""), encoding="utf-8", newline="\n")
    elif u.get("kind") == "toml":
        set_toml(workspace.config.path, tuple(u["path"]), u.get("old"))
    elif u.get("kind") == "lesson":
        from mush import napkin
        for lesson in napkin.load(workspace):
            if lesson.text == u.get("text"):
                napkin.drop(workspace, lesson.id)
    c["status"] = "undone"
    c["undone"] = time.strftime("%Y-%m-%dT%H:%M:%S")
    write_changes(workspace, items)
    return c


def state(workspace: Workspace, save: bool = True) -> dict:
    """For the pages: the proposals that wait and the changes with their effect."""
    items = check_effects(workspace, save)
    try:
        last = json.loads((folder(workspace) / "last.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        last = {}
    from mush.intelligence import approval
    from mush import redact
    return {"pending": [dict(asdict(p),diff=redact.text(approval.diff(workspace,p))) for p in pending(workspace)],
            "changes": [{k: v for k, v in c.items() if k != "undo"} for c in items if c.get("status") != "rejected"],
            "rejected": sum(1 for c in items if c.get("status") == "rejected"), "last": last}


def lines(workspace: Workspace) -> list[str]:
    waiting = pending(workspace)
    out = [f"{len(waiting)} proposal(s) wait for your yes or no:" if waiting else "No proposal waits."]
    for p in waiting:
        out.append(f"[{p.id}] {p.title}" + (f"  ({p.part})" if p.part else ""))
        if p.change:
            out.append(f"    change: {' '.join(p.change.split())[:300]}")
        if p.edit:
            out.append(f"    edit: {p.edit.splitlines()[0][:200]}" + (" ..." if "\n" in p.edit else ""))
        if p.number:
            out.append(f"    number: {p.number}")
    done = [c for c in changes(workspace) if c.get("status") in ("applied", "undone")]
    if done:
        out.append("")
        out.append("Changes:")
        for c in done[-10:]:
            effect = ("not measured" if c.get("before") is None else "waiting for 10 tasks" if c.get("after") is None
                      else f"{c.get('before')} -> {c.get('after')}")
            out.append(f"[{c['id']}] {c['status']}  {c['title'][:80]}  {c.get('number', '')}: {effect}"
                       + ("  WORSE: `mush calibrate undo " + c["id"] + "`" if c.get("worse") and c["status"] == "applied" else ""))
    return out


def since_days(stamp: str) -> int:
    try:
        return (datetime.now() - datetime.fromisoformat(stamp)).days
    except ValueError:
        return 0
