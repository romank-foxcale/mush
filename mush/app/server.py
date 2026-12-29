"""The local server of the app window: its page, the terminals and the workspaces.

A terminal can run anything, so every call needs the secret of this start, which only the app window gets.
"""

from __future__ import annotations

import hmac
import json
import queue
import secrets
import socket
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlparse

from mush.app import connect, find, memory, pages, setup
from mush.app.terms import KINDS, Hub

STATIC = Path(__file__).parent / "static"
KINDS_OF_FILE = {".js": "text/javascript", ".css": "text/css"}


class App:
    def __init__(self) -> None:
        self.hub = Hub()
        self.token = secrets.token_urlsafe(32)
        self.lock = threading.Lock()
        self.workspaces: dict[str, Path] = {}
        self.uis: dict[str, tuple[subprocess.Popen[bytes], int]] = {}

    def add(self, folder: Path) -> str:
        folder = folder.resolve()
        seen = setup.look(folder)
        if not seen["ok"]:
            raise ValueError(seen["why"])
        for name, known in self.workspaces.items():
            if known == folder:
                return name
        base = folder.name.removesuffix("_mush") or folder.name
        name, n = base, 2
        while name in self.workspaces:
            name, n = f"{base} {n}", n + 1
        self.workspaces[name] = folder
        setup.remember(open=[str(f) for f in self.workspaces.values()])
        return name

    def folder(self, name: Any) -> Path:
        if name not in self.workspaces:
            raise ValueError(f"unknown workspace: {name}")
        return self.workspaces[name]

    def show(self, name: str, *args: str) -> dict[str, Any]:
        """A verb of the setup in a terminal that belongs to no workspace: the dialog shows it."""
        return self.hub.open("", Path.home(), "setup", name, [setup.python(), "-m", "mush.app.setup", *args])

    def chat(self, name: str, task: str, fix: list[str] | None = None) -> dict[str, Any]:
        """The agent chat of a task: its terminal when one has it open, else a new terminal that opens it again."""
        from mush import chat, tasks
        from mush.ui.storage_api import _workspace
        ws = _workspace(self.folder(name) / "mush.toml")
        found = chat.of_task(ws, task)
        ask = ""
        if fix:   # debts or issues that the chat must look at (mush.fixnow)
            from mush import fixnow
            ask = fixnow.message([str(n.get("id")) for n in fixnow.load(ws, fix)], task)
            found.say(ask)
        run = chat.newest_run(ws, tasks.get(ws, task), found.session) or None   # the page made it before it asked
        with self.hub.lock:   # a second click must not open the chat twice
            pid = chat.process(found.session)
            for term in self.hub.terms.values():
                if term.info["state"] != "done" and (memory.inside(term, pid) if pid else term.chat == found.session and term.fresh()):
                    self.hub.change(term, run=run or term.info["run"])
                    if ask:
                        term.write(ask)   # the chat may be in its work: the person reads it and presses Enter
                    return term.info
            if pid:
                raise ValueError(f"the chat of {task} is open already, in a terminal outside the app")
            info = self.hub.open(name, found.folder, "claude", task, found.argv, found.session)
            self.hub.change(self.hub.terms[info["id"]], run=run)
            return info

    def record_chats(self) -> None:
        """Each chat that the person started in a terminal becomes a run of a task with its first message."""
        from mush import chat
        from mush.ui.storage_api import _workspace
        with self.hub.lock:
            terms = [t for t in self.hub.terms.values() if t.info["kind"] == "claude" and t.info["workspace"] in self.workspaces and t.pty is not None and t.info["state"] != "done"]
        done = {s for t in terms for s in t.recorded}
        new = {pid: s for pid, s in chat.processes().items() if s not in done} if terms else {}
        if not new:
            return
        programs = memory.programs(terms)
        for term in terms:
            for pid, session in new.items():
                if pid in programs.get(term.id, ()) and (message := chat.first_message(session, term.began)):
                    chat.record(_workspace(self.folder(term.info["workspace"]) / "mush.toml"), session, message)
                    term.recorded.add(session)

    def watch_chats(self) -> None:
        while True:
            time.sleep(3)
            try:
                self.record_chats()
            except Exception as error:   # a file that is being written, or a broken workspace: the next look tries again
                print(f"the chats of the terminals were not recorded: {error}", file=sys.stderr)

    def closed(self, term: Any) -> dict[str, Any]:
        """The task that the page offers to close after its terminal closed."""
        from mush import chat
        from mush.ui.storage_api import _workspace
        name = term.info["workspace"]
        if not term.recorded or name not in self.workspaces:
            return {}
        try:
            task = chat.to_close(_workspace(self.folder(name) / "mush.toml"), term.recorded)
        except (ValueError, OSError):   # the terminal is closed all the same
            return {}
        return {"task": {"id": task.id, "name": task.name, "workspace": name}} if task else {}

    def ui(self, name: str) -> int:
        """The port of the workspace's pages; the first call starts them."""
        with self.lock:
            child, port = self.uis.get(name, (None, 0))
            if child is None or child.poll() is not None:
                child, port = self.uis[name] = pages.start(self.folder(name) / "mush.toml")
            for _ in range(150):
                if child.poll() is not None:
                    raise ValueError("the pages did not start; run `mush ui` in the workspace to see why")
                try:
                    socket.create_connection(("127.0.0.1", port), 0.2).close()
                    return port
                except OSError:
                    time.sleep(0.1)
            raise ValueError("the pages did not start in time")

    def stop(self) -> None:
        self.hub.close_all()
        for child, _ in self.uis.values():
            if child.stdin:
                child.stdin.close()


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    wbufsize = -1                    # headers and body in one packet: a key press must not wait
    disable_nagle_algorithm = True
    server: Server

    def log_message(self, fmt: str, *args: Any) -> None:
        pass

    def reply(self, status: int, body: Any, kind: str = "application/json") -> None:
        data = body if isinstance(body, bytes) else json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Type", kind + "; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Frame-Options", "DENY")
        self.end_headers()
        self.wfile.write(data)

    def allowed(self, token: str) -> bool:
        host = f"127.0.0.1:{self.server.server_address[1]}"
        origin = self.headers.get("Origin")
        return self.headers.get("Host") == host and origin in (None, f"http://{host}") and \
            hmac.compare_digest(token.encode(), self.server.app.token.encode())

    def do_GET(self) -> None:
        url = urlparse(self.path)
        if url.path == "/":
            if not self.allowed(parse_qs(url.query).get("t", [""])[0]):
                return self.reply(403, {"error": "open the app with `python -m mush.app`"})
            return self.reply(200, (STATIC / "index.html").read_bytes(), "text/html")
        if url.path == "/stream":
            if not self.allowed(self.headers.get("X-Token", "")):
                return self.reply(403, {"error": "forbidden"})
            return self.stream()
        file = STATIC / "vendor" / Path(url.path).name
        if url.path == f"/vendor/{file.name}" and file.suffix in KINDS_OF_FILE and file.is_file():
            return self.reply(200, file.read_bytes(), KINDS_OF_FILE[file.suffix])
        self.reply(404, {"error": "not found"})

    def stream(self) -> None:
        """One JSON message on each line, as long as the page is open."""
        self.close_connection = True
        self.send_response(200)
        self.send_header("Content-Type", "application/x-ndjson")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Connection", "close")
        self.end_headers()
        box: queue.SimpleQueue[dict[str, Any]] = queue.SimpleQueue()
        app = self.server.app
        box.put({"type": "hello", "workspaces": list(app.workspaces), "kinds": KINDS, "layout": setup.layout(setup.remembered().get("layout") or {}),
                 "build": sys.getwindowsversion().build if sys.platform == "win32" else 0})
        app.hub.listen(box.put)
        try:
            while True:
                try:
                    messages = [box.get(timeout=10)]
                except queue.Empty:
                    messages = [{"type": "ping"}]   # finds a page that is gone
                while not box.empty() and len(messages) < 500:
                    messages.append(box.get())
                self.wfile.write(b"".join(json.dumps(m).encode() + b"\n" for m in messages))
                self.wfile.flush()
        except OSError:
            pass
        finally:
            app.hub.leave(box.put)

    def do_POST(self) -> None:
        try:
            body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
        except ValueError:
            return self.reply(400, {"error": "not JSON"})
        if not self.allowed(self.headers.get("X-Token", "")):
            return self.reply(403, {"error": "forbidden"})
        try:
            self.reply(200, self.act(urlparse(self.path).path, body) or {})
        except (ValueError, KeyError, TypeError, OSError) as error:
            self.reply(400, {"error": str(error)})
        except Exception as error:   # winpty has its own error class
            self.reply(500, {"error": f"the terminal failed: {error}"})

    def act(self, path: str, body: dict[str, Any]) -> dict[str, Any] | None:
        app = self.server.app
        if path == "/open":
            return app.hub.open(body["workspace"], app.folder(body["workspace"]), body["kind"])
        if path == "/chat":
            return app.chat(body["workspace"], str(body["task"]), [str(i) for i in body.get("fix") or []])
        if path == "/task/close":
            from mush import tasks
            from mush.ui.storage_api import _workspace
            tasks.set_status(_workspace(app.folder(body["workspace"]) / "mush.toml"), str(body["task"]), "done")
            return None
        if path == "/ui":
            return {"port": app.ui(body["workspace"])}
        if path == "/find":
            return find.everything(app.workspaces)
        if path == "/memory":
            with app.hub.lock:
                terms = list(app.hub.terms.values())
            return memory.report(terms)
        if path == "/layout":
            return setup.remember(layout=setup.layout(body))
        if path == "/project/found":
            return setup.found(list(app.workspaces.values()))
        if path == "/project/choose":
            return {"folder": self.server.choose()}
        if path == "/project/look":
            return setup.look(Path(body["folder"]))
        if path == "/project/add":
            return {"name": app.add(Path(body["folder"])), "workspaces": list(app.workspaces)}
        if path == "/project/repos":
            return {"repos": setup.child("repos")}
        if path == "/project/plan":
            return setup.child("plan", json.dumps(body))
        if path == "/project/create":   # planned again: the page does not decide what is safe
            return app.show("Create the project", "create", json.dumps(setup.child("plan", json.dumps(body))))
        if path == "/connections":
            return connect.report(list(app.workspaces.values()))
        if path.startswith("/connections/"):
            verbs = {"account": connect.save_account, "source": connect.save_source, "model": connect.save_model, "model-key": connect.model_key, "remove": connect.remove, "key": connect.set_key,
                     "allow": connect.allow, "check": connect.check}
            return verbs[path.rpartition("/")[2]](body)
        if path == "/setup/check":
            return {"items": setup.child("check")}
        if path == "/setup/step":
            return app.show(str(body["name"]), "step", str(body["id"]))
        if path == "/setup/identity":
            name, email = str(body["name"]).strip(), str(body["email"]).strip()
            if not name or "@" not in email:
                raise ValueError("Give your name and your email address.")
            return setup.child("identity", name, email)
        term = app.hub.terms.get(body.get("id"))
        if term is None:
            raise ValueError("this terminal is gone")
        if path == "/input":
            term.write(str(body["data"]))
        elif path == "/size":
            term.resize(max(2, int(body["cols"])), max(1, int(body["rows"])))
        elif path == "/name":
            app.hub.change(term, name=str(body["name"]).strip()[:60] or term.info["label"])
        elif path == "/close":
            app.hub.close(term.id)
            return app.closed(term)
        else:
            raise ValueError("not found")
        return None


class Server(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, app: App) -> None:
        super().__init__(("127.0.0.1", 0), Handler)
        self.app = app
        self.choose = lambda: None   # the window sets it: asks the person for a folder

    def handle_error(self, request: Any, client_address: Any) -> None:
        if not isinstance(sys.exception(), ConnectionError):   # the page closed or loaded again
            super().handle_error(request, client_address)

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.server_address[1]}/?t={self.app.token}"
