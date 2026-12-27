"""Test goals and the proof check (plans/proof.md).

Before the code, a run fixes its test goals in `goals.toml`: the input, the output, and one `[[goal]]` per thing the
result must do, each with a check:

| check | how mush checks it |
|---|---|
| `test` | runs `run` (the test command) where the gate runs; the files in `test` are fixed by hash |
| `command` | runs `run`; `pass` says what counts: `exit 0` (default), `exit <n>` or `contains: <text>` |
| `judge` | a judge model, not the writer, compares the change with the goal text: MET or NOT MET, with evidence |

The current goals live in the run folder (`.mush/runs/<id>/goals.toml`), which no agent container mounts; each
version is kept (`goals/v<n>.toml`). Only the person changes them (`mush goals edit`). After the agent says DONE, the
proof check runs every goal; a goal that is not met raises `proof.fail`, and the failed goals go back to the agent.
"""

from __future__ import annotations

import hashlib
import json
import re
import tomllib
from datetime import datetime
from pathlib import Path
from typing import Any

CHECKS = ("test", "command", "judge")
KEYS = {"id", "text", "check", "run", "test", "pass", "repo", "why"}
TOP = {"task", "input", "output", "goal"}
ID = re.compile(r"[A-Za-z0-9_-]+")
PASS = re.compile(r"^(exit\s+-?\d+|contains:\s*\S.*)$")
FILE = "goals.toml"


class GoalsError(Exception):
    pass


def settings_problems(data: dict[str, Any]) -> list[tuple[str, str]]:
    """`[proof]`: `goals` (true turns the goals step on; off by default until an eval shows that it pays, plans/proof.md)."""
    table = data.get("proof", {})
    if not isinstance(table, dict):
        return [("proof", "a table: goals")]
    out = [("proof." + k, f"unknown key '{k}'; the key is goals") for k in sorted(set(table) - {"goals"})]
    if "goals" in table and not isinstance(table["goals"], bool):
        out.append(("proof.goals", "true or false"))
    return out


def step_on(data: dict[str, Any]) -> bool:
    table = data.get("proof") if isinstance(data.get("proof"), dict) else {}
    return table.get("goals", False) is True


FIRST_TURN = """Before any code, fix the test goals of this task. This turn, do only this:

1. Read the task and the code. Find what goes in and what must come out.
2. Write each thing the result must do as one goal that can pass or fail. Take them from the task's "Done when". Do not add goals the task does not ask for.
3. For each goal pick the check: `test` (a test you write now, in the repository's framework; it must fail on the current code because the behaviour is missing), `command` (a command and the result it must give), or `judge` (only what no test or command can check; say why).
4. Change only test files. Do not write the code yet.
5. End the turn with the line `GOALS`, then a fenced ```toml block:

```toml
task   = "<the task in one line>"
input  = "<what goes in>"
output = "<what must come out>"

[[goal]]
id    = "g1"
text  = "<one thing the result must do>"
check = "test"
test  = "<test file, relative to the trail root>"
run   = "<the command that runs only this test, from the repo root>"
```

If the task changes only docs, or nothing can be checked, end the turn with `GOALS: NONE` and a `## Why` section.

mush then runs each goal test where the gate runs, fixes the goals and the test files, and tells you to do the task. After you say DONE, mush checks each goal; you cannot change the fixed files."""

BLOCK = re.compile(r"```toml[ \t]*\n(.*?)```", re.S)


def from_reply(text: str) -> str | None:
    """The TOML of the `## Goals` section of a goals reply, or None."""
    match = BLOCK.search(text or "")
    return match.group(1) if match else None


def problems(data: Any) -> list[str]:
    """What is wrong with a goals table (the parsed goals.toml). One message per problem."""
    if not isinstance(data, dict):
        return ["the goals are a table"]
    out = [f"unknown key '{k}'; the keys are task, input, output and [[goal]]" for k in sorted(set(data) - TOP)]
    for key in ("task", "input", "output"):
        if key in data and not isinstance(data[key], str):
            out.append(f"{key} is text")
    goals = data.get("goal")
    if not isinstance(goals, list) or not goals or not all(isinstance(g, dict) for g in goals):
        return [*out, "at least one [[goal]] with id, text and check"]
    seen: set[str] = set()
    for n, goal in enumerate(goals, 1):
        where = f"goal {goal.get('id') or n}"
        out += [f"{where}: unknown key '{k}'" for k in sorted(set(goal) - KEYS)]
        gid = goal.get("id")
        if not (isinstance(gid, str) and ID.fullmatch(gid)):
            out.append(f"{where}: id is letters, digits, '-' and '_'")
        elif gid in seen:
            out.append(f"{where}: the id is used twice")
        else:
            seen.add(gid)
        if not (isinstance(goal.get("text"), str) and goal["text"].strip()):
            out.append(f"{where}: text says what the result must do")
        check = goal.get("check")
        if check not in CHECKS:
            out.append(f"{where}: check is one of {', '.join(CHECKS)}")
            continue
        if check in ("test", "command") and not (isinstance(goal.get("run"), str) and goal["run"].strip()):
            out.append(f"{where}: a {check} goal needs run: the command that checks it")
        if check == "test":
            files = goal.get("test")
            if not files or not all(isinstance(f, str) and f.strip() for f in _many(files)):
                out.append(f"{where}: a test goal needs test: the test file (or a list of files) that mush fixes")
            elif any(Path(f).is_absolute() or ".." in Path(f).parts for f in _many(files)):
                out.append(f"{where}: test paths are relative to the trail, without '..'")
        if "pass" in goal and (check == "judge" or not (isinstance(goal["pass"], str) and PASS.match(goal["pass"].strip()))):
            out.append(f"{where}: pass is \"exit <n>\" or \"contains: <text>\" (test and command goals only)")
        if "repo" in goal and not isinstance(goal["repo"], str):
            out.append(f"{where}: repo is the name of a repo")
    return out


