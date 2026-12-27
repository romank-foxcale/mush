"""Opt-in call observations. Never put prompts, arbitrary labels, paths or provider events on disk."""

from __future__ import annotations

import hashlib
import json
import os
import re
import secrets
import sys
import tempfile
import threading
import time
from collections import OrderedDict
from functools import wraps
from itertools import islice
from pathlib import Path

MAX_BYTES = 32768
MAX_SECTIONS = 48
MAX_SOURCES = 96


def enabled() -> bool:
    return os.environ.get("MUSH_OBSERVE_CALLS") == "1"


def optional(fn):
    """An unavailable measurement must never prevent dispatch or replace a provider exception."""
    @wraps(fn)
    def safe(*args, **kwargs):
        try:
            return fn(*args, **kwargs)
        except Exception:
            return None
    return safe


def identifier(value: str) -> str:
    # Stable opaque references for joining against the local run. Never use customer labels as filenames.
    return hashlib.sha256(value.encode()).hexdigest()[:24]


def size(value: str) -> int:
    return len(value.encode())


def _remember(table: OrderedDict, key, value, capacity: int):
    table[key] = value
    table.move_to_end(key)
    if len(table) > capacity:
        table.popitem(last=False)


class Recorder:
    """Shared by shallow copies of one flow. Bounded metadata only, even for long sessions."""

    def __init__(self, folder: Path, run_id: str | None, flow=""):
        self.flow = flow
        self.folder = folder
        self.run_id = identifier(run_id) if run_id else None
        self.lock = threading.Lock()
        self.parts = OrderedDict()
        self.plans = OrderedDict()
        self.wait = {"confirm": 0.0, "ask": 0.0}

    @optional
    def waited(self, kind, seconds):
        with self.lock:
            self.wait[kind] += seconds

    @optional
    def sources(self, body, reason, ids):
        # The body digest is only a temporary join key, never exported.
        refs = [identifier(i) for i in islice(ids, MAX_SOURCES)]
        with self.lock:
            _remember(self.parts, (reason, identifier(body)), (refs, len(ids)), 96)

    @optional
    def plan(self, prompt, sections, role, config):
        from mush import context, know, recall
        labels = {context.KNOWN_TITLE: "graph", context.DEBT_TITLE: "debt", context.RELATED_TITLE: "related",
                  "Rules": "rules", "Lessons (the napkin)": "lessons", "Your job": "job", "Task": "task",
                  "Areas": "areas", "Diff": "diff", "Handoff": "handoff", "Reviews": "reviews", "Plan": "plan"}
        mode, budget = recall.settings(config.data)
        graph = know.settings(config.data)
        job = know.job_of(role, self.flow)
        rows, total, included = [], 0, 0
        for title, body in sections:
            label = labels.get(title, "other")
            with self.lock:
                refs, count = self.parts.get((label, identifier(body)), ([], 0))
            total += count
            if len(rows) < MAX_SECTIONS:
                selected = refs[:MAX_SOURCES - included]
                included += len(selected)
                reason = {"rules": "area_recall", "lessons": "lesson_recall", "graph": "job_search",
                          "debt": "open_item", "related": "task_overlap", "job": "selected_job"}.get(label, "step_input")
                row = {"kind": label, "bytes": size(body.rstrip()), "sources": selected, "reason": reason}
                if title.startswith("Input:") and (slot := re.search(r"\[\[handoff-[0-9a-f]{32}\]\]", body)):
                    row.update(kind="handoff", sources=[identifier(slot[0])])
                rows.append(row)
        plan = {"sections": rows, "sections_omitted": len(sections) - len(rows), "sources_omitted": total - included,
                "recall_budget": budget if mode == "search" else None,
                "graph_budget": graph["budgets"].get(job) if graph["on"] else None}
        with self.lock:
            _remember(self.plans, (len(prompt), identifier(prompt)), plan, 32)

    @optional
    def start(self, invocation, step, role, asked, attempt, previous, prompt):
        # A job, repair reminder or fallback handoff can be appended after the initial build.
        with self.lock:
            plans = self.plans.copy()
            wait = dict(self.wait)
        plan = plans.get((len(prompt), identifier(prompt)))
        if plan is None:
            for length in sorted({k[0] for k in plans if k[0] < len(prompt) and prompt[k[0]] == "\n"}, reverse=True):
                plan = plans.get((length, identifier(prompt[:length])))
                if plan is not None:
                    break
        return Observation(self.folder, {
            "schema": 1, "run_id": self.run_id, "id": identifier(invocation), "step_id": identifier(step),
            "role_id": identifier(role), "requested_id": identifier(asked), "attempt": attempt,
            "previous_id": identifier(previous) if previous else None,
            "run_wait_seconds": wait if self.run_id else None,
            "plan": plan,
        })


@optional
def standalone(config, agent, prompt):
    if config.root is not None:
        folder = config.root / ".mush" / "observations"
        return Recorder(folder, None).start(secrets.token_hex(16), "", "", agent, 1, None, prompt)


def _write(folder, record):
    payload = json.dumps(record, separators=(",", ":"), allow_nan=False).encode()
    if len(payload) > MAX_BYTES:
        raise ValueError("observation exceeds budget")
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    dest = folder / (record["id"] + ".json")
    tmp = tempfile.NamedTemporaryFile(dir=folder, suffix=".tmp", delete=False)
    name = Path(tmp.name)
    try:
        with tmp:
            tmp.write(payload)
        name.replace(dest)
    finally:
        name.unlink(missing_ok=True)


