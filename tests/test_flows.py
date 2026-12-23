"""WP5: the flow engine with fake agents. Each step, M09, M15, M19 and red before green in the fix flow."""

import re
import sys
from pathlib import Path

import pytest

from conftest import make_remote
from helpers import MODELS, by_role, config_text, set_flow
from mush import cli, trails
from mush import workspace as ws
from mush.agents import Reply, Usage
from mush.flows import engine, prompts, runs, scan
from mush.flows.engine import GateRun, Options, Runtime
from mush.gates import source, stamps
from mush.gates.check import RepoOutcome
from mush.workspace import git

ROLES = {"propose": ["a", "b"], "judge": "c", "review": ["a", "c"], "assess": ["a", "b"]}
TEAM = """[workspace]
lead = "roman"

[mushers]
roman = { github = "r" }
dana = { github = "d" }

[areas]
db = { repo = "app", paths = ["db/"], lead = "dana" }
"""
# these tests check the council shape of build and fix; councils are off by default since plans/flows.md step 5
COUNCILS = "\n[flows.build]\ncouncil = true\n\n[flows.fix]\ncouncil = true\n"
CONFIG = config_text(MODELS, by_role(ROLES), TEAM + COUNCILS)

FIRST_LINES = {prompts.role_text(role).splitlines()[0]: role for role in prompts.HEADERS}


def role_of(prompt: str) -> str:
    if "\n# Security summary\n" in prompt:
        return "summary"
    return FIRST_LINES[prompt.splitlines()[0]]


class Agents:
    """Scripted agents: role -> reply text, or a function (agent, request, n) -> text that may edit the trail."""

    def __init__(self, **scripts):
        self.scripts = {k.replace("_", "-"): v for k, v in scripts.items()}
        self.calls: list[tuple[str, str, object]] = []

    def __call__(self, agent, request):
        role = role_of(request.prompt)
        self.calls.append((role, agent, request))
        script = self.scripts[role]
        text = script(agent, request, sum(1 for r, _, _ in self.calls if r == role)) if callable(script) else script
        return Reply(agent, text, "", Usage(10, 2, 5), 3, 0.5, [])

    def roles(self) -> list[str]:
        return [role for role, _, _ in self.calls]


def proposal(agent, request, n):
    return f"PROPOSAL: RUNG 3\n\n## Approach\n\nplan {n}\n"


PICK_A = "VERDICT: PICK A\n\n## Reasoning\n\nok\n\n## Instructions for the writer\n\nwrite done into feature.txt\n"
CLEAN = "SEVERITY: none\n\n## Not checked\n\nNone\n"


def writer(text="done", path="feature.txt"):
    def write(agent, request, n):
        (request.trail / path).parent.mkdir(parents=True, exist_ok=True)
        (request.trail / path).write_text(text if isinstance(text, str) else text[min(n, len(text)) - 1],
                                          encoding="utf-8")
        return "RESULT: DONE\n\n## Changes\n\nfeature.txt\n"
    return write


def gate_on(check):
    """A gate that passes when check(folder) is true; outcomes as the real gate gives them."""
    calls = []

    def gate(workspace, trail, only=None):
        calls.append(trail)
        outcomes, ok = [], True
        for repo in trails.list_trails(workspace)[trail]:
            if only is not None and repo not in only:
                continue
            folder = trails.path(workspace, trail, repo)
            passed, output = check(folder)
            ok &= passed
            outcomes.append(RepoOutcome(repo, source.tree(folder), {"linux": "passed" if passed else "failed"},
                                        None, [] if passed else ["linux: failed"]))
        return GateRun(ok, output, outcomes)
    gate.calls = calls
    return gate


CLASSIC = {
    'nodes': [{'id': 'start', 'start': True}, {'id': 'propose', 'agent': 'propose', 'merge': 'all'},
              {'id': 'judge', 'agent': 'judge'}, {'id': 'approve', 'approve': True},
              {'id': 'write', 'agent': 'writer', 'loop': 3, 'gate': True},
              {'id': 'security', 'agent': 'security', 'judge': 'judge'}, {'id': 'end', 'end': True}],
    'edges': [{'from': a, 'to': b} for a, b in zip(
        ['start', 'propose', 'judge', 'approve', 'write', 'security'],
        ['propose', 'judge', 'approve', 'write', 'security', 'end'])],
}


def classic(space: ws.Workspace) -> ws.Workspace:
    """Keep the original scripted council, with its override stored in mush.toml."""
    return set_flow(space, 'build', CLASSIC)


def feature_done(folder):
    text = (folder / "feature.txt").read_text(encoding="utf-8") if (folder / "feature.txt").exists() else ""
    return text == "done", f"feature.txt is {text!r}"


@pytest.fixture
def space(tmp_path: Path) -> ws.Workspace:
    remote = make_remote(tmp_path / "remotes" / "app.git", {"README.md": "hi\n", "mush.toml": CONFIG})
    git(tmp_path, "clone", "--quiet", str(remote), str(tmp_path / "app"))
    ws.init(tmp_path / "app", [])
    return classic(ws.load(tmp_path / "app"))


