"""Model fallbacks (`fallback` in [models.<name>]): a failed call goes to the next model of the chain, the person
sees one switch line for it, a model that failed is not asked again in the run, and a failed writer's edits are undone.
A fallback entry is a model of its own, named `<model>/fallback<n>`."""

from pathlib import Path

import pytest

from conftest import make_remote
from helpers import by_role, config_text
from mush import agents as agents_module
from mush import workspace as ws
from mush.agents import Access, Reply
from mush.config import validate
from mush.flows import engine
from mush.flows.engine import Options
from mush.workspace import git
from test_flows import runtime
from test_team_build import calls, job, team

A = {"cli": "claude", "model": "opus", "effort": "high"}
B = {"cli": "codex", "model": "gpt", "effort": "high"}
D = {"cli": "claude", "model": "sonnet", "effort": "medium"}
MODELS = {"a": {**A, "fallback": [D]}, "b": {**B, "fallback": [A, D]},
          "c": {"cli": "cursor", "model": "grok", "fallback": [A, B, D]}}
ROLES = {"planner": "b", "critique": ["a"], "judge": "b", "review": ["c", "c"], "write": "a"}
# these tests check the council shape; councils are off by default (plans/flows.md step 5)
CONFIG = config_text(MODELS, by_role(ROLES), "[flows.build]\ncouncil = true\n")


@pytest.fixture
def space(tmp_path: Path) -> ws.Workspace:
    remote = make_remote(tmp_path / "remotes" / "app.git", {"README.md": "hi\n", "mush.toml": CONFIG})
    git(tmp_path, "clone", "--quiet", str(remote), str(tmp_path / "app"))
    ws.init(tmp_path / "app", [])
    return ws.load(tmp_path / "app")


def failing(scripted, down: dict[tuple[str, str], str]):
    """scripted agents, but (role, agent) in `down` fails with that error after running its script."""
    def call(agent, request):
        reply = scripted(agent, request)
        error = down.get((engine_role(scripted), agent))
        return Reply(agent, "", "", None, 0, 1.0, [], error) if error else reply
    return call


def engine_role(scripted) -> str:
    return scripted.calls[-1][0]


def test_a_failed_reviewer_goes_to_its_fallback_never_the_writer_and_is_not_asked_again(space):
    agents = team()
    said = []
    rt = runtime(space, failing(agents, {("check", "c"): "usage limit reached"}), said=said)
    run = engine.start(rt, "build", "add the feature", Options(yes=True))
    assert run.data["status"] == "done", run.data["reason"]
    checks = calls(agents, "check")
    used = [agent for agent, _ in checks]
    assert set(used) - {"c"} == {"c/fallback2"}  # a wrote the change: its twin c/fallback1 never reviews it
    assert {job(r) for agent, r in checks if agent == "c/fallback2"} == {"review#break", "review#task"}
    assert used.count("c") in (1, 2)  # the two jobs run in parallel: both may ask c before it is marked down
    switches = run.data["switches"]
    assert switches and all(s.startswith("6. REVIEW (") for s in switches)   # 5 is the UI review: no UI file changed
    assert any("Cursor: grok -> Codex: gpt high. REASON: usage limit reached (down until " in s for s in switches)
    assert any("agent switches in this run:" in line for line in said)
    instead = [c for c in run.data["calls"] if c.get("instead_of") == "c"]
    assert instead and all(c["agent"] == "c/fallback2" for c in instead)


def test_a_failed_writer_is_undone_and_its_fallback_writes(space):
    def write(agent, request, n):
        (request.trail / ("junk.txt" if agent == "a" else "feature.txt")).write_text("done", encoding="utf-8")
        return "RESULT: DONE\n\n## Changes\n\nfeature.txt\n"
    agents = team(write=write)
    run = engine.start(runtime(space, failing(agents, {("write", "a"): "exit code 1: API Error 529"})),
                       "build", "add the feature", Options(yes=True))
    assert run.data["status"] == "done", run.data["reason"]
    assert run.data["nodes"]["write"]["result"]["writer"] == "a/fallback1"
    assert "junk.txt" not in run.data["nodes"]["write"]["result"]["diff"]
    assert not (Path(run.data["folder"]) / "junk.txt").exists()
    assert run.data["switches"] == ["4. WRITE: Claude: opus high -> Claude: sonnet medium. "
                                    "REASON: exit code 1: API Error 529"]


def test_a_writer_that_ran_out_of_time_keeps_its_edits_and_the_fallback_continues_them(space):
    def write(agent, request, n):
        name = "part1.txt" if agent == "a" else "feature.txt"
        (request.trail / name).write_text("done", encoding="utf-8")
        return "RESULT: DONE\n\n## Changes\n\npart1.txt, feature.txt\n"
    agents = team(write=write)
    run = engine.start(runtime(space, failing(agents, {("write", "a"): "timed out after 1800 s"})),
                       "build", "add the feature", Options(yes=True))
    assert run.data["status"] == "done", run.data["reason"]
    diff = run.data["nodes"]["write"]["result"]["diff"]
    assert "part1.txt" in diff and "feature.txt" in diff  # the stuck writer's work is not thrown away
    (_, first), (_, second) = calls(agents, "write")
    assert "Partial work in the trail" not in first.prompt
    assert "## Partial work in the trail" in second.prompt and "- part1.txt" in second.prompt