class Observation:
    def __init__(self, folder, data):
        self.folder = folder
        self.data = data
        self.start_time = time.perf_counter()
        self.data["started_ns"] = time.time_ns()
        self.turns = set()
        self.usage = None
        self.finished = False

    @optional
    def handoffs(self, sizes):
        # Amend only this attempt. Parallel readers can share the unrendered plan and use different access.
        plan = self.data.get("plan")
        if plan:
            deltas = {identifier(k): v for k, v in sizes.items()}
            rows = []
            for row in plan["sections"]:
                if row["kind"] == "handoff" and row["sources"] and row["sources"][0] in deltas:
                    row = dict(row, bytes=row["bytes"] + deltas[row["sources"][0]], sources=[])
                rows.append(row)
            self.data["plan"] = dict(plan, sections=rows)

    @optional
    def rendered(self, agent, spec, original, expanded, final, render_ms):
        before = time.perf_counter()
        from mush.agents import api, skills
        cli = spec.get("cli")
        provider = spec.get("api", cli)
        access = final.access.value
        session = final.session if cli and final.session and final.session.get("cli") == cli else None
        match = skills.pending(original)
        names = skills.REF.findall(match.group(1)) if match else []
        marker = size(match.group()) if match else 0
        original_bytes, expanded_bytes, final_bytes = map(size, (original, expanded, final.prompt))
        self.data.update(
            provider=provider if provider in ("claude", "cursor", "codex", "openai", "anthropic") else "other",
            transport="api" if "api" in spec else "cli", agent_id=identifier(agent), model_id=identifier(spec["model"]),
            fallback=identifier(agent) != self.data["requested_id"], access=access,
            files=access in ("read", "write"), writes=access == "write", allowed_collect_tools=len(final.allowed_tools),
            resumed=bool(session and session.get("resume")), tool_cap=0 if "api" in spec else final.tool_cap,
            timeout_seconds=final.timeout, output_limit=api.MAX_TOKENS if provider == "anthropic" else None,
            session_tokens=None, tool_overhead_tokens=None, provider_overhead_tokens=None,
            request_bytes=final_bytes, request_chars=len(final.prompt), base_bytes=original_bytes - marker,
            stdin_bytes=None if "api" in spec else final_bytes,
            skill_bytes=expanded_bytes - original_bytes + marker, style_bytes=final_bytes - expanded_bytes,
            skill_ids=[identifier(n) for n in names[:MAX_SOURCES]], skills_omitted=max(0, len(names) - MAX_SOURCES),
            render_ms=round(render_ms, 4), outcome="pending", usage=None, tool_calls=None,
            elapsed_seconds=None, provider_seconds=None)
        self.save()
        self.data["observer_before_dispatch_ms"] = round((time.perf_counter() - before) * 1000, 4)

    @optional
    def api_payload(self, payload):
        self.data["stdin_bytes"] = size(payload)

    @optional
    def save(self):
        try:
            _write(self.folder, self.data)
        except OSError:
            if self.data["outcome"] != "pending":
                print("mush: call observation unavailable (storage error)", file=sys.stderr)

    @optional
    def measured(self, provider, event, used):
        """Claude and Cursor report cumulative results. Codex reports distinct turn totals."""
        raw = event.get("usage")
        if used is None or not isinstance(raw, dict) or not raw:
            return
        names = {"cursor": ("inputTokens", "outputTokens"), "openai": ("prompt_tokens", "completion_tokens")}
        in_key, out_key = names.get(provider, ("input_tokens", "output_tokens"))
        if in_key not in raw and out_key not in raw:
            return
        if provider == "codex":
            turn = event.get("turn_id") or event.get("id")
            if turn:
                key = identifier(str(turn))
                if key in self.turns:
                    return
                if len(self.turns) >= 1024:
                    self.data["usage_incomplete"] = True
                    return
                self.turns.add(key)
        creation = raw.get("cacheWriteTokens" if provider == "cursor" else "cache_creation_input_tokens")
        counts = {"input": used.input, "cached": used.cached, "output": used.output}
        if not all(type(x) is int and 0 <= x < 2**63 for x in counts.values()):
            return
        if in_key not in raw:
            counts["input"] = None
        cache_key = {"cursor": "cacheReadTokens", "codex": "cached_input_tokens"}.get(provider, "cache_read_input_tokens")
        cache_reported = ("cached_tokens" in (raw.get("prompt_tokens_details") or {}) if provider == "openai"
                          else cache_key in raw)
        if not cache_reported:
            counts["cached"] = None
        if out_key not in raw:
            counts["output"] = None
        if provider == "codex" and self.usage:
            counts = {k: v + self.usage[k] if v is not None and self.usage[k] is not None else None
                      for k, v in counts.items()}
        counts["cache_write"] = creation if type(creation) is int and 0 <= creation < 2**63 else None
        self.usage = counts

    @optional
    def finish(self, reply):
        if self.finished:
            return
        self.finished = True
        self.data.update(outcome="ok" if reply and reply.ok else "failed", usage=self.usage,
                         elapsed_seconds=round(time.perf_counter() - self.start_time, 6),
                         provider_seconds=reply.seconds if reply else None, tool_calls=reply.tool_calls if reply else None)
        self.save()
