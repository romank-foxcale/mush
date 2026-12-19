"""Events and triggers (mush.triggers, plans/triggers.md steps 1 and 2): every run records its events in order, a
flow with `on = [<event>]` runs when an event matches its `match` tests, a failed trigger on agent.done fails the
attempt, and a trigger run never starts another trigger."""

from __future__ import annotations

from pathlib import Path

import pytest

from conftest import make_remote
from helpers import MODELS, by_role, config_text
from mush import triggers
from mush import workspace as ws
from mush.config import validate
from mush.flows import engine, runs
from mush.flows.engine import Options
from mush.workspace import git
from test_flows import runtime
from test_team_build import ROLES, team


def flow_toml(name: str, on: list[str], match: str = "", outcome: str = "") -> str:
    end = f', outcome = "{outcome}"' if outcome else ""
    return (f'[flows.{name}]\nnodes = [\n  {{ id = "start", start = true, on = {on!r}'.replace("'", '"')
            + (f", match = {{ {match} }}" if match else "") + ' },\n'
            f'  {{ id = "end", end = true{end} }},\n]\nedges = [{{ from = "start", to = "end" }}]\n')


def make(tmp_path: Path, extra: str) -> ws.Workspace:
    text = config_text(MODELS, by_role(ROLES), extra)
    remote = make_remote(tmp_path / "remotes" / "app.git", {"README.md": "hi\n", "mush.toml": text})
    git(tmp_path, "clone", "--quiet", str(remote), str(tmp_path / "app"))
    ws.init(tmp_path / "app", [])
    return ws.load(tmp_path / "app")


def test_match_tests_and_why():
    context = {"flow": "build", "areas": ["db"], "files": ["src/a.py", "docs/x.md"], "model": "claude", "try": 2}
    assert triggers.matches({"files": "src/*", "area": ["db", "fe"], "try": 2}, context) == (
        True, "files src/a.py; area db; try 2 >= 2")
    assert triggers.matches({"files": "lib/*"}, context) == (False, "no changed file matches lib/*")
    assert triggers.matches({"flow": "fix"}, context) == (False, "flow build is not fix")
    assert triggers.matches({}, context) == (True, "no match tests")


def test_an_event_start_node_is_checked():
    good = {"models": MODELS, "flows": {"t": {"nodes": [{"id": "start", "start": True, "on": ["agent.done"], "match": {"files": "src/**"}},
                                                        {"id": "end", "end": True}], "edges": [{"from": "start", "to": "end"}]}}}
    assert [e for e in validate(good) if "flows.t" in e] == []
    bad = {"models": MODELS, "flows": {"t": {"nodes": [{"id": "start", "start": True, "on": ["agent.finished"], "match": {"x": 1}},
                                                       {"id": "end", "end": True}], "edges": [{"from": "start", "to": "end"}]}}}
    errors = " ".join(validate(bad))
    assert "unknown event 'agent.finished'" in errors and "match.x: unknown test" in errors
    legacy = {"models": MODELS, "flows": {"t": {"nodes": [{"id": "start", "start": True, "match": {"flow": "x"}},
                                                          {"id": "end", "end": True}], "edges": [{"from": "start", "to": "end"}]}}}
    assert any("'match' is only for an event trigger" in e for e in validate(legacy))


