"""Free mode (`mush do`, plans/triggers.md step 3): one agent session does the whole task; on DONE mush runs the
built-in gate-on-done and review-on-done and the workspace's agent.done triggers; a failed check goes back to the
agent; ASK waits for the person; STUCK climbs the ladder; the session id is kept between turns."""

from __future__ import annotations

from pathlib import Path

import pytest

from conftest import make_remote
from helpers import MODELS, by_role, config_text
from mush import agents as agents_module
from mush import workspace as ws
from mush.agents import Access, Reply
from mush.agents.events import Usage
from mush.flows import engine
from mush.flows.engine import Options
from mush.workspace import git
from test_flows import Agents, gate_on, feature_done, runtime
from test_team_build import LGTM, ROLES, finder_judge

BUG = ("CHECK: CHANGES 1\n\n## Findings\n\n### [BREAK] feature.txt:1 · the bug\nImpact: it breaks.\n"
       "Evidence: feature.txt:1 · bad\nFix: fix it.\n")


def make(tmp_path: Path, extra: str = "") -> ws.Workspace:
    remote = make_remote(tmp_path / "remotes" / "app.git",
                         {"README.md": "hi\n", "mush.toml": config_text(MODELS, by_role(ROLES), extra)})
    git(tmp_path, "clone", "--quiet", str(remote), str(tmp_path / "app"))
    ws.init(tmp_path / "app", [])
    return ws.load(tmp_path / "app")


def free(*turns):
    """The free agent: turn n writes turns[n-1] = (path, text, reply) into the trail."""
    def work(agent, request, n):
        path, text, reply = turns[min(n, len(turns)) - 1]
        if path:
            (request.trail / path).parent.mkdir(parents=True, exist_ok=True)
            (request.trail / path).write_text(text, encoding="utf-8")
        return reply
    return work


DONE = "DONE\n\n## Changes\n\n- feature.txt\n\n## Lesson\n\nNone\n"


def test_done_runs_the_gate_and_the_review_and_ends_with_the_change(tmp_path):
    space = make(tmp_path)
    agents = Agents(free=free(("feature.txt", "done", DONE)), check=LGTM)
    gate = gate_on(feature_done)
    run = engine.start(runtime(space, agents, gate=gate), "do", "write done into feature.txt", Options(yes=True))
    assert run.data["status"] == "done", run.data["reason"]
    done = next(t for t in run.data["triggers"] if t["event"] == "agent.done")
    assert [(t["flow"], t["status"]) for t in done["triggers"]] == [("debts-on-done", "done"), ("gate-on-done", "done"), ("proof-on-done", "done"), ("review-on-done", "done")]
    assert run.data["free"]["turns"][0]["head"] == "DONE" and run.data["nodes"]["work"]["result"]["gate_status"] == "passed"
    assert agents.calls[0][2].session["cli"] in ("claude", "codex")


def test_a_failed_gate_goes_back_to_the_agent_and_it_fixes_it(tmp_path):
    space = make(tmp_path)
    agents = Agents(free=free(("feature.txt", "wrong", DONE), ("feature.txt", "done", DONE)), check=LGTM)
    run = engine.start(runtime(space, agents, gate=gate_on(feature_done)), "do", "write done into feature.txt", Options(yes=True))
    assert run.data["status"] == "done", run.data["reason"]
    prompts = [r.prompt for role, _, r in agents.calls if role == "free"]
    assert len(prompts) == 2 and "The gate-on-done check failed (1 of 2)" in prompts[1] and "feature.txt is 'wrong'" in prompts[1]


