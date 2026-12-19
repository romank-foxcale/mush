import shutil
from pathlib import Path

import pytest

from mush.ui import devmode


@pytest.fixture
def pkg(tmp_path, monkeypatch):
    """A copy of the built-in sources in a fake checkout, so the tests never write the real mush source."""
    root = tmp_path / "checkout"
    real = Path(devmode.PACKAGE)
    for sub in ("roles", "styles", "flows/builtin"):
        shutil.copytree(real / sub, root / "mush" / sub)
    (root / "mush" / "ui" / "static").mkdir(parents=True)
    (root / "mush" / "ui" / "static" / "index.html").write_text("<html>", encoding="utf-8")
    (root / ".git").mkdir()
    (root / "pyproject.toml").write_text('[project]\nname = "mush"\n', encoding="utf-8")
    monkeypatch.setattr(devmode, "ROOT", root)
    monkeypatch.setattr(devmode, "PACKAGE", root / "mush")
    monkeypatch.setitem(devmode.MODE, "on", False)
    return root


def test_available_only_in_a_mush_checkout(pkg, monkeypatch):
    assert devmode.available()
    monkeypatch.setenv("MUSH_UI_DEVMODE", "0")
    assert not devmode.available()
    monkeypatch.delenv("MUSH_UI_DEVMODE")
    shutil.rmtree(pkg / ".git")
    assert not devmode.available()
    assert devmode.set_mode({"on": True})[0] == 409


def test_source_reads_each_kind_and_refuses_paths_outside(pkg):
    status, body = devmode.source("skill", "lean-code", None)
    assert status == 200 and body["file"] == "mush/roles/skills/lean-code/SKILL.md" and "SKILL.md" in body["files"]
    assert devmode.source("role", "judge", None)[0] == 200
    assert devmode.source("style", "plain", None)[0] == 200
    assert devmode.source("flow", "build", None)[0] == 200
    assert devmode.source("skill", "../roles", None)[0] == 404
    assert devmode.source("skill", "lean-code", "../../cli.py")[0] == 404
    assert devmode.source("skill", "lean-code", "LICENSE-ponytail")[0] == 404  # not a text suffix
    assert devmode.source("nope", "x", None)[0] == 404


def test_save_needs_dev_mode_then_writes_the_source(pkg):
    path = pkg / "mush" / "roles" / "skills" / "lean-code" / "SKILL.md"
    old = path.read_text(encoding="utf-8")
    new = old + "\nOne more line.\n"
    payload = {"kind": "skill", "name": "lean-code", "text": new, "expected_text": old}
    assert devmode.save_source(payload)[0] == 403
    assert devmode.set_mode({"on": True})[0] == 200
    status, body = devmode.save_source(payload)
    assert status == 200, body
    assert path.read_text(encoding="utf-8") == new
    assert devmode.save_source(payload)[0] == 409  # the file changed since `expected_text`


def test_save_checks_the_text(pkg):
    devmode.set_mode({"on": True})
    assert devmode.save_source({"kind": "role", "name": "judge", "text": "  "})[0] == 422
    assert devmode.save_source({"kind": "flow", "name": "fix", "text": "nodes = ["})[0] == 422
    status, body = devmode.save_source({"kind": "flow", "name": "fix", "text": 'nodes = [{ id = "start", start = true }]\nedges = []\n'})
    assert status == 422 and body["errors"]
    flow = pkg / "mush" / "flows" / "builtin" / "fix.toml"
    text = flow.read_text(encoding="utf-8").replace("loop = 3", "loop = 2")
    assert devmode.save_source({"kind": "flow", "name": "fix", "text": text})[0] == 200


def test_submit_checks_the_request_before_queuing(pkg, monkeypatch):
    assert devmode.submit({"comment": "x"})[0] == 403
    devmode.set_mode({"on": True})
    assert devmode.submit({"comment": " "})[0] == 422
    assert devmode.submit({"comment": "x", "agent": "cursor"})[0] == 422
    monkeypatch.setattr(devmode, "agents", lambda: {"claude": False, "codex": False})
    assert devmode.submit({"comment": "x", "agent": "claude"})[0] == 422


