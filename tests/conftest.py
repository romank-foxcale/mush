import http.server
import json
import os
import sys
import threading
from pathlib import Path

import pytest

from mush.workspace import git


@pytest.fixture(autouse=True)
def isolated_git(tmp_path_factory: pytest.TempPathFactory, monkeypatch: pytest.MonkeyPatch) -> None:
    """Every test sees the same git setup, not the machine's global config."""
    home = tmp_path_factory.mktemp("gitconfig")
    (home / ".gitconfig").write_text(
        "[user]\n\tname = Test Musher\n\temail = test@example.invalid\n[init]\n\tdefaultBranch = main\n",
        encoding="utf-8")
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(home / ".gitconfig"))
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")


@pytest.fixture(autouse=True)
def isolated_clean_state(tmp_path_factory: pytest.TempPathFactory, monkeypatch: pytest.MonkeyPatch) -> None:
    """mush clean keeps its owner locks and image uses under ~/.mush: each test gets its own, and no engine a test
    found makes a later verb offer a clean."""
    from mush import health
    from mush.sandbox import clean, engine

    state = tmp_path_factory.mktemp("mush-state")
    monkeypatch.setattr(clean, "STATE", state)
    monkeypatch.setattr(health, "STATE", state)  # the shared health file too: a test's usage limit stays in it
    monkeypatch.setattr(health, "TRANSIENT_WAIT", 0.0)
    monkeypatch.setattr(clean, "_owner", None)
    monkeypatch.setattr(engine, "USED", [])


@pytest.fixture(autouse=True)
def isolated_keys(monkeypatch: pytest.MonkeyPatch) -> None:
    """No test reads the real keys of this computer: a test must never reach a real Trello board or Slack workspace."""
    from mush import keys

    def no_store() -> None:
        raise RuntimeError("no password store in tests")

    monkeypatch.setattr(keys, "_ring", no_store)
    monkeypatch.setenv("MUSH_NO_BACKGROUND", "1")   # no test starts a model call in the background
    for name in list(os.environ):
        if name.startswith("NEWS_") or name.startswith("MUSH_") and name.endswith(("_KEY", "_TOKEN")):
            monkeypatch.delenv(name)


def make_remote(folder: Path, files: dict[str, str] | None = None) -> Path:
    """A bare repo with one commit on main, usable as a clone URL."""
    work = folder.with_name(folder.name + "-work")
    work.mkdir(parents=True)
    git(work, "init", "--quiet")
    for name, text in (files or {"README.md": "hello\n"}).items():
        (work / name).parent.mkdir(parents=True, exist_ok=True)
        (work / name).write_text(text, encoding="utf-8")
    git(work, "add", "-A")
    git(work, "commit", "--quiet", "-m", "first")
    git(folder.parent, "clone", "--quiet", "--bare", str(work), str(folder))
    return folder


class StubHeadroom:
    """A stand-in for Headroom on the host: GET answers 200; POST records the request and answers like the
    OpenAI or Anthropic API, by path."""

    def __init__(self) -> None:
        self.requests: list[dict] = []
        stub = self

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                self._send(200, b"stub headroom")

            def do_POST(self):
                body = self.rfile.read(int(self.headers.get("content-length") or 0))
                stub.requests.append({"path": self.path, "headers": {k.lower(): v for k, v in self.headers.items()},
                                      "body": json.loads(body or b"{}")})
                if self.path.endswith("/chat/completions"):
                    reply = {"choices": [{"message": {"content": "```\nSTUB OPENAI\n```"}}],
                             "usage": {"prompt_tokens": 30, "completion_tokens": 5,
                                       "prompt_tokens_details": {"cached_tokens": 10}}}
                elif self.path.endswith("/v1/messages"):
                    reply = {"content": [{"type": "text", "text": "STUB ANTHROPIC"}],
                             "usage": {"input_tokens": 7, "cache_read_input_tokens": 3, "output_tokens": 2}}
                else:
                    return self._send(404, b'{"error": {"message": "no route"}}')
                self._send(200, json.dumps(reply).encode())

            def _send(self, code, data):
                self.send_response(code)
                self.send_header("content-length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def log_message(self, *args):
                pass

        # Docker Desktop reaches the host's loopback; a Linux engine reaches the host on its bridge address.
        self.server = http.server.ThreadingHTTPServer(("0.0.0.0" if sys.platform == "linux" else "127.0.0.1", 0), Handler)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.url = f"http://localhost:{self.server.server_address[1]}"


@pytest.fixture(scope="session")
def stub_headroom():
    stub = StubHeadroom()
    yield stub
    stub.server.shutdown()


@pytest.fixture(scope="module")
def headroom(stub_headroom) -> str:
    return stub_headroom.url