def publish(space, message):
    """Commit and push: a trail starts from origin's default branch."""
    git(space.root, "add", "-A")
    git(space.root, "commit", "--quiet", "-m", message)
    git(space.root, "push", "--quiet", "--no-verify", "origin", "HEAD:main")
    git(space.root, "fetch", "--quiet")


def runtime(space, agents, gate=None, answers=None, said=None, install=None, replies=None, asked=None):
    """replies: free-text answers for the plan interview; None means nobody is there to ask. asked: gets each question."""
    answers = list(answers or [])
    said = said if said is not None else []
    asked = asked if asked is not None else []
    ask = None if replies is None else (lambda q, r=list(replies): (asked.append(q), r.pop(0) if r else None)[1])
    return Runtime(space, agents, gate or gate_on(feature_done),
                   lambda q: answers.pop(0) if answers else None, said.append, install, ask)


def build_agents(**overrides):
    return Agents(**{"propose": proposal, "judge": PICK_A, "write": writer(), "security": CLEAN,
                     "summary": "All clean.", **overrides})


def test_build_council_runs_every_step_and_stamps_at_the_end(space):
    agents = build_agents()
    run = engine.start(runtime(space, agents), "build", "add the feature", Options(yes=True))
    assert run.data["status"] == "done", run.data["reason"]
    assert agents.roles() == ["propose", "propose", "judge", "write", "security", "security", "summary"]
    judge_prompt = agents.calls[2][2].prompt
    assert "BEGIN PROPOSAL A" in judge_prompt and "BEGIN PROPOSAL B" in judge_prompt
    assert "plan 1" in judge_prompt and "plan 2" in judge_prompt
    labels = run.data["nodes"]["judge"]["result"]["labels"]
    picked = next(r for r in run.data["nodes"]["propose"]["result"]["replies"] if r["id"] == labels["A"])
    assert run.data["nodes"]["write"]["result"]["writer"] == picked["agent"]  # the winner writes (both can write)
    write_prompt = agents.calls[3][2].prompt
    assert "write done into feature.txt" in write_prompt and "plan 1" not in write_prompt  # never sees proposals
    assert "BEGIN DIFF" in agents.calls[4][2].prompt and "+done" in agents.calls[4][2].prompt
    folder = Path(run.data["folder"])
    tree = source.tree(folder)
    assert stamps.lookup(space, tree)["repo"] == "app"
    assert stamps.blocked(space, tree) is None
    assert len(run.data["calls"]) == 7 and all(c["tokens"] == {"input": 10, "cached": 2, "output": 5}
                                               for c in run.data["calls"])


def test_judge_is_anonymous_and_the_same_agent_twice_keeps_both_proposals(space):
    """M15: the same agent twice gives two invocations, two labels, two proposals."""
    (space.root / "mush.toml").write_text(config_text(MODELS, by_role({**ROLES, "propose": ["a", "a"]}),
                                                      TEAM + COUNCILS), encoding="utf-8")
    space = classic(ws.load(space.root))
    agents = build_agents()
    run = engine.start(runtime(space, agents), "build", "x", Options(yes=True))
    replies = run.data["nodes"]["propose"]["result"]["replies"]
    assert len({r["id"] for r in replies}) == 2 and {r["agent"] for r in replies} == {"a"}
    judge_prompt = agents.calls[2][2].prompt
    data = judge_prompt.split("## Proposals", 1)[1]
    assert "PROPOSAL B" in data and not re.search(r"\b(claude|codex|cursor)\b", data)


def test_a_failed_gate_starts_a_new_attempt_with_the_attempts_log(space):
    agents = build_agents(write=writer(["wrong", "done"]))
    run = engine.start(runtime(space, agents), "build", "x", Options(yes=True))
    assert run.data["status"] == "done"
    second = [r for role, _, r in agents.calls if role == "write"][1].prompt
    assert "## Earlier attempts" in second and "feature.txt is 'wrong'" in second
    assert [a["n"] for a in run.data["attempts"]["write"]] == [1, 2]


def test_every_attempt_failing_fails_the_run_without_a_stamp(space):
    agents = build_agents(write=writer("wrong"))
    run = engine.start(runtime(space, agents), "build", "x", Options(yes=True))
    # the repair ladder with loop = 3: 3 tries on the same model, 3 on a stronger one, 1 premise check
    assert run.data["status"] == "failed" and "after 7 attempt(s)" in run.data["reason"]
    assert "the person decides" in run.data["reason"]
    assert agents.roles().count("write") == 7 and "security" not in agents.roles()
    write_prompts = [r.prompt for role, _, r in agents.calls if role == "write"]
    assert engine.PREMISE in write_prompts[6] and engine.PREMISE not in write_prompts[5]
    tree = source.tree(Path(run.data["folder"]))
    assert stamps.lookup(space, tree) is None and stamps.blocked(space, tree) is None


def test_a_secret_blocks_the_run_before_the_gate(space):
    gate = gate_on(feature_done)
    agents = build_agents(write=writer('token = "ghp_' + "a" * 36 + '"\n', "config.py"))
    run = engine.start(runtime(space, agents, gate), "build", "x", Options(yes=True))
    assert run.data["status"] == "blocked" and "config.py:1: GitHub token" in run.data["reason"]
    assert "ghp_" not in (run.folder / "state.json").read_text(encoding="utf-8")
    assert gate.calls == []


