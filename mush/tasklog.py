"""Task logs: one line per run of a task, kept after the run folder is cleaned (plans/core.md, C).

`.mush/task-logs/<task>.jsonl` (local, git-ignored), one JSON line per run, written when the run ends (a run that
ends again after a resume replaces its line). The inputs and outputs stay in the run records; the log keeps numbers:

| key | what |
|---|---|
| `run`, `flow`, `status`, `reason`, `started`, `ended`, `seconds` | the run |
| `calls`, `failed_calls`, `tokens` (`input`, `cached`, `output`) | every agent call |
| `steps` | per step (node): calls, failed, seconds, tokens in and out, models, skills |
| `models` | per model: calls, failed, seconds |
| `hooks` | each hook that ran: event, flow, status |
| `gate_fails`, `proof_fails`, `review_findings` | the checks that failed, and the review findings |
| `person` | how many times the run asked the person and got an answer (the main number: talks per task) |
| `issues`, `debts`, `fixes`, `lessons` | what the run found or closed |
| `stuck`, `switches` | the stuck ladder and fallbacks |
"""

from __future__ import annotations

import json
from collections import defaultdict
from datetime import datetime
from pathlib import Path

from mush.workspace import Workspace

ENDED = ("done", "stopped", "failed", "rejected", "blocked")


def folder(workspace: Workspace) -> Path:
    return workspace.state / "task-logs"


def path_of(workspace: Workspace, task_id: str) -> Path:
    return folder(workspace) / f"{task_id}.jsonl"


def seconds_between(start: str, end: str) -> float:
    try:
        return round((datetime.fromisoformat(end) - datetime.fromisoformat(start)).total_seconds(), 1)
    except (TypeError, ValueError):
        return 0.0


