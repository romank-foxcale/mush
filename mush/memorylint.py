"""The memory lint: a health check of the memory folder (SPEC: The memory folder, "The memory lint").

Part 1 is this script, no model: duplicates, links to superseded facts, facts with no evidence, facts and lessons no
prompt used, and dictionary problems. Part 2 is the agent review in the system flow `memory-lint` (script, agent,
approve): one call reads every active fact, the lessons, the dictionary and the part 1 result, and reports
contradictions, stale facts, facts to merge and words to add. It never edits a fact; the person does.

When it runs:
- on its own, after every `[memory] lint_every` (default 20) work runs that ended since the last lint: the next work
  run starts it in the background (`mush memory lint --auto`), so the run does not wait;
- on demand (`mush memory lint`, the Lint button), only when more than `[memory] lint_min` (default 5) work runs
  ended since the last lint.

A work run is one run of a flow that is not a system flow (note, triage, digest, learn, skill-check, memory-lint),
that ended (done, stopped, failed, rejected, blocked). `.mush/memory-lint.json` keeps the time of the last lint. Each
lint writes its report to `.mush/memory-lint/<time>.md` and trims the use log to the last 90 days.
"""

from __future__ import annotations

import json
import re
import subprocess
import sys
import time
from dataclasses import dataclass
from itertools import combinations
from pathlib import Path
from typing import Callable

from mush import dictionary, napkin, notes, recall
from mush.workspace import Workspace

EVERY, MIN = 20, 5
STATE = Path(".mush") / "memory-lint.json"
REPORTS = Path(".mush") / "memory-lint"
ENDED = ("done", "stopped", "failed", "rejected", "blocked")
OVERLAP = 0.6       # two facts (or lessons) that share this part of their words may be one
UNUSED_DAYS = 90
NOT_WORK = ("note", "triage", "digest", "learn", "skill-check", "memory-lint", "chat")


@dataclass(frozen=True)
class Finding:
    kind: str       # duplicate, link, evidence, unused, dictionary, invalid
    where: str
    message: str

    def __str__(self) -> str:
        return f"{self.kind}: {self.where}: {self.message}"


def settings(config_data: dict) -> tuple[int, int]:
    table = config_data.get("memory", {}) if isinstance(config_data.get("memory"), dict) else {}
    every, least = table.get("lint_every", EVERY), table.get("lint_min", MIN)
    ok = lambda v: isinstance(v, int) and not isinstance(v, bool) and v > 0
    return (every if ok(every) else EVERY), (least if ok(least) else MIN)