def _many(value: Any) -> list[str]:
    return [value] if isinstance(value, str) else list(value) if isinstance(value, list) else []


def parse(text: str) -> dict[str, Any]:
    try:
        data = tomllib.loads(text)
    except tomllib.TOMLDecodeError as error:
        raise GoalsError(f"goals.toml is not valid TOML: {error}") from None
    found = problems(data)
    if found:
        raise GoalsError("; ".join(found))
    return data


def files(data: dict[str, Any]) -> list[str]:
    """The test files the goals fix, each once, in goal order."""
    out: list[str] = []
    for goal in data.get("goal", []):
        if goal.get("check") == "test":
            out += [f.replace("\\", "/") for f in _many(goal.get("test")) if f.replace("\\", "/") not in out]
    return out


def file_hash(path: Path) -> str | None:
    return hashlib.sha256(path.read_bytes()).hexdigest() if path.is_file() else None


def text(data: dict[str, Any]) -> str:
    """The goals as the agent reads them in its prompt."""
    lines = []
    for key in ("task", "input", "output"):
        if data.get(key):
            lines.append(f"{key.capitalize()}: {data[key]}")
    lines.append("")
    for goal in data["goal"]:
        how = f"`{goal['run']}`" if goal.get("run") else "a judge compares the change with this text"
        lines.append(f"- {goal['id']}: {goal['text']} (check: {goal['check']}, {how})")
    fixed = files(data)
    if fixed:
        lines += ["", "These files are fixed; a change to them fails the attempt and is undone: " + ", ".join(fixed)]
    return "\n".join(lines).strip()


# ------------------------------------------------------------------ the run's copy


def folder(run) -> Path:
    return Path(run.folder)


def load(run) -> dict[str, Any] | None:
    path = folder(run) / FILE
    return parse(path.read_text(encoding="utf-8")) if path.is_file() else None


def save(run, raw: str, trail: Path, who: str) -> dict[str, Any]:
    """Fix the goals of a run: the current copy, a new version, and the hash of each test file in the trail."""
    data = parse(raw)
    missing = [f for f in files(data) if not (trail / f).is_file()]
    if missing:
        raise GoalsError("these goal test files are not in the trail; write the tests before the goals are fixed: "
                         + ", ".join(missing))
    base = folder(run)
    versions = base / "goals"
    versions.mkdir(parents=True, exist_ok=True)
    n = len(list(versions.glob("v*.toml"))) + 1
    (versions / f"v{n}.toml").write_text(raw, encoding="utf-8", newline="\n")
    (base / FILE).write_text(raw, encoding="utf-8", newline="\n")
    kept = base / "goals" / "fixed"
    for f in files(data):   # a copy of each fixed file: a change by the agent is undone from it
        (kept / f).parent.mkdir(parents=True, exist_ok=True)
        (kept / f).write_bytes((trail / f).read_bytes())
    hashes = {f: file_hash(trail / f) for f in files(data)}
    # the files are the truth: a run that goes on in another process reads them at its next check
    (versions / "hashes.json").write_text(json.dumps({"version": n, "hashes": hashes}, indent=2), encoding="utf-8")
    state = run.data.setdefault("goals", {})
    state.update(version=n, hashes=hashes)
    state.setdefault("versions", []).append({"version": n, "by": who, "time": datetime.now().isoformat(timespec="seconds"),
                                             "goals": [g["id"] for g in data["goal"]]})
    run.save()
    return data


def fixed_state(run) -> dict[str, Any]:
    """{version, hashes} of the current goals, from the run folder (an edit from the page is seen at once)."""
    path = folder(run) / "goals" / "hashes.json"
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        state = run.data.get("goals") or {}
        return {"version": state.get("version"), "hashes": state.get("hashes") or {}}


