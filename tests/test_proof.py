"""Proof (plans/proof.md, step 1): the test goals are fixed before the code; after DONE the built-in proof-on-done
checks each goal where the gate runs; a goal not met raises proof.fail and goes back to the agent; a change to a fixed
test file is undone and fails the attempt."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

from conftest import make_remote
from helpers import MODELS, by_role, config_text
from mush import goals, trails
from mush import workspace as ws
from mush.config import validate
from mush.flows import engine
from mush.flows.engine import Options
from mush.workspace import git
from test_flows import Agents, gate_on, runtime, writer
from test_free import NO_GOAL, DONE, free
from test_team_build import LGTM, ROLES, team

GOALS = '''task   = "write done into feature.txt"
input  = "nothing"
output = "feature.txt holds the word done"

[[goal]]
id    = "g1"
text  = "feature.txt holds exactly the word done"
check = "test"
test  = "tests/feature_test.txt"
run   = "check-feature"

[[goal]]
id    = "g2"
text  = "the README stays"
check = "command"
run   = "check-readme"
pass  = "contains: README ok"

[[goal]]
id    = "g3"
text  = "the word reads well"
check = "judge"
'''


MET = "GOALS: CHECKED\n\n- g3: MET | feature.txt:1 reads done\n"


def make(tmp_path: Path) -> ws.Workspace:
    remote = make_remote(tmp_path / "remotes" / "app.git",
                         {"README.md": "hi\n", "tests/feature_test.txt": "expect: done\n",
                          "mush.toml": config_text(MODELS, by_role(ROLES))})
    git(tmp_path, "clone", "--quiet", str(remote), str(tmp_path / "app"))
    ws.init(tmp_path / "app", [])
    return ws.load(tmp_path / "app")


def prover(calls: list):
    """The goal checks: check-feature passes when feature.txt is 'done'; check-readme prints 'README ok'."""
    def prove(workspace, trail, repo, command):
        folder = trails.path(workspace, trail, "app")
        calls.append(command)
        if command == "check-feature":
            text = (folder / "feature.txt").read_text(encoding="utf-8") if (folder / "feature.txt").exists() else ""
            return (0 if text == "done" else 1), f"feature.txt is {text!r}"
        return 0, "README ok" if (folder / "README.md").exists() else "no README"
    return prove


def goals_file(tmp_path: Path, text: str = GOALS) -> str:
    path = tmp_path / "goals.toml"
    path.write_text(text, encoding="utf-8")
    return str(path)


def test_the_goals_file_is_checked():
    assert goals.problems(goals.parse(GOALS)) == []
    bad = goals.problems({"goal": [{"id": "g1", "text": "x", "check": "test"},
                                   {"id": "g1", "text": "", "check": "maybe"},
                                   {"id": "g3", "text": "x", "check": "command", "run": "x", "pass": "exit zero"},
                                   {"id": "g4", "text": "x", "check": "test", "run": "x", "test": "../out.py"}]})
    text = " ".join(bad)
    assert "a test goal needs run" in text and "a test goal needs test" in text
    assert "the id is used twice" in text and "check is one of test, command, judge" in text
    assert "pass is" in text and "without '..'" in text
    assert goals.problems({"task": "x"}) == ["at least one [[goal]] with id, text and check"]


def test_proof_on_done_cannot_be_turned_off():
    errors = [e for e in validate({"models": MODELS, "hooks": {"proof-on-done": {"off": True}}}) if "hooks." in e]
    assert any("'proof-on-done' cannot be turned off" in e for e in errors)


def test_free_mode_a_goal_not_met_goes_back_to_the_agent(tmp_path):
    space = make(tmp_path)
    calls: list = []
    agents = Agents(free=free(("feature.txt", "almost", DONE), ("feature.txt", "done", DONE)), check=LGTM, goal_judge=MET)
    rt = replace(runtime(space, agents, gate=gate_on(lambda f: (True, "ok"))), prove=prover(calls))
    run = engine.start(rt, "do", "write done into feature.txt", Options(yes=True, goals=goals_file(tmp_path)))
    assert run.data["status"] == "done", run.data["reason"]
    prompts = [r.prompt for role, _, r in agents.calls if role == "free"]
    assert "Test goals (fixed" in prompts[0] and "g1: feature.txt holds exactly the word done" in prompts[0]
    assert "The proof-on-done check failed" in prompts[1] and "g1 FAILED" in prompts[1] and "'almost'" in prompts[1]
    events = [t["event"] for t in run.data["triggers"]]
    assert "proof.fail" in events
    checks = run.data["goals"]["checks"]
    assert [c["ok"] for c in checks] == [False, True]
    assert {r["id"]: r["status"] for r in checks[-1]["results"]} == {"g1": "passed", "g2": "passed", "g3": "passed"}
    assert (run.folder / "goals.toml").is_file() and (run.folder / "goals" / "v1.toml").is_file()


def test_a_change_to_a_fixed_test_file_is_undone_and_fails(tmp_path):
    space = make(tmp_path)
    agents = Agents(free=free(("tests/feature_test.txt", "expect: anything", DONE), ("feature.txt", "done", DONE)),
                    check=LGTM, goal_judge=MET)
    rt = replace(runtime(space, agents, gate=gate_on(lambda f: (True, "ok"))), prove=prover([]))
    run = engine.start(rt, "do", "write done into feature.txt", Options(yes=True, goals=goals_file(tmp_path)))
    assert run.data["status"] == "done", run.data["reason"]
    prompts = [r.prompt for role, _, r in agents.calls if role == "free"]
    assert "fixed test files were changed" in prompts[1] and "tests/feature_test.txt" in prompts[1]
    assert (Path(run.data["folder"]) / "tests" / "feature_test.txt").read_text(encoding="utf-8") == "expect: done\n"
    assert run.data["goals"]["checks"][0]["changed"] == ["tests/feature_test.txt"]


def test_a_step_flow_writer_gets_the_failed_goals_as_its_gate_output(tmp_path):
    space = make(tmp_path)
    calls: list = []
    agents = team(write=writer(["wrong", "done"]), goal_judge=MET)
    rt = replace(runtime(space, agents, gate=gate_on(lambda f: (True, "ok"))), prove=prover(calls))
    run = engine.start(rt, "build", "write done into feature.txt", Options(yes=True, goals=goals_file(tmp_path)))
    assert run.data["status"] == "done", run.data["reason"]
    attempts = run.data["attempts"]["write"]
    assert len(attempts) == 2 and "the proof check failed" in attempts[0]["gate"] and "g1 FAILED" in attempts[0]["gate"]
    assert calls.count("check-feature") == 2


def test_goals_whose_test_file_is_missing_are_refused(tmp_path):
    space = make(tmp_path)
    text = GOALS.replace("tests/feature_test.txt", "tests/missing.txt")
    agents = Agents(free=free(("feature.txt", "done", DONE)), check=LGTM)
    run = engine.start(runtime(space, agents), "do", "x", Options(yes=True, goals=goals_file(tmp_path, text)))
    assert run.data["status"] == "failed" and "tests/missing.txt" in run.data["reason"]
    assert not agents.calls


def test_the_real_runner_runs_a_goal_command_where_the_host_gate_runs(tmp_path):
    from mush.flows import real_prove
    from mush.gates import HOST_TARGET
    gate = f'\n[gate]\nenv = "none"\ntarget = "{HOST_TARGET}"\ncheck = "python -c \\"print(1)\\""\n'
    remote = make_remote(tmp_path / "remotes" / "app.git",
                         {"README.md": "hi\n", "mush.toml": config_text(MODELS, by_role(ROLES), gate)})
    git(tmp_path, "clone", "--quiet", str(remote), str(tmp_path / "app"))
    ws.init(tmp_path / "app", [])
    space = ws.load(tmp_path / "app")
    trails.open_trail(space, "t1")
    (trails.path(space, "t1", "app") / "feature.txt").write_text("done", encoding="utf-8")
    code, output = real_prove(space, "t1", "app", 'python -c "print(open(\'feature.txt\').read())"')
    assert code == 0 and "done" in output
    code, _ = real_prove(space, "t1", "app", 'python -c "import sys; sys.exit(3)"')
    assert code == 3
    assert goals.passes({"pass": "exit 3"}, code, "") and not goals.passes({}, code, "")
    assert real_prove(space, "t1", "nope", "x") == (None, "no repo 'nope' in the trail")


# ------------------------------------------------------------------ step 2: the goals step

ON = "\n[proof]\ngoals = true\n"


def make_on(tmp_path: Path, extra: str = "") -> ws.Workspace:
    remote = make_remote(tmp_path / "remotes" / "app.git",
                         {"README.md": "hi\n", "tests/feature_test.txt": "expect: done\n",
                          "mush.toml": config_text(MODELS, by_role(ROLES), ON + "\n" + extra)})
    git(tmp_path, "clone", "--quiet", str(remote), str(tmp_path / "app"))
    ws.init(tmp_path / "app", [])
    return ws.load(tmp_path / "app")


def goals_reply(run="check-feature", conflict="None", path="tests/new_test.txt", extra=None, head="RESULT: DONE"):
    """The goals agent: writes a test file (and on the first try maybe another file), then replies with the goals."""
    def reply(agent, request, n):
        target = request.trail / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text("expect: done\n", encoding="utf-8")
        if extra and n == 1:
            (request.trail / extra).write_text("not a test\n", encoding="utf-8")
        command = run(n) if callable(run) else run
        return (f"{head}\n\n## Goals\n\n```toml\ntask = \"write done\"\ninput = \"nothing\"\noutput = \"feature.txt\"\n\n"
                f"[[goal]]\nid = \"g1\"\ntext = \"feature.txt holds done\"\ncheck = \"test\"\ntest = \"{path}\"\nrun = \"{command}\"\n```\n\n"
                f"## Plan conflict\n\n{conflict}\n")
    return reply


def session(goal_turns: int, goals, *work):
    """The free agent in one session: the first goal_turns turns write goals, then the work turns."""
    rest = free(*work)

    def turn(agent, request, n):
        return goals(agent, request, n) if n <= goal_turns else rest(agent, request, n - goal_turns)
    return turn


WORK = ("feature.txt", "done", DONE)


def test_free_mode_fixes_the_goals_in_its_first_turn_and_the_work_meets_them(tmp_path):
    space = make_on(tmp_path)
    calls: list = []
    said: list = []
    agents = Agents(free=session(1, goals_reply(head="GOALS"), WORK), check=LGTM)
    rt = replace(runtime(space, agents, gate=gate_on(lambda f: (True, "ok")), said=said), prove=prover(calls))
    run = engine.start(rt, "do", "write done into feature.txt", Options(yes=True))
    assert run.data["status"] == "done", run.data["reason"]
    assert run.data["free"]["goals"] == "fixed" and run.data["goals"]["versions"][0]["goals"] == ["g1"]
    assert calls == ["check-feature", "check-feature"]   # red before the code, green after
    assert any("Test goals:" in s and "g1: feature.txt holds done" in s for s in said)   # on the screen at once
    prompts = [r for role, _, r in agents.calls if role == "free"]
    assert len(prompts) == 2 and "Before any code, fix the test goals" in prompts[0].prompt
    assert "mush checked your test goals" in prompts[1].prompt
    assert not any(role == "goals" for role, _, _ in agents.calls)   # no separate call


def test_a_test_that_passes_now_is_refused_once_and_the_second_try_is_fixed(tmp_path):
    space = make_on(tmp_path)
    goals = goals_reply(run=lambda n: "check-readme" if n == 1 else "check-feature", head="GOALS")
    agents = Agents(free=session(2, goals, WORK), check=LGTM)
    rt = replace(runtime(space, agents, gate=gate_on(lambda f: (True, "ok"))), prove=prover([]))
    run = engine.start(rt, "do", "write done into feature.txt", Options(yes=True))
    assert run.data["status"] == "done", run.data["reason"]
    prompts = [r.prompt for role, _, r in agents.calls if role == "free"]
    assert len(prompts) == 3 and "these tests pass on the current code" in prompts[1]


def test_two_refused_tries_wait_for_the_person(tmp_path):
    space = make_on(tmp_path, NO_GOAL)
    agents = Agents(free=session(2, goals_reply(run="check-readme", head="GOALS"), WORK), check=LGTM)
    rt = replace(runtime(space, agents, gate=gate_on(lambda f: (True, "ok"))), prove=prover([]))
    run = engine.start(rt, "do", "write done into feature.txt", Options())
    assert run.data["status"] == "waiting" and "the test goals need the person" in run.data["reason"]
    assert len([1 for role, _, _ in agents.calls if role == "free"]) == 2


def test_a_file_that_is_not_a_test_is_undone_and_a_plan_conflict_asks_first(tmp_path):
    space = make_on(tmp_path, NO_GOAL)
    goals = goals_reply(extra="feature.txt", conflict="The plan says X; the task says Y.", head="GOALS")
    agents = Agents(free=session(2, goals, WORK), check=LGTM)
    rt = replace(runtime(space, agents, gate=gate_on(lambda f: (True, "ok")), answers=[True, True]), prove=prover([]))
    run = engine.start(rt, "do", "write done into feature.txt", Options())
    prompts = [r.prompt for role, _, r in agents.calls if role == "free"]
    assert "you changed files that are not tests (undone): feature.txt" in prompts[1]
    assert run.data["free"]["goals_result"]["concern"].startswith("the goals agent says the plan and the task disagree")
    assert run.data["status"] == "done", run.data["reason"]


def test_no_goals_for_a_task_that_cannot_be_checked_and_done_first_is_sent_back(tmp_path):
    space = make_on(tmp_path)
    agents = Agents(free=session(1, lambda a, r, n: "GOALS: NONE\n\n## Why\n\nonly the README text changes\n",
                                 ("README.md", "hello\n", DONE)), check=LGTM)
    rt = replace(runtime(space, agents, gate=gate_on(lambda f: (True, "ok"))), prove=prover([]))
    run = engine.start(rt, "do", "fix the README text", Options(yes=True))
    assert run.data["status"] == "done", run.data["reason"]
    assert run.data["free"]["goals_result"] == {"goals": "none", "why": "only the README text changes"}
    assert not (run.folder / "goals.toml").exists()
    hasty = make_on(tmp_path / "hasty")
    agents = Agents(free=session(0, None, WORK, ("", "", "GOALS: NONE\n\n## Why\n\nalready done\n"), WORK), check=LGTM)
    rt = replace(runtime(hasty, agents, gate=gate_on(lambda f: (True, "ok"))), prove=prover([]))
    run = engine.start(rt, "do", "write done into feature.txt", Options(yes=True))
    prompts = [r.prompt for role, _, r in agents.calls if role == "free"]
    assert "you ended with DONE before the test goals" in prompts[1] and run.data["status"] == "done"


def test_in_build_the_goals_step_comes_after_the_plan_and_gets_it(tmp_path):
    space = make_on(tmp_path)
    calls: list = []
    agents = team(goals=goals_reply())
    rt = replace(runtime(space, agents, gate=gate_on(lambda f: (True, "ok"))), prove=prover(calls))
    run = engine.start(rt, "build", "write done into feature.txt", Options(yes=True))
    assert run.data["status"] == "done", run.data["reason"]
    roles = agents.roles()
    assert roles.index("draft") < roles.index("goals") < roles.index("write")
    goals_prompt = next(r for role, _, r in agents.calls if role == "goals").prompt
    assert "BEGIN PLAN" in goals_prompt
    assert calls == ["check-feature", "check-feature"]


# ------------------------------------------------------------------ step 3: judge goals


def test_a_judge_goal_not_met_goes_back_and_the_judge_is_not_the_writer(tmp_path):
    space = make(tmp_path)
    verdicts = ["GOALS: CHECKED\n\n- g3: NOT MET | feature.txt:1 says 'done ' with a space\n", MET]
    agents = Agents(free=free(("feature.txt", "done", DONE), ("feature.txt", "done", DONE)), check=LGTM,
                    goal_judge=lambda a, r, n: verdicts[min(n, 2) - 1])
    rt = replace(runtime(space, agents, gate=gate_on(lambda f: (True, "ok"))), prove=prover([]))
    run = engine.start(rt, "do", "write done into feature.txt", Options(yes=True, goals=goals_file(tmp_path)))
    assert run.data["status"] == "done", run.data["reason"]
    prompts = [r.prompt for role, _, r in agents.calls if role == "free"]
    assert "g3 FAILED" in prompts[1] and "with a space" in prompts[1]
    judged = [(agent, r) for role, agent, r in agents.calls if role == "goal-judge"]
    writer = next(agent for role, agent, _ in agents.calls if role == "free")
    assert len(judged) == 2 and "BEGIN GOALS" in judged[0][1].prompt and "g3: the word reads well" in judged[0][1].prompt
    assert all(agent != writer for agent, _ in judged) or len({a for a, _ in judged}) == 1
    assert goals.verdicts("- g1: MET | a.py:3 ok\n- `g2`: NOT MET | missing") == {"g1": ("passed", "a.py:3 ok"),
                                                                                  "g2": ("failed", "missing")}


# ------------------------------------------------------------------ step 4: the goals on the screen and the person's edit


def test_the_person_changes_the_goals_and_the_run_page_shows_them(tmp_path, capsys):
    from mush import cli
    from mush.ui import activity
    space = make(tmp_path)
    agents = Agents(free=free(("feature.txt", "done", DONE)), check=LGTM, goal_judge=MET)
    rt = replace(runtime(space, agents, gate=gate_on(lambda f: (True, "ok"))), prove=prover([]))
    run = engine.start(rt, "do", "write done into feature.txt", Options(goals=goals_file(tmp_path)))
    assert run.data["status"] == "waiting", run.data["reason"]   # nobody accepts the change: the run waits
    status, detail = activity.run_steps(space.root, run.id)
    assert status == 200 and detail["run"]["goals"]["version"] == 1
    view = activity.goals_view(run.folder, run.data)
    assert view["version"] == 1 and view["fixed"] == ["tests/feature_test.txt"] and view["checks"][-1]["ok"]
    status, body = activity.set_goals(space.root, run.id, GOALS.replace("the README stays", "the README is kept"))
    assert status == 200 and body["goals"]["version"] == 2 and "the README is kept" in body["goals"]["text"]
    status, body = activity.set_goals(space.root, run.id, "[[goal]]\nid = 'x'\n")
    assert status == 422 and "text says" in body["errors"][0]["message"]
    import os
    os.chdir(space.root)
    assert cli.main(["goals", run.id]) == 0
    out = capsys.readouterr().out
    assert "the README is kept" in out and "last check" in out