def test_a_build_records_its_events_and_runs_a_matching_trigger(tmp_path):
    space = make(tmp_path, flow_toml("on-done", ["agent.done"], 'files = "*.txt"') + "\n"
                 + flow_toml("on-docs", ["agent.done"], 'files = "docs/**"'))
    run = engine.start(runtime(space, team()), "build", "add the feature", Options(yes=True))
    assert run.data["status"] == "done", run.data["reason"]
    events = [t["event"] for t in run.data["triggers"]]
    assert events[0] == "task.start" and events[-1] == "run.end"
    assert events.index("agent.done") < events.index("gate.pass")
    done = next(t for t in run.data["triggers"] if t["event"] == "agent.done")
    by_flow = {t["flow"]: t for t in done["triggers"]}
    assert by_flow["on-done"]["status"] == "done" and by_flow["on-done"]["why"] == "files feature.txt"
    assert by_flow["on-docs"]["status"] == "skipped" and "no changed file matches docs/**" in by_flow["on-docs"]["why"]
    sub = runs.load(space, by_flow["on-done"]["run"])
    assert sub.data["trigger_of"] == run.id and sub.data["event"]["event"] == "agent.done"
    assert all(not t["triggers"] for t in sub.data.get("triggers", []))   # a trigger run starts no trigger
    steps = (run.folder / "events.jsonl").read_text(encoding="utf-8")
    assert "on-done runs on agent.done: files feature.txt" in steps and "on-docs not run" in steps


def test_a_failed_trigger_on_agent_done_fails_the_attempt(tmp_path):
    space = make(tmp_path, flow_toml("veto", ["agent.done"], outcome="failed"))
    run = engine.start(runtime(space, team()), "build", "add the feature", Options(yes=True))
    assert run.data["status"] == "failed"
    attempts = run.data["attempts"]["write"]
    assert attempts[0]["gate"].startswith("the veto trigger failed on agent.done")


def test_a_trigger_on_task_start_can_stop_the_run_and_an_event_flow_is_not_started_by_hand(tmp_path):
    space = make(tmp_path, flow_toml("gatekeeper", ["task.start"], outcome="failed"))
    run = engine.start(runtime(space, team()), "build", "add the feature", Options(yes=True))
    assert run.data["status"] == "stopped" and "the gatekeeper trigger failed on task.start" in run.data["reason"]
    with pytest.raises(engine.FlowError, match="runs on the events task.start"):
        engine.start(runtime(space, team()), "gatekeeper", "x", Options(yes=True))


def test_a_routine_starts_only_by_the_person_or_a_timer(tmp_path):
    from mush.flows import poll
    space = make(tmp_path, flow_toml("nippo", ["routine.manual", "routine.timer"]) + "\n"
                 + flow_toml("handmade", ["routine.manual"]))
    rt = runtime(space, team())
    run = poll.routine(rt, "nippo", "routine.manual", "today, please")
    assert run.data["status"] == "done", run.data["reason"]
    assert run.data["task"] == "today, please" and run.data["event"]["event"] == "routine.manual"
    assert run.data["nodes"]["start"]["result"]["text"].startswith("routine.manual: today, please")
    timed = poll.poll(rt, "nippo")
    assert len(timed) == 1 and timed[0].data["event"]["event"] == "routine.timer"
    assert timed[0].data["task"].startswith("routine nippo (routine.timer, ")
    with pytest.raises(engine.FlowError, match="no hook starts it on routine.timer"):
        poll.poll(rt, "handmade")
    with pytest.raises(engine.FlowError, match="is not a routine for routine.manual"):
        poll.routine(rt, "build", "routine.manual", "")
    with pytest.raises(engine.FlowError, match="runs on the events"):
        engine.start(rt, "nippo", "x", Options(yes=True))


def test_a_connect_node_reads_a_configured_slack_source(tmp_path, monkeypatch):
    from mush import sources
    from mush.flows import connections
    space = make(tmp_path, '[sources.team]\nvia = "a"\nkind = "slack"\nchannels = ["#team"]\n')
    seen = {}

    def collect(workspace, call, name, spec, me):
        seen["name"] = name
        return sources.Collected(name, [sources.Item("1", "deploy done", "https://slack/1", "slack", "open")])
    monkeypatch.setattr(sources, "collect", collect)

    class Flow:
        config, ws, rt = space.config, space, runtime(space, team())
    out = connections.slack_read(Flow, {"id": "read", "target": "team"})
    assert seen["name"] == "team" and out["items"][0]["title"] == "deploy done"
    assert out["text"] == "- deploy done (https://slack/1)"


