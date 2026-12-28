"""The agent session that started a run: what it did before the run, while it ran, and after it.

Claude Code gives its commands the session id (`CLAUDE_CODE_SESSION_ID`) and keeps the session on disk
(`~/.claude/projects/<folder>/<id>.jsonl`). A run stores only that id. The run view reads the steps from the log of
Claude Code each time, with secrets masked: mush never stores the conversation. An older run has no id; it is matched
by a log of this workspace that names the run and called mush just before it started.
"""

from __future__ import annotations

import json
import os
import re
import time
from datetime import datetime
from pathlib import Path
from typing import Any

from mush import redact
from mush.agents import events
from mush.flows import runs

VARIABLE = "CLAUDE_CODE_SESSION_ID"
SESSION = re.compile(r"[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}")
LIVE_SECONDS = 600      # a log that changed in this time can still grow: the page asks again
CALL_SECONDS = 180      # an older run: the session called mush at most this long before the run started
WRAPPER = re.compile(r"<([a-z][a-z0-9_-]*)(?:\s[^>]*)?>.*?</\1>", re.S)   # injected context, not the person's words
COMMAND = re.compile(r"<command-name>\s*(/?[^<]+?)\s*</command-name>")
ARGUMENTS = re.compile(r"<command-args>(.*?)</command-args>", re.S)

_PARSED: dict[str, tuple[tuple[int, int], list[dict[str, Any]]]] = {}   # the last logs read, by path
_MATCHED: dict[str, str] = {}                                           # an older run -> its session log


def here() -> dict[str, str] | None:
    """The session this process runs in, or None: a plain terminal, or another tool."""
    session = os.environ.get(VARIABLE, "")
    return {"tool": "claude", "session": session} if SESSION.fullmatch(session) else None


def _projects() -> Path:
    from mush.plugins import sessions
    return sessions.homes()["claude"]


