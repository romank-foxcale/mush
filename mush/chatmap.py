"""The map of a chat run: what really happened in the chat, not a flow that was written before.

The upper row is the chat: one node, and a new one after each flow that it started. The flow is one node below: "plan
flow", with the state of that run. The page opens the run on a click. Everything is read from the log of the chat and the run folders; nothing is stored."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from mush import names, redact
from mush.flows import runs

STEP, LANE = 200, 110        # from one node to the next, and down to the row of the flows
OPEN = ("running", "waiting")


def started(folder: Path, data: dict[str, Any], end: float | None) -> list[tuple[Path, dict[str, Any]]]:
    """The runs that this chat started in the time of the chat run, oldest first."""
    from mush import caller
    session, begin = str((data.get("caller") or {}).get("session", "")), caller._time(data.get("started")) or 0
    out = []
    for path in folder.parent.iterdir() if session else ():
        if path.name <= folder.name or not (run := runs.summary(path)) or run.get("flow") == runs.CHAT:
            continue
        at = caller._time(run.get("started")) or 0
        if (run.get("caller") or {}).get("session") == session and at >= begin and (end is None or at < end):
            out.append((path, run))
    return sorted(out, key=lambda x: (x[1].get("started", ""), x[0].name))


def parents(found: dict[str, dict[str, Any]]) -> dict[str, str]:
    """run -> the run it was started from: the run of its trigger or branch, or the chat run (Continue) of its session
    that was the newest one at that time. A run that the person started has none."""
    chats: dict[str, list[str]] = {}
    for id in sorted(found):   # an id begins with its time
        if found[id].get("flow") == runs.CHAT:
            chats.setdefault(str((found[id].get("caller") or {}).get("session", "")), []).append(id)
    out = {}
    for id, data in found.items():
        branch = data.get("branch_of")
        parent = data.get("trigger_of") or (branch.get("run") if isinstance(branch, dict) else None)
        if not parent and data.get("flow") != runs.CHAT and (session := str((data.get("caller") or {}).get("session", ""))):
            parent = max((c for c in chats.get(session, ()) if c < id), default=None)
        if parent:
            out[id] = parent
    return out


def turns(steps: list[dict[str, Any]]) -> list[list[dict[str, Any]]]:
    """The steps from one message of the person to the next."""
    out: list[list[dict[str, Any]]] = []
    for s in steps:
        if s["kind"] == "prompt" or not out:
            out.append([])
        out[-1].append(s)
    return out


def build(folder: Path, data: dict[str, Any], steps: list[dict[str, Any]], end: float | None, works: bool) -> dict[str, Any] | None:
    """The map, and each step gets its node (`node_id`, `node`). None: nothing happened yet. works: the chat is in use."""
    from mush import caller
    said, found = turns(steps), started(folder, data, end)
    if not said and not found:
        return None
    of: dict[int, list[dict[str, Any]]] = {}
    for path, run in found:   # a run belongs to the last message before it; its time has whole seconds
        at = (caller._time(run.get("started")) or 0) + 1
        status, reason = runs.shown_status(path, run)
        of.setdefault(max((i for i, t in enumerate(said) if t[0]["at"] <= at), default=0), []).append(
            {"run": path.name, "flow": run.get("flow", ""), "name": names.of_run(path, run), "status": status, "reason": reason[:300]})
    pieces: list[list[int]] = []   # the chat goes on in one node until it starts a flow
    for i in range(max(1, len(said))):
        if pieces and pieces[-1][-1] not in of:
            pieces[-1].append(i)
        else:
            pieces.append([i])
    first = 1 if said and said[0][0]["kind"] == "prompt" else 0   # a chat that was open can go on before the person writes
    waits = any(f["status"] in OPEN for part in of.values() for f in part)
    nodes: list[dict[str, Any]] = [{"id": "start", "start": True, "x": 0, "y": 0}]
    edges, info, states = [], {}, {"start": "done"}
    before, x = ["start"], 100
    for piece in pieces:
        id, mine = f"chat:{piece[0] + 1}", [s for i in piece if i < len(said) for s in said[i]]
        for i in piece if said else ():   # the list of steps still has a group for each message
            for s in said[i]:
                s.update(node_id=id, node=f"Message {i + first}" if i + first else "The chat")
        words = [s["title"] for s in mine if s["kind"] == "prompt"]
        info[id] = {"label": "Chat", "texts": words, "steps": len(mine) - len(words)}
        states[id] = "done" if piece is not pieces[-1] else "running" if works else "waiting" if waits else "done"
        nodes.append({"id": id, "agent": "agent", "x": x, "y": 0})
        edges += [{"from": a, "to": id} for a in before]
        before, x = [id], x + STEP
        for flow in of.get(piece[-1], []):
            key = "run:" + flow["run"]
            info[key], states[key] = {"label": f"{flow['flow']} flow", **flow}, flow["status"] if flow["status"] in ("done", *OPEN) else "failed"
            nodes.append({"id": key, "agent": "agent", "x": x, "y": LANE})
            edges.append({"from": id, "to": key})
            if flow["status"] not in OPEN:   # its result went back to the chat
                before.append(key)
            x += STEP
    if not works and not waits:
        nodes.append({"id": "end", "end": True, "x": x, "y": 0})
        edges += [{"from": a, "to": "end"} for a in before]
        states["end"] = "done"
    return redact.deep({"nodes": nodes, "edges": edges, "states": states, "info": info})
