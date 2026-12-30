"""The goal at the start of `mush do` (goal-on-start), the check of it at the end (proof-on-done), and the question before a
chat leaves its task (task-on-run). Real case, T022, 2026-12-29: no goal was stored, and its chat built a demo ticket."""

import pytest

from mush import caller, flowsteps, tasks
from mush.flows import engine, runs
from mush.flows.engine import Options
from test_flows import Agents, feature_done, gate_on, runtime
from test_free import DONE, free, make
from test_team_build import LGTM

GOAL = ("GOAL\n\n## Goal\n\nfeature.txt holds the word done.\n\n## Not part of it\n\nThe demo page.\n\n"
        "## Done when\n\n- feature.txt holds done\n")
MET = "GOALS: CHECKED\n\n- goal: MET | feature.txt:1 done\n- scope: MET | only feature.txt\n- d1: MET | feature.txt:1\n"
CHAT = "11111111-2222-3333-4444-555555555555"


def prompts_of(agents, role="free"):
    return [r.prompt for x, _, r in agents.calls if x == role]


def test_the_person_agrees_on_the_goal_before_the_code_and_a_judge_checks_it(tmp_path):
    space = make(tmp_path)
    agents = Agents(free=free((None, None, GOAL), ("feature.txt", "done", DONE)), check=LGTM, goal_judge=MET)
    asked = []
    run = engine.start(runtime(space, agents, gate=gate_on(feature_done), replies=["yes"], asked=asked, answers=[True]), "do", "write done", Options())
    assert run.data["status"] == "done", run.data["reason"]
    assert len(asked) == 1 and asked[0].startswith("Is this the goal?") and "The demo page." in asked[0]
    first, second = prompts_of(agents)
    assert engine.GOAL_TURN in first and "The person agreed on the goal" in second
    assert "Not part of it: The demo page." in tasks.get(space, run.data["task_id"]).goal
    assert "- scope: The change does nothing" in prompts_of(agents, "goal-judge")[0]
    names = [(s["name"], s["state"]) for s in flowsteps.read(run.events(), "done")]
    assert ("your yes to the goal", "done") in names and ("goal check", "done") in names


def test_a_change_of_the_goal_goes_back_and_a_task_with_a_goal_gets_no_question(tmp_path):
    space = make(tmp_path)
    agents = Agents(free=free((None, None, GOAL), (None, None, GOAL), ("feature.txt", "done", DONE)), check=LGTM, goal_judge=MET)
    asked = []
    run = engine.start(runtime(space, agents, gate=gate_on(feature_done), replies=["yes, but also the title", "ok"], asked=asked, answers=[True]),
                       "do", "write done", Options())
    assert run.data["status"] == "done" and len(asked) == 2
    assert "yes, but also the title" in prompts_of(agents)[1]

    asked.clear()
    agents = Agents(free=free(("feature.txt", "done!", DONE)), check=LGTM, goal_judge=MET)
    again = engine.start(runtime(space, agents, gate=gate_on(lambda f: (True, "ok")), replies=["?"], asked=asked, answers=[True]),
                         "do", "write more", Options(task=run.data["task_id"]))
    assert again.data["status"] == "done" and not asked
    assert engine.HAS_GOAL in prompts_of(agents)[0] and "The demo page." in prompts_of(agents)[0]


def test_with_nobody_to_ask_the_run_waits_and_the_answer_resumes_it(tmp_path):
    space = make(tmp_path)
    agents = Agents(free=free((None, None, GOAL), ("feature.txt", "done", DONE)), check=LGTM, goal_judge=MET)
    rt = runtime(space, agents, gate=gate_on(feature_done))
    run = engine.start(rt, "do", "write done", Options())
    assert run.data["status"] == "waiting" and "Is this the goal?" in run.data["reason"]
    run = engine.resume(rt, "do", run.id, Options(answer=["yes"]))
    assert "accept the change?" in run.data["reason"] and run.data["goal"].startswith("feature.txt holds")


def test_a_goal_that_is_not_met_goes_back_to_the_agent(tmp_path):
    space = make(tmp_path)
    miss = MET.replace("- scope: MET | only feature.txt", "- scope: NOT MET | demo.html:1 is the demo page")
    agents = Agents(free=free(("feature.txt", "done", DONE), ("feature.txt", "done", DONE)), check=LGTM, goal_judge=lambda a, r, n: miss if n == 1 else MET)
    task = tasks.new(space, "the feature")
    tasks.set_goal(space, task.id, "feature.txt holds done. Not part of it: the demo page. Done when: feature.txt holds done")
    run = engine.start(runtime(space, agents, gate=gate_on(feature_done)), "do", "write done", Options(yes=True, task=task.id))
    assert run.data["status"] == "done", run.data["reason"]
    assert "demo.html:1 is the demo page" in prompts_of(agents)[1]
    assert [c["ok"] for c in run.data["goal_checks"]] == [False, True]


def test_a_chat_that_leaves_its_task_asks_first(tmp_path):
    space = make(tmp_path)
    mine, other = tasks.new(space, "Core code"), tasks.new(space, "Demo page")
    tasks.set_goal(space, mine.id, "the core")
    talk = runs.new(space, runs.CHAT, "chat", None, {"caller": {"tool": "claude", "session": CHAT}})
    mine = tasks.get(space, mine.id)
    mine.add("runs", talk.id)
    tasks.save(space, mine)
    who = {"tool": "claude", "session": CHAT}
    here, there = tasks.leaves(space, other.id, who)
    assert (here.id, there.id) == (mine.id, other.id)
    assert tasks.leaves(space, mine.id, who) is None and tasks.leaves(space, other.id, None) is None

    old, caller.here = caller.here, lambda: who
    try:
        rt = runtime(space, Agents(), answers=[None])
        with pytest.raises(engine.FlowError, match="This leaves T001 .* and starts T002 .*--leave-task"):
            engine.start(rt, "do", "the demo", Options(yes=True, task=other.id))
        assert not [r for r in runs.all_runs(space) if r.data["flow"] == "do"]
        engine.ask_to_leave(rt, space, Options(task=other.id, leave=True))
        engine.ask_to_leave(runtime(space, Agents(), answers=[True]), space, Options(task=other.id))
    finally:
        caller.here = old