def _time(text: Any) -> float | None:
    try:
        return datetime.fromisoformat(str(text).replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


def _prompt(event: dict[str, Any]) -> str:
    """The words of the person in a user event, '' for a tool result, injected context or a notification."""
    content = (event.get("message") or {}).get("content")
    if isinstance(content, list):
        content = "\n".join(b.get("text", "") for b in content if isinstance(b, dict) and b.get("type") == "text")
    if not isinstance(content, str):
        return ""
    command = COMMAND.search(content)
    if command:
        arguments = ARGUMENTS.search(content)
        return f"{command.group(1)} {arguments.group(1).strip() if arguments else ''}".strip()
    text = WRAPPER.sub("", content).strip()
    return "" if text.startswith("[Request interrupted") else text


def read(path: Path) -> list[dict[str, Any]]:
    """The steps of a session log, each with its time in seconds (`at`); a tool output is joined to its call."""
    stat = path.stat()
    stamp = (stat.st_mtime_ns, stat.st_size)
    if _PARSED.get(str(path), (None,))[0] == stamp:
        return _PARSED[str(path)][1]
    out: list[dict[str, Any]] = []
    calls: dict[str, dict[str, Any]] = {}
    with path.open(encoding="utf-8", errors="replace") as file:
        for number, line in enumerate(file, 1):
            if '"user"' not in line and '"assistant"' not in line:
                continue
            try:
                event = json.loads(line)
            except ValueError:
                continue   # a line that is being written
            if not isinstance(event, dict) or event.get("type") not in ("user", "assistant") or \
                    event.get("isMeta") or event.get("isSidechain") or (at := _time(event.get("timestamp"))) is None:
                continue
            found = events.steps_claude(event) if isinstance((event.get("message") or {}).get("content"), list) else []
            if event["type"] == "user" and (text := _prompt(event)):
                found = [*found, {"kind": "prompt", "title": " ".join(text.split())[:200], "output": text}]
            for i, step in enumerate(found):
                if step["kind"] == "output":
                    call = calls.get(step["id"])
                    if call is not None:
                        call["output"] = step["output"]
                        if step.get("failed"):
                            call["failed"] = True
                    continue
                model = (event.get("message") or {}).get("model")
                step = {**step, "n": f"c{number}-{i}", "at": at, "time": event["timestamp"],
                        "agent": "person" if step["kind"] == "prompt" else "claude",
                        **({"model": model} if model and step["kind"] != "prompt" else {})}
                if step["kind"] == "tool":
                    calls[step.get("id", "")] = step
                out.append(step)
    while len(_PARSED) >= 4:
        _PARSED.pop(next(iter(_PARSED)))
    _PARSED[str(path)] = (stamp, out)
    return out


def _match(base: Path, run_id: str, started: float) -> Path | None:
    """The log of an older run: one of this workspace that names the run and called mush just before its start."""
    if run_id in _MATCHED:
        return Path(_MATCHED[run_id])
    from mush.plugins import sessions
    prefix, home = sessions.encoded(base.resolve()).lower(), _projects()
    found = []
    for path in home.glob("*/*.jsonl") if home.is_dir() else []:
        if not path.parent.name.lower().startswith(prefix):
            continue
        try:
            if path.stat().st_mtime < started or run_id not in path.read_text(encoding="utf-8", errors="replace"):
                continue
            if any(s["kind"] == "tool" and started - CALL_SECONDS <= s["at"] <= started + 1
                   and "mush" in json.dumps(s.get("input") or {}) for s in read(path)):
                found.append(path)
        except OSError:
            continue
    if len(found) != 1:   # none, or two that fit: never a guess
        return None
    _MATCHED[run_id] = str(found[0])
    return found[0]


def log(base: Path, folder: Path, data: dict[str, Any]) -> tuple[Path | None, bool, str]:
    """(the session log of a run, whether it was matched, why there is none)."""
    caller = data.get("caller")
    if isinstance(caller, dict):
        session = str(caller.get("session", ""))
        home = _projects()
        path = next(iter(home.glob(f"*/{session}.jsonl")), None) if SESSION.fullmatch(session) and home.is_dir() else None
        return path, False, "" if path else "the log of the session that started this run is gone"
    started = _time(data.get("started"))
    path = _match(base, str(data.get("id") or folder.name), started) if started else None
    return path, True, "" if path else "no agent session is known for this run"


def _ended(folder: Path, data: dict[str, Any], status: str) -> float | None:
    """When the run ended: its last event (a later rename or label changes the state, not the events)."""
    if status in ("running", "waiting"):
        return None
    times = []
    try:
        for line in (folder / "events.jsonl").read_text(encoding="utf-8").splitlines():
            try:
                times.append(_time(json.loads(line).get("time")))
            except (ValueError, AttributeError):
                continue
    except OSError:
        pass
    return max((t for t in times if t is not None), default=_time(data.get("updated")))


def phases(steps: list[dict[str, Any]], started: float, ended: float | None) -> list[dict[str, Any]]:
    """The steps that belong to a run, each with its `phase`: before (from the person's last message before the start),
    during, or after (up to the person's next message). Run times are whole seconds."""
    first = max((s["at"] for s in steps if s["kind"] == "prompt" and s["at"] < started + 1), default=None)
    out = []
    for s in steps:
        if first is None or s["at"] < first:
            continue
        phase = "before" if s["at"] < started + 1 else "during" if ended is None or s["at"] < ended + 1 else "after"
        if phase == "after" and s["kind"] == "prompt":
            break
        out.append({**s, "phase": phase})
    return out


def _short(step: dict[str, Any]) -> dict[str, Any]:
    """A step for the feed: long values keep a preview, and `more` says that the full text can be loaded."""
    out = {k: v for k, v in step.items() if k != "at"}
    if isinstance(out.get("output"), str) and len(out["output"]) > runs.INLINE:
        out["output"], out["more"] = runs.preview(out["output"]), True
    if isinstance(out.get("input"), dict) and any(isinstance(v, str) and len(v) > runs.INLINE for v in out["input"].values()):
        out["input"] = {k: runs.preview(v) if isinstance(v, str) and len(v) > runs.INLINE else v
                        for k, v in out["input"].items()}
        out["more"] = True
    return out


def until(folder: Path, data: dict[str, Any]) -> float | None:
    """When a chat run ends: at the next Continue of the same chat. None: it is the newest one."""
    mine, session = _time(data.get("started")) or 0, (data.get("caller") or {}).get("session")
    later = [_time(d.get("started")) or 0 for p in folder.parent.glob("*-chat-*") if p.name > folder.name
             and (d := runs.summary(p)) and (d.get("caller") or {}).get("session") == session]
    return min((t for t in later if t > mine), default=None)


def chat_steps(folder: Path, data: dict[str, Any], path: Path) -> list[dict[str, Any]]:
    """The steps of a chat run (mush.chat): all that was said and done in the chat since the person clicked Continue."""
    started, end = _time(data.get("started")) or 0, until(folder, data)
    return [{**s, "phase": "chat"} for s in read(path) if s["at"] >= started and (end is None or s["at"] < end)]


def _chat_view(base: Path, folder: Path, data: dict[str, Any]) -> dict[str, Any]:
    from mush import chatmap
    path, _, _ = log(base, folder, data)
    works, end = runs.chat_in_use(folder, data), until(folder, data)
    live = works
    try:
        steps = chat_steps(folder, data, path) if path else []
        live = live or end is None and path is not None and time.time() - path.stat().st_mtime < LIVE_SECONDS
    except OSError:
        return {"steps": [], "live": False, "matched": False, "why": "the log of this chat cannot be read"}
    seen = chatmap.build(folder, data, steps, end, works)
    live = live or bool(seen) and any(s in chatmap.OPEN for s in seen["states"].values())   # a flow of the chat goes on
    why = "" if steps or live else "no message was sent in this chat" if path else "the log of this chat is not on this computer"
    return {"steps": [redact.deep(_short(s)) for s in steps], "live": live, "matched": False, "why": why, "map": seen}


def view(base: Path, folder: Path) -> dict[str, Any]:
    """The session's steps around a run, for the run view. live: the log can still grow."""
    data = runs.read_state(folder) or {}
    if data.get("flow") == runs.CHAT:
        return _chat_view(base, folder, data)
    path, matched, why = log(base, folder, data)
    started = _time(data.get("started"))
    if path is None or started is None:
        return {"steps": [], "live": False, "matched": False, "why": why or "the run has no start time"}
    status, _ = runs.shown_status(folder, data)
    ended = _ended(folder, data, status)
    try:
        found = read(path)
        steps = phases(found, started, ended)
        # the person's next message closes "after": what follows is other work, also in the same chat
        closed = ended is not None and any(s["kind"] == "prompt" and s["at"] >= ended + 1 for s in found)
        live = not closed and (ended is None or time.time() - path.stat().st_mtime < LIVE_SECONDS)
    except OSError:
        return {"steps": [], "live": False, "matched": False, "why": "the session log cannot be read"}
    return {"steps": [redact.deep(_short(s)) for s in steps], "live": live, "matched": matched, "why": ""}


def full(base: Path, folder: Path, n: str) -> dict[str, Any] | None:
    """The whole text of one step that the view shows; no other part of the session can be read."""
    data = runs.read_state(folder) or {}
    path, _, _ = log(base, folder, data)
    started = _time(data.get("started"))
    if path is None or started is None:
        return None
    try:
        steps = chat_steps(folder, data, path) if data.get("flow") == runs.CHAT else \
            phases(read(path), started, _ended(folder, data, runs.shown_status(folder, data)[0]))
    except OSError:
        return None
    step = next((s for s in steps if s["n"] == n), None)
    return redact.deep({k: step[k] for k in ("input", "output") if k in step}) if step else None
