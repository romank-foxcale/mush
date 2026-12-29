"""Run state in `.mush/runs/<id>/`: `state.json` (nodes, calls, status), `events.jsonl` (progress) and
`steps.jsonl` (the Activity feed: each mush event and each agent step, numbered, as it happens).

An ended run (done, stopped, failed, rejected) not updated for an hour is packed: `state.json` becomes
`state.json.xz` (about 5 times smaller). Read a state with `read_state`; a save writes `state.json` again.

Notes, task and repo commits are hashed. Settings and call assets are kept in the run snapshot.
"""

from __future__ import annotations

import calendar
import copy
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
from contextlib import contextmanager
from dataclasses import dataclass, field
from functools import lru_cache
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
        try:
            data = json.loads((path / "state.json").read_bytes())
        except FileNotFoundError:
            with lzma.open(path / PACKED, "rt", encoding="utf-8") as file:
                data = json.load(file)
        return data if isinstance(data, dict) else None
    except (OSError, EOFError, ValueError, lzma.LZMAError):
        return None
    return None


@contextmanager
def _state_lock(path: Path, wait=True):
    """Serialize only the publish step with saves. The OS releases the lock on process exit."""
    from mush.sandbox import clean
    with (path / ".state.lock").open("a+b") as handle:
        deadline = time.monotonic() + 5
        while True:
            try:
                clean._lock(handle)
                break
            except OSError:
                if not wait or time.monotonic() >= deadline:
                    raise
                time.sleep(.025)
        try:
            yield
        finally:
            clean._unlock(handle)


def pack(path: Path, age: float = PACK_AFTER) -> int:
    """Pack the state of one ended run not saved for `age` seconds. Returns the bytes saved (0: not packed).
    The plain file goes only when no save changed it meanwhile."""
    plain = path / "state.json"
    try:
        before = plain.stat()
        if time.time() - before.st_mtime < age:
            return 0
        raw = plain.read_bytes()
        state = json.loads(raw)
        if not isinstance(state, dict) or state.get("status") not in PACKABLE:
            return 0
        del state
        # Preset 9 allocates hundreds of MiB even for tiny states. Keep the standard XZ format.
        packed = lzma.compress(raw, preset=1)
        if len(packed) >= len(raw):
            return 0
        with _state_lock(path, wait=False):
            # A resume can keep both mtime and length unchanged. Compare exact contents
            # while concurrent saves are excluded, without a second full copy in RAM.
            with plain.open("rb") as current:
                view = memoryview(raw)
                for start in range(0, len(raw), 65536):
                    chunk = view[start:start+65536]
                    if current.read(len(chunk)) != chunk:
                        return 0
                if current.read(1):
                    return 0
            tmp = path / (PACKED + ".tmp")
            tmp.write_bytes(packed)
            tmp.replace(path / PACKED)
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


CHAT = "chat"          # the flow name of a run that is the person's own chat with an agent (mush.chat)
CHAT_QUIET = 600       # seconds without a change in its log: the chat waits for the person, nothing works


def chat_in_use(path: Path, data: dict) -> bool:
    """Whether the chat of a chat run is open and in use. Its file always says "done": no mush process owns it."""
    from mush import caller, chat
    session = str((data.get("caller") or {}).get("session", ""))
    log = chat._log(session)
    begun = caller._time(data.get("started")) or 0
    try:
        last = max(begun, log.stat().st_mtime if log else 0)
    except OSError:
        return False
    if time.time() - last > CHAT_QUIET or caller.until(path, data) is not None:
        return False
    return os.name != "nt" or time.time() - begun < 30 or chat.process(session) is not None   # it needs some seconds to start


def _chat_works(path: Path, data: dict) -> bool:
    """The chat is in use, or a flow that it started works and the chat waits for it."""
    from mush import caller, chatmap
    return chat_in_use(path, data) or any(shown_status(p, run)[0] == "running" for p, run in chatmap.started(path, data, caller.until(path, data)))


SILENT_HOURS = 2   # a run with no `owner` (before 2026-12-23) that wrote nothing for this long has no process


def shown_status(path: Path, data: dict) -> tuple[str, str]:
    """The status and the reason for the person. A run whose process was killed still says "running" in its file: it
    is "interrupted" here. Only for display; the file keeps "running", which `--resume` accepts."""
    status, reason = str(data.get("status", "")), str(data.get("reason", ""))
    if data.get("flow") == CHAT:
        return ("running", "") if _chat_works(path, data) else (status, reason)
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
class RunInfo:
    """A run list entry. Saving is only available on a complete Run."""
    folder: Path
    data: dict

    @property
    def id(self) -> str:
        return self.data["id"]


