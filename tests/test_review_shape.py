"""The review of plans/flows.md step 4: code decides the risk group from the diff (a model can only raise it, only
the person lowers it); every change gets one reviewer against the task; a risky change also gets the break job from
the other model family; the judge verifies each finding, also of a single reviewer; a PR review runs its focuses."""

from __future__ import annotations

from mush.flows import engine
from mush.flows.engine import Options
from test_flows import Agents, gate_on, feature_done, runtime
from test_free import DONE, BUG, free, make
from test_team_build import LGTM, finder_judge, job



def diff_of(path: str, removed: str = "", added: str = "x") -> str:
    return (f"diff --git a/{path} b/{path}\n--- a/{path}\n+++ b/{path}\n@@ -1 +1 @@\n"
            + (f"-{removed}\n" if removed else "") + f"+{added}\n")


def test_risk_signals():
    assert engine.risk(diff_of("src/app.py")) == ("NC", [])
    assert engine.risk(diff_of("src/auth/login.py"))[0] == "C"
    group, why = engine.risk(diff_of("tests/test_app.py", removed="def test_total():", added="pass"))
    assert group == "C" and why[0].startswith("a test removed or weakened")
    assert engine.risk(diff_of("ruff.toml"))[1] == ["a check changed: ruff.toml"]
    assert engine.risk(diff_of("gates/backend/Dockerfile"))[0] == "C"
    assert engine.risk(diff_of("src/app.py"), outside=["db (lead: dana)"])[1] == ["outside the named areas: db (lead: dana)"]
    assert engine.risk(diff_of("src/rates.py"), debt_files=["src/rates*"])[1] == [
        "an open debt or issue names: src/rates.py"]
    assert engine.risk(diff_of("src/billing/x.py"), globs=["src/billing/**"])[0] == "C"


def test_risky_globs_and_review_second_are_valid_config_and_raise_the_group(tmp_path):
    space = make(tmp_path, '[review]\nsecond = "always"\n')
    agents = Agents(free=free(("feature.txt", "done", DONE)), check=LGTM)
    run = engine.start(runtime(space, agents, gate=gate_on(feature_done)), "do", "write done into feature.txt",
                       Options(yes=True))
    assert run.data["status"] == "done", run.data["reason"]
    assert run.data["risk"] == {"group": "C", "why": ['[review] second = "always"']}
    assert [r for r, _, _ in agents.calls].count("check") == 2


def test_a_normal_change_gets_one_reviewer_who_sees_the_task(tmp_path):
    space = make(tmp_path)
    agents = Agents(free=free(("feature.txt", "done", DONE)), check=LGTM)
    run = engine.start(runtime(space, agents, gate=gate_on(feature_done)), "do",
                       "write done into feature.txt\n\nDone when: feature.txt holds done", Options(yes=True))
    assert run.data["status"] == "done", run.data["reason"]
    checks = [r.prompt for role, _, r in agents.calls if role == "check"]
    assert len(checks) == 1 and "feature.txt holds done" in checks[0]
    assert run.data["risk"]["group"] == "NC"


def test_a_risky_change_gets_the_other_family_for_the_second_review(tmp_path):
    space = make(tmp_path)
    agents = Agents(free=free(("auth/feature.txt", "done", DONE)), check=LGTM)
    run = engine.start(runtime(space, agents, gate=gate_on(lambda f: (True, "ok"))), "do", "write done",
                       Options(yes=True, model="a"))
    assert run.data["status"] == "done", run.data["reason"]
    # Parallel reviewers can enter the adapter in either order. Identify the second opinion by its job.
    checks = [(job(r), agent) for role, agent, r in agents.calls if role == "check"]
    assert sorted(name for name, _ in checks) == ["review#break", "review#task"]
    writer_cli = space.config.models["a"]["cli"]
    assert space.config.models[dict(checks)["review#break"]]["cli"] != writer_cli
    assert run.data["risk"]["why"][0].startswith("risky path")


def test_the_person_lowers_the_group_with_group_nc(tmp_path):
    space = make(tmp_path)
    agents = Agents(free=free(("auth/feature.txt", "done", DONE)), check=LGTM)
    run = engine.start(runtime(space, agents, gate=gate_on(lambda f: (True, "ok"))), "do", "write done",
                       Options(yes=True, group="NC"))
    assert run.data["risk"] == {"group": "NC", "why": ["set by the person (--group)"]}
    assert [r for r, _, _ in agents.calls].count("check") == 1


def test_a_single_reviewers_finding_is_verified_by_the_judge(tmp_path):
    space = make(tmp_path)
    agents = Agents(free=free(("feature.txt", "done", DONE), ("feature.txt", "done ", DONE)),
                    check=lambda a, r, n: BUG if n == 1 else LGTM, **{"check-judge": finder_judge()})
    run = engine.start(runtime(space, agents, gate=gate_on(lambda f: (True, "ok"))), "do", "write done",
                       Options(yes=True))
    assert run.data["status"] == "done", run.data["reason"]
    assert "check-judge" in [r for r, _, _ in agents.calls]
    frees = [r.prompt for role, _, r in agents.calls if role == "free"]
    assert len(frees) == 2 and "the bug" in frees[1]   # the verified finding went back to the agent