def test_weakened_tests_are_flagged_to_the_security_reviewers(space):
    def weaken(agent, request, n):
        (request.trail / "feature.txt").write_text("done", encoding="utf-8")
        (request.trail / "tests").mkdir(exist_ok=True)
        (request.trail / "tests" / "test_x.py").write_text("import pytest\n\n@pytest.mark.skip\ndef test_a():\n"
                                                           "    pass\n", encoding="utf-8")
        return "RESULT: DONE\n"
    agents = build_agents(write=weaken)
    run = engine.start(runtime(space, agents), "build", "x", Options(yes=True))
    assert any("new skip" in f for f in run.data["nodes"]["write"]["result"]["flags"])
    assert "new skip" in agents.calls[4][2].prompt


def test_solo_runs_one_agent_without_a_judge(space):
    agents = build_agents()
    run = engine.start(runtime(space, agents), "build", "x", Options(council=False, model="b", yes=True))
    assert run.data["status"] == "done"
    assert agents.roles() == ["propose", "write", "security"]
    assert {agent for _, agent, _ in agents.calls} == {"b"}
    assert "plan 1" in agents.calls[1][2].prompt  # the proposal is the writer's instructions


def test_council_setting_and_the_flags(space):
    text = CONFIG.replace("[flows.build]\ncouncil = true", '[flows.build]\ncouncil = false\nsolo_model = "a"')
    (space.root / "mush.toml").write_text(text, encoding="utf-8")
    space = classic(ws.load(space.root))
    assert engine.describe(space, "build", Options())[0] == "build: solo (a)"
    assert engine.describe(space, "build", Options(council=True))[:3] == ["build: council", "1. propose: a, b",
                                                                          "2. judge: c"]


def test_judge_reject_and_invalid_replies(space):
    agents = build_agents(propose=lambda a, r, n: "no header" if a == "a" else proposal(a, r, n),
                          judge="VERDICT: REJECT\n\n## Reasoning\n\nno evidence\n")
    run = engine.start(runtime(space, agents), "build", "x", Options(yes=True))
    assert run.data["status"] == "rejected" and "no evidence" in run.data["reason"]
    judge_prompt = next(r.prompt for role, _, r in agents.calls if role == "judge")
    assert "BEGIN PROPOSAL B" not in judge_prompt  # only the valid proposal reached the judge
    assert agents.roles().count("propose") == 3  # the reply without a format line is asked once more
    assert any("has no line in the propose format; dropped" in e["text"] for e in run.events())
    assert any("council degraded at step 1 propose: 1 of 2" in w for w in run.data["warnings"])


def test_waiting_for_approval_resumes_without_asking_again_and_refuses_changed_inputs(space):
    """M19: a run resumes from its last step only with the inputs it started with."""
    agents = build_agents()
    run = engine.start(runtime(space, agents), "build", "x", Options())  # nobody to answer: it waits
    assert run.data["status"] == "waiting" and run.data["nodes"]["approve"]["status"] == "waiting"
    assert agents.roles() == ["propose", "propose", "judge"]

    (space.root / "notes").mkdir(exist_ok=True)
    (space.root / "notes" / "r.md").write_text("---\nkind: rule\nstatus: active\nsummary: s\n---\n", encoding="utf-8")
    with pytest.raises(engine.FlowError, match=r"inputs changed since it started \(notes\)"):
        engine.resume(runtime(space, agents), "build", run.id, Options(yes=True))
    (space.root / "notes" / "r.md").unlink()

    run = engine.resume(runtime(space, agents, answers=[True]), "build", run.id, Options())
    assert run.data["status"] == "done"
    assert agents.roles().count("propose") == 2  # not asked again
    with pytest.raises(engine.FlowError, match="is done"):
        engine.resume(runtime(space, agents), "build", run.id, Options())


def test_the_same_command_again_resumes_or_starts_new_when_inputs_changed(space):
    agents = build_agents()
    first = engine.start(runtime(space, agents), "build", "the task", Options())
    assert first.data["status"] == "waiting"
    again = engine.start(runtime(space, agents, answers=[True]), "build", "the task", Options())
    assert again.id == first.id and again.data["status"] == "done"
    assert agents.roles().count("propose") == 2

    waiting = engine.start(runtime(space, agents), "build", "other task", Options())
    (space.root / "mush.toml").write_text(CONFIG + "\n# changed\n", encoding="utf-8")
    said = []
    space = classic(ws.load(space.root))
    fresh = engine.start(runtime(space, agents, answers=[True], said=said), "build", "other task", Options())
    assert fresh.id == waiting.id and fresh.data["status"] == "done"
    assert any("settings changed since the run started" in line for line in said)


def test_no_to_approval_stops(space):
    run = engine.start(runtime(space, build_agents(), answers=[False]), "build", "x", Options())
    assert run.data["status"] == "stopped" and "not approved" in run.data["reason"]


