"""The run view of the Sessions page: the runs of the workspace and the steps of one run, read from `.mush/runs/<id>/`.

A new run writes `steps.jsonl` (each mush event and each agent step). An older run has only `events.jsonl`; its
events are shown as steps. A tool's output arrives as its own line ({"kind": "output", "id": ...}) and is joined
here to its call. The person's drift marks live in `marks.json` next to the steps.
"""

from __future__ import annotations

import json
import os
import re
import threading
from functools import lru_cache
from pathlib import Path
from typing import Any

from mush import names
from mush.flows import runs as run_store
from mush.workspace import STATE

RUN_ID = re.compile(r"[A-Za-z0-9_.-]+")


def runs_folder(base: Path) -> Path:
    return base / STATE / "runs"


def run_folder(base: Path, run_id: str) -> Path | None:
    if not RUN_ID.fullmatch(run_id):
        return None
    folder = runs_folder(base) / run_id
    return folder if run_store.has_state(folder) else None


def _json(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _lines(path: Path) -> list[dict[str, Any]]:
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        return []
    out = []
    for line in text.splitlines():
        try:
            item = json.loads(line)
        except ValueError:
            continue  # a line that is being written
        if isinstance(item, dict):
            out.append(item)
    return out


def list_runs(base: Path, limit: int = 100) -> list[dict[str, Any]]:
    """Newest first: id, flow, task, status, started, updated, parent (the run it was started from)."""
    folder = runs_folder(base)
    if not folder.is_dir():
        return []
    from mush import chatmap, flowsteps, outcome
    out = []
    found = {path: data for path in sorted(folder.iterdir(), reverse=True)[:limit] if isinstance(data := run_store.summary(path), dict)}
    parents = chatmap.parents({path.name: data for path, data in found.items()})
    for path, data in found.items():
        status, reason = run_store.shown_status(path, data)
        result, why = outcome.of(path, data)
        out.append({"id": data.get("id", path.name), "result": result, "why": why[:300], "flow": data.get("flow", ""), "task": str(data.get("task", ""))[:300],
                    "name": names.of_run(path, data), "named": bool(names.given(path, data)),
                    "status": status, "reason": reason[:300],
                    "started": data.get("started", ""), "updated": data.get("updated", ""),
                    "parent": parents.get(path.name), "steps": flowsteps.of(path),
                    "trigger": (data.get("event") or {}).get("event") if data.get("trigger_of") else None,
                    "continues": data.get("continues", ""),
                    "detailed": (path / "steps.jsonl").is_file()})
    return out


def _from_events(folder: Path) -> list[dict[str, Any]]:
    out = []
    for i, e in enumerate(_lines(folder / "events.jsonl"), 1):
        out.append({"n": i, "time": e.get("time", ""), "kind": "event", "node": e.get("step", ""), "agent": "mush",
                    "title": str(e.get("text", ""))})
    return out


class _Cursor:
    """Position in an append-only step log. Keep only unanswered call numbers and timing bounds."""

    def __init__(self):
        self.lock = threading.Lock()
        self.identity = None
        self.offset = self.last = 0
        self.pending: dict[tuple[str, str], int] = {}
        self.times: dict[str, tuple[str, str]] = {}

    def read(self, path: Path, since: int):
        with self.lock, path.open("rb") as file:
            stat = os.fstat(file.fileno())
            identity = (stat.st_dev, stat.st_ino)
            if not since or since != self.last or self.identity != identity or stat.st_size < self.offset:
                self.offset = self.last = 0
                self.pending.clear()
                self.times.clear()
            file.seek(self.offset)
            self.identity = None   # a failed read must restart from the beginning
            steps, late = {}, []
            while raw := file.readline():
                if not raw.endswith(b"\n"):
                    break   # leave an incomplete line for the next poll
                self.offset += len(raw)
                try:
                    item = json.loads(raw)
                except ValueError:
                    continue
                if not isinstance(item, dict) or not isinstance(item.get("n"), int):
                    continue
                n = item["n"]
                self.last = max(self.last, n)
                key = str(item.get("call", "")), str(item.get("id", ""))
                if item.get("kind") == "output":
                    target = self.pending.pop(key, None)
                    if target is None or n <= since:
                        continue
                    result = {"output": item.get("output", "")}
                    if item.get("blob"):
                        result["blob_out"] = n
                    if target <= since:
                        late.append({"n": target, "failed": bool(item.get("failed")), **result})
                    elif target in steps:
                        steps[target].update(result)
                        if item.get("failed"):
                            steps[target]["failed"] = True
                    continue
                if item.get("kind") == "tool" and item.get("id"):
                    self.pending[key] = n
                if (node := item.get("node_id")) and (when := item.get("time")):
                    start, end = self.times.get(node, (when, when))
                    self.times[node] = min(start, when), max(end, when)
                if n > since:
                    if item.pop("blob", False):
                        item["blob_in" if item.get("kind") == "tool" else "blob_out"] = n
                    steps[n] = item
            self.identity = identity
            return list(steps.values()), late, self.last, self.times.copy()


@lru_cache(maxsize=8)
def _cursor(path: Path) -> _Cursor:
    return _Cursor()


def run_steps(base: Path, run_id: str, since: int = 0) -> tuple[int, dict[str, Any]]:
    """The steps after number `since`, with tool outputs joined to their calls. `outputs` holds outputs that arrived
    for a call already sent (number <= since), so the page can fill them in."""
    folder = run_folder(base, run_id)
    if folder is None:
        return 404, {"ok": False, "errors": [{"message": f"no run '{run_id}'"}]}
    path = folder / "steps.jsonl"
    try:
        steps, late, last, times = _cursor(path).read(path, since)
    except FileNotFoundError:
        events = _from_events(folder)
        steps, late, last, times = events[since:], [], len(events), {}
    data = run_store.read_state(folder) or {}
    marks = _json(folder / "marks.json") or {}
    states = {k: v for k, v in (data.get("nodes") or {}).items() if isinstance(v, dict)}
    results = {k: v["result"] if isinstance(v.get("result"), dict) else {} for k, v in states.items()}
    brief = folder / "brief.md"
    status, reason = run_store.shown_status(folder, data)
    return 200, {"ok": True, "run": {"id": data.get("id", run_id), "flow": data.get("flow", ""), "task": data.get("task", ""),
                                     "name": names.of_run(folder, data),
                                     "status": status, "reason": reason, "known": data.get("known_before", ""),
                                     # what each step knew: its saved context packs (GET /api/tasks/context/<run>/<file>)
                                     "context": sorted(p.name for p in (folder / "context").glob("*.md")),
                                     "started": data.get("started", ""), "detailed": (folder / "steps.jsonl").is_file(),
                                     # the events of the run and the triggers each one started, with why (mush.triggers)
                                     "triggers": [t for t in data.get("triggers", []) if isinstance(t, dict)],
                                     # the fixed test goals (plans/proof.md): the text, its versions, each proof check
                                     "goals": goals_view(folder, data),
                                     "graph": data.get("graph") if isinstance(data.get("graph"), dict) else None,
                                     "states": {k: v.get("status", "") for k, v in states.items()},
                                     # S9: why a step was skipped, and the steps of a job the agent did not do
                                     "skips": {k: str(r.get("reason") or "no reason was recorded (an older run)")
                                               for k, r in results.items() if r.get("skipped") or states[k].get("status") == "skipped"},
                                     "skipped_steps": {k: r["skipped_steps"] for k, r in results.items()
                                                       if isinstance(r.get("skipped_steps"), list)},
                                     # S10: the chat brief the agents read (C18), and whether the person approved it
                                     "brief": brief.read_text(encoding="utf-8", errors="replace") if brief.is_file() else "",
                                     "brief_approved": (folder / "brief.approved").exists(),
                                     # the review group the code decided (NC or C) and why, and each review's raw/kept findings
                                     "risk": data.get("risk") if isinstance(data.get("risk"), dict) else None,
                                     "reviews": [{"raw": r.get("raw", 0), "kept": r.get("kept", 0), "group": r.get("group")}
                                                 for r in data.get("reviews") or [] if isinstance(r, dict)]},
                 "steps": steps, "outputs": late, "usage": usage(data, times), "last": last,
                 "marks": marks if isinstance(marks, dict) else {}}


def _seconds(a: str, b: str) -> float | None:
    from datetime import datetime
    try:
        return (datetime.fromisoformat(b.replace("Z", "+00:00")) - datetime.fromisoformat(a.replace("Z", "+00:00"))).total_seconds()
    except (ValueError, AttributeError):
        return None


def usage(data: dict[str, Any], times: dict[str, tuple[str, str]]) -> dict[str, Any]:
    """Tokens and time of a run: total, per node and per agent. From the calls in state.json (kept after the step
    logs are pruned), plus each node's wall time from its first to its last step."""
    def blank() -> dict[str, Any]:
        return {"calls": 0, "failed": 0, "seconds": 0.0, "tool_calls": 0, "input": 0, "cached": 0, "output": 0}

    def add(row: dict[str, Any], call: dict[str, Any]) -> None:
        tokens = call.get("tokens") or {}
        row["calls"] += 1
        row["failed"] += 0 if call.get("ok", True) else 1
        row["seconds"] = round(row["seconds"] + float(call.get("seconds") or 0), 1)
        row["tool_calls"] += int(call.get("tool_calls") or 0)
        for k in ("input", "cached", "output"):
            row[k] += int(tokens.get(k) or 0)

    total, nodes, agents = blank(), {}, {}
    for call in data.get("calls") or []:
        if not isinstance(call, dict):
            continue
        add(total, call)
        add(nodes.setdefault(str(call.get("node", "")), blank()), call)
        add(agents.setdefault(str(call.get("agent", "")), blank()), call)
    for nid, (first, last) in times.items():
        nodes.setdefault(nid, blank())["wall"] = _seconds(first, last)
    total["wall"] = _seconds(data.get("started", ""), data.get("updated", ""))
    for row in (total, *nodes.values(), *agents.values()):
        row["total"] = row["input"] + row["cached"] + row["output"]
    return {"total": total, "nodes": nodes, "agents": agents}


def blob(base: Path, run_id: str, n: str) -> tuple[int, dict[str, Any]]:
    """The whole text of a long step: {"output": ..., "input": ...} from blobs/<n>.json.gz."""
    import gzip
    folder = run_folder(base, run_id)
    if folder is None or not n.isdigit():
        return 404, {"ok": False, "errors": [{"message": "no such step"}]}
    try:
        data = json.loads(gzip.decompress((folder / "blobs" / f"{int(n)}.json.gz").read_bytes()).decode("utf-8"))
    except (OSError, ValueError):
        return 404, {"ok": False, "errors": [{"message": "the full text of this step is gone (older than [clean] steps_days, or never saved)"}]}
    return 200, {"ok": True, **data}


def caller_steps(base: Path, run_id: str, n: str | None = None) -> tuple[int, dict[str, Any]]:
    """The steps of the agent session that started the run (mush.caller), or the full text of its step `n`."""
    from mush import caller
    folder = run_folder(base, run_id)
    if folder is None:
        return 404, {"ok": False, "errors": [{"message": f"no run '{run_id}'"}]}
    if n is None:
        return 200, {"ok": True, **caller.view(base, folder)}
    found = caller.full(base, folder, n)
    if found is None:
        return 404, {"ok": False, "errors": [{"message": "no such step of the session"}]}
    return 200, {"ok": True, **found}


def goals_view(folder: Path, data: dict[str, Any]) -> dict[str, Any] | None:
    path = folder / "goals.toml"
    if not path.is_file():
        return None
    state = data.get("goals") if isinstance(data.get("goals"), dict) else {}
    return {"text": path.read_text(encoding="utf-8"), "version": state.get("version"),
            "versions": state.get("versions", []), "checks": state.get("checks", []),
            "fixed": sorted((state.get("hashes") or {}).keys())}


def set_goals(base: Path, run_id: str, text: Any) -> tuple[int, dict[str, Any]]:
    """The person changes the goals of a run: a new version; the next proof check and the agent's next turn use it."""
    from mush import goals, workspace as ws
    from mush.flows import runs
    if not isinstance(text, str) or not text.strip():
        return 422, {"ok": False, "errors": [{"message": "the goals are the text of goals.toml"}]}
    try:
        space = ws.load(base)
        run = runs.load(space, run_id)
    except (KeyError, OSError, ValueError) as error:
        return 404, {"ok": False, "errors": [{"message": str(error)}]}
    if run.data.get("status") == "done":
        return 409, {"ok": False, "errors": [{"message": "the run is done: its goals stay as they were checked"}]}
    try:
        goals.save(run, text, Path(run.data["folder"]), "the person (UI)")
    except goals.GoalsError as error:
        return 422, {"ok": False, "errors": [{"message": str(error)}]}
    run.event("goals", f"the person changed the test goals (version {run.data['goals']['version']})")
    return 200, {"ok": True, "goals": goals_view(run.folder, run.data)}


def mark(base: Path, run_id: str, n: Any, drift: Any) -> tuple[int, dict[str, Any]]:
    """Mark or unmark one step as the point where the agent started to drift."""
    folder = run_folder(base, run_id)
    if folder is None:
        return 404, {"ok": False, "errors": [{"message": f"no run '{run_id}'"}]}
    if not isinstance(n, int) or isinstance(n, bool) or n < 1:
        return 422, {"ok": False, "errors": [{"message": "n must be a step number"}]}
    marks = _json(folder / "marks.json")
    marks = marks if isinstance(marks, dict) else {}
    if drift:
        marks[str(n)] = "drift"
    else:
        marks.pop(str(n), None)
    (folder / "marks.json").write_text(json.dumps(marks, indent=2), encoding="utf-8")
    return 200, {"ok": True, "marks": marks}