def test_review_findings_go_back_and_docs_only_skip_the_gate_and_the_review(tmp_path):
    space = make(tmp_path)
    agents = Agents(free=free(("feature.txt", "done", DONE), ("feature.txt", "done ", DONE)),
                    check=lambda a, r, n: BUG if n == 1 else LGTM, **{"check-judge": finder_judge()})
    run = engine.start(runtime(space, agents, gate=gate_on(lambda f: (True, "ok"))), "do", "write done", Options(yes=True, council=False))
    assert run.data["status"] == "done", run.data["reason"]
    prompts = [r.prompt for role, _, r in agents.calls if role == "free"]
    assert "The review-on-done check failed" in prompts[1] and "the bug" in prompts[1]

    docs = make(tmp_path / "docs")
    gate = gate_on(feature_done)
    agents = Agents(free=free(("docs/guide.md", "how to", DONE)))
    run = engine.start(runtime(docs, agents, gate=gate), "do", "write the guide", Options(yes=True))
    assert run.data["status"] == "done", run.data["reason"]
    done = next(t for t in run.data["triggers"] if t["event"] == "agent.done")
    assert [t["why"] for t in done["triggers"]] == ["every open debt and issue is answered", "only docs changed: no gate", "the task has no goal and no \"Done when\"", "only docs changed: no review"]


def test_review_on_done_can_be_turned_off(tmp_path):
    space = make(tmp_path, '[triggers]\noff = ["review-on-done"]\n')
    agents = Agents(free=free(("feature.txt", "done", DONE)))
    run = engine.start(runtime(space, agents, gate=gate_on(feature_done)), "do", "write done", Options(yes=True))
    assert run.data["status"] == "done", run.data["reason"]
    assert "check" not in agents.roles()


def test_ask_waits_for_the_person_and_an_answer_goes_back(tmp_path):
    space = make(tmp_path)
    agents = Agents(free=free((None, "", "ASK: which file?"), ("feature.txt", "done", DONE)), check=LGTM)
    run = engine.start(runtime(space, agents, gate=gate_on(feature_done)), "do", "write done", Options(yes=True))
    assert run.data["status"] == "waiting" and "the agent asks: which file?" in run.data["reason"]
    run = engine.start(runtime(space, agents, gate=gate_on(feature_done), replies=["feature.txt"]), "do", "write done",
                       Options(yes=True))
    assert run.data["status"] == "done", run.data["reason"]
    last = [r.prompt for role, _, r in agents.calls if role == "free"][-1]
    assert "## The person's answers" in last and "Q: which file?\nA: feature.txt" in last   # a new session


def test_the_answer_reaches_the_next_session_when_the_turn_after_it_fails(tmp_path):
    """Seen in the flows eval (U1, 2026-12-21): the person answered, the next turn failed, and the stronger model
    started a new session without the answer, so it asked again and guessed. Each answer stays in every new session."""
    space = make(tmp_path)
    agents = Agents(free=free((None, "", "ASK: which file?"), ("feature.txt", "done", DONE)), check=LGTM)
    free_calls = []

    def call(agent, request):
        if request.session is not None:
            free_calls.append(agent)
            if len(free_calls) == 2:   # the turn that gets the answer fails
                return Reply(agent, "", "", None, 0, 1.0, [], "exit code 2: error: unexpected argument")
        return agents(agent, request)
    run = engine.start(runtime(space, call, gate=gate_on(feature_done), replies=["feature.txt"]), "do", "write done",
                       Options(yes=True))
    assert run.data["status"] == "done", run.data["reason"]
    assert len(set(free_calls)) == 2   # the stronger model took over
    last = [r.prompt for role, _, r in agents.calls if role == "free"][-1]
    assert "## The person's answers" in last and "Q: which file?\nA: feature.txt" in last
    assert "Another agent worked on this task and got stuck" in last


def test_stuck_goes_to_a_stronger_model_with_a_handoff(tmp_path):
    space = make(tmp_path)
    agents = Agents(free=free((None, "", "STUCK: the API is unclear"), ("feature.txt", "done", DONE)), check=LGTM)
    run = engine.start(runtime(space, agents, gate=gate_on(feature_done)), "do", "write done", Options(yes=True))
    assert run.data["status"] == "done", run.data["reason"]
    used = [a for role, a, _ in agents.calls if role == "free"]
    assert len(set(used)) == 2
    assert any("stuck: the API is unclear" in s for s in run.data["switches"])
    assert "Another agent worked on this task and got stuck" in [r.prompt for role, _, r in agents.calls if role == "free"][1]


