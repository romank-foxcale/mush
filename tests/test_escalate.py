"""Escalation (`escalate` in [models.<name>]): a stuck step goes to a stronger model, named `<model>/escalate`. Stuck: a timeout or the tool-call cap,
the gate red on every attempt but the last, or no reply in the format after a reminder."""

from pathlib import Path

import pytest

from conftest import make_remote
from helpers import by_role, config_text
from mush import workspace as ws
from mush.agents import Reply
from mush.config import validate
from mush.flows import engine
from mush.flows.engine import Options
from mush.workspace import git
from test_fallback import failing
from test_flows import gate_on, runtime
from test_team_build import calls, team

A = {"cli": "claude", "model": "sonnet", "effort": "medium"}
MODELS = {
    "a": {**A, "escalate": {"cli": "claude", "model": "opus", "effort": "max"},
          "fallback": [{"cli": "codex", "model": "gpt"}]},
    "b": {"cli": "codex", "model": "gpt", "escalate": {"effort": "xhigh"}},
    "c": {"cli": "cursor", "model": "grok", "escalate": A},
}
ROLES = {"planner": "b", "critique": ["a"], "judge": "b", "review": ["c", "c"], "write": "a"}
# these tests check the council shape; councils are off by default (plans/flows.md step 5)
CONFIG = config_text(MODELS, by_role(ROLES), "[flows.build]\ncouncil = true\n")


@pytest.fixture
def space(tmp_path: Path) -> ws.Workspace:
    remote = make_remote(tmp_path / "remotes" / "app.git", {"README.md": "hi\n", "mush.toml": CONFIG})
    git(tmp_path, "clone", "--quiet", str(remote), str(tmp_path / "app"))
    ws.init(tmp_path / "app", [])
    return ws.load(tmp_path / "app")


def test_a_timeout_goes_to_the_stronger_agent_before_the_fallback(space):
    agents = team()
    run = engine.start(runtime(space, failing(agents, {("write", "a"): "timed out after 900 s"})),
                       "build", "add the feature", Options(yes=True))
    assert run.data["status"] == "done", run.data["reason"]
    assert [agent for agent, _ in calls(agents, "write")] == ["a", "a/escalate"]
    assert run.data["switches"][0] == ("4. WRITE: Claude: sonnet medium -> Claude: opus max. "
                                       "REASON: stuck: timed out after 900 s")


def test_timeout_skips_same_model_at_higher_effort(space):
    space.config.data["models"]["a"]["escalate"] = {"effort": "max"}
    agents = team()
    run = engine.start(runtime(space, failing(agents, {("write", "a"): "timed out after 900 s"})),
                       "build", "add the feature", Options(yes=True))
    assert run.data["status"] == "done", run.data["reason"]
    assert [agent for agent, _ in calls(agents, "write")] == ["a", "a/fallback1"]


def test_the_last_write_attempt_goes_to_the_stronger_writer_which_keeps_the_change(space):
    def write(agent, request, n):
        (request.trail / "feature.txt").write_text("done" if agent == "a/escalate" else "wrong", encoding="utf-8")
        return "RESULT: DONE\n\n## Changes\n\nfeature.txt\n"
    agents = team(write=write)
    gate = gate_on(lambda folder: ((folder / "feature.txt").read_text(encoding="utf-8") == "done", "out"))
    run = engine.start(runtime(space, agents, gate=gate), "build", "add the feature", Options(yes=True))
    assert run.data["status"] == "done", run.data["reason"]
    assert [agent for agent, _ in calls(agents, "write")] == ["a", "a", "a/escalate"]
    assert run.data["nodes"]["write"]["result"]["writer"] == "a/escalate"
    assert run.data["switches"] == ["4. WRITE: Claude: sonnet medium -> Claude: opus max. "
                                    "REASON: stuck: the gate failed after 2 attempt(s)"]


def test_no_format_after_a_reminder_goes_to_the_stronger_agent(space):
    agents = team(draft=lambda agent, request, n: "no plan here" if agent == "b" else
                  "PLAN: GROUP C\n\n## Goal\n\nthe draft plan: write done into feature.txt\n")
    run = engine.start(runtime(space, agents), "build", "add the feature", Options(yes=True))
    assert run.data["status"] == "done", run.data["reason"]
    assert [agent for agent, _ in calls(agents, "draft")] == ["b", "b", "b/escalate"]
    assert run.data["nodes"]["draft"]["result"]["planner"] == "b/escalate"
    assert run.data["switches"][0] == ("1. PLAN: Codex: gpt -> Codex: gpt xhigh. "
                                       "REASON: stuck: no reply in the draft format after a reminder")


def test_a_usage_limit_is_not_stuck_it_goes_to_the_fallback(space):
    agents = team()
    run = engine.start(runtime(space, failing(agents, {("write", "a"): "usage limit reached"})),
                       "build", "add the feature", Options(yes=True))
    assert run.data["status"] == "done", run.data["reason"]
    assert [agent for agent, _ in calls(agents, "write")] == ["a", "a/fallback1"]  # not a/escalate: a limit needs another subscription


def test_a_stuck_reviewer_never_escalates_to_the_writer(space):
    agents = team()
    run = engine.start(runtime(space, failing(agents, {("check", "c"): "stopped at the cap of 100 tool calls"})),
                       "build", "add the feature", Options(yes=True))
    # c escalates to a, but a wrote the change; a C change has a reviewer of the other family (b), which finishes
    checkers = [agent for agent, _ in calls(agents, "check")]
    assert run.data["status"] == "done", run.data["reason"]
    assert "a" not in checkers and "a/escalate" not in checkers and checkers.count("c") == 1 and "b" in checkers


@pytest.mark.parametrize("value, error", [
    ('"zz"', "a model entry"), ('["s"]', "a model entry"), ('{ effort = "turbo" }', "is not one of"),
    ('{ effort = "low" }', "is not higher than the model's own effort"),
    ('{ model = "m" }', "exactly one of 'cli' or 'api'"), ('{ cli = "claude", model = "m", effort = "medium" }', "the same entry")])
def test_escalate_is_checked(value, error):
    import tomllib
    text = f'[models]\na = {{ cli = "claude", model = "m", effort = "medium", escalate = {value} }}\n'
    assert any(error in e for e in validate(tomllib.loads(text))), validate(tomllib.loads(text))
