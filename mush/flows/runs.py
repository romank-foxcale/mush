"""Run state in `.mush/runs/<id>/`: `state.json` (nodes, calls, status), `events.jsonl` (progress) and
`steps.jsonl` (the Activity feed: each mush event and each agent step, numbered, as it happens).

An ended run (done, stopped, failed, rejected) not updated for an hour is packed: `state.json` becomes
`state.json.xz` (about 5 times smaller). Read a state with `read_state`; a save writes `state.json` again.

Notes, task and repo commits are hashed. Settings and call assets are kept in the run snapshot.
"""

from __future__ import annotations

import calendar
import hashlib
import gzip
import json
import lzma
import os
import shutil
import secrets
import time
import threading
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from mush import names, redact
from mush.workspace import Workspace

STEPS_DAYS = 30

STATUSES = ("running", "waiting", "done", "stopped", "failed", "blocked", "rejected")
PACKED = "state.json.xz"
PACKABLE = ("done", "stopped", "failed", "rejected")   # not running, waiting or blocked: those change soon
PACK_AFTER = 3600  # seconds since the last save


def has_state(path: Path) -> bool:
    return (path / "state.json").is_file() or (path / PACKED).is_file()


def read_state(path: Path) -> dict | None:
    """The state of the run in folder `path`, plain or packed; None when there is none or it is broken."""
    try:
        if (path / "state.json").is_file():
            return json.loads((path / "state.json").read_text(encoding="utf-8"))
        if (path / PACKED).is_file():
            return json.loads(lzma.decompress((path / PACKED).read_bytes()).decode("utf-8"))
    except (OSError, ValueError, lzma.LZMAError):
        return None
    return None


def pack(path: Path, age: float = PACK_AFTER) -> int:
    """Pack the state of one ended run not saved for `age` seconds. Returns the bytes saved (0: not packed).
    The plain file goes only when no save changed it meanwhile."""
    plain = path / "state.json"
    try:
        before = plain.stat()
        if time.time() - before.st_mtime < age:
            return 0
        raw = plain.read_bytes()
        if json.loads(raw.decode("utf-8")).get("status") not in PACKABLE:
            return 0
        packed = lzma.compress(raw, preset=9)
        tmp = path / (PACKED + ".tmp")
        tmp.write_bytes(packed)
        tmp.replace(path / PACKED)
        now_stat = plain.stat()
        if (now_stat.st_mtime_ns, now_stat.st_size) != (before.st_mtime_ns, before.st_size):
            (path / PACKED).unlink(missing_ok=True)   # a save came in between: keep the newer plain file
            return 0
        plain.unlink()
        return len(raw) - len(packed)
    except (OSError, ValueError, lzma.LZMAError):
        return 0


def pack_ended(workspace: Workspace, age: float = PACK_AFTER) -> tuple[int, int]:
    """Pack every ended run not saved for `age` seconds: (runs packed, bytes saved)."""
    base = folder(workspace)
    count = saved = 0
    if base.is_dir():
        for path in base.iterdir():
            if (path / "state.json").is_file():
                gain = pack(path, age)
                count, saved = count + (gain > 0), saved + gain
    return count, saved


def now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def digest(text: str) -> str:
    return hashlib.sha256(text.replace("\r\n", "\n").encode("utf-8")).hexdigest()[:16]


def inputs(workspace: Workspace, task: str, heads: dict[str, str]) -> dict[str, str]:
    from mush import notes as notes_module
    notes = notes_module.notes_dir(workspace)
    # the napkin grows during a run (mush.napkin) and the index and log are generated: they are not inputs, so
    # they do not stop a resume. The dictionary is an input (it changes the prompts).
    note_text = "".join(f"{p.relative_to(notes).as_posix()}\0{p.read_text(encoding='utf-8-sig')}\0"
                        for p in sorted(notes.rglob("*.md"))
                        if notes_module.is_note(notes, p) or p == notes / "dictionary.md") if notes.is_dir() else ""
    return {"notes": digest(note_text), "task": digest(task), "commits": digest(json.dumps(heads, sort_keys=True))}


