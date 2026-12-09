from pathlib import Path

import pytest

from mush import cli, doctor
from mush.sandbox import engine as engine_module


@pytest.fixture
def workspace(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.chdir(tmp_path)
    return tmp_path


def test_council_and_solo_exclude_each_other(workspace):
    with pytest.raises(SystemExit):
        cli.main(["build", "--council", "--solo", "x"])


def test_invalid_config_stops_every_verb(workspace, capsys):
    (workspace / "mush.toml").write_text("[models]\nx = { cli = \"vim\", model = \"m\" }\n", encoding="utf-8")
    assert cli.main(["doctor"]) == 1
    assert "models.x.cli" in capsys.readouterr().err


def test_doctor_reports_missing_login_and_engine(workspace, capsys, monkeypatch):
    (workspace / "mush.toml").write_text('[models]\nc = { cli = "claude", model = "m", login = "none.json" }\n',
                                         encoding="utf-8")
    monkeypatch.delenv("CLAUDE_CODE_OAUTH_TOKEN", raising=False)
    monkeypatch.setattr(doctor.shutil, "which", lambda name: "/bin/git" if name == "git" else None)
    monkeypatch.setattr(engine_module, "DESKTOP_DOCKER", workspace / "no-docker.exe")
    assert cli.main(["doctor"]) == 1
    out = capsys.readouterr().out
    assert "FAIL model c: claude: no login at none.json; log in with claude or set `login`" in out
    assert "FAIL upstream c: no base_url: set [defaults] base_url to Headroom" in out
    assert "FAIL engine docker: not found" in out


def test_doctor_accepts_a_login_file_or_a_token_variable(workspace, capsys, monkeypatch):
    (workspace / "auth.json").write_text("{}", encoding="utf-8")
    (workspace / "mush.toml").write_text(
        '[defaults]\nbase_url = "http://localhost:8787"\n[models]\n'
        'a = { cli = "codex", model = "m", login = "auth.json" }\nb = { cli = "claude", model = "m", login = "none.json" }\n',
        encoding="utf-8")
    monkeypatch.setenv("CLAUDE_CODE_OAUTH_TOKEN", "t")
    monkeypatch.setattr(doctor, "fetch", lambda url, timeout=5: (200, HEALTH))
    monkeypatch.setattr(doctor.shutil, "which", lambda name: f"/bin/{name}")
    monkeypatch.setattr(doctor, "run", lambda command, timeout=20: type("R", (), {"returncode": 0, "stdout": "1\n"})())
    assert cli.main(["doctor"]) == 0
    out = capsys.readouterr().out
    assert "ok   model a: codex: login at auth.json" in out
    assert "ok   model b: claude: token variable CLAUDE_CODE_OAUTH_TOKEN is set" in out


def test_doctor_with_everything_present(workspace, capsys, monkeypatch):
    (workspace / "mush.toml").write_text(
        '[defaults]\nbase_url = "http://localhost:8787/v1"\n'
        '[models]\nz = { api = "openai", model = "m", key_env = "MUSH_TEST_KEY" }\n', encoding="utf-8")
    monkeypatch.setattr(doctor, "fetch", lambda url, timeout=5: (200, HEALTH))
    monkeypatch.setenv("MUSH_TEST_KEY", "x")
    monkeypatch.setattr(doctor.shutil, "which", lambda name: f"/bin/{name}")
    monkeypatch.setattr(doctor, "run", lambda command, timeout=20: type("R", (), {"returncode": 0, "stdout": "29.9.3\n"})())
    assert cli.main(["doctor"]) == 0
    assert "ok   engine docker: server 29.9.3" in capsys.readouterr().out


def test_doctor_names_cursor_agents_as_direct(workspace, capsys, monkeypatch):
    (workspace / "auth.json").write_text("{}", encoding="utf-8")
    (workspace / "mush.toml").write_text('[models]\ng = { cli = "cursor", model = "m", login = "auth.json" }\n',
                                         encoding="utf-8")
    monkeypatch.setattr(doctor.shutil, "which", lambda name: f"/bin/{name}")
    monkeypatch.setattr(doctor, "run", lambda command, timeout=20: type("R", (), {"returncode": 0, "stdout": "1\n"})())
    assert cli.main(["doctor"]) == 0
    assert "ok   route g: direct to the Cursor hosts, not through Headroom" in capsys.readouterr().out


HEALTH = '{"version": "0.39.1", "checks": {"upstream": {"status": "healthy", "url": "https://api.anthropic.com"}}}'
AGENTS = """
[defaults]
base_url = "http://localhost:8787"
[models]
claude = { cli = "claude", model = "m" }
gpt    = { cli = "codex", model = "m", base_url = "http://localhost:8787/v1" }
grok   = { cli = "cursor", model = "m" }
glm    = { api = "openai", model = "m", base_url = "https://api.z.example/v1" }
"""


def upstream_lines(monkeypatch, replies) -> dict[str, tuple[bool, str]]:
    import tomllib
    from mush.config import Config
    seen = []
    monkeypatch.setattr(doctor, "fetch", lambda url, timeout=5: seen.append(url) or replies[url])
    found = {c.name: (c.ok, c.detail) for c in doctor.upstreams(Config(None, tomllib.loads(AGENTS)))}
    assert len(seen) == len(set(seen))  # one request per address
    return found


def test_upstreams_through_headroom(monkeypatch):
    found = upstream_lines(monkeypatch, {"http://127.0.0.1:8787/health": (200, HEALTH),
                                         "https://api.z.example": (404, "")})
    assert found["upstream claude"] == (True, "Headroom 0.39.1 at http://localhost:8787; Anthropic upstream "
                                              "https://api.anthropic.com (healthy)")
    assert found["upstream gpt"][0] and "chatgpt.com/backend-api/codex" in found["upstream gpt"][1]
    assert found["upstream glm"] == (True, "https://api.z.example/v1: not Headroom, direct to this host")
    assert "upstream grok" not in found  # Cursor has its own route line


def test_upstreams_when_headroom_is_down_or_unhealthy(monkeypatch):
    down = upstream_lines(monkeypatch, {"http://127.0.0.1:8787/health": (None, "connection refused"),
                                        "https://api.z.example": (None, "no route")})
    assert down["upstream claude"] == (False, "Headroom at http://localhost:8787 does not answer /health "
                                              "(connection refused)")
    assert down["upstream glm"][0] is False
    sick = HEALTH.replace('"healthy"', '"unhealthy"')
    assert upstream_lines(monkeypatch, {"http://127.0.0.1:8787/health": (200, sick),
                                        "https://api.z.example": (200, "")})["upstream claude"][0] is False


def test_fetch_reads_a_real_server():
    import http.server
    import threading

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200 if self.path == "/health" else 404)
            self.end_headers()
            self.wfile.write(b'{"ok": 1}')

        def log_message(self, *args):
            pass

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    port = server.server_address[1]
    try:
        assert doctor.fetch(f"http://127.0.0.1:{port}/health") == (200, '{"ok": 1}')
        assert doctor.fetch(f"http://127.0.0.1:{port}/x")[0] == 404
    finally:
        server.shutdown()
    assert doctor.fetch(f"http://127.0.0.1:{port}/health", timeout=2)[0] is None


