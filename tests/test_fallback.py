"""Agent fallbacks ([agents] fallback): a failed call goes to the next agent of the chain, the person sees one
switch line for it, an agent that failed is not asked again in the run, and a failed writer's edits are undone."""

from pathlib import Path

import pytest

from conftest import make_remote
from mush import agents as agents_module
from mush import workspace as ws
from mush.agents import Access, Reply
from mush.config import validate
from mush.flows import engine
from mush.flows.engine import Options
from mush.workspace import git
from test_flows import runtime
from test_team_build import calls, job, team

CONFIG = """
[agents]
a = { cli = "claude", model = "opus", effort = "high", fallback = ["d"] }
b = { cli = "codex", model = "gpt", effort = "high", fallback = ["a"] }
c = { cli = "cursor", model = "grok", fallback = ["a", "b"] }
d = { cli = "claude", model = "sonnet", effort = "medium" }

[roles]
planner = "b"
critique = ["a"]
judge = "b"
review = ["c", "c"]
write = "a"
"""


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
    assert set(used) - {"c"} == {"b"}  # a wrote the change: it never reviews it
    assert {job(r) for agent, r in checks if agent == "b"} == {"BREAK CHECK", "TASK CHECK"}
    assert used.count("c") in (1, 2)  # the two jobs run in parallel: both may ask c before it is marked down
    switches = run.data["switches"]
    assert switches and all(s.startswith("5. REVIEW (") for s in switches)
    assert any("Cursor: grok -> Codex: gpt high. REASON: usage limit reached (down until " in s for s in switches)
    assert any("agent switches in this run:" in line for line in said)
    instead = [c for c in run.data["calls"] if c.get("instead_of") == "c"]
    assert instead and all(c["agent"] == "b" for c in instead)


def test_a_failed_writer_is_undone_and_its_fallback_writes(space):
    def write(agent, request, n):
        (request.trail / ("junk.txt" if agent == "a" else "feature.txt")).write_text("done", encoding="utf-8")
        return "RESULT: DONE\n\n## Changes\n\nfeature.txt\n"
    agents = team(write=write)
    run = engine.start(runtime(space, failing(agents, {("write", "a"): "exit code 1: API Error 529"})),
                       "build", "add the feature", Options(yes=True))
    assert run.data["status"] == "done", run.data["reason"]
    assert run.data["results"]["3"]["writer"] == "d"
    assert "junk.txt" not in run.data["results"]["3"]["diff"]
    assert not (Path(run.data["folder"]) / "junk.txt").exists()
    assert run.data["switches"] == ["4. WRITE: Claude: opus high -> Claude: sonnet medium. "
                                    "REASON: exit code 1: API Error 529"]


def test_an_agent_that_failed_once_goes_straight_to_its_fallback(space):
    agents = team()
    run = engine.start(runtime(space, failing(agents, {("critique", "a"): "timed out after 900 s"})),
                       "build", "add the feature", Options(yes=True))
    assert run.data["status"] == "done", run.data["reason"]
    assert [agent for agent, _ in calls(agents, "critique")] == ["a", "d"]
    assert [agent for agent, _ in calls(agents, "write")] == ["d"]  # a is down: no second try
    assert run.data["switches"] == [
        "2. CRITIQUE (PLAN CHECK): Claude: opus high -> Claude: sonnet medium. REASON: timed out after 900 s",
        "4. WRITE: Claude: opus high -> Claude: sonnet medium. REASON: failed earlier in this run "
        "(timed out after 900 s)"]


def test_a_failed_planner_hands_the_plan_to_its_fallback_which_then_does_not_write(space):
    agents = team()
    run = engine.start(runtime(space, failing(agents, {("draft", "b"): "429 Too Many Requests"})),
                       "build", "add the feature", Options(yes=True))
    assert run.data["status"] == "done", run.data["reason"]
    assert run.data["results"]["0"]["planner"] == "a"
    assert run.data["results"]["3"]["writer"] != "a"


def test_the_last_agent_of_the_chain_keeps_the_old_handling(space):
    """a and d both fail: d is the end of the chain, so its edits stay and the gate decides, as before fallbacks."""
    agents = team()
    run = engine.start(runtime(space, failing(agents, {("write", "a"): "boom", ("write", "d"): "boom"})),
                       "build", "add the feature", Options(yes=True))
    assert [agent for agent, _ in calls(agents, "write")][:2] == ["a", "d"]
    assert run.data["switches"][0] == "4. WRITE: Claude: opus high -> Claude: sonnet medium. REASON: boom"
    assert run.data["attempts"]["3"][0]["result"] == "the writer failed: boom"


@pytest.mark.parametrize("agent, error", [
    ('{ cli = "claude", model = "m", effort = "turbo" }', "is not one of"),
    ('{ cli = "cursor", model = "m", effort = "high" }', "only for claude and codex agents"),
    ('{ cli = "claude", model = "m", fallback = "b" }', "a list of agent names"),
    ('{ cli = "claude", model = "m", fallback = ["zz"] }', "unknown agent 'zz'"),
    ('{ cli = "claude", model = "m", fallback = ["a"] }', "cannot be its own fallback"),
])
def test_effort_and_fallback_are_checked(agent, error):
    import tomllib
    errors = validate(tomllib.loads(f'[agents]\na = {agent}\nb = {{ cli = "codex", model = "m", effort = "minimal" }}\n'))
    assert any(error in e for e in errors), errors


def test_the_effort_goes_on_the_cli_command():
    claude = agents_module.command("claude", "m", Access.READ, None, [], "xhigh")
    assert claude[claude.index("--effort") + 1] == "xhigh"
    codex = agents_module.command("codex", "m", Access.READ, "http://x/v1", [], "low")
    assert 'model_reasoning_effort="low"' in codex
    assert "--effort" not in agents_module.command("claude", "m", Access.READ, None, [])
    assert not any("reasoning" in arg for arg in agents_module.command("codex", "m", Access.READ, "http://x", []))
