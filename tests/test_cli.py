from pathlib import Path

import pytest

from mush import cli, doctor
from mush.sandbox import engine as engine_module


@pytest.fixture
def workspace(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.chdir(tmp_path)
    return tmp_path


def test_unbuilt_verb_says_so(workspace, capsys):
    assert cli.main(["build", "add a thing"]) == 2
    assert "not built yet (WP5)" in capsys.readouterr().err


def test_council_and_solo_exclude_each_other(workspace):
    with pytest.raises(SystemExit):
        cli.main(["build", "--council", "--solo", "x"])


def test_invalid_config_stops_every_verb(workspace, capsys):
    (workspace / "mush.toml").write_text("[agents]\nx = { cli = \"vim\", model = \"m\" }\n", encoding="utf-8")
    assert cli.main(["doctor"]) == 1
    assert "agents.x.cli" in capsys.readouterr().err


def test_doctor_reports_missing_cli_and_engine(workspace, capsys, monkeypatch):
    (workspace / "mush.toml").write_text('[agents]\nc = { cli = "claude", model = "m" }\n', encoding="utf-8")
    monkeypatch.setattr(doctor.shutil, "which", lambda name: "/bin/git" if name == "git" else None)
    monkeypatch.setattr(engine_module, "DESKTOP_DOCKER", workspace / "no-docker.exe")
    assert cli.main(["doctor"]) == 1
    out = capsys.readouterr().out
    assert "FAIL agent c: claude not found" in out
    assert "FAIL engine docker: not found" in out


def test_doctor_with_everything_present(workspace, capsys, monkeypatch):
    (workspace / "mush.toml").write_text(
        '[agents]\nz = { api = "openai", model = "m", key_env = "MUSH_TEST_KEY" }\n', encoding="utf-8")
    monkeypatch.setenv("MUSH_TEST_KEY", "x")
    monkeypatch.setattr(doctor.shutil, "which", lambda name: f"/bin/{name}")
    monkeypatch.setattr(doctor, "run", lambda command, timeout=20: type("R", (), {"returncode": 0, "stdout": "29.9.3\n"})())
    assert cli.main(["doctor"]) == 0
    assert "ok   engine docker: server 29.9.3" in capsys.readouterr().out


def test_doctor_names_cursor_agents_as_direct(workspace, capsys, monkeypatch):
    (workspace / "mush.toml").write_text('[agents]\ng = { cli = "cursor", model = "m" }\n', encoding="utf-8")
    monkeypatch.setattr(doctor.shutil, "which", lambda name: f"/bin/{name}")
    monkeypatch.setattr(doctor, "run", lambda command, timeout=20: type("R", (), {"returncode": 0, "stdout": "1\n"})())
    assert cli.main(["doctor"]) == 0
    assert "ok   route g: direct to the Cursor hosts, not through Headroom" in capsys.readouterr().out
