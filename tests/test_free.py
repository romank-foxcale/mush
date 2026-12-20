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
from test_team_build import LGTM, ROLES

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
    assert [(t["flow"], t["status"]) for t in done["triggers"]] == [("gate-on-done", "done"), ("proof-on-done", "done"), ("review-on-done", "done")]
    assert run.data["free"]["turns"][0]["head"] == "DONE" and run.data["nodes"]["work"]["result"]["gate_status"] == "passed"
    assert agents.calls[0][2].session["cli"] in ("claude", "codex")


def test_a_failed_gate_goes_back_to_the_agent_and_it_fixes_it(tmp_path):
    space = make(tmp_path)
    agents = Agents(free=free(("feature.txt", "wrong", DONE), ("feature.txt", "done", DONE)), check=LGTM)
    run = engine.start(runtime(space, agents, gate=gate_on(feature_done)), "do", "write done into feature.txt", Options(yes=True))
    assert run.data["status"] == "done", run.data["reason"]
    prompts = [r.prompt for role, _, r in agents.calls if role == "free"]
    assert len(prompts) == 2 and "The gate-on-done check failed (1 of 3)" in prompts[1] and "feature.txt is 'wrong'" in prompts[1]


def test_review_findings_go_back_and_docs_only_skip_the_gate_and_the_review(tmp_path):
    space = make(tmp_path)
    agents = Agents(free=free(("feature.txt", "done", DONE), ("feature.txt", "done ", DONE)),
                    check=lambda a, r, n: BUG if n == 1 else LGTM, **{"check-judge": "VERDICT: CONFIRMED 1\n\n### F1 [BREAK] feature.txt:1 · the bug\nFix: fix it.\n"})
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
    assert [t["why"] for t in done["triggers"]] == ["only docs changed: no gate", "the run has no test goals", "only docs changed: no review"]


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
    assert "The person's answer to your question (which file?):" in last and "feature.txt" in last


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
    assert codex[3:7] == ["codex", "exec", "resume", "t1"] and '"$HOME/.codex/sessions"' in codex[2]
    plain = agents_module.command("claude", "m", Access.WRITE, None, [])
    assert plain[0] == "claude" and "--no-session-persistence" in plain


LESSON = "DONE\n\n## Changes\n\n- feature.txt\n\n## Lesson\n\n- Read check.py before you write.\n"


def test_lessons_need_the_persons_yes(tmp_path):
    from mush import napkin
    space = make(tmp_path)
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