def test_a_writer_stopped_at_the_tool_cap_with_no_edits_is_not_a_partial(space):
    def write(agent, request, n):
        if agent != "a":  # a only read, then hit the cap
            (request.trail / "feature.txt").write_text("done", encoding="utf-8")
        return "RESULT: DONE\n\n## Changes\n\nfeature.txt\n"
    agents = team(write=write)
    run = engine.start(runtime(space, failing(agents, {("write", "a"): "stopped at the cap of 250 tool calls"})),
                       "build", "add the feature", Options(yes=True))
    assert run.data["status"] == "done", run.data["reason"]
    assert "Partial work" not in calls(agents, "write")[-1][1].prompt


def test_the_limits_come_from_the_agent_and_a_writer_gets_more():
    import tomllib
    from mush.config import Config
    from mush.flows import prompts
    data = tomllib.loads('[models]\na = { cli = "claude", model = "m" }\n'
                        '[agents.reviewer]\ntimeout = 1200\ntool_cap = 150\n')
    config = Config(None, data)
    assert config.limits("write") == (7200, 250)
    assert config.limits("test-first") == (7200, 250)
    assert config.limits("review") == (1200, 150)
    assert config.limits("judge") == (3600, 100)
    assert "at most 250 tool calls and 7200 seconds" in prompts.build("write", [("Task", "x")], config=config)
    assert not validate(data)
    for bad in ("timeout = 0", 'tool_cap = "lots"'):
        errors = validate(tomllib.loads(f'[models]\na = {{ cli = "claude", model = "m" }}\n[agents.writer]\n{bad}\n'))
        assert any("positive whole number" in e for e in errors), errors


def test_the_flow_call_gets_the_role_limits_and_a_model_timeout_only_adds_time(space):
    agents = team()
    engine.start(runtime(space, agents), "build", "add the feature", Options(yes=True))
    (_, write), *_ = calls(agents, "write")
    (_, check), *_ = calls(agents, "check")
    assert (write.timeout, write.idle, write.tool_cap, write.agent_limits) == (7200, 900, 250, True)
    assert (check.timeout, check.tool_cap) == (3600, 100)


def test_an_agent_that_failed_once_goes_straight_to_its_fallback(space):
    agents = team()
    run = engine.start(runtime(space, failing(agents, {("draft", "b"): "timed out after 900 s"})),
                       "build", "add the feature", Options(yes=True))
    assert run.data["status"] == "done", run.data["reason"]
    assert [agent for agent, _ in calls(agents, "draft")] == ["b", "b/fallback1"]
    # b is down for the rest of the run: no later step asks it again
    assert [c["agent"] for c in run.data["calls"]].count("b") == 1
    assert run.data["switches"][0] == "1. PLAN: Codex: gpt high -> Claude: opus high. REASON: timed out after 900 s"


def test_a_failed_planner_hands_the_plan_to_its_fallback_which_then_does_not_write(space):
    agents = team()
    run = engine.start(runtime(space, failing(agents, {("draft", "b"): "429 Too Many Requests"})),
                       "build", "add the feature", Options(yes=True))
    assert run.data["status"] == "done", run.data["reason"]
    assert run.data["nodes"]["draft"]["result"]["planner"] == "b/fallback1"  # the entry of a
    # the entry of a planned, so a does not write; b is down in this run, so its next entry (sonnet) does
    assert run.data["nodes"]["write"]["result"]["writer"] == "b/fallback2"


def test_the_last_agent_of_the_chain_keeps_the_old_handling(space):
    """a and d both fail: d is the end of the chain, so its edits stay and the gate decides, as before fallbacks."""
    agents = team()
    run = engine.start(runtime(space, failing(agents, {("write", "a"): "boom", ("write", "a/fallback1"): "boom"})),
                       "build", "add the feature", Options(yes=True))
    assert [agent for agent, _ in calls(agents, "write")][:2] == ["a", "a/fallback1"]
    assert run.data["switches"][0] == "4. WRITE: Claude: opus high -> Claude: sonnet medium. REASON: boom"
    assert run.data["attempts"]["write"][0]["result"] == "the writer failed: boom"


@pytest.mark.parametrize("model, error", [
    ('{ cli = "claude", model = "m", effort = "turbo" }', "is not one of"),
    ('{ cli = "cursor", model = "m", effort = "high" }', "only for claude and codex models"),
    ('{ cli = "claude", model = "m", fallback = "b" }', "a list of tables"),
    ('{ cli = "claude", model = "m", fallback = ["b"] }', "a list of tables"),
    ('{ cli = "claude", model = "m", fallback = [{ cli = "x", model = "m" }] }', "is not one of"),
    ('{ cli = "claude", model = "m", fallback = [{ model = "m" }] }', "exactly one of 'cli' or 'api'"),
    ('{ cli = "claude", model = "m", fallback = [{ cli = "claude", model = "m", fallback = [] }] }',
     "unknown key 'fallback'"),
])
def test_effort_and_fallback_are_checked(model, error):
    import tomllib
    text = f'[models]\na = {model}\nb = {{ cli = "codex", model = "m", effort = "minimal" }}\n'
    errors = validate(tomllib.loads(text))
    assert any(error in e for e in errors), errors


def test_the_effort_goes_on_the_cli_command():
    claude = agents_module.command("claude", "m", Access.READ, None, [], "xhigh")
    assert claude[claude.index("--effort") + 1] == "xhigh"
    codex = agents_module.command("codex", "m", Access.READ, "http://x/v1", [], "low")
    assert 'model_reasoning_effort="low"' in codex
    assert "--effort" not in agents_module.command("claude", "m", Access.READ, None, [])
    assert not any("reasoning" in arg for arg in agents_module.command("codex", "m", Access.READ, "http://x", []))