def test_the_session_is_resumed_between_turns_with_the_same_cli(tmp_path):
    space = make(tmp_path)
    seen = []
    work = free(("feature.txt", "wrong", DONE), ("feature.txt", "done", DONE))
    scripted = Agents(check=LGTM)

    def call(agent, request):
        if request.session is None:
            return scripted(agent, request)
        seen.append((dict(request.session), request.prompt))
        text = work(agent, request, len(seen))
        return Reply(agent, text, "", Usage(1, 1, 1), 1, 0.1, [], session="s-1")
    run = engine.start(runtime(space, call, gate=gate_on(feature_done)), "do", "write done", Options(yes=True))
    assert run.data["status"] == "done", run.data["reason"]
    (first, whole), (second, news) = seen
    assert first["resume"] is False and whole.startswith("# Free agent")
    assert second["id"] == "s-1" and second["resume"] is True
    assert news.startswith("mush ran its checks after your DONE. The gate-on-done check failed")


def test_the_cli_commands_and_the_container_mount_for_a_session():
    claude = agents_module.command("claude", "m", Access.WRITE, None, [], session="abc")
    assert claude[:2] == ["sh", "-c"] and 'ln -s /run/mush/session "$HOME/.claude/projects"' in claude[2]
    assert claude[3] == "claude" and "--session-id" in claude and "abc" in claude and "--no-session-persistence" not in claude
    assert "--resume" in agents_module.command("claude", "m", Access.WRITE, None, [], session="abc", resume=True)
    codex = agents_module.command("codex", "m", Access.WRITE, "http://x/v1", [], session="t1", resume=True)
    assert codex[3:7] == ["codex", "exec", "resume", "t1"]
    # the whole codex home is kept (its thread list is in SQLite), never the login (eval, 2026-12-21)
    assert 'cp -a /run/mush/session/. "$HOME/.codex"/' in codex[2] and "auth.json|" in codex[2]
    assert codex[2].endswith("exit $rc")
    first = agents_module.command("codex", "m", Access.WRITE, "http://x/v1", [], kept=True)   # a new session: no id yet
    assert "resume" not in first and 'cp -a /run/mush/session/. "$HOME/.codex"/' in first[2]
    assert "--color" not in codex and "--json" in codex   # `codex exec resume` has no --color (eval, 2026-12-21)
    assert "--color" in agents_module.command("codex", "m", Access.WRITE, "http://x/v1", [], session="t1")
    plain = agents_module.command("claude", "m", Access.WRITE, None, [])
    assert plain[0] == "claude" and "--no-session-persistence" in plain


NO_GOAL = "[hooks.goal-on-start]\noff = true\n"   # these tests are about later questions
LESSON = "DONE\n\n## Changes\n\n- feature.txt\n\n## Lesson\n\n- Read check.py before you write.\n"


def test_lessons_need_the_persons_yes(tmp_path):
    from mush import napkin
    space = make(tmp_path, NO_GOAL)
    agents = Agents(free=free(("feature.txt", "done", LESSON)), check=LGTM)
    run = engine.start(runtime(space, agents, gate=gate_on(feature_done), answers=[None, True]), "do", "write done", Options())
    assert run.data["status"] == "done", run.data["reason"]
    assert run.data["proposed_lessons"] == ["Read check.py before you write."]
    assert not any("check.py" in x.text for x in napkin.load(space))
    record = next(t for t in run.data["triggers"] if t["event"] == "memory.change")
    assert record["triggers"][0]["flow"] == "yes-on-memory" and "nobody to ask" in record["triggers"][0]["why"]

    other = make(tmp_path / "yes")
    run = engine.start(runtime(other, Agents(free=free(("feature.txt", "done", LESSON)), check=LGTM),
                               gate=gate_on(feature_done)), "do", "write done", Options(yes=True))
    assert any("Read check.py before you write." in x.text for x in napkin.load(other))


