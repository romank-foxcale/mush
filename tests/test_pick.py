"""Which model does a job (mush.pick, plans/models.md step 2): the ranking per job class, the limit rules of each
subscription (reserve, pace, use before reset, no paid extra), `model = "auto"`, and the generated fallback and
escalation of an auto step."""

from __future__ import annotations

from datetime import datetime, timedelta
from pathlib import Path

import pytest

from conftest import make_remote
from helpers import by_role, config_text
from mush import pick, usage
from mush import workspace as ws
from mush.config import Config, validate
from mush.flows import engine
from mush.flows.engine import Options
from mush.workspace import git
from test_flows import runtime
from test_team_build import calls, team

# the tests run now: model_of and the flows read the real clock, so a fixed date would expire (it did on 2026-12-21)
NOW = datetime.now().replace(second=0, microsecond=0)
HUB = {"claude": {"cli": "claude", "model": "claude-opus-5-5"},
       "claude-max": {"cli": "claude", "model": "claude-opus-5-5", "effort": "max"},
       "sonnet": {"cli": "claude", "model": "claude-sonnet-5-5"},
       "gpt": {"cli": "codex", "model": "gpt-6.1-sol"},
       "cursor": {"cli": "cursor", "model": "grok-4.7-high-fast"}}


def config(**extra) -> Config:
    return Config(Path("mush.toml"), {"models": HUB, **extra})


def used(key: str, share: float, resets: timedelta = timedelta(days=3), window: str = "7d", extra: bool = False) -> None:
    usage.record(key, {"windows": {window: {"used": share, "resets": (NOW + resets).isoformat(timespec="minutes")}},
                       "extra": extra}, now=NOW)


def test_the_ranking_maps_the_defaults_to_the_workspace_models():
    c = config()
    assert pick.ranking(c, "write")[:3] == ["claude", "claude-max", "gpt"]
    assert pick.ranking(c, "review")[:3] == ["gpt", "claude", "claude-max"]
    assert pick.ranking(c, "light")[:2] == ["sonnet", "cursor"]
    assert pick.ranking(config(rank={"review": ["cursor"]}), "review")[:2] == ["cursor", "gpt"]


def test_the_class_of_a_role():
    assert [pick.class_of(r) for r in ("planner", "propose", "critique", "write", "check", "judge", "triage", "memory-lint")] == \
        ["plan", "plan", "review", "write", "review", "judge", "light", "light"]
    assert pick.class_of("check", writes=True) == "write"


def test_the_reserve_stops_every_job_class():
    used("claude", 0.85)
    reason = pick.blocked(config(), "claude", "write", NOW)
    assert reason.startswith("claude 7d window at 85% (reserve 20%), resets in 3d 0h")
    assert pick.blocked(config(), "gpt", "write", NOW) is None
    assert pick.blocked(config(usage={"reserve": 0.1}), "claude", "write", NOW) is None


def test_the_pace_stops_only_light_jobs():
    used("claude", 0.6, resets=timedelta(hours=3), window="5h")  # 2 of 5 hours gone: the pace is 40%
    assert pick.blocked(config(), "sonnet", "write", NOW) is None
    assert "ahead of its pace 40% (a light job)" in pick.blocked(config(), "sonnet", "light", NOW)


def test_paid_extra_usage_is_never_used():
    used("claude", 0.1, extra=True)
    assert pick.blocked(config(), "claude", "plan", NOW) == "claude is on paid extra usage"


def test_use_before_reset_moves_a_model_up_one_place():
    used("codex", 0.2, resets=timedelta(minutes=40), window="5h")
    assert pick.order(config(), "write", NOW)[:3] == ["claude", "gpt", "claude-max"]
    assert pick.order(config(), "review", NOW)[0] == "gpt"


def test_auto_takes_the_best_model_that_passes_the_rules():
    assert pick.best(config(), "write", now=NOW) == "claude"
    used("claude", 0.9)
    assert pick.best(config(), "write", now=NOW) == "gpt"
    assert pick.best(config(), "light", now=NOW) == "cursor"
    used("codex", 0.95)
    assert pick.best(config(), "write", now=NOW) == "claude"  # every writer is stopped: the best one still works


def test_generated_fallback_and_escalation():
    c = config()
    assert pick.chain(c, "review", "gpt") == ["claude", "claude-max", "cursor"]
    assert pick.stronger(c, "claude") == "claude-max"
    assert pick.stronger(c, "gpt") == "claude-max"  # no gpt with a higher effort: the model above it in the plan ranking


def test_auto_is_a_valid_model_and_resolves_by_job_class():
    data = {"models": HUB, "agents": {"reviewer": {"model": "auto"}, "writer": {"tools": "write", "model": "auto"}},
            "rank": {"review": ["cursor"]}, "usage": {"reserve": 0.2}}
    assert validate(data) == []
    c = Config(Path("mush.toml"), data)
    assert c.model_of("reviewer") == ["cursor", "gpt", "claude"] and c.model_of("writer") == "claude"