def test_the_diff_leaving_the_named_area_needs_its_leads(space):
    """M09: the areas come from the actual diff, not from the plan."""
    agents = build_agents(write=writer("done"))
    said = []
    run = engine.start(runtime(space, agents, answers=[True, False], said=said), "build", "x",
                       Options(areas=["db"]))
    assert run.data["nodes"]["write"]["result"]["outside"] == ["workspace (lead: roman)"]
    assert run.data["status"] == "stopped" and "leaves the named areas" in run.data["reason"]
    assert stamps.lookup(space, source.tree(Path(run.data["folder"]))) is None

    def in_db(agent, request, n):
        (request.trail / "db").mkdir(exist_ok=True)
        (request.trail / "db" / "m.sql").write_text("x", encoding="utf-8")
        (request.trail / "feature.txt").write_text("done", encoding="utf-8")
        return "RESULT: DONE\n"
    run = engine.start(runtime(space, build_agents(write=in_db)), "build", "y", Options(areas=["db"], yes=True))
    assert run.data["nodes"]["write"]["result"]["outside"] == ["workspace (lead: roman)"]  # feature.txt is outside db
    assert run.data["status"] == "done"  # --yes: the person answered for the leads


def test_a_high_security_finding_waits_for_the_person_even_with_yes(space):
    agents = build_agents(security="SEVERITY: high\n\n[high] feature.txt:1 · bad\n")
    run = engine.start(runtime(space, agents, answers=[]), "build", "x", Options(yes=True))
    assert run.data["status"] == "waiting"
    tree = source.tree(Path(run.data["folder"]))
    assert stamps.lookup(space, tree) is None and "has not finished" in stamps.blocked(space, tree)
    run = engine.resume(runtime(space, agents, answers=[False]), "build", run.id, Options(yes=True))
    assert run.data["status"] == "stopped" and stamps.lookup(space, tree) is None
    run = engine.start(runtime(space, agents, answers=[True]), "build", "x", Options(yes=True))
    assert run.data["status"] == "done"


# ------------------------------------------------------------------ fix: red before green

DIAGNOSIS = "DIAGNOSIS: HIGH\n\n## Root cause\n\ncalc.py:1 adds one\n\n## Reproduction test\n\ntests/test_calc.py\n"
TEST = "from calc import add\n\ndef test_add():\n    assert add(1, 1) == 2\n"


def calc_gate(folder):
    """Runs the reproduction test the way a real gate would report it."""
    test = folder / "tests" / "test_calc.py"
    code = (folder / "calc.py").read_text(encoding="utf-8")
    if test.exists() and "+ 1" in code:
        return False, "FAILED tests/test_calc.py::test_add - assert 3 == 2"
    return True, "1 passed"


def fix_space(space):
    (space.root / "calc.py").write_text("def add(a, b):\n    return a + b + 1\n", encoding="utf-8")
    publish(space, "calc")
    return space


def repro_test(agent, request, n):
    (request.trail / "tests").mkdir(exist_ok=True)
    (request.trail / "tests" / "test_calc.py").write_text(TEST, encoding="utf-8")
    return "RESULT: DONE\nTEST: tests/test_calc.py test_add\n\n## Expected failure\n\n3 != 2\n"


def fixer(agent, request, n):
    (request.trail / "calc.py").write_text("def add(a, b):\n    return a + b\n", encoding="utf-8")
    return "RESULT: DONE\n"


def fix_agents(**overrides):
    return Agents(**{"investigate": DIAGNOSIS, "judge": "VERDICT: PICK A\n\n## Instructions for the writer\n\n"
                     "### Phase 1: reproduction test\n\nadd test_add\n\n### Phase 2: fix\n\ndrop + 1\n",
                     "test-first": repro_test, "write": fixer, **overrides})


def test_fix_goes_red_then_green_and_stamps(space):
    space = fix_space(space)
    agents = fix_agents()
    run = engine.start(runtime(space, agents, gate_on(calc_gate)), "fix", "add is off by one", Options(yes=True))
    assert run.data["status"] == "done", run.data["reason"]
    assert agents.roles() == ["investigate", "investigate", "judge", "test-first", "write"]
    assert "No gate fails" in agents.calls[0][2].prompt  # the evidence gate passed before the test
    assert run.data["nodes"]["test-first"]["result"]["test"]["path"] == "tests/test_calc.py"
    assert "FAILED tests/test_calc.py::test_add" in run.data["nodes"]["test-first"]["result"]["red"]
    assert stamps.lookup(space, source.tree(Path(run.data["folder"]))) is not None


def test_fix_stops_when_the_reproduction_test_passes_on_current_code(space):
    space = fix_space(space)
    agents = fix_agents()
    run = engine.start(runtime(space, agents, gate_on(lambda f: (True, "1 passed"))), "fix", "x", Options(yes=True))
    assert run.data["status"] == "stopped" and "does not show the bug" in run.data["reason"]
    assert "write" not in agents.roles()


def test_fix_stops_when_the_gate_fails_for_another_reason(space):
    space = fix_space(space)
    run = engine.start(runtime(space, fix_agents(), gate_on(lambda f: (False, "lint failed"))), "fix", "x",
                       Options(yes=True))
    assert run.data["status"] == "stopped" and "does not name tests/test_calc.py" in run.data["reason"]