@lru_cache(maxsize=2048)
def _summary(path: Path, stamp: tuple) -> dict | None:
    # Only keep fields used by the lists. In particular, drop diffs, node results, tools and call history.
    state = read_state(path)
    if not state:
        return None
    keys = ("id", "flow", "task", "task_id", "name", "status", "reason", "started", "updated", "owner", "trigger_of",
            "pr_ref", "trail", "proposed_lessons", "proposed_debts", "caller", "continues", "fix_items")
    data = {k: state[k] for k in keys if k in state}
    data.setdefault("id", path.name)
    for key, field_name in (("branch_of", "run"), ("event", "event")):
        if isinstance(state.get(key), dict):
            data[key] = {field_name: state[key].get(field_name)}
    return data


def summary(path: Path) -> dict | None:
    """A save, resume or pack invalidates the cached entry. Renames and liveness are checked separately."""
    for name in ("state.json", PACKED):
        try:
            st = (path / name).stat()
        except OSError:
            continue
        return copy.deepcopy(_summary(path, (name, st.st_ino, st.st_mtime_ns, st.st_ctime_ns, st.st_size)))
    return None


def summaries(workspace: Workspace) -> list[RunInfo]:
    base = folder(workspace)
    return [RunInfo(p, data) for p in sorted(base.glob("*"), reverse=True) if (data := summary(p))]


@dataclass
class Run(RunInfo):
    lock: object = field(default_factory=threading.RLock, repr=False)

    def save(self, touch: bool = True) -> None:
        """touch=False keeps `updated` (a label added later, such as the task id, is not a change of the run)."""
        with self.lock, _state_lock(self.folder):
            self._save(touch)

    def _save(self, touch: bool = True) -> None:
        if touch and self.data.get("status") == "running":   # whose process works on it (shown_status)
            from mush.sandbox import clean
            self.data["owner"] = clean.owner()
        if touch or not self.data.get("updated"):
            self.data["updated"] = now()
        tmp = self.folder / "state.json.tmp"
        tmp.write_text(json.dumps(self.data, separators=(",", ":"), ensure_ascii=False), encoding="utf-8", newline="\n")
        published = False
        for attempt in range(40):  # Windows refuses the replace while a reader (a scanner, `mush status`) has it open
            try:
                if not published:
                    tmp.replace(self.folder / "state.json")
                    published = True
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
            state = {'status': status, 'seq': self.data['seq'], 'result': result}
            if status == 'done' and node in self.data.get('handoff_sources', ()):
                from mush.flows import handoffs
                state['handoff'] = handoffs.capture(self, node, result)
            self.data['nodes'][node] = state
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
    # Freeze this contract once. Resuming a legacy run never opts it into a new format.
    from mush.intelligence import policy
    options = policy(workspace.root)
    if options:
        from mush.intelligence import dependencies
        options["denied_dependencies"] = dependencies.read(workspace.root)
        if options.get("sharing"):
            from mush.intelligence import sharing
            options["shared_checks"] = sharing.checks(workspace.root, extra.get("areas", []))
        run.data["intelligence"] = options
        from mush.intelligence import overrides
        preferences = overrides.claim(workspace, task, extra.get("areas", []), flow)
        if preferences:
            run.data["context_preferences"] = preferences
    if options or os.environ.get("MUSH_HANDOFFS") == "1":
        run.data["handoff_version"] = 1
    run.save()
    return run


def load(workspace: Workspace, run_id: str) -> Run:
    path = folder(workspace) / run_id
    data = read_state(path) if has_state(path) else None
    if data is None:
        known = [r.id for r in summaries(workspace)[:5]]
        raise KeyError(f"no run '{run_id}'" + (f"; recent runs: {', '.join(known)}" if known else ""))
    return Run(path, data)


def iter_runs(workspace: Workspace):
    """Newest first."""
    base = folder(workspace)
    for path in sorted(base.glob("*"), reverse=True):
        if has_state(path) and (data := read_state(path)) is not None:
            yield Run(path, data)


def all_runs(workspace: Workspace) -> list[Run]:
    return list(iter_runs(workspace))


def writes_per_agent(workspace: Workspace) -> dict[str, int]:
    """How often each agent wrote, over all runs: the least-used writer gets the next write."""
    counts: dict[str, int] = {}
    for run in iter_runs(workspace):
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
