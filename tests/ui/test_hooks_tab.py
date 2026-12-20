"""The Hooks tab (plans/hooks-ui.md, step 2): every hook can be turned on, turned off and changed from the page, the
built-in hooks included (except the two that ask the person), and a flow that a hook runs cannot be deleted."""

from __future__ import annotations

import tomllib

from tests.ui.test_agent_ui import live, toml_file  # noqa: F401  (fixtures)

FLOW = '''
[flows.sec]
nodes = [
  { id = "start", start = true },
  { id = "end", end = true },
]
edges = [
  { from = "start", to = "end" },
]
'''


def saved(path):
    return tomllib.loads(path.read_text(encoding="utf-8"))


def test_built_in_hooks_turn_off_and_on_and_two_never_turn_off(live):
    call, path = live
    status, state = call("GET", "/api/state")
    names = [b["name"] for b in state["events"]["builtin"]]
    assert names == ["intake", "debts-on-done", "gate-on-done", "proof-on-done", "review-on-done", "yes-on-push", "ship-check", "yes-on-memory", "lessons-on-end"]
    status, body = call("POST", "/api/hooks", {"base": state["base"], "name": "review-on-done", "spec": {"off": True}})
    assert status == 200 and body["ok"], body
    assert saved(path)["hooks"]["review-on-done"] == {"off": True}
    status, body = call("DELETE", "/api/hooks/review-on-done?base=" + body["state"]["base"])
    assert status == 200 and "review-on-done" not in saved(path).get("hooks", {})
    status, body = call("POST", "/api/hooks", {"base": body["state"]["base"], "name": "yes-on-push", "spec": {"off": True}})
    assert status == 422 and "cannot be turned off" in str(body["errors"])


def test_a_flow_hook_with_when_saves_and_its_flow_cannot_be_deleted(live):
    call, path = live
    path.write_text(path.read_text(encoding="utf-8") + FLOW, encoding="utf-8")
    status, state = call("GET", "/api/state")
    spec = {"flow": "sec", "on": ["agent.done", "before.push"], "match": {"files": "auth/*, login/*", "try": "2"}}
    status, body = call("POST", "/api/hooks", {"base": state["base"], "name": "sec-review", "spec": spec})
    assert status == 200 and body["ok"], body
    assert saved(path)["hooks"]["sec-review"] == {"flow": "sec", "on": ["agent.done", "before.push"],
                                                  "match": {"files": ["auth/*", "login/*"], "try": 2}}
    status, body = call("DELETE", "/api/flows/sec?base=" + body["state"]["base"])
    assert status == 409 and body["used_by"] == {"hooks": ["sec-review"]}
    status, state = call("GET", "/api/state")
    spec = {**saved(path)["hooks"]["sec-review"], "off": True}
    status, body = call("PUT", "/api/hooks/sec-review", {"base": state["base"], "spec": spec})
    assert status == 200 and saved(path)["hooks"]["sec-review"]["off"] is True


def test_a_command_hook_with_a_reminder_and_the_errors_of_a_wrong_one(live):
    call, path = live
    status, state = call("GET", "/api/state")
    spec = {"run": "echo wait", "on": ["run.wait"], "remind_every": "15", "match": {"flow": "build"}}
    status, body = call("POST", "/api/hooks", {"base": state["base"], "name": "ping", "spec": spec})
    assert status == 200 and body["ok"], body
    assert saved(path)["hooks"]["ping"] == {"run": "echo wait", "on": ["run.wait"], "match": {"flow": "build"}, "remind_every": 15}
    bad = {"run": "echo", "on": ["routine.manual"]}
    status, body = call("POST", "/api/hooks?dry=1", {"base": body["state"]["base"], "name": "x", "spec": bad})
    assert status == 422 and "a routine is a flow hook" in str(body["errors"])


def test_run_now_refuses_a_hook_that_is_not_a_manual_routine(live):
    call, path = live
    status, state = call("GET", "/api/state")
    status, body = call("POST", "/api/providers/routine", {"base": state["base"], "name": "nope"})
    assert status == 404 and "not a routine" in str(body["errors"])
