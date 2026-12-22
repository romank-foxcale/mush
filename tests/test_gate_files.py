"""A writer sees the gate's own files (mush/gates/files.py): the flows eval, 2026-12-21, stopped on a lock file the
agent could not read."""

from pathlib import Path

from mush.flows import engine
from mush.flows.engine import Options
from mush.gates import files
from test_flows import Agents, feature_done, gate_on, runtime
from test_free import DONE, free, make
from test_team_build import LGTM

GATE = '\n[gate]\nenv = "docker"\nimage = "hub:gates/app/Dockerfile"\ncheck = ["pytest -q"]\n'   # a one-repo hub: its repo is app


def hub_gate(root: Path) -> Path:
    folder = root / "gates" / "app"
    folder.mkdir(parents=True)
    (folder / "Dockerfile").write_text("FROM python:3.13\n", encoding="utf-8")
    (folder / "requirements.lock").write_text("pydantic-settings==2.7.1\n", encoding="utf-8")
    (folder / "src.tar").write_bytes(b"x" * (files.MAX_FILE + 1))      # too large: stays out
    (folder / "cache.bin").write_bytes(b"\0\1\2")                       # binary: stays out
    return folder


def test_stage_copies_the_small_text_files_of_a_hub_gate(tmp_path):
    space = make(tmp_path, GATE)
    hub_gate(space.root)
    copied = files.stage(space, ["app"], tmp_path / "staged")
    assert copied == {"app": ["Dockerfile", "requirements.lock"]}
    assert (tmp_path / "staged" / "app" / "requirements.lock").read_text(encoding="utf-8") == "pydantic-settings==2.7.1\n"
    text = files.section(space, ["app"], copied)
    assert "`pytest -q`" in text and "/mush/gate/app: Dockerfile, requirements.lock" in text


def test_a_writer_gets_the_gate_section_and_the_mount_a_reviewer_does_not(tmp_path):
    space = make(tmp_path, GATE)
    hub_gate(space.root)
    agents = Agents(free=free(("feature.txt", "done", DONE)), check=LGTM)
    run = engine.start(runtime(space, agents, gate=gate_on(feature_done)), "do", "write done", Options(yes=True))
    assert run.data["status"] == "done", run.data["reason"]
    writer = next(r for role, _, r in agents.calls if role == "free")
    assert "# Gate" in writer.prompt and "/mush/gate/app" in writer.prompt
    assert writer.gate is not None and (writer.gate / "app" / "requirements.lock").is_file()
    reviewer = next(r for role, _, r in agents.calls if role == "check")
    assert reviewer.gate is None and "/mush/gate/app" not in reviewer.prompt
