"""The terminals of the app: each one is a program in a Windows pseudo console (ConPTY)."""

from __future__ import annotations

import os
import re
import secrets
import shutil
import subprocess
import threading
import time
from collections import deque
from collections.abc import Callable
from pathlib import Path
from typing import Any

from mush.app.setup import fresh_path

KEEP = 400_000        # characters of output kept, to draw a terminal again after a reload of the page
QUIET = 2.0           # an agent draws all the time while it works; this many quiet seconds mean that it stopped
TURN = 3.0            # shorter activity is not a turn of the agent (a redraw, an echo)
ECHO = 0.8            # output this soon after a key or a resize is only its echo
STARTING = 15.0       # an agent needs some seconds before its chat is open
AGENTS = {"claude": "Claude Code", "codex": "Codex"}
KINDS = {**AGENTS, "powershell": "PowerShell", "bash": "Git Bash"}
RUN = re.compile(r"(?<!\d)\d{8}-\d{6}-[a-z][a-z0-9-]*-[0-9a-f]{4}\b")
OSC = re.compile(r"\x1b\](.*?)(?:\x07|\x1b\\)", re.S)
REPORT = re.compile(r"\x1b(?:\[(?:[IO]|[?>]?[\d;]*[cRnuy]|\?[\d;]*\$y)|[\]P].*)", re.S)   # xterm answers these itself; no person typed


def environment() -> dict[str, str]:
    """The environment for a terminal, without what an agent session or `uv run` added for its own commands."""
    env = dict(os.environ)
    if env.pop("CLAUDECODE", None):
        for name in [n for n in env if n.startswith("CLAUDE_CODE_")]:
            del env[name]
        for name in ("NO_COLOR", "GIT_EDITOR", "PYTHONUNBUFFERED"):
            env.pop(name, None)
    if venv := env.pop("VIRTUAL_ENV", None):
        scripts = os.path.normcase(os.path.join(venv, "Scripts"))
        path = next((n for n in env if n.upper() == "PATH"), "PATH")
        env[path] = os.pathsep.join(p for p in env.get(path, "").split(os.pathsep) if os.path.normcase(p.rstrip("\\/")) != scripts)
    fresh_path(env)   # a program that the setup installed a minute ago
    env.update(TERM="xterm-256color", COLORTERM="truecolor")
    return env


def command(kind: str) -> list[str]:
    """An agent runs in cmd.exe, so the terminal stays open when the agent ends."""
    if kind in AGENTS:
        return [shutil.which("cmd.exe") or "cmd.exe", "/k", kind]
    if kind == "bash":
        git = shutil.which("git")
        found = [p / "bin" / "bash.exe" for p in Path(git).resolve().parents if (p / "bin" / "bash.exe").is_file()] if git else []
        if not found:
            raise ValueError("Git Bash is not installed")
        return [str(found[0]), "--login", "-i"]
    if kind == "powershell":
        return [shutil.which("pwsh.exe") or shutil.which("powershell.exe") or "powershell.exe", "-NoLogo"]
    raise ValueError(f"unknown terminal kind: {kind}")


class Term:
    def __init__(self, hub: Hub, workspace: str, folder: Path, kind: str, name: str, argv: list[str] | None = None, chat: str = "") -> None:
        self.argv = argv or command(kind)
        self.chat, self.opened = chat, time.monotonic()   # chat: the id of the agent chat that it opens again
        self.recorded = {chat} if chat else set()   # the chats of this terminal that are runs of a task already
        self.began = time.time()
        self.hub, self.folder = hub, folder
        self.id = secrets.token_hex(4)
        self.info: dict[str, Any] = {"id": self.id, "workspace": workspace, "kind": kind, "label": KINDS.get(kind, name),
                                     "name": name or KINDS[kind], "state": "idle", "run": None, "code": None}
        self.kept: deque[str] = deque()
        self.size = 0
        self.tail = ""              # the end of the last output: an escape code or a run id can be cut in two
        self.last_out = self.last_in = self.work_since = 0.0
        self.pty: Any = None        # starts with the first size: a program that starts too wide draws its prompt wrong

    def fresh(self) -> bool:
        """The agent may still be starting: it does not say yet which chat it has open."""
        return self.pty is None or time.monotonic() - self.opened < STARTING

    def _start(self, cols: int, rows: int) -> None:
        from winpty import PTY
        pty = PTY(cols, rows)
        pty.spawn(self.argv[0], cmdline=" " + subprocess.list2cmdline(self.argv[1:]), cwd=str(self.folder),
                  env="\0".join(f"{k}={v}" for k, v in environment().items()) + "\0")
        self.pty = pty
        threading.Thread(target=self._read, daemon=True).start()

    def _read(self) -> None:
        while True:
            try:
                data = self.pty.read(blocking=True)
            except Exception:   # winpty raises its own error when the console is closed
                break
            if data:
                self.hub.output(self, data)
            elif not self.pty.isalive():
                break
            else:
                time.sleep(0.01)
        self.hub.finished(self)

    def write(self, data: str) -> None:
        if self.pty is None:
            return
        if not REPORT.fullmatch(data):
            self.last_in = time.monotonic()
            if self.info["state"] == "ask":
                self.hub.change(self, state="idle")
        self.pty.write(data)

    def resize(self, cols: int, rows: int) -> None:
        self.last_in = max(self.last_in, time.monotonic())
        with self.hub.lock:
            if self.pty is None:
                self._start(cols, rows)
            else:
                self.pty.set_size(cols, rows)


