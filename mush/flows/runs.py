"""Run state in `.mush/runs/<id>/`: `state.json` (nodes, calls, status) and `events.jsonl` (progress).

Notes, task and repo commits are hashed. Settings and call assets are kept in the run snapshot.
"""

from __future__ import annotations

import hashlib
import json
import secrets
import time
import threading
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from mush.workspace import Workspace

STATUSES = ("running", "waiting", "done", "stopped", "failed", "blocked", "rejected")


def now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def digest(text: str) -> str:
    return hashlib.sha256(text.replace("\r\n", "\n").encode("utf-8")).hexdigest()[:16]


def inputs(workspace: Workspace, task: str, heads: dict[str, str]) -> dict[str, str]:
    notes = workspace.root / "notes"
    # the napkin grows during a run (mush.napkin): it is not an input, so it does not stop a resume
    note_text = "".join(f"{p.relative_to(notes).as_posix()}\0{p.read_text(encoding='utf-8-sig')}\0"
                        for p in sorted(notes.rglob("*.md")) if p != notes / "napkin.md") if notes.is_dir() else ""
    return {"notes": digest(note_text), "task": digest(task), "commits": digest(json.dumps(heads, sort_keys=True))}


@dataclass
class Run:
    folder: Path
    data: dict
    lock: object = field(default_factory=threading.RLock, repr=False)

    @property
    def id(self) -> str:
        return self.data["id"]

    def save(self) -> None:
        with self.lock:
            self._save()

    def _save(self) -> None:
        self.data["updated"] = now()
        tmp = self.folder / "state.json.tmp"
        tmp.write_text(json.dumps(self.data, indent=2, ensure_ascii=False), encoding="utf-8", newline="\n")
        for attempt in range(40):  # Windows refuses the replace while a reader (a scanner, `mush status`) has it open
            try:
                tmp.replace(self.folder / "state.json")
                return
            except PermissionError:
                if attempt == 39:
                    raise
                time.sleep(0.05)

    def event(self, step: str, text: str, say: Callable[[str], None] | None = None) -> None:
        with (self.folder / "events.jsonl").open("a", encoding="utf-8", newline="\n") as file:
            file.write(json.dumps({"time": now(), "step": step, "text": text}, ensure_ascii=False) + "\n")
        if say:
            say(f"[{step}] {text}")

    def events(self) -> list[dict]:
        path = self.folder / "events.jsonl"
        if not path.is_file():
            return []
        return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]

    def finish(self, status: str, reason: str = "") -> None:
        assert status in STATUSES, status
        self.data["status"], self.data["reason"] = status, reason
        self.save()

    def complete(self, node: str, result: dict, status: str = 'done') -> None:
        with self.lock:
            self.data['seq'] = self.data.get('seq', 0) + 1
            self.data['nodes'][node] = {'status': status, 'seq': self.data['seq'], 'result': result}
            self.save()

    def latest(self, key: str, default=None):
        with self.lock:
            for state in sorted(self.data['nodes'].values(), key=lambda s: s.get('seq', 0), reverse=True):
                if state['status'] == 'done' and key in state.get('result', {}):
                    return state['result'][key]
        return default

    def clear(self, nodes: set[str]) -> None:
        """Invalidate nodes and their retry and question state; keep the call history."""
        for table in ('nodes', 'loops', 'attempts', 'interview', 'interview_pending', 'pending', 'answers'):
            values = self.data.get(table, {})
            for key in list(values):
                if key in nodes or any(key.startswith((n + '-fix', n + '-q')) for n in nodes):
                    del values[key]
        self.save()


def folder(workspace: Workspace) -> Path:
    return workspace.state / "runs"


def new(workspace: Workspace, flow: str, task: str, trail: str | None, extra: dict) -> Run:
    run_id = f"{time.strftime('%Y%m%d-%H%M%S')}-{flow}-{secrets.token_hex(2)}"
    path = folder(workspace) / run_id
    path.mkdir(parents=True)
    run = Run(path, {"id": run_id, "flow": flow, "task": task, "trail": trail, "status": "running", "reason": "",
                     "started": now(), "nodes": {}, "seq": 0, "calls": [], **extra})
    run.save()
    return run


def load(workspace: Workspace, run_id: str) -> Run:
    path = folder(workspace) / run_id
    if not (path / "state.json").is_file():
        known = [r.id for r in all_runs(workspace)][:5]
        raise KeyError(f"no run '{run_id}'" + (f"; recent runs: {', '.join(known)}" if known else ""))
    return Run(path, json.loads((path / "state.json").read_text(encoding="utf-8")))


def all_runs(workspace: Workspace) -> list[Run]:
    """Newest first."""
    base = folder(workspace)
    if not base.is_dir():
        return []
    return [Run(p, json.loads((p / "state.json").read_text(encoding="utf-8")))
            for p in sorted(base.iterdir(), reverse=True) if (p / "state.json").is_file()]


def writes_per_agent(workspace: Workspace) -> dict[str, int]:
    """How often each agent wrote, over all runs: the least-used writer gets the next write."""
    counts: dict[str, int] = {}
    for run in all_runs(workspace):
        for call in run.data.get("calls", []):
            if call.get("role") in ("write", "test-first"):
                counts[call["agent"]] = counts.get(call["agent"], 0) + 1
    return counts


def status_lines(workspace: Workspace, run_id: str | None = None) -> list[str]:
    """`mush status`: every run in one line each, or one run's events."""
    if run_id is None:
        runs = all_runs(workspace)
        if not runs:
            return ["no runs yet"]
        out = []
        for run in runs:
            last = (run.events() or [{"text": ""}])[-1]["text"]
            reason = f" ({run.data['reason']})" if run.data.get("reason") else ""
            out.append(f"{run.id}  {run.data['status']}{reason}  {run.data['task'][:50]!r}  last: {last[:80]}")
        return out
    run = load(workspace, run_id)
    out = [f"{run.id}: {run.data['flow']} {run.data['task']!r}", f"status: {run.data['status']}"
           + (f" ({run.data['reason']})" if run.data.get("reason") else "")]
    if run.data.get("trail"):
        out.append(f"trail: {run.data['trail']}")
    out += [f"{e['time']} [{e['step']}] {e['text']}" for e in run.events()]
    tokens = [c["tokens"] for c in run.data.get("calls", []) if c.get("tokens")]
    if tokens:
        out.append(f"tokens: {sum(t['input'] for t in tokens)} in, {sum(t['cached'] for t in tokens)} cached, "
                   f"{sum(t['output'] for t in tokens)} out, over {len(run.data['calls'])} call(s)")
    return out