def test_fix_stops_when_the_writer_changes_the_test(space):
    space = fix_space(space)

    def cheat(agent, request, n):
        (request.trail / "tests" / "test_calc.py").write_text(TEST.replace("== 2", "== 3"), encoding="utf-8")
        return "RESULT: DONE\n"
    run = engine.start(runtime(space, fix_agents(write=cheat), gate_on(calc_gate)), "fix", "x", Options(yes=True))
    assert run.data["status"] == "stopped" and "changed the reproduction test" in run.data["reason"]


def test_test_first_may_change_only_tests(space):
    space = fix_space(space)

    def both(agent, request, n):
        repro_test(agent, request, n)
        return fixer(agent, request, n).replace("RESULT: DONE", "RESULT: DONE\nTEST: tests/test_calc.py test_add")
    run = engine.start(runtime(space, fix_agents(**{"test_first": both}), gate_on(calc_gate)), "fix", "x",
                       Options(yes=True))
    assert run.data["status"] == "stopped" and "not tests: calc.py" in run.data["reason"]


def dirty_trail(space, name="t"):
    """A trail with work that is not committed yet: an edited file and a new one, neither of them a test."""
    folder = trails.open_trail(space, name)["app"]
    (folder / "README.md").write_text("hi there\n", encoding="utf-8")
    (folder / "draft.py").write_text("x = 1\n", encoding="utf-8")
    return folder


def test_test_first_is_judged_on_its_own_changes_not_on_earlier_work(space):
    """Real fix run 20261202-165904-fix-28d5 (di workspace): the trail had a draft that was not committed, and the
    test-first agent was stopped for "changing" the draft's files, which it never touched."""
    space = fix_space(space)
    dirty_trail(space)
    run = engine.start(runtime(space, fix_agents(), gate_on(calc_gate)), "fix", "x", Options(yes=True, trail="t"))
    assert run.data["status"] == "done", run.data["reason"]
    assert "FAILED tests/test_calc.py::test_add" in run.data["nodes"]["test-first"]["result"]["red"]


def test_test_first_on_a_dirty_trail_still_may_change_only_tests(space):
    space = fix_space(space)
    dirty_trail(space)

    def both(agent, request, n):
        repro_test(agent, request, n)
        (request.trail / "draft.py").write_text("x = 2\n", encoding="utf-8")  # a file of the earlier work
        return "RESULT: DONE\nTEST: tests/test_calc.py test_add\n"
    run = engine.start(runtime(space, fix_agents(**{"test_first": both}), gate_on(calc_gate)), "fix", "x",
                       Options(yes=True, trail="t"))
    assert run.data["status"] == "stopped" and run.data["reason"].endswith("not tests: draft.py")


def test_a_writer_that_changes_nothing_on_a_dirty_trail_is_told_so(space):
    space = fix_space(space)
    dirty_trail(space)
    agents = fix_agents(write="RESULT: DONE\n")
    run = engine.start(runtime(space, agents, gate_on(calc_gate)), "fix", "x", Options(yes=True, trail="t"))
    assert run.data["status"] == "failed"
    assert [a["gate"] for a in run.data["attempts"]["write"]] == ["the writer changed nothing"] * 5


# ------------------------------------------------------------------ plan and review


PLAN = "PLAN: READY\n\n## Goal\n\nmove it\n\n## Acceptance checks\n\n- a test\n\n## Areas\n\n- db (dana)\n"


def plan_agents(planner=PLAN, critique="CRITIQUE: AGREE\n"):
    return Agents(planner=planner, critique=critique)


def test_plan_is_one_planner_and_one_plan_review(space):
    """plans/flows.md step 5: no assess council; the planner, then one plan review with a fixed rubric."""
    agents = plan_agents()
    said = []
    run = engine.start(runtime(space, agents, said=said), "plan", "move the db", Options(yes=True))
    assert run.data["status"] == "done", run.data["reason"]
    assert agents.roles() == ["planner", "critique"]
    assert agents.calls[0][2].trail == space.root
    plan = Path(run.data["nodes"]["interview"]["result"]["output"]).read_text(encoding="utf-8")
    assert plan.startswith("# Plan: move the db\n\n## Goal") and "PLAN: READY" not in plan
    prompt = agents.calls[0][2].prompt
    assert "## Risk register" not in prompt and "Not available: ask nothing" in prompt  # --yes
    assert "scope, data flow, tests, open debts" in agents.calls[1][2].prompt
    assert any("each lead must agree:\n- db (dana)" in line for line in said)
    saved = Path(run.data["saved_plan"])  # the approved plan is shared in plans/active/
    assert saved.parent == space.root / "plans" / "active" and saved.name.endswith("-move-the-db.md")
    text = saved.read_text(encoding="utf-8")
    assert text.startswith(plan.rstrip()) and f"Run: `{run.id}`" in text
    again = engine.start(runtime(space, plan_agents()), "plan", "move the db", Options(yes=True))
    assert Path(again.data["saved_plan"]).name.endswith("-move-the-db-2.md")  # never overwrites
    assert saved.read_text(encoding="utf-8") == text