def test_a_null_device_that_looks_like_a_terminal_means_nobody_answers(monkeypatch):
    """Windows reports NUL as a terminal; `mush threads 3 < /dev/null` crashed with EOFError (found in a real run)."""
    import io

    from mush import flows

    monkeypatch.setattr("sys.stdin", io.StringIO(""))
    monkeypatch.setattr("sys.stdin.isatty", lambda: True)
    assert flows.terminal_confirm("post?") is None
    assert flows.terminal_ask("which version?") is None
    monkeypatch.setattr("sys.stdin", io.StringIO("y\n"))
    monkeypatch.setattr("sys.stdin.isatty", lambda: True)
    assert flows.terminal_confirm("post?") is True


def test_an_old_file_is_refused_and_names_migrate(workspace, capsys):
    (workspace / "mush.toml").write_text('[agents]\nx = { cli = "claude", model = "m" }\n[roles]\njudge = "x"\n',
                                         encoding="utf-8")
    assert cli.main(["doctor"]) == 1
    assert "run `mush migrate`" in capsys.readouterr().err


def test_the_old_agent_flag_names_the_new_one(workspace, capsys):
    (workspace / "mush.toml").write_text('[models.x]\ncli = "claude"\nmodel = "m"\n', encoding="utf-8")
    assert cli.main(["build", "--solo", "--agent", "x", "task"]) == 2
    assert "--agent is now --model" in capsys.readouterr().err
    assert cli.main(["--dry-run", "build", "--solo", "--model", "x", "task"]) == 0
