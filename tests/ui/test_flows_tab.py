"""The Flows tab (plans/flows.md, step 8): the flows and the hooks in one tab, in 3 groups (Work, Checks, Routines).
Every hook can be turned on, turned off and changed from the page, the built-in hooks included (except the ones that
cannot be turned off), and a flow that a hook runs cannot be deleted. Also the other UI cuts of step 8: the node
colors, the accounts and models on the Models tab, the risk settings on the Team tab and the review group of a run."""

from __future__ import annotations

import json
import re
import tomllib
from pathlib import Path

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
    assert names == ["task-on-run", "goal-on-start", "debts-on-done", "gate-on-done", "proof-on-done", "review-on-done", "yes-on-push", "ship-check", "yes-on-memory", "lessons-on-end"]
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


PAGE = (Path(__file__).parents[2] / "mush" / "ui" / "static" / "index.html").read_text(encoding="utf-8")


def section(tab):
    return re.search(rf'<section class="tab hidden" id="tab-{tab}">(.*?)</section>', PAGE, re.S)[1]


def test_hooks_live_in_the_flows_tab_and_old_links_land_there():
    assert 'data-tab="hooks"' not in PAGE and 'id="tab-hooks"' not in PAGE
    flow = section("flow")
    assert all(f'id="{i}"' in flow for i in ("h-add", "h-groups", "h-saved", "f-when", "f-legend"))
    assert all(f'"{g}"' in PAGE for g in ("Work", "Checks", "Routines"))
    tab_of = re.search(r"const TAB_OF = \{(.*?)\};", PAGE)[1]
    assert 'hooks: "flow"' in tab_of and 'accounts: "models"' in tab_of and 'usage: "models"' in tab_of
    assert '"Runs when: "' in PAGE and '"1 step: command"' in PAGE


def test_the_models_tab_has_the_accounts_their_limits_and_the_order_per_job():
    for gone in ("accounts", "usage"):
        assert f'data-tab="{gone}"' not in PAGE and f'id="tab-{gone}"' not in PAGE
    models = section("models")
    assert all(f'id="{i}"' in models for i in ("md-accts", "md-keys", "md-jobs", "md-det", "md-switch", "pv-add", "pv-refresh"))
    assert models.count("data-us-scope=") == 2 and 'draggable: "true"' in PAGE and "ArrowUp: -1" in PAGE   # drag, or the keys
    assert "fallback" not in models.lower() and "escalat" not in models.lower()
    assert 'id="mp-add"' in models and 'id="dlg"' not in PAGE   # the old model dialog is gone
    form = re.search(r'<dialog id="mpdlg".*?</dialog>', PAGE, re.S)[0]
    assert all(f'id="{i}"' in form for i in ("mp-login", "mp-key", "mp-model", "mp-name", "mp-base", "mp-save"))
    assert not re.search(r"fallback|escalat|effort", form, re.I)
    for gone in ("entryView", "addFallback", "syncEscalate", "openModel", "makeModelPicker"):
        assert gone not in PAGE


def test_the_add_model_form_saves_only_login_model_and_base_url_and_a_model_can_be_deleted(live):
    call, path = live
    status, state = call("GET", "/api/state")
    body = {"name": "haiku", "spec": {"cli": "claude", "model": "claude-haiku-5-5"}, "comment": "", "base": state["base"]}
    status, res = call("POST", "/api/models", body)
    assert status == 200 and res["ok"], res
    assert saved(path)["models"]["haiku"] == {"cli": "claude", "model": "claude-haiku-5-5"}
    body = {"name": "team", "spec": {"api": "anthropic", "model": "claude-sonnet-5-5", "key_env": "TEAM_KEY",
                                     "base_url": "http://localhost:8787"}, "comment": "", "base": res["state"]["base"]}
    status, res = call("POST", "/api/models", body)
    assert status == 200 and res["ok"], res
    assert saved(path)["models"]["team"] == body["spec"]
    status, res = call("DELETE", "/api/models/haiku?base=" + res["state"]["base"])
    assert status == 200 and "haiku" not in saved(path)["models"]
    status, res = call("DELETE", "/api/models/claude?base=" + res["state"]["base"])
    assert status == 409   # an agent or a flow step still names it


def test_where_a_step_runs_is_the_node_color_with_a_legend():
    assert "whereBadge" not in PAGE and "wbadge" not in PAGE
    assert all(f"svg .node.w-{c} .shape" in PAGE for c in ("docker", "host", "you", "both"))
    assert 'id="where-split"' in PAGE and "url(#where-split)" in PAGE
    assert 'class="nogate"' in PAGE or 'class: "nogate"' in PAGE
    legend = re.search(r'id="f-legend".*?</span>\s*</div>', PAGE, re.S)[0]
    assert all(w in legend for w in ("Docker", "Your machine or mush", "Waits for you", "No gate"))