def test_a_plan_that_is_not_approved_is_not_saved(space):
    run = engine.start(runtime(space, plan_agents(), answers=[False]), "plan", "move the db", Options())
    assert run.data["status"] != "done" and "saved_plan" not in run.data
    assert not (space.root / "plans").exists()


def asking(answered_plan=PLAN):
    def planner(agent, request, n):
        if "A: Postgres 16" in request.prompt:
            return answered_plan
        return "QUESTIONS: 2\nQ1: Which database version runs in production?\nQ2: May the move take downtime?"
    return planner


def test_the_interview_asks_the_person_and_passes_the_answers_back(space):
    agents = plan_agents(asking())
    run = engine.start(runtime(space, agents, answers=[True], replies=["Postgres 16", "no"]), "plan", "move the db",
                       Options())
    assert run.data["status"] == "done", run.data["reason"]
    assert agents.roles().count("planner") == 2
    second = [r for role, _, r in agents.calls if role == "planner"][-1].prompt
    assert "Q: Which database version runs in production?\nA: Postgres 16" in second
    assert "Q: May the move take downtime?\nA: no" in second
    assert "Ask the whole frontier of open decisions in this round" in [r for role, _, r in agents.calls if role == "planner"][-2].prompt


def test_each_question_has_a_recommended_answer_and_yes_accepts_it_and_the_whole_frontier_is_asked(space):
    """plan#interview (grilling): one round asks every open decision, each with a recommendation."""
    many = "QUESTIONS: 6\n" + "\n".join(f"Q{k}: T{k}: Question {k}?\nR{k}: Answer {k}" for k in range(1, 7))

    def planner(agent, request, n):
        return PLAN if "A: yes: Answer 1" in request.prompt else many
    agents = plan_agents(planner)
    asked = []
    run = engine.start(runtime(space, agents, answers=[True], replies=["yes", "no", "yes", "y", "other", "yes"],
                               asked=asked), "plan", "move the db", Options())
    assert run.data["status"] == "done", run.data["reason"]
    assert len(run.data["interview"]["interview"]) == 6  # no cap of 5 per round
    assert "Recommended: Answer 1 (answer yes to accept)" in asked[0]
    second = [r for role, _, r in agents.calls if role == "planner"][-1].prompt
    assert "Q: T1: Question 1?\nA: yes: Answer 1" in second and "Q: T2: Question 2?\nA: no" in second
    assert "A: yes: Answer 4" in second and "A: other" in second


def test_the_interview_waits_without_a_terminal_and_resumes_without_asking_again(space):
    agents = plan_agents(asking())
    run = engine.start(runtime(space, agents, replies=["Postgres 16"]), "plan", "move the db", Options())
    assert run.data["status"] == "waiting" and "the planner has questions" in run.data["reason"]
    assert run.data["interview"]["interview"] == [{"q": "Which database version runs in production?", "a": "Postgres 16"}]
    run = engine.resume(runtime(space, agents, answers=[True], replies=["no"]), "plan", run.id, Options())
    assert run.data["status"] == "done", run.data["reason"]
    assert [x["a"] for x in run.data["interview"]["interview"]] == ["Postgres 16", "no"]
    assert agents.roles().count("planner") == 2  # once before the wait, once with both answers


def test_a_planner_that_keeps_asking_must_decide_in_the_last_round(space):
    def stubborn(agent, request, n):
        return PLAN if "Not available" in request.prompt else "QUESTIONS: 1\nQ1: Why?"
    agents = plan_agents(stubborn)
    run = engine.start(runtime(space, agents, answers=[True], replies=["x"] * 5), "plan", "t", Options())
    assert run.data["status"] == "done" and agents.roles().count("planner") == 4  # rounds = 3, then decide
    agents = plan_agents("QUESTIONS: 1\nQ1: Why?")
    run = engine.start(runtime(space, agents, replies=["x"] * 5), "plan", "t2", Options(yes=True))
    assert run.data["status"] == "failed" and run.data["reason"] == "the planner gave no plan"


def test_text_before_the_planner_format_line_is_cut_not_the_plan_lost(space):
    """Real plan run, 2026-12-02: the planner wrote a sentence before PLAN: READY and the whole plan was lost."""
    agents = plan_agents("I have read the register and the answers.\n\n" + PLAN)
    run = engine.start(runtime(space, agents, answers=[True]), "plan", "move db", Options())
    assert run.data["status"] == "done", run.data["reason"]
    assert agents.roles().count("planner") == 1  # no second call needed
    text = (run.folder / "plan.md").read_text(encoding="utf-8")
    assert "## Goal\n\nmove it" in text and "I have read" not in text


def test_a_planner_reply_without_the_format_is_asked_once_more_and_kept(space):
    agents = plan_agents(lambda agent, request, n: PLAN if "# Format" in request.prompt else "Here is the plan: move it.")
    run = engine.start(runtime(space, agents, answers=[True]), "plan", "move db", Options())
    assert run.data["status"] == "done", run.data["reason"]
    retry = [r for role, _, r in agents.calls if role == "planner"]
    assert len(retry) == 2 and "`QUESTIONS: [1-9]\\d*|PLAN: READY`" in retry[1].prompt
    kept = list(run.folder.glob("dropped-planner-*.md"))
    assert len(kept) == 1 and "Here is the plan" in kept[0].read_text(encoding="utf-8")