def changed(run, trail: Path) -> list[str]:
    """The fixed test files that are not as they were when the goals were fixed."""
    hashes = fixed_state(run).get("hashes") or {}
    return [f for f, sha in hashes.items() if file_hash(trail / f) != sha]


def restore(run, trail: Path, paths: list[str]) -> None:
    """Put the fixed test files back as they were when the goals were fixed."""
    kept = folder(run) / "goals" / "fixed"
    for f in paths:
        (trail / f).parent.mkdir(parents=True, exist_ok=True)
        (trail / f).write_bytes((kept / f).read_bytes())


def passes(goal: dict[str, Any], code: int | None, output: str) -> bool:
    rule = (goal.get("pass") or "exit 0").strip()
    if code is None:
        return False
    if rule.startswith("contains:"):
        return rule.split(":", 1)[1].strip() in output
    return code == int(rule.split()[1])


def repo_of(goal: dict[str, Any], repos: dict[str, str]) -> str | None:
    """The repo a goal runs in: its `repo`, the only repo, or the first folder of its test path when that is a repo."""
    if goal.get("repo"):
        return goal["repo"]
    if len(repos) <= 1:
        return next(iter(repos), "workspace")
    first = (_many(goal.get("test")) or [""])[0].replace("\\", "/").split("/")[0]
    return first if first in repos else None


VERDICT = re.compile(r"^\s*[-*]\s*`?([A-Za-z0-9_-]+)`?\s*:\s*(MET|NOT MET)\s*\|?\s*(.*)$", re.M)


def verdicts(text: str) -> dict[str, tuple[str, str]]:
    """The goal judge's lines: {goal id: ("passed" or "failed", evidence)}."""
    return {m.group(1): ("passed" if m.group(2) == "MET" else "failed", m.group(3).strip()) for m in VERDICT.finditer(text or "")}


def prove(run, trail: Path, repos: dict[str, str], runner, say=lambda text: None, judge=None) -> dict[str, Any]:
    """The proof check: the fixed files first, then each goal. runner(repo, command) -> (exit code or None, output);
    judge(goals) -> {id: (status, text)} for the judge goals, or None (they stay pending).
    Returns {ok, results: [{id, check, status, output, seconds}], changed}."""
    data = load(run)
    if data is None:
        return {"ok": True, "results": [], "changed": [], "none": True}
    moved = changed(run, trail)
    if moved:
        restore(run, trail, moved)
    results = []
    for goal in data["goal"]:
        entry = {"id": goal["id"], "text": goal["text"], "check": goal["check"]}
        if goal["check"] == "judge":
            entry.update(status="pending", output="")
        else:
            repo = repo_of(goal, repos)
            start = datetime.now()
            if repo is None:
                code, output = None, "the goal names no repo, and its test path does not start with one"
            else:
                say(f"goal {goal['id']}: {goal['run']}")
                code, output = runner(repo, goal["run"])
            entry.update(status="passed" if passes(goal, code, output) else "failed", output=(output or "")[-3000:],
                         seconds=round((datetime.now() - start).total_seconds(), 1), exit=code)
        results.append(entry)
    asked = [g for g in data["goal"] if g["check"] == "judge"]
    if asked and judge is not None:
        say(f"goal judge: {len(asked)} goal(s)")
        from mush.flows.handoffs import Invalid
        try:
            found = judge(asked)
        except Invalid:
            raise
        except Exception as error:
            found = {g["id"]: ("failed", f"the goal judge could not run: {type(error).__name__}: {error}") for g in asked}
        for entry in results:
            if entry["check"] == "judge":
                status, why = found.get(entry["id"], ("failed", "the goal judge gave no verdict for this goal"))
                entry.update(status=status, output=why)
    ok = not moved and all(r["status"] != "failed" for r in results)
    record = {"time": datetime.now().isoformat(timespec="seconds"), "version": fixed_state(run).get("version"),
              "ok": ok, "changed": moved, "results": results}
    run.data.setdefault("goals", {}).setdefault("checks", []).append(record)
    run.save()
    return record


def report(record: dict[str, Any]) -> str:
    """The proof result as the agent reads it after a failure."""
    lines = []
    if record.get("changed"):
        lines.append("These fixed test files were changed; the change is not allowed and is undone: "
                     + ", ".join(record["changed"]))
    failed = [r for r in record["results"] if r["status"] == "failed"]
    for r in failed:
        lines.append(f"- {r['id']} FAILED: {r['text']}\n```\n{r['output'][-1500:]}\n```")
    passed = [r["id"] for r in record["results"] if r["status"] == "passed"]
    if passed:
        lines.append("Passed: " + ", ".join(passed))
    return "\n".join(lines)
