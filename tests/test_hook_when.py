"""Hooks as When -> Does (plans/hooks-ui.md, step 1): `[hooks.<name>]` holds `on` and `match`, and runs a command
(`run`) or a flow (`flow`). Built-in hooks take only `off`. `mush migrate` moves the old When keys into hooks."""

from __future__ import annotations

import tomllib

import pytest

from helpers import MODELS
from mush import hooks, migrate, triggers
from mush.config import validate
from mush.flows import engine, nodes, poll
from mush.flows.engine import Options
from test_graph_engine import line, runtime, space

FLOW = {"nodes": [{"id": "start", "start": True}, {"id": "end", "end": True}], "edges": [{"from": "start", "to": "end"}]}


def errors(hooks_table, flows=None):
    return [e for e in validate({"models": MODELS, "flows": flows or {"sec": FLOW}, "hooks": hooks_table}) if "hooks." in e]


def test_a_hook_runs_a_command_or_a_flow_never_both():
    assert errors({"a": {"run": "echo", "on": ["run.end"], "match": {"flow": "build"}},
                   "b": {"flow": "sec", "on": ["agent.done"], "match": {"files": "auth/*"}},
                   "c": {"run": "ruff format ."}}) == []
    found = " ".join(errors({"a": {"run": "echo", "flow": "sec", "on": ["run.end"]},
                             "b": {"flow": "nope", "on": ["run.end"]},
                             "c": {"flow": "sec"},
                             "d": {"run": "echo", "on": ["routine.manual"]},
                             "e": {"run": "echo", "remind_every": 5, "on": ["run.end"]},
                             "f": {"flow": "sec", "on": ["agent.finished"]}}))
    assert "run (a command) or flow (a flow), not both" in found
    assert "flow 'nope' is not a flow" in found
    assert "a flow hook needs on" in found
    assert "a routine is a flow hook" in found
    assert "remind_every needs on = [\"run.wait\"]" in found
    assert "unknown event 'agent.finished'" in found


def test_a_built_in_hook_takes_only_off_and_two_never_turn_off():
    assert errors({"review-on-done": {"off": True}, "yes-on-push": {"off": False}}) == []
    found = " ".join(errors({"gate-on-done": {"run": "echo"}, "yes-on-memory": {"off": True}}))
    assert "'gate-on-done' is a built-in hook: only `off` can be set" in found
    assert "'yes-on-memory' cannot be turned off" in found
    assert triggers.turned_off({"hooks": {"review-on-done": {"off": True}}}) == {"review-on-done"}


def test_hooks_for_lists_hooks_that_are_on_in_name_order_with_the_old_start_node_shape():
    data = {"hooks": {"z": {"run": "echo", "on": ["run.end"]}, "a": {"flow": "sec", "on": ["run.end"]},
                      "off": {"run": "echo", "on": ["run.end"], "off": True}, "gate-on-done": {"off": True}},
            "flows": {"old": {"nodes": [{"id": "start", "start": True, "on": ["run.end"]}, {"id": "end", "end": True}]}}}
    config = type("C", (), {"data": data})()
    assert [n for n, _ in triggers.hooks_for(config, "run.end")] == ["a", "old", "z"]
    assert triggers.hooks_for(config, "run.end")[1][1]["legacy"] is True


def test_a_command_hook_on_run_end_runs_with_its_match(tmp_path, monkeypatch):
    hook = '\n[hooks.notify]\nrun = "echo done"\non = ["run.end"]\nmatch = { flow = "plan" }\n'
    hook += '\n[hooks.other]\nrun = "echo other"\non = ["run.end"]\nmatch = { flow = "build" }\n'
    workspace = space(tmp_path, line({"id": "read", "agent": "reader"}), extra=hook)
    calls = []
    monkeypatch.setitem(nodes.NODES, "agent", lambda *a: {})
    monkeypatch.setattr(hooks, "run", lambda flow, names, **kw: (calls.append(names), (True, "ok"))[1])
    run = engine.start(runtime(workspace), "plan", "x", Options())
    assert run.data["status"] == "done"
    assert calls == [["notify"]]
    end = next(t for t in run.data["triggers"] if t["event"] == "run.end")
    by_hook = {t["hook"]: t for t in end["triggers"]}
    assert by_hook["notify"]["status"] == "done" and by_hook["notify"]["command"] is True
    assert by_hook["other"]["status"] == "skipped"


def test_a_run_wait_hook_with_remind_every_drives_the_reminder(tmp_path):
    hook = '\n[hooks.ping]\nrun = "echo"\non = ["run.wait"]\nremind_every = 3\nmatch = { flow = "plan" }\n'
    workspace = space(tmp_path, line(), extra=hook)
    run = engine.runs.new(workspace, "plan", "x", None, {"folder": str(tmp_path), "repos": {}})
    flow = engine.Flow(runtime(workspace), run, line(), Options())
    assert flow.reminder()[0] == 3