def node_skills(run_folder: Path | None, flow: str) -> dict[str, list[str]]:
    """The skills of each step, from the run's snapshot (the frozen config)."""
    if run_folder is None:
        return {}
    path = run_folder / "snapshot" / "config.json"
    try:
        frozen = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    import tomllib
    from mush.flows import prompts
    definition = (frozen.get("flows") or {}).get(flow)
    if not isinstance(definition, dict):   # a built-in flow the workspace does not change
        try:
            definition = tomllib.loads((Path(prompts.__file__).parent / "builtin" / f"{flow}.toml").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            definition = None
    nodes = definition.get("nodes", []) if isinstance(definition, dict) else []
    agents = frozen.get("agents") or {}
    out = {}
    for node in nodes:
        if isinstance(node, dict) and node.get("id"):
            try:
                out[node["id"]] = prompts.step_skills(node, agents)
            except Exception:   # an odd node gives no skills
                out[node["id"]] = []
    return out


def count_gate_fails(data: dict) -> int:
    fails = 0
    for attempts in (data.get("attempts") or {}).values():
        for attempt in attempts if isinstance(attempts, list) else []:
            if not isinstance(attempt, dict):
                continue
            if "gate_ok" in attempt:
                fails += 0 if attempt["gate_ok"] else 1
            elif "\nFAIL " in "\n" + str(attempt.get("gate", "")):   # runs before gate_ok was kept
                fails += 1
    free = data.get("free") or {}
    fails += int((free.get("fails") or {}).get("gate-on-done", 0)) if isinstance(free, dict) else 0
    return fails


def gate_outputs(data: dict) -> list[str]:
    out = []
    for attempts in (data.get("attempts") or {}).values():
        for attempt in attempts if isinstance(attempts, list) else []:
            if not isinstance(attempt, dict):
                continue
            failed = attempt.get("gate_ok") is False or ("gate_ok" not in attempt and "\nFAIL " in "\n" + str(attempt.get("gate", "")))
            if failed:
                out.append(str(attempt.get("gate", "")))
    free = data.get("free") if isinstance(data.get("free"), dict) else {}
    return out + [str(x) for x in free.get("gate_outputs") or []]


def signature(output: str) -> str:
    """The first failing line of a gate output, without numbers, times and hashes: the same failure gets the same
    text in two runs."""
    import re
    lines = [l.strip() for l in output.splitlines() if l.strip()]
    line = next((l for l in lines if l.startswith("FAIL")), None) or next(
        (l for l in lines if re.search(r"\b(error|failed|FAILED|Error)\b", l)), lines[0] if lines else "")
    line = re.sub(r"\(\d+(\.\d+)?s\)", "", line)
    line = re.sub(r"\b[0-9a-f]{7,40}\b", "<hash>", line)
    line = re.sub(r"\d+", "<n>", line)
    return " ".join(line.split())[:200]


def changed_files(data: dict) -> list[str]:
    from mush.flows import scan
    found: list[str] = []
    diffs = [data.get("diff") or ""]
    for node in (data.get("nodes") or {}).values():
        result = node.get("result") if isinstance(node, dict) else None
        if isinstance(result, dict) and isinstance(result.get("diff"), str):
            diffs.append(result["diff"])
    for diff in diffs:
        for f in scan.files(diff):
            if f not in found:
                found.append(f)
    return found[:200]


def summarize(data: dict, run_folder: Path | None = None) -> dict:
    calls = data.get("calls") or []
    tokens = {"input": 0, "cached": 0, "output": 0}
    steps: dict[str, dict] = defaultdict(lambda: {"calls": 0, "failed": 0, "seconds": 0.0, "input": 0, "output": 0,
                                                 "models": []})
    models: dict[str, dict] = defaultdict(lambda: {"calls": 0, "failed": 0, "seconds": 0.0})
    for call in calls:
        t = call.get("tokens") or {}
        for key in tokens:
            tokens[key] += int(t.get(key, 0) or 0)
        step = steps[str(call.get("node") or call.get("role") or "?")]
        step["calls"] += 1
        step["failed"] += 0 if call.get("ok", True) else 1
        step["seconds"] = round(step["seconds"] + float(call.get("seconds") or 0), 1)
        step["input"] += int(t.get("input", 0) or 0) + int(t.get("cached", 0) or 0)
        step["output"] += int(t.get("output", 0) or 0)
        agent = str(call.get("agent") or "?")
        if agent not in step["models"]:
            step["models"].append(agent)
        model = models[agent]
        model["calls"] += 1
        model["failed"] += 0 if call.get("ok", True) else 1
        model["seconds"] = round(model["seconds"] + float(call.get("seconds") or 0), 1)
    skills = node_skills(run_folder, str(data.get("flow") or ""))
    for name, step in steps.items():
        step["skills"] = skills.get(name, [])
    hooks = []
    for event in data.get("triggers") or []:
        for hook in event.get("triggers") or []:
            hooks.append({"event": event.get("event"), "flow": hook.get("flow"), "status": hook.get("status")})
    goals = data.get("goals") or {}
    checks = goals.get("checks") if isinstance(goals, dict) else None
    proof_fails = sum(1 for c in checks or [] if isinstance(c, dict) and c.get("ok") is False)
    proof_fails += sum(1 for h in hooks if h["event"] == "proof.fail")
    findings = 0
    for node in (data.get("nodes") or {}).values():
        result = node.get("result") if isinstance(node, dict) else None
        if isinstance(result, dict) and isinstance(result.get("findings"), list):
            findings += len(result["findings"])
    ended = str(data.get("updated") or "")
    return {
        "run": data.get("id"), "flow": data.get("flow"), "status": data.get("status"), "reason": str(data.get("reason") or "")[:300],
        "started": data.get("started"), "ended": ended, "seconds": seconds_between(str(data.get("started") or ""), ended),
        "call_seconds": round(sum(float(c.get("seconds") or 0) for c in calls), 1),
        "calls": len(calls), "failed_calls": sum(1 for c in calls if not c.get("ok", True)), "tokens": tokens,
        "steps": dict(steps), "models": dict(models), "hooks": hooks,
        "gate_fails": count_gate_fails(data), "proof_fails": proof_fails, "review_findings": findings,
        "person": int(data.get("person", 0) or 0), "issues": list(data.get("issues") or []),
        "gate_signatures": sorted({signature(o) for o in gate_outputs(data) if o.strip()}),
        "files": changed_files(data), "asks": [a.get("question", "") for a in data.get("person_asks") or []
                                               if a.get("kind") == "ask"],
        "outside": list(((data.get("nodes") or {}).get("write") or {}).get("result", {}).get("outside") or [])
        if isinstance((data.get("nodes") or {}).get("write"), dict) else [],
        "goals_not_met": sum(1 for c in ((data.get("goals") or {}).get("checks") or []) if isinstance(c, dict)
                             for r in c.get("results") or [] if r.get("check") == "judge" and r.get("status") == "failed")
        if isinstance(data.get("goals"), dict) else 0,
        "debts": list(data.get("debts") or []), "fixes": list(data.get("fixes") or []),
        "lessons": len(data.get("learned") or []),
        "stuck": int((data.get("free") or {}).get("ladder") or 0) if isinstance(data.get("free"), dict) else 0,
        "switches": len(data.get("switches") or []),
        # plans/flows.md step 7: reviewer precision (kept / raw) and the kept finding titles
        "review_raw": sum(int(r.get("raw", 0) or 0) for r in data.get("reviews") or [] if isinstance(r, dict)),
        "review_kept": sum(int(r.get("kept", 0) or 0) for r in data.get("reviews") or [] if isinstance(r, dict)),
        "finding_titles": sorted({t for r in data.get("reviews") or [] if isinstance(r, dict) for t in r.get("titles") or []}),
    }


def write(workspace: Workspace, task_id: str, line: dict) -> Path:
    path = path_of(workspace, task_id)
    path.parent.mkdir(parents=True, exist_ok=True)
    kept = [x for x in read(workspace, task_id) if x.get("run") != line.get("run")]
    kept.append(line)
    kept.sort(key=lambda x: str(x.get("started") or ""))
    path.write_text("".join(json.dumps(x, ensure_ascii=False) + "\n" for x in kept), encoding="utf-8", newline="\n")
    return path


def record(workspace: Workspace, run_data: dict, run_folder: Path | None = None) -> Path | None:
    """Write the line of an ended run into its task's log. A run with no task writes nothing."""
    task_id = run_data.get("task_id")
    if not task_id or run_data.get("status") not in ENDED:
        return None
    return write(workspace, task_id, summarize(run_data, run_folder))


def read(workspace: Workspace, task_id: str) -> list[dict]:
    path = path_of(workspace, task_id)
    if not path.is_file():
        return []
    out = []
    for line in path.read_text(encoding="utf-8").splitlines():
        try:
            out.append(json.loads(line))
        except ValueError:
            continue
    return out


def total(lines: list[dict]) -> dict:
    """The sums of a task over its runs."""
    out = {"runs": len(lines), "seconds": 0.0, "call_seconds": 0.0, "calls": 0, "failed_calls": 0, "input": 0, "cached": 0, "output": 0,
           "person": 0, "gate_fails": 0, "proof_fails": 0, "review_findings": 0, "issues": 0, "debts": 0,
           "done": 0, "stuck": 0, "switches": 0}
    for line in lines:
        out["seconds"] = round(out["seconds"] + float(line.get("seconds") or 0), 1)
        out["call_seconds"] = round(out["call_seconds"] + float(line.get("call_seconds") or 0), 1)
        for key in ("calls", "failed_calls", "person", "gate_fails", "proof_fails", "review_findings", "stuck", "switches"):
            out[key] += int(line.get(key) or 0)
        for key in ("input", "cached", "output"):
            out[key] += int((line.get("tokens") or {}).get(key) or 0)
        out["issues"] += len(line.get("issues") or [])
        out["debts"] += len(line.get("debts") or [])
        out["done"] += 1 if line.get("status") == "done" else 0
    return out


def rebuild(workspace: Workspace) -> int:
    """Write the logs again from the run folders that still exist (after `mush tasks migrate`)."""
    from mush.flows import runs
    count = 0
    for run in runs.all_runs(workspace):
        if record(workspace, run.data, run.folder):
            count += 1
    return count


def lines_for(workspace: Workspace, task_id: str) -> list[str]:
    found = read(workspace, task_id)
    if not found:
        return [f"{task_id}: no log yet (a line is written when a run of the task ends)"]
    t = total(found)
    out = [f"{task_id}: {t['runs']} run(s), {t['done']} done, {t['seconds']} s from start to end, "
           f"{t['call_seconds']} s in model calls, {t['calls']} call(s) "
           f"({t['failed_calls']} failed), tokens {t['input']} in, {t['cached']} cached, {t['output']} out",
           f"person asked {t['person']} time(s); gate fails {t['gate_fails']}, proof fails {t['proof_fails']}, "
           f"review findings {t['review_findings']}; issues {t['issues']}, debts {t['debts']}"]
    for line in found:
        out.append(f"- {line['run']}  {line['flow']}  {line['status']}  {line['seconds']} s  {line['calls']} call(s)  "
                   f"person {line['person']}")
        for name, step in (line.get("steps") or {}).items():
            out.append(f"    {name}: {step['calls']} call(s), {step['seconds']} s, {step['input']} in, {step['output']} out, "
                       f"{', '.join(step['models'])}" + (f"; skills {', '.join(step['skills'])}" if step.get("skills") else ""))
    return out