# --- when
def last(root: Path) -> dict:
    try:
        return json.loads((root / STATE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def runs_since(workspace: Workspace) -> int:
    """Work runs that ended after the last lint (all of them before the first)."""
    from mush.flows import runs
    since = str(last(workspace.root).get("when", ""))
    base = runs.folder(workspace)
    count = 0
    if base.is_dir():
        for path in base.iterdir():
            data = runs.summary(path)
            if not data or data.get("flow") in NOT_WORK or data.get("trigger_of") or data.get("status") not in ENDED:
                continue
            if str(data.get("updated") or data.get("started") or "") > since:
                count += 1
    return count


def can_start(workspace: Workspace, done: int | None = None) -> tuple[bool, str]:
    """On demand: only when more than `lint_min` work runs ended since the last lint."""
    _, least = settings(workspace.config.data)
    if done is None:
        done = runs_since(workspace)
    if done > least:
        return True, f"{done} work run(s) ended since the last lint"
    return False, (f"only {done} work run(s) ended since the last lint; the lint runs after more than {least} "
                   f"({least + 1 - done} more), and on its own after {settings(workspace.config.data)[0]}")


def due(workspace: Workspace) -> bool:
    return runs_since(workspace) >= settings(workspace.config.data)[0]


def mark(root: Path, report: Path | None, findings: int, status: str = "done") -> None:
    path = root / STATE
    path.parent.mkdir(parents=True, exist_ok=True)
    data = {"when": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "status": status, "findings": findings}
    if report is not None:
        data["report"] = report.relative_to(root).as_posix()
    path.write_text(json.dumps(data, indent=1) + "\n", encoding="utf-8", newline="\n")


def start_auto(workspace: Workspace) -> bool:
    """Start `mush memory lint --auto` in the background when it is due. Marks the lint as started first, so the
    next run does not start a second one. Never raises: a run must not fail on it."""
    try:
        if not due(workspace):
            return False
        mark(workspace.root, None, 0, "started")
        flags = getattr(subprocess, "DETACHED_PROCESS", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
        subprocess.Popen([sys.executable, "-m", "mush", "memory", "lint", "--auto"], cwd=workspace.root,
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                         creationflags=flags, start_new_session=not flags)
        return True
    except (OSError, ValueError):
        return False


# --- part 1: the script
def _words(text: str) -> set[str]:
    return {w for w in re.findall(r"\w{3,}", text.lower())} - recall.STOP


def _similar(a: str, b: str) -> bool:
    x, y = _words(a), _words(b)
    return bool(x and y) and len(x & y) / min(len(x), len(y)) >= OVERLAP and len(x & y) >= 3


def check(workspace: Workspace, now: float | None = None) -> list[Finding]:
    all_notes = notes.load(workspace)
    active = [n for n in all_notes if n.get("status") == "active"]
    superseded = {n.path for n in all_notes if n.get("status") == "superseded"}
    lessons = napkin.load(workspace)
    out: list[Finding] = [Finding("invalid", e.split(":", 1)[0], e.split(":", 1)[1].strip() if ":" in e else e)
                          for e in notes.validate(workspace, all_notes)]
    for a, b in combinations(active, 2):
        if _similar(str(a.get("summary")), str(b.get("summary"))):
            out.append(Finding("duplicate", f"{a.path}, {b.path}", "the summaries share most words: one fact, or two?"))
    for a, b in combinations(lessons, 2):
        if _similar(a.text, b.text):
            out.append(Finding("duplicate", f"napkin [{a.id}], [{b.id}]", "the lessons share most words"))
    for x in lessons:
        for n in active:
            if _similar(x.text, f"{n.get('summary')} {n.body}") and _similar(x.text, str(n.get("summary"))):
                out.append(Finding("duplicate", f"napkin [{x.id}], {n.path}", "the lesson is already this fact: drop it"))
    for n in active:
        for target in n.related:
            if target in superseded:
                out.append(Finding("link", n.path, f"links to {target}, which is superseded"))
        if not n.get("evidence"):
            out.append(Finding("evidence", n.path, "no evidence: name the file, PR or run it comes from"))
    used = recall.uses(workspace.root)
    log = workspace.root / recall.USE_LOG
    if log.is_file():
        first = next((json.loads(line).get("when", "") for line in log.read_text(encoding="utf-8").splitlines()[:1]), "")
        cutoff = time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime((now or time.time()) - UNUSED_DAYS * 86400))
        if first and first <= cutoff:   # the log covers the whole window: a fact missing from it was not used
            for n in active:
                if used.get(n.path, {}).get("last", "") < cutoff and n.get("kind") != "rule":
                    out.append(Finding("unused", n.path, f"no prompt got it in {UNUSED_DAYS} days"))
            for x in lessons:
                if used.get(f"napkin:{x.id}", {}).get("last", "") < cutoff:
                    out.append(Finding("unused", f"napkin [{x.id}]", f"no prompt got it in {UNUSED_DAYS} days"))
    areas = set(workspace.config.data.get("areas", {}) or {})
    path = dictionary.location(workspace.root)
    if path.is_file():
        entries, problems = dictionary.parse(path.read_text(encoding="utf-8-sig"))
        rel = path.relative_to(workspace.root).as_posix()
        out += [Finding("dictionary", rel, p) for p in problems + dictionary.check(entries, areas)]
    return out


def trim_uses(root: Path, now: float | None = None) -> None:
    """Keep the last UNUSED_DAYS days of the use log."""
    log = root / recall.USE_LOG
    if not log.is_file():
        return
    cutoff = time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime((now or time.time()) - UNUSED_DAYS * 86400))
    keep = [line for line in log.read_text(encoding="utf-8").splitlines()
            if line.strip() and json.loads(line).get("when", "") >= cutoff]
    log.write_text("".join(line + "\n" for line in keep), encoding="utf-8", newline="\n")


# --- part 2: the agent review
def memory_text(workspace: Workspace) -> str:
    """Every active fact, the lessons and the dictionary, as the review reads them."""
    from mush.flows import prompts
    active = [n for n in notes.load(workspace) if n.get("status") == "active"]
    facts = "\n".join(f"- {n.path} ({n.get('kind')}, {n.area or 'workspace'}): {n.get('summary')}" for n in active)
    lessons = "\n".join(f"- [{x.id}] {x.text}" for x in napkin.load(workspace))
    words = dictionary.render(dictionary.load(workspace.root))
    return "\n\n".join([prompts.block("FACTS", "", facts or "None."), prompts.block("LESSONS", "", lessons or "None."),
                        prompts.block("DICTIONARY", "", words or "None.")])


def review(workspace: Workspace, findings: list[Finding], call: Callable[[str], str]) -> str:
    from mush.flows import prompts, system
    config = workspace.config
    read = system.steps(config, "memory-lint", "memory")
    sections = [("Memory", memory_text(workspace))]
    if "lint check" in read:
        sections.append(("Script check", "\n".join(str(f) for f in findings) or "No problems."))
    reply = call(system.prompt(config, "memory-lint", sections))
    return prompts.from_header("memory-lint", reply) or reply.strip()


def run(workspace: Workspace, call: Callable[[str], str] | None) -> tuple[Path, list[Finding], str]:
    """Part 1, then part 2 when `call` is given; write the report; mark the lint. Returns (report, findings, review)."""
    findings = check(workspace)
    text = ""
    if call is not None:
        try:
            text = review(workspace, findings, call)
        except ValueError as error:
            text = f"The agent review failed: {error}"
    stamp = time.strftime("%Y%m%d-%H%M%S")
    report = workspace.root / REPORTS / f"{stamp}.md"
    report.parent.mkdir(parents=True, exist_ok=True)
    body = [f"# Memory lint {stamp}", "", "## Script check", "",
            *([f"- {f}" for f in findings] or ["No problems."]), ""]
    if text:
        body += ["## Agent review", "", text, ""]
    report.write_text("\n".join(body), encoding="utf-8", newline="\n")
    trim_uses(workspace.root)
    mark(workspace.root, report, len(findings))
    return report, findings, text


def latest(root: Path) -> tuple[dict, str]:
    """The state of the last lint and its report text ('' when there is none)."""
    state = last(root)
    report = root / state["report"] if state.get("report") else None
    return state, (report.read_text(encoding="utf-8") if report and report.is_file() else "")