def test_the_repo_help_block_is_gone():
    assert "What is a repo here?" not in PAGE


def test_state_gives_the_limits_of_the_checks_and_the_system_flows(live):
    from mush.flows.engine import ASK_MAX, NO_PROGRESS, PING_PONG
    call, path = live
    status, state = call("GET", "/api/state")
    assert state["limits"] == {"loop": 2, "premise": 1, "no_progress": NO_PROGRESS, "ping_pong": PING_PONG, "ask_max": ASK_MAX, "idle": 900, "most": 7200}
    assert "triage" in state["system_flows"] and "do" not in state["system_flows"]


def test_the_model_switch_writes_off_and_removes_it(live):
    call, path = live
    status, state = call("GET", "/api/state")
    model = next(m for m in state["models"] if m["name"] == "sonnet")
    body = {"name": "sonnet", "new_name": "sonnet", "spec": {**model["spec"], "off": True}, "comment": model["comment"], "base": state["base"]}
    status, res = call("PUT", "/api/models/sonnet", body)
    assert status == 200 and res["ok"], res
    assert saved(path)["models"]["sonnet"]["off"] is True
    assert saved(path)["models"]["sonnet"]["escalate"] == model["spec"]["escalate"]   # the rest is kept
    spec = dict(model["spec"])
    status, res = call("PUT", "/api/models/sonnet", {**body, "spec": spec, "base": res["state"]["base"]})
    assert status == 200 and "off" not in saved(path)["models"]["sonnet"]
    status, res = call("PUT", "/api/models/sonnet?dry=1", {**body, "spec": {**spec, "off": "yes"}, "base": res["state"]["base"]})
    assert status == 422


def test_the_team_tab_sets_risky_paths_and_the_second_reviewer(live):
    call, path = live
    assert 'id="risk-second"' in section("team") and 'id="risk-rows"' in section("team")
    status, state = call("GET", "/api/state")
    assert state["mushers"]["review_second"] == "risky"
    assert [a["name"] for a in state["mushers"]["areas"]] == ["app", "web"]
    body = {"areas": {"app": ["src/billing/**", " "]}, "second": "always", "base": state["base"]}
    status, res = call("PUT", "/api/workspace/risk", body)
    assert status == 200 and res["ok"], res
    data = saved(path)
    assert data["areas"]["app"] == {"repo": "app", "lead": "alex", "risky": ["src/billing/**"]}
    assert data["areas"]["web"] == {"repo": "web", "lead": "alex"} and data["review"] == {"second": "always"}
    area = next(a for a in res["state"]["mushers"]["areas"] if a["name"] == "app")
    assert area["risky"] == ["src/billing/**"] and res["state"]["mushers"]["review_second"] == "always"
    status, res = call("PUT", "/api/workspace/risk", {"areas": {"app": []}, "second": "risky", "base": res["state"]["base"]})
    assert status == 200 and res["ok"], res
    data = saved(path)
    assert data["areas"]["app"] == {"repo": "app", "lead": "alex"} and "review" not in data
    status, res = call("PUT", "/api/workspace/risk", {"areas": {"nope": ["x"]}, "base": res["state"]["base"]})
    assert status == 422 and "unknown area" in str(res["errors"])
    status, res = call("PUT", "/api/workspace/risk", {"second": "often", "base": server_base(path)})
    assert status == 422


def server_base(path):
    from tests.ui.support import digest
    return digest(path.read_bytes())


def test_the_run_view_gets_the_review_group(live):
    call, path = live
    folder = path.parent / ".mush" / "runs" / "r1"
    folder.mkdir(parents=True)
    (folder / "state.json").write_text(json.dumps({
        "id": "r1", "flow": "do", "task": "t", "status": "done", "started": "2026-12-20T10:00:00",
        "risk": {"group": "C", "why": ["a test was removed or weakened: tests/test_a.py"]},
        "reviews": [{"raw": 4, "kept": 1, "group": "C", "titles": ["x"]}]}), encoding="utf-8")
    status, body = call("GET", "/api/runs/r1")
    assert status == 200, body
    assert body["run"]["risk"] == {"group": "C", "why": ["a test was removed or weakened: tests/test_a.py"]}
    assert body["run"]["reviews"] == [{"raw": 4, "kept": 1, "group": "C"}]
    assert '"Review group: "' in PAGE