def test_request_keeps_the_selection_as_data():
    text = devmode._request({"page": "#flow"}, "make it blue", {"kind": "element", "tag": "button", "text": "Save"})
    assert text.startswith("<comment>\nmake it blue\n</comment>") and '"tag": "button"' in text
    assert devmode._short({"kind": "element", "tag": "button", "id": "f-save", "text": "Save"}) == '<button> #f-save "Save"'
    assert devmode._short({"kind": "area", "rect": {"width": 10.4, "height": 20}}) == "area 10x20 px"


def test_commands_edit_only_in_the_checkout():
    claude = devmode.command("claude")
    assert "--permission-mode" in claude and "acceptEdits" in claude and "Bash" not in " ".join(claude)
    codex = devmode.command("codex")
    assert "workspace-write" in codex and str(devmode.ROOT) in codex


def test_requests_survive_a_restart(pkg, monkeypatch):
    monkeypatch.setattr(devmode, "_tasks", [{"id": 1, "status": "running", "comment": "x", "request": "secret prompt"}])
    devmode._save()
    saved = (pkg / ".git" / "mush-ui-dev-tasks.json").read_text(encoding="utf-8")
    assert "secret prompt" not in saved
    monkeypatch.setattr(devmode, "_tasks", [])
    monkeypatch.setattr(devmode, "_restored", [])
    task = devmode.info()["tasks"][0]
    assert task["status"] == "failed" and "stopped" in task["error"]


def test_create_adds_a_builtin_of_each_kind_only_in_dev_mode(pkg):
    assert devmode.create({"kind": "skill", "name": "docs-only"})[0] == 403
    devmode.set_mode({"on": True})
    status, body = devmode.create({"kind": "skill", "name": "docs-only"})
    assert status == 200 and body["file"] == "mush/roles/skills/docs-only/SKILL.md"
    assert "name: docs-only" in (pkg / body["file"]).read_text(encoding="utf-8")
    assert devmode.create({"kind": "skill", "name": "docs-only"})[0] == 409
    assert devmode.create({"kind": "skill", "name": "Bad Name"})[0] == 422
    assert devmode.create({"kind": "role", "name": "docs-writer"})[0] == 200
    assert "role: docs-writer" in (pkg / "mush" / "roles" / "docs-writer.md").read_text(encoding="utf-8")
    assert devmode.create({"kind": "flow", "name": "docs"})[0] == 200
    assert devmode.create({"kind": "flow", "name": "check"})[0] == 422  # a mush verb
    assert devmode.create({"kind": "flow", "name": "x", "text": "nodes = []\nedges = []\n"})[0] == 422


def test_the_canvas_saves_a_builtin_flow_as_its_toml(pkg):
    import tomllib
    flow = pkg / "mush" / "flows" / "builtin" / "fix.toml"
    spec = tomllib.loads(flow.read_text(encoding="utf-8"))
    assert devmode.flow_toml(spec) == flow.read_text(encoding="utf-8")  # the same text back
    spec["nodes"][-1]["x"] = 1200
    assert devmode.save_flow({"name": "fix", "spec": spec, "dry": True})[0] == 200
    assert devmode.save_flow({"name": "fix", "spec": spec})[0] == 403
    devmode.set_mode({"on": True})
    assert devmode.save_flow({"name": "fix", "spec": spec})[0] == 200
    assert '{ id = "end", end = true, x = 1200, y = 120 }' in flow.read_text(encoding="utf-8")
    bad = {"nodes": [{"id": "start", "start": True}], "edges": []}
    assert devmode.save_flow({"name": "fix", "spec": bad})[0] == 422
    assert devmode.save_flow({"name": "nope", "spec": spec})[0] == 404


def test_builtin_flows_lists_the_core_first_then_new_files(tmp_path):
    from mush.config import builtin_flows
    for name in ("build", "docs", "a-flow", "plan"):
        (tmp_path / f"{name}.toml").write_text("", encoding="utf-8")
    assert builtin_flows(tmp_path) == ("plan", "build", "fix", "review", "do", "a-flow", "docs")
