"""A writer works with the tools of the gate (mush/sandbox/writer.py), and a call stops when nothing happens any more."""

import subprocess
import sys
import time
from types import SimpleNamespace

import pytest

from mush import sandbox
from mush.flows import engine
from mush.flows.engine import Options
from mush.sandbox import call as sc
from mush.sandbox import writer
from test_flows import Agents, feature_done, gate_on, runtime
from test_free import DONE, free, make
from test_gate_files import GATE, hub_gate
from test_team_build import LGTM


def collect(script: str, **limits) -> tuple[dict, float]:
    process = subprocess.Popen([sys.executable, "-u", "-c", script], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    started = time.monotonic()
    _, _, flags = sc._collect(process, sc.Call(sc.Kind.READER, [], "x", **limits), process.kill)
    return flags, time.monotonic() - started


def test_a_call_with_no_output_stops_early_and_one_that_works_goes_on():
    flags, seconds = collect("import time; print(1); time.sleep(30)", timeout=30, idle=1)
    assert flags["idle"] and flags["timeout"] and seconds < 15
    flags, _ = collect("import time\nfor i in range(8): print(i); time.sleep(0.4)", timeout=30, idle=2)
    assert not flags["idle"] and not flags["timeout"]


class Engine:
    """docker, as far as the writer image needs it."""
    def __init__(self, trial=0):
        self.trial, self.calls = trial, []

    def user_args(self):
        return []

    def run(self, *args, check=True, timeout=0):
        self.calls.append(args)
        code = 0
        if args[:2] == ("image", "inspect") and "--format" not in args:
            code = 1   # not built yet
        elif args[0] == "run":
            code = self.trial
        return SimpleNamespace(returncode=code, stdout="sha256:gate\n" if "--format" in args else "", stderr="not found" if code else "")


def test_the_writer_image_is_tried_before_it_is_used(monkeypatch):
    monkeypatch.setattr(writer.clean, "mark_used", lambda tag: None)
    good = Engine()
    tag = writer.ensure(good, "agent:1", "gate:latest")
    assert tag == writer.tag_for("agent:1", "sha256:gate") != writer.tag_for("agent:2", "sha256:gate")
    bad = Engine(trial=127)
    with pytest.raises(sandbox.SandboxError, match="do not start"):
        writer.ensure(bad, "agent:1", "gate:latest")
    assert ("rmi", tag) in bad.calls


def test_only_the_writer_gets_the_image_and_its_prompt_says_so(tmp_path):
    space = make(tmp_path, GATE)
    hub_gate(space.root)
    agents = Agents(free=free(("feature.txt", "done", DONE)), check=LGTM)
    rt = runtime(space, agents, gate=gate_on(feature_done))
    rt.tools = lambda folder, repos: (repos[0], "localhost/mush-writer:1")
    run = engine.start(rt, "do", "write done", Options(yes=True))
    assert run.data["status"] == "done", run.data["reason"]
    writes = next(r for role, _, r in agents.calls if role == "free")
    checks = next(r for role, _, r in agents.calls if role == "check")
    assert writes.image == "localhost/mush-writer:1" and "has the tools of the gate of app" in writes.prompt
    assert checks.image is None and "has the tools of the gate" not in checks.prompt