SILENT_HOURS = 2   # a run with no `owner` (before 2026-12-23) that wrote nothing for this long has no process


def shown_status(path: Path, data: dict) -> tuple[str, str]:
    """The status and the reason for the person. A run whose process was killed still says "running" in its file: it
    is "interrupted" here. Only for display; the file keeps "running", which `--resume` accepts."""
    status, reason = str(data.get("status", "")), str(data.get("reason", ""))
    if status != "running":
        return status, reason
    if data.get("owner"):
        from mush.sandbox import clean
        live = clean.alive(str(data["owner"]))
    else:
        try:   # the time in the file, not the file date: a copy of a workspace has new dates
            wrote = calendar.timegm(time.strptime(str(data.get("updated", "")), "%Y-%m-%dT%H:%M:%SZ"))
        except ValueError:
            wrote = 0
        if (path / "steps.jsonl").is_file():   # a long agent call writes steps, not the state
            wrote = max(wrote, (path / "steps.jsonl").stat().st_mtime)
        live = time.time() - wrote < SILENT_HOURS * 3600
    if live:
        return status, reason
    return "interrupted", f"mush ended before this run did. Continue it with `mush {data.get('flow', '')} --resume {data.get('id', path.name)}`"


@dataclass
class Run:
    folder: Path
    data: dict
    lock: object = field(default_factory=threading.RLock, repr=False)

    @property
    def id(self) -> str:
        return self.data["id"]

    def save(self, touch: bool = True) -> None:
        """touch=False keeps `updated` (a label added later, such as the task id, is not a change of the run)."""
        with self.lock:
            self._save(touch)

    def _save(self, touch: bool = True) -> None:
        if touch and self.data.get("status") == "running":   # whose process works on it (shown_status)
            from mush.sandbox import clean
            self.data["owner"] = clean.owner()
        if touch or not self.data.get("updated"):
            self.data["updated"] = now()
        tmp = self.folder / "state.json.tmp"
        tmp.write_text(json.dumps(self.data, indent=2, ensure_ascii=False), encoding="utf-8", newline="\n")
        for attempt in range(40):  # Windows refuses the replace while a reader (a scanner, `mush status`) has it open
            try:
                tmp.replace(self.folder / "state.json")
                (self.folder / PACKED).unlink(missing_ok=True)   # a resumed packed run is plain again
                return
            except PermissionError:
                if attempt == 39:
                    raise
                time.sleep(0.05)

    def event(self, step: str, text: str, say: Callable[[str], None] | None = None) -> None:
        with (self.folder / "events.jsonl").open("a", encoding="utf-8", newline="\n") as file:
            file.write(json.dumps({"time": now(), "step": step, "text": text}, ensure_ascii=False) + "\n")
        self.step({"kind": "event", "node": step, "agent": "mush", "title": text})
        if say:
            say(f"[{step}] {text}")

    def step(self, record: dict) -> None:
        """One line of `steps.jsonl`. Secrets are masked first. A long output or input value keeps a preview here;
        the whole text goes to `blobs/<n>.json.gz`, read when the person opens the step. Never raises: the feed
        must not stop a run."""
        try:
            record = redact.deep(record)
            with self.lock:
                self._steps = getattr(self, "_steps", None)
                if self._steps is None:
                    path = self.folder / "steps.jsonl"
                    self._steps = sum(1 for _ in path.open(encoding="utf-8")) if path.is_file() else 0
                self._steps += 1
                line = {"n": self._steps, "time": now(), **record}
                full = {}
                if isinstance(line.get("output"), str) and len(line["output"]) > INLINE:
                    full["output"] = line["output"]
                    line["output"] = preview(line["output"])
                if isinstance(line.get("input"), dict):
                    long = {k: v for k, v in line["input"].items() if isinstance(v, str) and len(v) > INLINE}
                    if long:
                        full["input"] = dict(line["input"])
                        line["input"] = {k: preview(v) if k in long else v for k, v in line["input"].items()}
                if full:
                    blobs = self.folder / "blobs"
                    blobs.mkdir(exist_ok=True)
                    (blobs / f"{self._steps}.json.gz").write_bytes(gzip.compress(json.dumps(full, ensure_ascii=False).encode("utf-8")))
                    line["blob"] = True
                with (self.folder / "steps.jsonl").open("a", encoding="utf-8", newline="\n") as file:
                    file.write(json.dumps(line, ensure_ascii=False) + "\n")
        except (OSError, TypeError, ValueError):
            pass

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