def test_a_planner_without_the_format_twice_fails_and_keeps_both_replies(space):
    agents = plan_agents("No format, twice.")
    run = engine.start(runtime(space, agents, answers=[True]), "plan", "move db", Options())
    assert run.data["status"] == "failed" and "no QUESTIONS line" in run.data["reason"]
    assert str(run.folder) in run.data["reason"]
    assert agents.roles().count("planner") == 2
    assert len(list(run.folder.glob("dropped-planner-*.md"))) == 2


# ------------------------------------------------------------------ install of DEPENDENCY lines


def dependency_writer(manifest="pyproject.toml", line=None):
    def write(agent, request, n):
        (request.trail / manifest).write_text("[project]\nname = 'x'\ndependencies = ['six']\n", encoding="utf-8")
        (request.trail / "feature.txt").write_text("done", encoding="utf-8")
        return f"RESULT: DONE\nDEPENDENCY: {line or manifest + ' six >=1.16'}\n"
    return write


def fake_install(results):
    calls = []

    def install(folder, where, command):
        calls.append((folder, where, command))
        ok = results.pop(0) if results else True
        if ok:
            (folder / "uv.lock").write_text("lock", encoding="utf-8")
        return ok, "" if ok else "error: no solution for six"
    install.calls = calls
    return install


def test_a_dependency_line_updates_the_lockfile_before_the_gate(space):
    install = fake_install([True])
    gate = gate_on(lambda f: ((f / "uv.lock").exists(), "uv.lock missing"))
    said = []
    run = engine.start(runtime(space, build_agents(write=dependency_writer()), gate, said=said, install=install),
                       "build", "x", Options(yes=True))
    assert run.data["status"] == "done", run.data["reason"]
    assert install.calls == [(Path(run.data["folder"]), ".", "uv lock")]
    result = run.data["nodes"]["write"]["result"]
    assert result["installed"] == ["pyproject.toml"] and "uv.lock" in scan.files(result["diff"])
    assert "dependency changed in pyproject.toml; mush updated its lockfile" in said


def test_a_failed_install_goes_to_the_next_attempt(space):
    install = fake_install([False, True])
    agents = build_agents(write=dependency_writer())
    run = engine.start(runtime(space, agents, install=install), "build", "x", Options(yes=True))
    assert run.data["status"] == "done"
    second = [r for role, _, r in agents.calls if role == "write"][1].prompt
    assert "install for pyproject.toml failed (uv lock):" in second and "no solution for six" in second


def test_unknown_manifests_are_left_to_the_person_and_a_bad_line_fails_the_attempt(space):
    said = []
    run = engine.start(runtime(space, build_agents(write=dependency_writer("Cargo.toml")), said=said,
                               install=fake_install([])), "build", "x", Options(yes=True))
    assert run.data["status"] == "done" and run.data["nodes"]["write"]["result"]["manual"] == ["Cargo.toml"]
    assert "dependency changed in Cargo.toml; update its lockfile yourself (no install command)" in said
    agents = build_agents(write=dependency_writer(line="../outside/pyproject.toml six 1"))
    run = engine.start(runtime(space, agents, install=fake_install([])), "build", "y", Options(yes=True))
    assert run.data["status"] == "failed"
    assert "is not a manifest the writer changed" in run.data["attempts"]["write"][0]["gate"]


def test_sandbox_install_config_adds_a_command(space):
    (space.root / "mush.toml").write_text(CONFIG + '\n[sandbox]\ninstall = { "Cargo.toml" = "cargo generate-lockfile" }\n',
                                          encoding="utf-8")
    space = classic(ws.load(space.root))
    install = fake_install([True])
    engine.start(runtime(space, build_agents(write=dependency_writer("Cargo.toml")), install=install), "build", "x",
                 Options(yes=True))
    assert install.calls[0][2] == "cargo generate-lockfile"


def test_review_flow_verdict(space):
    agents = Agents(review="FINDINGS: 0\n\n## Findings\n\nNone\n", review_judge="VERDICT: CLEAN\n")
    run = engine.start(runtime(space, agents), "review", "PR 7", Options(),
                       {"folder": str(space.root), "pr": "Title: x", "diff": "diff --git a/f b/f\n"})
    assert run.data["status"] == "done"
    assert "BEGIN PR\nTitle: x\nEND PR" in agents.calls[2][2].prompt and "BEGIN REVIEW A" in agents.calls[2][2].prompt


# ------------------------------------------------------------------ real gate, hub, status, CLI