def test_issues_are_saved_debts_need_a_yes_and_fixes_close_at_the_end(tmp_path):
    """plans/core.md, B: the run gets a task; `## Issue` is saved on its own, `## Debt` after the yes, `## Fixes`
    closes the named items when the run ends done."""
    from mush import debts, tasks
    space = make(tmp_path)
    tasks.new(space, "earlier work")
    old = debts.add(space, "debt", debts.Item("No paging"), "T001")
    reply = ("DONE\n\n## Changes\n\n- feature.txt\n\n## Lesson\n\nNone\n\n## Issue\n\n- The report test is flaky -- files: "
             "tests/report.py\n\n## Debt\n\n- No CSV escaping -- fix when: a customer exports commas\n\n## Fixes\n\n- " + old + "\n")
    agents = Agents(free=free(("feature.txt", "done", reply)), check=LGTM)
    run = engine.start(runtime(space, agents, gate=gate_on(feature_done)), "do", "write done into feature.txt",
                       Options(yes=True))
    assert run.data["status"] == "done", run.data["reason"]
    task_id = run.data["task_id"]
    assert task_id == "T002" and run.data["issues"] == ["T002-I1"] and run.data["debts"] == ["T002-D1"]
    assert debts.load(space, "T002-D1").get("fix_when") == "a customer exports commas"
    assert debts.load(space, "T002-I1").get("files") == ["tests/report.py"]
    assert debts.load(space, old).get("fixed_by") == "T002" and debts.load(space, old).get("status") == "retired"
    assert tasks.get(space, "T002").get("debts") == ["T002-D1"]


def test_each_answer_of_the_person_is_counted_and_the_task_log_keeps_it(tmp_path):
    """plans/core.md, C: talks with the person per task."""
    from mush import tasklog
    space = make(tmp_path, NO_GOAL)
    agents = Agents(free=free(("feature.txt", "done", DONE)), check=LGTM)
    run = engine.start(runtime(space, agents, gate=gate_on(feature_done), answers=[True]), "do", "write done", Options())
    assert run.data["status"] == "done", run.data["reason"]
    assert run.data["person"] == 1 and run.data["person_asks"][0]["kind"] == "confirm"
    line = tasklog.read(space, run.data["task_id"])[0]
    assert line["person"] == 1 and line["status"] == "done" and line["steps"]["work"]["calls"] == 2   # the agent and the review


def test_an_open_debt_reaches_the_agent_and_must_be_answered(tmp_path):
    """plans/core.md, D: the debt of an earlier task is in the agent's prompt; a DONE that does not name it goes back
    (debts-on-done); naming it in `## Fixes` closes it when the run ends."""
    from mush import debts, tasks
    space = make(tmp_path)
    tasks.new(space, "earlier work on the feature file")
    debts.add(space, "debt", debts.Item("The feature file has no header", ["feature.txt"]), "T001")
    fixed = DONE + "\n## Fixes\n\n- T001-D1\n"
    agents = Agents(free=free(("feature.txt", "done", DONE), ("feature.txt", "done", fixed)), check=LGTM)
    run = engine.start(runtime(space, agents, gate=gate_on(feature_done)), "do", "write done into the feature file",
                       Options(yes=True))
    assert run.data["status"] == "done", run.data["reason"]
    prompts = [r.prompt for role, _, r in agents.calls if role == "free"]
    assert "T001-D1 (debt): The feature file has no header" in prompts[0]
    assert "These are not named: T001-D1" in prompts[1]
    assert run.data["known_before"].startswith("Known before the start: 1 open debt(s)")
    assert debts.load(space, "T001-D1").get("fixed_by") == run.data["task_id"]
    assert (run.folder / "context" / "work-free.md").is_file()

    off = make(tmp_path / "off", '[hooks.debts-on-done]\noff = true\n')
    tasks.new(off, "earlier work on the feature file")
    debts.add(off, "debt", debts.Item("The feature file has no header", ["feature.txt"]), "T001")
    run = engine.start(runtime(off, Agents(free=free(("feature.txt", "done", DONE)), check=LGTM), gate=gate_on(feature_done)),
                       "do", "write done into the feature file", Options(yes=True))
    assert run.data["status"] == "done" and len([c for c in run.data["calls"] if c.get("role") == "free"]) == 1