INLINE = 4000  # characters of one value in steps.jsonl; the rest is in blobs/<n>.json.gz


def preview(text: str) -> str:
    return text[:INLINE] + f"\n… ({len(text) - INLINE} more characters; open the step to see all)"


STEP_FILES = ("steps.jsonl", "blobs")   # the drift marks (marks.json) are the person's: pruning keeps them


def prune_steps(workspace: Workspace, days: int, dry_run: bool = False) -> tuple[list[str], int]:
    """Remove the Activity step logs of runs not updated for `days` days; the rest of each run stays.
    Returns (run ids, bytes freed). A running run is never touched."""
    base = folder(workspace)
    if not base.is_dir():
        return [], 0
    limit = time.time() - days * 86400
    gone, freed = [], 0
    for path in base.iterdir():
        files = [path / name for name in STEP_FILES if (path / name).exists()]
        if not files:
            continue
        data = read_state(path)
        if data is None:
            continue
        if data.get("status") in ("running", "waiting"):
            continue
        if max(f.stat().st_mtime for f in files) > limit:
            continue
        size = sum(p.stat().st_size for f in files for p in ([f] if f.is_file() else f.rglob("*")) if p.is_file())
        if not dry_run:
            for f in files:
                shutil.rmtree(f, ignore_errors=True) if f.is_dir() else f.unlink(missing_ok=True)
        gone.append(path.name)
        freed += size
    return sorted(gone), freed


def folder(workspace: Workspace) -> Path:
    return workspace.state / "runs"


def new(workspace: Workspace, flow: str, task: str, trail: str | None, extra: dict) -> Run:
    try:  # old step logs go at the start of a run ([clean] steps_days, default 30)
        table = workspace.config.data.get("clean", {})
        days = table.get("steps_days", STEPS_DAYS) if isinstance(table, dict) else STEPS_DAYS
        prune_steps(workspace, days if isinstance(days, int) and not isinstance(days, bool) and days >= 1 else STEPS_DAYS)
        pack_ended(workspace)
    except (OSError, AttributeError):
        pass
    run_id = f"{time.strftime('%Y%m%d-%H%M%S')}-{flow}-{secrets.token_hex(2)}"
    path = folder(workspace) / run_id
    path.mkdir(parents=True)
    from mush import caller
    session = caller.here()   # only the id of the agent session that started the run, never its text
    if session:
        extra = {"caller": session, **extra}
    run = Run(path, {"id": run_id, "flow": flow, "task": task, "trail": trail, "status": "running", "reason": "",
                     "started": now(), "nodes": {}, "seq": 0, "calls": [], **extra})
    run.save()
    return run


def load(workspace: Workspace, run_id: str) -> Run:
    path = folder(workspace) / run_id
    data = read_state(path) if has_state(path) else None
    if data is None:
        known = [r.id for r in all_runs(workspace)][:5]
        raise KeyError(f"no run '{run_id}'" + (f"; recent runs: {', '.join(known)}" if known else ""))
    return Run(path, data)


def all_runs(workspace: Workspace) -> list[Run]:
    """Newest first."""
    base = folder(workspace)
    if not base.is_dir():
        return []
    found = ((p, read_state(p)) for p in sorted(base.iterdir(), reverse=True) if has_state(p))
    return [Run(p, data) for p, data in found if data is not None]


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
            out.append(f"{run.id}  {run.data['status']}{reason}  {names.of_run(run.folder, run.data)[:50]!r}  last: {last[:80]}")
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
