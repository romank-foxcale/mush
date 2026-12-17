"""`mush sessions`: turn what was decided in interactive agent sessions into notes and tasks, after a yes.

A session in Claude Code or Codex can end at any time: the window closes and nothing runs at its end. Both tools
already save every session on disk (`~/.claude/projects/`, `~/.codex/sessions/`). So mush does not depend on the
end of a session: it reads, later, the sessions whose working folder is inside this workspace and that it has not
digested yet. The `digest` role finds the durable facts and open tasks in the person's and the agent's words (tool
output is left out, known secret patterns are redacted). Each fact goes through the note flow (`mush note`): a
draft, shown, written only after a yes. Each task becomes a local task (`mush next`) after a yes.

mush stores no conversation text: `.mush/sessions.json` keeps, per session file, only how far it was read. A
session counts as finished after `quiet_minutes` (default 10) without a change; a session that grows later is read
again from where it stopped.

To be reminded at the start of each Claude Code session, add a SessionStart hook that runs
`mush sessions --pending`; it prints one line only when sessions wait. Every mush verb prints the same line.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
from dataclasses import dataclass, field
from pathlib import Path

from mush import notes
from mush.flows import scan
from mush.plugins import Context, Plugin
from mush.workspace import Workspace

STATE = "sessions.json"
QUIET_MINUTES = 10
MAX_CHARS = 60_000  # one digest call reads at most this much; a longer session takes several calls
TURN_CHARS = 4_000  # one turn longer than this is cut in the middle
WRAPPER = re.compile(r"<([a-z][a-z0-9_-]*)(?:\s[^>]*)?>.*?</\1>", re.S)  # injected context, e.g. <system-reminder>


class CallFailed(Exception):
    """An agent call failed: the session stays pending."""


@dataclass
class Session:
    tool: str  # claude | codex
    path: Path
    size: int
    mtime: float
    start: int = 0  # first line not digested yet
    turns: list[tuple[str, str]] = field(default_factory=list)


def homes() -> dict[str, Path]:
    claude = Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude") / "projects"
    codex = Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex") / "sessions"
    return {"claude": claude, "codex": codex}


def settings(workspace: Workspace) -> tuple[int, int]:
    table = workspace.config.data.get("sessions", {})
    return table.get("quiet_minutes", QUIET_MINUTES), table.get("max_chars", MAX_CHARS)


def _norm(path: str | Path) -> str:
    return os.path.normcase(os.path.normpath(str(path)))


def inside(cwd: str | None, root: Path) -> bool:
    if not cwd:
        return False
    base, here = _norm(root.resolve()), _norm(cwd)
    return here == base or here.startswith(base.rstrip(os.sep) + os.sep)


def encoded(path: Path) -> str:
    """Claude Code names a project folder after its working folder, each other character as '-'."""
    return re.sub(r"[^A-Za-z0-9]", "-", str(path))


def load_state(workspace: Workspace) -> dict:
    path = workspace.state / STATE
    if not path.is_file():
        return {"read": {}, "cwd": {}}
    data = json.loads(path.read_text(encoding="utf-8"))
    return {"read": data.get("read", {}), "cwd": data.get("cwd", {})}


def save_state(workspace: Workspace, state: dict) -> None:
    workspace.state.mkdir(parents=True, exist_ok=True)
    (workspace.state / STATE).write_text(json.dumps(state, indent=1, sort_keys=True), encoding="utf-8", newline="\n")


def _lines(path: Path) -> list[dict]:
    out = []
    with path.open(encoding="utf-8", errors="replace") as file:
        for line in file:
            try:
                out.append(json.loads(line))
            except json.JSONDecodeError:
                out.append({})  # a line being written; it keeps its place in the count
    return out


def _cwd(tool: str, path: Path) -> str | None:
    with path.open(encoding="utf-8", errors="replace") as file:
        for number, line in enumerate(file):
            if number > 200:
                return None
            try:
                data = json.loads(line)
            except json.JSONDecodeError:
                continue
            if tool == "claude" and data.get("cwd"):
                return data["cwd"]
            if tool == "codex" and data.get("type") == "session_meta":
                return (data.get("payload") or {}).get("cwd")
    return None


def candidates(workspace: Workspace) -> list[tuple[str, Path]]:
    found = []
    claude, codex = homes()["claude"], homes()["codex"]
    if claude.is_dir():
        prefix = encoded(workspace.root.resolve()).lower()
        for folder in claude.iterdir():  # a cheap filter on the folder name; the cwd inside decides
            if folder.is_dir() and folder.name.lower().startswith(prefix):
                found += [("claude", p) for p in folder.glob("*.jsonl")]
    if codex.is_dir():
        found += [("codex", p) for p in codex.rglob("*.jsonl")]
    return found


def pending(workspace: Workspace, state: dict, quiet_minutes: int, now: float | None = None) -> list[Session]:
    """Sessions in this workspace with lines not digested yet, quiet for quiet_minutes."""
    now = time.time() if now is None else now
    out = []
    for tool, path in candidates(workspace):
        key = f"{tool}:{path}"
        try:
            stat = path.stat()
        except OSError:
            continue
        seen = state["read"].get(key)
        if seen and seen["size"] == stat.st_size:
            continue
        if key not in state["cwd"]:
            state["cwd"][key] = _cwd(tool, path) or ""
        if not inside(state["cwd"][key], workspace.root):
            continue
        if now - stat.st_mtime < quiet_minutes * 60:
            continue
        out.append(Session(tool, path, stat.st_size, stat.st_mtime, seen["lines"] if seen else 0))
    return sorted(out, key=lambda s: s.mtime)


def redact(text: str) -> str:
    for kind, pattern in scan.SECRETS:
        text = pattern.sub(f"[{kind} redacted]", text)
    return text


def _clean(text: str) -> str:
    text = WRAPPER.sub("", text).strip()
    if len(text) > TURN_CHARS:
        half = TURN_CHARS // 2
        text = f"{text[:half]}\n[... cut ...]\n{text[-half:]}"
    return redact(text)


def _claude_turn(data: dict) -> tuple[str, str] | None:
    if data.get("type") not in ("user", "assistant") or data.get("isSidechain") or data.get("isMeta"):
        return None
    content = (data.get("message") or {}).get("content")
    if isinstance(content, str):
        parts = [content]
    elif isinstance(content, list):  # text blocks only: no thinking, tool calls or tool results
        parts = [b.get("text", "") for b in content if isinstance(b, dict) and b.get("type") == "text"]
    else:
        return None
    return ("PERSON" if data["type"] == "user" else "AGENT"), "\n".join(parts)


def _codex_turn(data: dict) -> tuple[str, str] | None:
    payload = data.get("payload") or {}
    if data.get("type") != "response_item" or payload.get("type") != "message":
        return None
    role = payload.get("role")
    if role not in ("user", "assistant"):
        return None
    parts = [b.get("text", "") for b in payload.get("content") or []
             if isinstance(b, dict) and b.get("type") in ("input_text", "output_text")]
    return ("PERSON" if role == "user" else "AGENT"), "\n".join(parts)


def read(session: Session) -> int:
    """Fill session.turns from its new lines; returns the line count, where the next read starts."""
    lines = _lines(session.path)
    pick = _claude_turn if session.tool == "claude" else _codex_turn
    for data in lines[session.start:]:
        turn = pick(data)
        if turn is None:
            continue
        text = _clean(turn[1])
        if text:
            session.turns.append((turn[0], text))
    return len(lines)


def chunks(turns: list[tuple[str, str]], max_chars: int) -> list[str]:
    out, current, size = [], [], 0
    for speaker, text in turns:
        piece = f"{speaker}: {text}"
        if current and size + len(piece) > max_chars:
            out.append("\n\n".join(current))
            current, size = [], 0
        current.append(piece)
        size += len(piece) + 2
    if current:
        out.append("\n\n".join(current))
    return out


def digest_prompt(workspace: Workspace, text: str) -> str:
    from mush.flows import prompts

    known = [f"- {n.path}: {n.get('kind')}, {n.area or 'workspace'}: {n.get('summary')}"
             for n in notes.load(workspace) if n.get("status") == "active"]
    from mush.flows import system
    return system.prompt(workspace.config, "digest", [("Existing notes", "\n".join(known) or "None"),
                                                      ("Session", f"BEGIN SESSION\n{text}\nEND SESSION")])


def parse(reply: str) -> list[tuple[str, str]] | None:
    """[(FACT|TASK, text)], or None when the reply has no DIGEST line."""
    from mush.flows import prompts

    if prompts.header("digest", reply) is None:
        return None
    items = []
    for line in prompts.clean(reply).splitlines()[1:]:
        kind, _, text = line.strip().partition(":")
        if kind in ("FACT", "TASK") and text.strip():
            items.append((kind, text.strip()))
    return items[:8]


def agent_for(workspace: Workspace) -> str | None:
    from mush.flows import system
    return system.model(workspace.config, "digest", "note", "judge")   # the digest flow's agent node


def reminder(workspace: Workspace) -> str | None:
    """One line when sessions wait, for every verb and for a SessionStart hook; None otherwise. No model call."""
    state = load_state(workspace)
    waiting = pending(workspace, state, settings(workspace)[0])
    save_state(workspace, state)  # keeps the cwd cache, so the next check reads no file twice
    if not waiting:
        return None
    return (f"mush: {len(waiting)} agent session(s) in this workspace are not digested; run `mush sessions` "
            "to turn their decisions into notes and tasks")


def arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--pending", action="store_true", help="only say how many sessions wait (for a hook)")
    parser.add_argument("--now", action="store_true", help="also read sessions changed in the last minutes")
    parser.add_argument("--yes", action="store_true", help="write every draft without asking")


def run(ctx: Context, args: argparse.Namespace) -> int:
    from mush import flows, sources
    from mush.agents import Access, Request
    from mush.flows import runs
    from mush.plugins import Recorder

    space = ctx.workspace
    if args.pending:
        line = reminder(space)
        if line:
            print(line)
        return 0
    quiet, max_chars = settings(space)
    state = load_state(space)
    waiting = pending(space, state, 0 if args.now else quiet)
    save_state(space, state)
    if not waiting:
        print("no sessions to digest")
        return 0
    ends = {id(s): read(s) for s in waiting}
    if args.dry_run:
        for s in waiting:
            size = sum(len(t) for _, t in s.turns)
            print(f"would digest {s.tool} {s.path.name}: {len(s.turns)} turn(s), {size} characters, "
                  f"{len(chunks(s.turns, max_chars))} call(s)")
        return 0
    if not args.yes and not sys.stdin.isatty():
        print(f"{len(waiting)} session(s) wait; run `mush sessions` in a terminal to confirm each note, "
              "or add --yes", file=sys.stderr)
        return 3
    agent = agent_for(space)
    if agent is None:
        print("no model: add one to [models]", file=sys.stderr)
        return 1
    from mush.flows import system
    digest_style = system.style(space.config, "digest")
    runtime = ctx.runtime()
    run_ = runs.new(space, "sessions", f"digest {len(waiting)} session(s)", None, {})
    record = Recorder(run_)

    def call(role: str, prompt: str) -> str:
        reply = runtime.call(agent, Request(prompt, None, Access.TEXT, timeout=600,
                                            style=digest_style))
        record(role, reply)
        if not reply.ok:
            raise CallFailed(f"the {role} call failed: {reply.error[:300]}")
        return reply.text

    def confirm(question: str) -> bool:
        return True if args.yes else bool(flows.terminal_confirm(question))

    failed = 0
    for s in waiting:
        print(f"\n== {s.tool} session {s.path.stem} ({time.strftime('%Y-%m-%d %H:%M', time.localtime(s.mtime))})")
        try:
            items = []
            for text in chunks(s.turns, max_chars):
                found = parse(call("digest", digest_prompt(space, text)))
                if found is None:
                    raise CallFailed("the digest reply has no DIGEST line")
                items += found
            if not items:
                print("nothing durable")
            for kind, text in items:
                if kind == "TASK":
                    if confirm(f"add the task {text!r}?"):
                        task = sources.add(space, text, None, None)
                        print(f"added {task.id}: {task.title}")
                    continue
                try:
                    written = notes.note_flow(space, text, lambda prompt: call("note", notes_prompt(prompt)), confirm)
                except ValueError as error:  # a draft that is not valid: show the fact, so nothing is lost
                    print(f"no valid note for: {text}\n  ({error}); record it with `mush note`", file=sys.stderr)
                    continue
                for path in written:
                    print(f"wrote {path}")
                if written and "memory log" in system.steps(space.config, "digest", "memory"):
                    system.remember(space.root, "digest", text, {"session": s.path.stem, "notes": [str(p) for p in written]})
        except CallFailed as error:
            failed += 1
            run_.event("digest", f"{s.tool} {s.path.stem}: {error}")
            print(f"error: {error}; this session stays pending", file=sys.stderr)
            continue
        state["read"][f"{s.tool}:{s.path}"] = {"size": s.size, "lines": ends[id(s)]}
        save_state(space, state)
        run_.event("digest", f"{s.tool} {s.path.stem}: {len(items)} item(s) shown")
    run_.finish("failed" if failed else "done", f"{failed} session(s) failed" if failed else "")
    if not failed:
        print("\nrun `mush sync` to spread new rules")
    return 1 if failed else 0


def notes_prompt(text: str) -> str:
    from mush.flows import prompts

    return prompts.build("note", [("Input", text)])


PLUGIN = Plugin("sessions", "digest finished agent sessions into notes and tasks, after a yes", arguments, run)