def test_before_push_runs_the_triggers_of_the_run_that_made_the_trail(tmp_path):
    space = make(tmp_path, flow_toml("no-push", ["before.push"], 'flow = "build"', outcome="failed"))
    rt = runtime(space, team())
    run = engine.start(rt, "build", "add the feature", Options(yes=True))
    assert run.data["status"] == "done", run.data["reason"]
    failed = triggers.before_push(rt, run.data["trail"], {"text": "push it"})
    assert failed and failed["flow"] == "no-push"
    record = runs.load(space, run.id).data["triggers"][-1]
    assert record["event"] == "before.push" and record["triggers"][0]["status"] != "done"
    assert triggers.before_push(rt, "a-trail-nobody-made", {"text": "x"}) is None


def test_since_last_run_gives_only_new_items(tmp_path, monkeypatch):
    from mush import sources
    from mush.flows import poll
    flow = ('[flows.digest-team]\nnodes = [\n  { id = "start", start = true, on = ["routine.manual"] },\n'
            '  { id = "read", connect = "slack", access = "read", read = ["channel"], target = "team", since = "last run" },\n'
            '  { id = "end", end = true },\n]\nedges = [{ from = "start", to = "read" }, { from = "read", to = "end" }]\n')
    space = make(tmp_path, '[sources.team]\nvia = "a"\nkind = "slack"\nchannels = ["#team"]\n\n' + flow)
    items = [sources.Item("1", "deploy done", "https://slack/1", "slack", "open")]
    monkeypatch.setattr(sources, "collect", lambda w, c, name, spec, me: sources.Collected(name, list(items)))
    rt = runtime(space, team())
    first = poll.routine(rt, "digest-team", "routine.manual", "")
    assert first.data["status"] == "done", first.data["reason"]
    assert first.data["nodes"]["read"]["result"]["text"] == "- deploy done (https://slack/1)"
    items.append(sources.Item("2", "new bug", "https://slack/2", "slack", "open"))
    second = poll.routine(rt, "digest-team", "routine.manual", "")
    result = second.data["nodes"]["read"]["result"]
    assert [i["id"] for i in result["items"]] == ["2"] and result["seen_before"] == 1
    third = poll.routine(rt, "digest-team", "routine.manual", "")
    assert third.data["nodes"]["read"]["result"]["text"] == "Nothing new since the last run."


def test_a_routine_posts_to_slack_only_after_the_persons_yes(tmp_path):
    from mush.agents import Access, Reply
    from mush.flows import poll
    flow = ('[flows.nippo]\nnodes = [\n  { id = "start", start = true, on = ["routine.manual"] },\n'
            '  { id = "post", connect = "slack", access = "write", write = ["message"], channels = ["#nippo"] },\n'
            '  { id = "end", end = true },\n]\nedges = [{ from = "start", to = "post" }, { from = "post", to = "end" }]\n')
    space = make(tmp_path, '[sources.team]\nvia = "a"\nkind = "slack"\nchannels = ["#team"]\n\n' + flow)
    posted = []

    def call(agent, request):
        assert request.access is Access.COLLECT and request.allowed_tools == [
            "mcp__claude_ai_Slack__slack_search_channels", "mcp__claude_ai_Slack__slack_send_message"]
        posted.append(request.prompt)
        return Reply(agent, '{"link": "https://slack/msg/1"}', "", None, 1, 0.1, [])
    run = poll.routine(runtime(space, call, answers=[True]), "nippo", "routine.manual", "Today: shipped the gate.")
    assert run.data["status"] == "done", run.data["reason"]
    assert run.data["nodes"]["post"]["result"]["links"] == {"#nippo": "https://slack/msg/1"}
    assert '"#nippo"' in posted[0] and "Today: shipped the gate." in posted[0]
    stopped = poll.routine(runtime(space, call, answers=[False]), "nippo", "routine.manual", "x")
    assert stopped.data["status"] == "stopped" and len(posted) == 1
    waiting = poll.routine(runtime(space, call), "nippo", "routine.manual", "y", Options(yes=True))
    assert waiting.data["status"] == "waiting" and len(posted) == 1   # --yes is never the yes to post