# --- intake and the stuck detector (plans/flows.md step 2) ---------------------------------------------------------

def test_intake_asks_the_first_turn_to_check_the_task_and_to_write_a_done_when(tmp_path):
    space = make(tmp_path)
    reply = DONE.replace("## Changes", "## Done when\n\n- feature.txt holds done\n\n## Changes")
    agents = Agents(free=free(("feature.txt", "done", reply)), check=LGTM)
    run = engine.start(runtime(space, agents, gate=gate_on(feature_done)), "do", "write done into feature.txt",
                       Options(yes=True))
    assert run.data["status"] == "done", run.data["reason"]
    first = [r.prompt for role, _, r in agents.calls if role == "free"][0]
    assert engine.INTAKE in first and engine.NO_DONE_WHEN in first
    assert run.data["done_when"] == "- feature.txt holds done"
    assert "Done when (written by the agent at the start): - feature.txt holds done" in run.data["task"]


def test_intake_can_be_turned_off_and_a_task_with_done_when_gets_no_request(tmp_path):
    space = make(tmp_path, '[triggers]\noff = ["intake"]\n')
    agents = Agents(free=free(("feature.txt", "done", DONE)), check=LGTM)
    engine.start(runtime(space, agents, gate=gate_on(feature_done)), "do", "write done into feature.txt",
                 Options(yes=True))
    assert engine.INTAKE not in [r.prompt for role, _, r in agents.calls if role == "free"][0]

    on = make(tmp_path / "on")
    agents = Agents(free=free(("feature.txt", "done", DONE)), check=LGTM)
    engine.start(runtime(on, agents, gate=gate_on(feature_done)), "do",
                 "write done into feature.txt\n\nDone when: feature.txt holds done", Options(yes=True))
    first = [r.prompt for role, _, r in agents.calls if role == "free"][0]
    assert engine.INTAKE in first and engine.NO_DONE_WHEN not in first


def test_the_person_gets_the_whole_question_and_more_than_three_go_back(tmp_path):
    space = make(tmp_path)
    many = "ASK: I need:\n1. the index?\n2. the fields?\n3. the dates?\n4. the owner?\n\n## Changes\n\n- None\n"
    two = "ASK: I need:\n1. the index? (recommended: docs)\n2. the fields? (recommended: body)\n\n## Changes\n\n- None\n"
    asked = []
    agents = Agents(free=free((None, None, many), (None, None, two), ("feature.txt", "done", DONE)), check=LGTM)
    run = engine.start(runtime(space, agents, gate=gate_on(feature_done), replies=["docs and body"], asked=asked),
                       "do", "write done into feature.txt", Options(yes=True))
    assert run.data["status"] == "done", run.data["reason"]
    assert asked == ["I need:\n1. the index? (recommended: docs)\n2. the fields? (recommended: body)"]
    prompts_ = [r.prompt for role, _, r in agents.calls if role == "free"]
    assert "at most 3 questions" in prompts_[1] and "docs and body" in prompts_[2]


def test_question_count_and_ping_pong():
    assert engine.question_count("which index?") == 1
    assert engine.question_count("I need:\n- the collections\n- the fields\n- the dates\n- the owner") == 4
    three = ("Can you confirm the scope?\n\n1. What does WP1 contain?\n   Recommended: these parts.\n   - a\n   - b\n"
             "   - c\n   - d\n2. What does pinned mean?\n   Recommended: ==.\n3. A pyproject?\n   Recommended: no.")
    assert engine.question_count(three) == 3   # the indented list is part of question 1 (eval U1, 2026-12-21)
    assert engine.question_count("which index? and which fields?") == 2
    assert engine.ping_pong(["a", "b", "a", "b", "a", "b"])
    assert not engine.ping_pong(["a", "b", "a", "b", "a"])
    assert not engine.ping_pong(["a", "b", "c", "b", "a", "b"])
    assert not engine.ping_pong(["a"] * 6)