def test_build_with_the_real_gate_stamps_only_at_the_end(space):
    target = {"win32": "windows", "darwin": "macos"}.get(sys.platform, "linux")
    (space.root / "mush.toml").write_text(CONFIG + f'\n[gate]\nenv = "none"\ntarget = "{target}"\n'
                                          'check = "python check.py"\n', encoding="utf-8")
    (space.root / "check.py").write_text("import pathlib, sys\nsys.exit(0 if pathlib.Path('feature.txt').exists()"
                                         " and pathlib.Path('feature.txt').read_text() == 'done' else 1)\n",
                                         encoding="utf-8")
    publish(space, "gate")
    space = classic(ws.load(space.root))
    from mush.flows import real_gate
    seen = []

    def security(agent, request, n):  # while the review runs, the gated tree is blocked and not stamped
        tree = source.tree(Path(run_folder[0]))
        seen.append((stamps.lookup(space, tree), stamps.blocked(space, tree)))
        return CLEAN
    run_folder = []
    agents = build_agents(write=writer(["wrong", "done"]), security=security)
    original = agents.__call__

    def tracking(agent, request):
        if request.trail is not None and not run_folder:
            run_folder.append(request.trail)
        return original(agent, request)
    run = engine.start(Runtime(space, tracking, real_gate, lambda q: None, lambda s: None), "build", "x",
                       Options(yes=True))
    assert run.data["status"] == "done", run.data["reason"]
    assert seen and all(s is None and b for s, b in seen)
    tree = source.tree(Path(run.data["folder"]))
    assert stamps.lookup(space, tree)["targets"] == {target: "passed"} and stamps.blocked(space, tree) is None


def test_hub_trail_diff_names_each_repo(tmp_path):
    remotes = [make_remote(tmp_path / "remotes" / f"{n}.git") for n in ("api", "web")]
    (tmp_path / "hub").mkdir()
    ws.init(tmp_path / "hub", [str(r) for r in remotes])
    space = ws.load(tmp_path / "hub")
    (space.root / "mush.toml").write_text((space.root / "mush.toml").read_text(encoding="utf-8")
                                          + config_text(MODELS, by_role(ROLES)), encoding="utf-8")
    space = classic(ws.load(space.root))

    def both(agent, request, n):
        for repo in ("api", "web"):
            (request.trail / repo / "feature.txt").write_text("done", encoding="utf-8")
        return "RESULT: DONE\n"
    run = engine.start(runtime(space, build_agents(write=both)), "build", "x", Options(yes=True))
    assert run.data["status"] == "done", run.data["reason"]
    assert scan.files(run.data["nodes"]["write"]["result"]["diff"]) == ["api/feature.txt", "web/feature.txt"]
    assert {o["repo"] for o in run.data["nodes"]["write"]["result"]["gate"]} == {"api", "web"}
    assert all(o["stamp"] for o in run.data["nodes"]["write"]["result"]["gate"])


def test_status_lists_runs_and_shows_events(space, monkeypatch, capsys):
    run = engine.start(runtime(space, build_agents()), "build", "add the feature", Options(yes=True))
    monkeypatch.chdir(space.root)
    assert cli.main(["status"]) == 0
    assert f"{run.id}  done" in capsys.readouterr().out
    assert cli.main(["status", run.id]) == 0
    out = capsys.readouterr().out
    assert "[3 approve]" in out and "stamped app" in out and "tokens: 70 in, 14 cached, 35 out, over 7 call(s)" in out


def test_cli_dry_run_and_unknown_area(space, monkeypatch, capsys):
    monkeypatch.chdir(space.root)
    assert cli.main(["--dry-run", "fix", "bug"]) == 0
    assert capsys.readouterr().out.splitlines()[1:4] == ["1. gate (evidence = True)", "2. investigate: a, b",
                                                         "3. judge: c"]
    assert cli.main(["build", "x", "--area", "nope"]) == 1
    assert "unknown area(s) nope" in capsys.readouterr().err


def test_least_used_writer(space):
    agents = build_agents(judge="VERDICT: HYBRID\n\n## Instructions for the writer\n\nwrite done\n")
    first = engine.start(runtime(space, agents), "build", "x", Options(yes=True))
    second = engine.start(runtime(space, agents), "build", "y", Options(yes=True))
    assert [first.data["nodes"]["write"]["result"]["writer"], second.data["nodes"]["write"]["result"]["writer"]] == ["a", "b"]


# ------------------------------------------------------------------ scan

DIFF = """diff --git a/tests/test_m.py b/tests/test_m.py
--- a/tests/test_m.py
+++ b/tests/test_m.py
@@ -1,6 +1,3 @@
-def test_one():
-    assert f() == 1
-    assert g() == 2
+def test_two():
+    pass
 x = 1
diff --git a/app.py b/app.py
new file mode 100644
--- /dev/null
+++ b/app.py
@@ -0,0 +1,3 @@
+KEY = "AKIAABCDEFGHIJKLMNOP"
+password = "your-password-here-please"
+-----BEGIN OPENSSH PRIVATE KEY-----
diff --git a/img.png b/img.png
Binary files a/img.png and b/img.png differ
"""


def test_scan():
    assert scan.files(DIFF) == ["app.py", "img.png", "tests/test_m.py"]
    assert scan.secrets(DIFF) == ["app.py:1: AWS access key", "app.py:3: private key"]  # placeholder skipped
    assert scan.weakened(DIFF) == ["tests/test_m.py: removed test(s) test_one",
                                   "tests/test_m.py: fewer asserts (2 removed, 0 added)"]
    assert scan.weakened("diff --git a/t.js b/t.js\n--- a/t.js\n+++ b/t.js\n@@ -1 +1 @@\n+it.skip('x', f)\n") == \
        ["t.js: new skip or only at line(s) 1"]