def test_a_routine_starts_by_its_hook_name_or_its_flow_name(tmp_path, monkeypatch):
    hook = '\n[hooks.nippo]\nflow = "plan"\non = ["routine.manual"]\n'
    workspace = space(tmp_path, line(), extra=hook)
    started = []
    monkeypatch.setattr(engine, "start", lambda rt, flow, task, opts, extra=None: started.append((flow, extra["hook"])))
    rt = runtime(workspace)
    poll.routine(rt, "nippo", "routine.manual", "")
    poll.routine(rt, "plan", "routine.manual", "")
    assert started == [("plan", "nippo"), ("plan", "nippo")]
    with pytest.raises(engine.FlowError, match="does not listen to routine.timer"):
        poll.routine(rt, "nippo", "routine.timer", "")


OLD = '''[hooks.ping]   # tell me
run = "echo wait"

[hooks.fmt]
run = "ruff format ."

[triggers]
off = ["review-on-done"]
docs = ["*.md"]

[flows.sec]   # security review
nodes = [
  { id = "start", start = true, on = ["agent.done"], match = { files = "auth/*" } },
  { id = "end", end = true },
]
edges = [
  { from = "start", to = "end" },
]

[flows.mine]
on_wait = { hook = "ping", remind_every = 15 }
on_end  = "fmt"
nodes = [
  { id = "start", start = true },
  { id = "end", end = true },
]
edges = [
  { from = "start", to = "end" },
]

[flows.yours]
on_wait = "ping"
nodes = [
  { id = "start", start = true },
  { id = "end", end = true },
]
edges = [
  { from = "start", to = "end" },
]
'''


def test_migrate_moves_the_when_into_hooks_and_keeps_comments():
    result = migrate.migrate_text(OLD)
    assert result.changed and result.backup == migrate.HOOKS_BACKUP
    data = tomllib.loads(result.text)
    assert data["hooks"]["sec"] == {"flow": "sec", "on": ["agent.done"], "match": {"files": "auth/*"}}
    assert data["hooks"]["ping"] == {"run": "echo wait", "on": ["run.wait"], "match": {"flow": ["mine", "yours"]},
                                     "remind_every": 15}
    assert data["hooks"]["fmt"] == {"run": "ruff format .", "on": ["run.end"], "match": {"flow": "mine"}}
    assert data["hooks"]["review-on-done"] == {"off": True}
    assert data["triggers"] == {"docs": ["*.md"]}
    assert "on_wait" not in data["flows"]["mine"] and "on" not in data["flows"]["sec"]["nodes"][0]
    assert "[hooks.ping]   # tell me" in result.text and "[flows.sec]   # security review" in result.text
    assert [e for e in validate({**data, "models": MODELS})] == []
    assert migrate.migrate_text(result.text).changed is False


def test_migrate_splits_a_hook_whose_events_have_different_flows():
    text = OLD.replace('on_end  = "fmt"', 'on_end  = "ping"')
    data = tomllib.loads(migrate.migrate_text(text).text)
    assert data["hooks"]["ping"]["on"] == ["run.wait"] and data["hooks"]["ping"]["match"] == {"flow": ["mine", "yours"]}
    assert data["hooks"]["ping-end"] == {"run": "echo wait", "on": ["run.end"], "match": {"flow": "mine"}}


OLD_AGENTS = '''[defaults]
base_url = "http://localhost:8787"   # the proxy

[models.claude]
cli   = "claude"
model = "opus"

[models.gpt]
cli   = "codex"
model = "gpt-6"

# the planner of the old shape
[agents.planner]
prompt = "builtin:planner"
skills = ["lean-code", "test"]
tools  = "read"
model  = "auto"

[agents.writer]
prompt = "builtin:write"
tools  = "write"
model  = "auto"

[agents.mine]
prompt = "roles/mine.md"
model  = "auto"

[agents.fixed]
prompt = "builtin:judge"
model  = "gpt"
'''


def test_migrate_removes_old_agent_blocks_and_adds_defaults_model_auto():
    result = migrate.migrate_text(OLD_AGENTS)
    assert result.changed and result.backup == migrate.AGENTS_BACKUP
    data = tomllib.loads(result.text)
    assert sorted(data["agents"]) == ["fixed", "mine"]
    assert data["defaults"] == {"base_url": "http://localhost:8787", "model": "auto"}
    assert "# the planner of the old shape" not in result.text and "# the proxy" in result.text
    notes = " ".join(result.notes)
    assert "removed the old agents (2): planner, writer" in notes
    assert "[agents.mine] stays: its prompt is a file of the workspace" in notes
    assert "[agents.fixed] stays: its model is 'gpt'" in notes
    assert migrate.migrate_text(result.text).changed is False


def test_defaults_model_auto_picks_by_the_role_class():
    from mush import config
    data = tomllib.loads(migrate.migrate_text(OLD_AGENTS).text)
    del data["agents"]
    cfg = config.Config(None, data)
    assert cfg.model_of("writer", role="write") in ("claude", "gpt")
    assert isinstance(cfg.model_of("thinker", role="critique"), list)   # a council
    assert config.validate({**data, "defaults": {"model": "nope"}})