class Hub:
    """All terminals, and the pages that listen to them. `send` of a listener gets each message."""

    def __init__(self) -> None:
        self.lock = threading.RLock()
        self.terms: dict[str, Term] = {}
        self.listeners: list[Callable[[dict[str, Any]], None]] = []
        threading.Thread(target=self._watch, daemon=True).start()

    def listen(self, send: Callable[[dict[str, Any]], None]) -> None:
        with self.lock:
            send({"type": "all", "terms": [{**t.info, "text": "".join(t.kept)} for t in self.terms.values()]})
            self.listeners.append(send)

    def leave(self, send: Callable[[dict[str, Any]], None]) -> None:
        with self.lock:
            if send in self.listeners:
                self.listeners.remove(send)

    def tell(self, message: dict[str, Any]) -> None:
        with self.lock:
            for send in self.listeners:
                send(message)

    def open(self, workspace: str, folder: Path, kind: str, name: str = "", argv: list[str] | None = None, chat: str = "") -> dict[str, Any]:
        with self.lock:
            term = Term(self, workspace, folder, kind, name, argv, chat)
            self.terms[term.id] = term
            self.tell({"type": "term", **term.info})
            return term.info

    def change(self, term: Term, **values: Any) -> None:
        with self.lock:
            if term.id in self.terms and any(term.info[k] != v for k, v in values.items()):
                term.info.update(values)
                self.tell({"type": "term", **term.info})

    def output(self, term: Term, data: str) -> None:
        now = time.monotonic()
        with self.lock:
            term.kept.append(data)
            term.size += len(data)
            while term.size > KEEP and len(term.kept) > 1:
                term.size -= len(term.kept.popleft())
            self.tell({"type": "out", "id": term.id, "data": data})
        text = term.tail + data
        asks = any(m.group(1).startswith(("9;", "777;")) and not m.group(1).startswith("9;4;") for m in OSC.finditer(text)) \
            or "\x07" in OSC.sub("", text).split("\x1b]")[0]
        ids = RUN.findall(text)
        cut = text.rfind("\x1b]")   # an unfinished title or message; else enough for a run id
        term.tail = text[cut:][-2000:] if cut >= 0 and not OSC.match(text, cut) else re.split(r"[\x07\x1b]", text)[-1][-80:]
        if ids and ids[-1] != term.info["run"] and (term.folder / ".mush" / "runs" / ids[-1]).is_dir():
            self.change(term, run=ids[-1])
        if now - term.last_in > ECHO:
            if now - term.last_out > QUIET or not term.work_since:
                term.work_since = now
            term.last_out = now
            if asks:
                term.work_since = 0.0
                self.change(term, state="ask")
            elif term.info["state"] != "ask" and now - term.work_since > 0.5:
                self.change(term, state="work")

    def _watch(self) -> None:
        while True:
            time.sleep(0.5)
            now = time.monotonic()
            with self.lock:
                terms = list(self.terms.values())
            for term in terms:
                if term.pty is None:
                    continue
                if not term.pty.isalive():
                    self.finished(term)
                elif term.info["state"] == "work" and now - term.last_out > QUIET:
                    turn = term.info["kind"] in AGENTS and term.last_out - term.work_since > TURN
                    term.work_since = 0.0
                    self.change(term, state="ask" if turn else "idle")

    def finished(self, term: Term) -> None:
        self.change(term, state="done", code=term.pty.get_exitstatus())

    def close(self, id_: str) -> None:
        """End a terminal and every program in it."""
        with self.lock:
            term = self.terms.pop(id_, None)
            if term is None:
                return
            self.tell({"type": "gone", "id": id_})
        if term.pty is not None and term.pty.isalive() and term.pty.pid:
            subprocess.run(["taskkill", "/T", "/F", "/PID", str(term.pty.pid)], capture_output=True, check=False,
                           creationflags=subprocess.CREATE_NO_WINDOW)

    def close_all(self) -> None:
        threads = [threading.Thread(target=self.close, args=(i,)) for i in list(self.terms)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(5)