def test_auto_councils_mix_providers_and_planners_and_judges_avoid_the_writers_provider():
    agents = {"writer": {"tools": "write", "model": "auto"}, "planner": {"model": "auto"}, "judge": {"model": "auto"},
              "thinker": {"model": "auto"}, "helper": {"model": "auto"}}
    c = Config(Path("mush.toml"), {"models": HUB, "agents": agents})
    assert c.model_of("writer") == "claude"
    assert c.model_of("planner") == "gpt" and c.model_of("judge") == "gpt"   # not the writer's provider
    assert c.model_of("thinker") == ["claude", "gpt"]   # the plan ranking has two providers
    assert c.model_of("helper") == "sonnet"
    used("codex", 0.9)
    assert c.model_of("planner") == "claude"   # no other provider passes the rules: the best one
    assert c.model_of("thinker") == ["claude", "claude"]   # one provider left: it takes both seats


def test_an_auto_council_node_is_valid_with_jobs():
    from mush.flows import graph
    flow = {"nodes": [{"id": "start", "start": True},
                      {"id": "review", "agent": "agent", "model": "auto", "jobs": ["", "", ""], "min_ok": 2},
                      {"id": "end", "end": True}],
            "edges": [{"from": "start", "to": "review"}, {"from": "review", "to": "end"}]}
    data = {"models": HUB, "flows": {"x": flow}}
    assert [e for e in validate(data) if "flows.x" in e] == []


def test_bad_usage_and_rank_settings():
    problems = {p.split(":")[0] for p in validate({"models": HUB, "usage": {"reserve": 1.5, "x": 1},
                                           "rank": {"fast": ["gpt"], "review": ["nope"]}})}
    assert {"usage.reserve", "usage.x", "rank.fast", "rank.review"} <= problems


MODELS = {"a": {"cli": "claude", "model": "opus", "fallback": [{"cli": "codex", "model": "gpt"}]},
          "w": {"cli": "claude", "model": "sonnet"}, "b": {"cli": "codex", "model": "gpt"}}
ROLES = {"planner": "b", "critique": ["a"], "judge": "b", "review": ["a", "a"], "write": "w"}


@pytest.fixture
def space(tmp_path: Path) -> ws.Workspace:
    remote = make_remote(tmp_path / "remotes" / "app.git", {"README.md": "hi\n", "mush.toml": config_text(MODELS, by_role(ROLES))})
    git(tmp_path, "clone", "--quiet", str(remote), str(tmp_path / "app"))
    ws.init(tmp_path / "app", [])
    return ws.load(tmp_path / "app")


def test_a_review_goes_to_codex_when_claude_is_at_its_weekly_reserve(space):
    usage.record("claude", {"windows": {"7d": {"used": 0.85, "resets": (datetime.now() + timedelta(days=2)).isoformat(
        timespec="minutes")}}, "extra": False})
    agents = team()
    run = engine.start(runtime(space, agents), "build", "add the feature", Options(yes=True))
    assert run.data["status"] == "done", run.data["reason"]
    # solo (the default): a/fallback1 (Codex) wrote; Claude is at its reserve, so a fresh Codex session reviews
    assert [agent for agent, _ in calls(agents, "write")] == ["a/fallback1"]
    assert {agent for agent, _ in calls(agents, "check")} == {"a/fallback1"}
    switches = run.data["switches"]
    assert any("REVIEW" in s and "-> Codex: gpt. REASON: claude 7d window at 85% (reserve 20%), resets in " in s
               for s in switches), switches


def test_the_persons_rank_for_every_hub_comes_after_the_workspace_rank():
    from mush import health
    (health.STATE).mkdir(parents=True, exist_ok=True)
    (health.STATE / "models.toml").write_text('[cli]\nclaude = ["x"]\n\n[rank]\nreview = ["cursor", "nope"]\n', encoding="utf-8")
    assert pick.ranking(config(), "review")[:2] == ["cursor", "gpt"]
    assert pick.ranking(config(rank={"review": ["claude"]}), "review")[:3] == ["claude", "cursor", "gpt"]


AUTO_MODELS = {"claude": {"cli": "claude", "model": "claude-opus-5-5"}, "gpt": {"cli": "codex", "model": "gpt-6.1-sol"},
               "cursor": {"cli": "cursor", "model": "grok-4.7-high-fast"}}
AUTO_ROLES = {"planner": "auto", "critique": "auto", "judge": "auto", "review": "auto", "write": "auto"}


@pytest.fixture
def auto_space(tmp_path: Path) -> ws.Workspace:
    remote = make_remote(tmp_path / "remotes" / "app.git",
                         {"README.md": "hi\n", "mush.toml": config_text(AUTO_MODELS, by_role(AUTO_ROLES),
                                                                      "[flows.build]\ncouncil = true\n")})
    git(tmp_path, "clone", "--quiet", str(remote), str(tmp_path / "app"))
    ws.init(tmp_path / "app", [])
    return ws.load(tmp_path / "app")


def test_a_build_with_every_model_auto_keeps_the_writer_out_of_review(auto_space):
    agents = team()
    run = engine.start(runtime(auto_space, agents), "build", "add the feature", Options(yes=True))
    assert run.data["status"] == "done", run.data["reason"]
    writer = run.data["nodes"]["write"]["result"]["writer"]
    planner = {a for a, _ in calls(agents, "draft")}
    assert writer == "claude" and planner == {"gpt"}
    assert {a for a, _ in calls(agents, "check")} == {"gpt", "cursor"}       # not the writer
    assert not calls(agents, "critique")   # build has no critique (plans/flows.md step 5; the plan review is in plan)