def test_a_trail_that_switches_between_two_states_climbs_the_ladder(tmp_path):
    space = make(tmp_path)
    flip = lambda n: ("feature.txt", "a" if n % 2 else "b", DONE)
    agents = Agents(free=lambda agent, request, n: free(flip(n))(agent, request, 1), check=LGTM)
    gate = gate_on(lambda folder: (False, "never"))
    run = engine.start(runtime(space, agents, gate=gate), "do", "write done into feature.txt",
                       Options(yes=True, council=False))
    stuck = [e for t in run.data["triggers"] if t["event"] == "agent.stuck" for e in [t]]
    assert stuck, run.data["reason"]


def test_rung_of_the_repair_ladder():
    assert [engine.rung(k, 2) for k in range(6)] == ["same model", "same model", "stronger model", "stronger model",
                                                      "premise check", "person"]


def test_free_mode_climbs_stronger_then_premise_then_the_person(tmp_path):
    space = make(tmp_path)
    agents = Agents(free=lambda agent, request, n: free(("feature.txt", f"wrong {n}", DONE))(agent, request, 1),
                    check=LGTM)
    run = engine.start(runtime(space, agents, gate=gate_on(feature_done)), "do", "write done into feature.txt",
                       Options(yes=True))
    assert run.data["status"] == "waiting" and "The person decides" in run.data["reason"]
    prompts_ = [r.prompt for role, _, r in agents.calls if role == "free"]
    assert len(prompts_) == 5   # 2 tries, 2 tries on a stronger model, 1 premise check
    assert "Another agent worked on this task" in prompts_[2]   # a new session with the full brief and a handoff
    assert engine.PREMISE in prompts_[4] and engine.PREMISE not in prompts_[3]
    assert len(run.data.get("switches", [])) == 1


def test_a_broken_login_goes_to_another_subscription_not_up_the_ladder(tmp_path):
    """A subscription that is down (a revoked login, a usage limit) is not a stuck agent: a stronger model of it fails
    the same way (seen in the flows eval, 2026-12-21). The next writer of another subscription continues."""
    from test_fallback import failing
    space = make(tmp_path)
    agents = Agents(free=free(("feature.txt", "done", DONE)), check=LGTM)
    first = []

    def call(agent, request):
        if request.session is not None and not first:
            first.append(agent)
            return failing(agents, {("free", agent): "Failed to authenticate: OAuth token revoked."})(agent, request)
        return agents(agent, request)
    run = engine.start(runtime(space, call, gate=gate_on(feature_done)), "do", "write done", Options(yes=True))
    assert run.data["status"] == "done", run.data["reason"]
    writers = [a for role, a, _ in agents.calls if role == "free"]
    cli = lambda name: space.config.models[name.split("/")[0]]["cli"]
    assert len(writers) == 2 and cli(writers[1]) != cli(writers[0])   # another subscription, not <model>/escalate
    assert not any("premise" in e.get("text", "") for e in run.data.get("events", []))
    assert any("OAuth token revoked" in s or "login" in s for s in run.data["switches"])
    assert "subscription stopped" in [r.prompt for role, _, r in agents.calls if role == "free"][1]


def test_a_broken_login_with_no_other_subscription_waits_for_the_person(tmp_path):
    from test_fallback import failing
    space = make(tmp_path)
    agents = Agents(free=free(("feature.txt", "done", DONE)), check=LGTM)
    down = {("free", name): "Failed to authenticate: OAuth token revoked." for name in space.config.models}
    run = engine.start(runtime(space, failing(agents, down), gate=gate_on(feature_done)), "do", "write done",
                       Options(yes=True))
    assert run.data["status"] == "waiting" and "No other subscription may write now" in run.data["reason"]
