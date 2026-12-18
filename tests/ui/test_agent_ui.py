"""Tests for the setup UI: the TOML text edits, the checks and the JSON API."""

from __future__ import annotations

import copy
import http.client
import json
import shutil
import threading
import tomllib
from pathlib import Path

import pytest

HERE = Path(__file__).parent
from tests.ui import support as server

MOCK = (HERE / "mock_mush.toml").read_bytes().decode("utf-8")


def lines(text: str) -> list[str]:
    return text.splitlines(keepends=True)


def changed(old: str, new: str) -> list[tuple[str, str]]:
    """The (old, new) pairs of the lines that differ; both texts must have the same number of lines."""
    a, b = lines(old), lines(new)
    assert len(a) == len(b)
    return [(x, y) for x, y in zip(a, b) if x != y]


def payload(sec: str, name: str, text: str = MOCK, **change) -> dict:
    """The payload of the form for an item as it is now, with some changes to its spec."""
    parsed = server.parse_text(text)
    body = {"spec": copy.deepcopy(parsed.data[sec][name] if sec != "style" else parsed.data["style"]),
            "comment": parsed.blocks[sec][name if sec != "style" else ""].comment, "new_name": name}
    for key, value in change.items():
        (body if key == "new_name" else body["spec"])[key] = value
    return body


def edit(sec: str, name: str, text: str = MOCK, **change):
    return server.run_op(text, sec, "edit", name, payload(sec, name, text, **change), HERE)


def add(sec: str, name: str, new_spec: dict, text: str = MOCK, comment: str = ""):
    return server.run_op(text, sec, "add", name, {"name": name, "spec": new_spec, "comment": comment}, HERE)


@pytest.fixture
def toml_file(tmp_path: Path) -> Path:
    path = tmp_path / "mush.toml"
    shutil.copyfile(HERE / "mock_mush.toml", path)
    shutil.copytree(HERE / "roles", tmp_path / "roles")
    return path


# --- the mock and the round trip ----------------------------------------------------------------------------
def test_mock_is_valid_and_has_the_four_sections():
    parsed = server.parse_text(MOCK)
    assert parsed.problem is None and "\r" not in MOCK
    assert {"claude", "gpt-headroom", "sonnet", "cursor"} <= set(parsed.data["models"])
    assert "roles" not in parsed.data and "planner" in parsed.data["agents"] and "reviewer" in parsed.data["agents"]
    assert set(parsed.data["style"]) == {"to_agents", "to_user"} and list(parsed.data["flows"]) == ["build"]
    assert server.check(parsed.data) == []


def test_round_trip_with_no_change_is_byte_identical(toml_file):
    parsed = server.parse_text(MOCK)
    for sec in server.SECTIONS:
        for name in parsed.blocks[sec]:
            result = edit(sec, name)
            assert result.ok, result.errors
            assert result.text == MOCK
    assert edit("style", "").text == MOCK
    before = toml_file.read_bytes()
    status, body = server.apply(toml_file, "agents", "edit", "writer", payload("agents", "writer"), dry=False)
    assert status == 200 and body["ok"] and toml_file.read_bytes() == before
    assert not toml_file.with_name("mush.toml.bak").exists()  # nothing changed: no backup


# --- models -------------------------------------------------------------------------------------------------
def test_model_edit_changes_only_its_block_and_keeps_comments():
    result = edit("models", "gpt-headroom", escalate={"effort": "max"})
    assert result.ok, result.errors
    assert changed(MOCK, result.text) == [('escalate = { effort = "xhigh" }\n', 'escalate = { effort = "max" }\n')]
    result = edit("models", "claude", effort="high")  # the trailing comment keeps its column
    assert 'escalate = { effort = "max" }'.ljust(37) + "# a stuck step" in result.text


def test_model_rename_updates_the_agents_that_name_it():
    result = edit("models", "gpt-headroom", new_name="codex-main")
    assert result.ok, result.errors
    pairs = changed(MOCK, result.text)
    assert pairs[0] == ("[models.gpt-headroom]\n", "[models.codex-main]\n")
    assert len(pairs) == 3  # the header and the two nodes
    after = server.parse_text(result.text).data
    assert after["flows"]["build"]["nodes"][5]["model"] == ["codex-main", "codex-main", "cursor"]
    assert after["flows"]["build"]["nodes"][1]["model"] == "codex-main" and server.check(after) == []


def test_model_delete_is_refused_while_an_agent_names_it(toml_file):
    before = toml_file.read_bytes()
    status, body = server.apply(toml_file, "models", "delete", "gpt-headroom", {}, dry=False)
    assert status == 409 and body["used_by"] == {"agents": [], "flows": ["build"]}
    assert "flows: build" in body["errors"][0]["message"] and toml_file.read_bytes() == before


def test_model_checks_still_apply():
    assert not add("models", "x", {"cli": "claude"}).ok
    assert not add("models", "x", {"cli": "claude", "model": "m", "effort": "minimal"}).ok
    assert add("models", "x", {"cli": "claude", "model": "m", "fallback": [{"cli": "codex", "model": "g"}]}).ok


def test_model_timeout_is_saved_and_checked():
    result = add("models", "x", {"cli": "claude", "model": "m", "timeout": 1800})
    assert result.ok and tomllib.loads(result.text)["models"]["x"]["timeout"] == 1800
    assert not add("models", "x", {"cli": "claude", "model": "m", "timeout": 0}).ok


def test_gate_timeout_survives_ui_edit():
    from mush.ui.gates import clean_gate, gate_body, gate_view_targets
    targets, errors = clean_gate({"targets": [{"target": "linux", "env": "none", "timeout": 120, "check": ["pytest"]}]})
    assert not errors
    saved = gate_body(targets[0], True)
    assert saved["timeout"] == 120
    assert gate_view_targets(saved)[0]["timeout"] == 120


def test_a_new_model_goes_after_the_last_model_block():
    result = add("models", "glm", {"api": "openai", "model": "glm-5", "key_env": "GLM_API_KEY"}, comment="text only")
    assert result.ok, result.errors
    old, new = lines(MOCK), lines(result.text)
    at = old.index("[agents.planner]".ljust(37) + "# writes the build plan; never the writer\n")
    block = ["[models.glm]".ljust(37) + "# text only\n",  # the comment uses the column of the other headers
             'api     = "openai"\n', 'model   = "glm-5"\n', 'key_env = "GLM_API_KEY"\n']
    assert new == old[:at - 1] + ["\n", *block] + old[at - 1:]  # after the last model block, before [agents.planner]


def test_the_first_block_of_a_section_goes_before_repos():
    text = '[defaults]\nx = 1\n\n[repos]\napp = { url = "u" }\n'
    result = add("models", "a", {"cli": "claude", "model": "m"}, text)
    assert result.ok and result.text == '[defaults]\nx = 1\n\n[models.a]\ncli   = "claude"\nmodel = "m"\n\n[repos]\napp = { url = "u" }\n'
    appended = add("models", "a", {"cli": "claude", "model": "m"}, "[defaults]\nx = 1")
    assert appended.ok and appended.text == '[defaults]\nx = 1\n\n[models.a]\ncli   = "claude"\nmodel = "m"\n'


# --- agents -------------------------------------------------------------------------------------------------
def test_a_write_agent_needs_claude_or_codex_models():
    bad = edit("agents", "writer", model="cursor")
    assert not bad.ok and bad.status == 422
    assert any("cannot write" in e["message"] and e["field"] == "model" for e in bad.errors)
    assert not edit("agents", "writer", model=["claude", "gpt-headroom"]).ok
    assert edit("agents", "writer", model="winner").ok
    assert not edit("agents", "debugger", model=["claude", "cursor"]).ok
    assert edit("agents", "planner", model="cursor").ok  # a read agent may use cursor


def test_agent_delete_is_refused_when_a_flow_node_names_it(toml_file):
    before = toml_file.read_bytes()
    status, body = server.apply(toml_file, "agents", "delete", "writer", {}, dry=False)
    assert status == 409 and body["used_by"] == {"flows": ["build"]} and "flows: build" in body["errors"][0]["message"]
    assert toml_file.read_bytes() == before
    status, body = server.apply(toml_file, "agents", "delete", "debugger", {}, dry=False)
    assert status == 200 and "[agents.debugger]" not in toml_file.read_text()


def test_agent_rename_updates_the_flow_nodes():
    result = edit("agents", "writer", new_name="coder")
    assert result.ok, result.errors
    pairs = changed(MOCK, result.text)
    assert len(pairs) == 2 and pairs[0][1].startswith("[agents.coder]")
    assert pairs[1] == ('  { id = "write", agent = "writer", model = "claude", gate = true, x = 660, y = 140 },\n',
                        '  { id = "write", agent = "coder", model = "claude", gate = true, x = 660, y = 140 },\n')


def test_agent_keys_are_written_in_order_and_checked():
    result = add("agents", "sec", {"model": ["gpt-headroom", "claude"], "prompt": "builtin:review", "skills": ["lean-code"],
                                   "output": "SEVERITY:", "tools": "read", "style": "user"})
    assert result.ok, result.errors
    assert server.block_text(result.text, "agents", "sec") == (
        '[agents.sec]\nmodel  = ["gpt-headroom", "claude"]\nprompt = "builtin:review"\nskills = ["lean-code"]\n'
        'output = "SEVERITY:"\ntools  = "read"\nstyle  = "user"\n')
    for bad in ({"model": "nobody", "prompt": "builtin:planner"}, {"model": "gpt-headroom", "prompt": "builtin:nope"},
                {"model": "gpt-headroom", "prompt": "builtin:planner", "skills": ["nope"]},
                {"model": "gpt-headroom", "prompt": "builtin:planner", "tools": "run"},
                {"model": "gpt-headroom", "prompt": "builtin:planner", "style": "x"}):
        assert not add("agents", "bad", bad).ok, bad


def test_a_prompt_path_outside_the_folder_is_refused(tmp_path):
    base = {"model": "gpt-headroom", "tools": "read"}
    for path in ("../x.md", "/etc/x.md", "C:/x.md", "~/x.md", "roles/../../x.md"):
        assert not add("agents", "p", {**base, "prompt": path}, MOCK).ok, path
    assert not add("agents", "p", {**base, "prompt": "roles/p.md"}).ok  # the prompt must exist
    for rel in ("../x.md", "/tmp/x.md"):  # a file to write must also be inside the folder
        result = server.run_op(MOCK, "agents", "add", "p", {"name": "p", "spec": {**base, "prompt": rel}, "files": {rel: "x"}}, tmp_path)
        assert not result.ok and not result.writes
    unrelated = server.run_op(MOCK, "agents", "add", "p", {"name": "p", "spec": {**base, "prompt": "roles/p.md"},
                                                          "files": {"other.md": "x"}}, tmp_path)
    assert not unrelated.ok  # only the file of the agent itself
    assert server.prompt_info("../x.md", tmp_path)["error"] and server.prompt_info("builtin:../x", tmp_path)["text"] == ""


def test_save_an_agent_with_its_custom_prompt_file(toml_file):
    spec_ = {"model": "claude", "prompt": "roles/mine.md", "tools": "write"}
    status, body = server.apply(toml_file, "agents", "add", "mine", {"name": "mine", "spec": spec_, "files": {"roles/mine.md": "Hi\r\nthere\n"}}, dry=True)
    assert status == 200 and not (toml_file.parent / "roles" / "mine.md").exists()  # a dry run writes nothing
    status, body = server.apply(toml_file, "agents", "add", "mine", {"name": "mine", "spec": spec_, "files": {"roles/mine.md": "Hi\r\nthere\n"}}, dry=False)
    assert status == 200 and (toml_file.parent / "roles" / "mine.md").read_bytes() == b"Hi\nthere\n"
    assert server.prompt_info("roles/mine.md", toml_file.parent) == {"kind": "file", "text": "Hi\nthere\n", "editable": True, "exists": True}
    builtin = server.prompt_info("builtin:planner", toml_file.parent)
    assert builtin["kind"] == "builtin" and builtin["text"] and not builtin["editable"]


# --- style --------------------------------------------------------------------------------------------------
def test_style_save_changes_only_the_style_block(toml_file):
    before = toml_file.read_text()
    status, body = server.apply(toml_file, "style", "edit", "", {"spec": {"to_agents": "none", "to_user": "styles/me.md"},
                                                                 "files": {"styles/me.md": "Short.\n"}}, dry=False)
    assert status == 200, body
    pairs = changed(before, toml_file.read_text())
    assert pairs == [('to_agents = "plain"'.ljust(37) + "# agent-to-agent messages\n", 'to_agents = "none"'.ljust(37) + "# agent-to-agent messages\n"),
                     ('to_user   = "~/.agents/style.md"'.ljust(37) + "# what the person reads\n",
                      'to_user   = "styles/me.md"'.ljust(37) + "# what the person reads\n")]
    assert (toml_file.parent / "styles" / "me.md").read_text() == "Short.\n"
    info = server.state(toml_file)["style"]["info"]
    assert info["to_user"]["editable"] and info["to_user"]["text"] == "Short.\n" and info["to_agents"]["kind"] == "none"


def test_style_values_are_checked():
    ok = {"to_agents": "plain", "to_user": "https://example.com/style.md"}
    assert edit("style", "", **ok).ok
    for bad in ({"to_user": "../style.md"}, {"to_user": "http://example.com/s.md"}, {"extra": "x"}):
        assert not edit("style", "", **bad).ok, bad
    assert server.style_info("plain", HERE)["text"] and not server.style_info("plain", HERE)["editable"]
    assert server.style_info("https://example.com/s.md", HERE) == {"kind": "url", "text": None, "editable": False}


# --- flows --------------------------------------------------------------------------------------------------
def flow_errors(**change):
    result = edit("flows", "build", **change)
    return [e["message"] for e in result.errors]


def test_flow_checks():
    flow = copy.deepcopy(server.parse_text(MOCK).data["flows"]["build"])
    nodes, edges = flow["nodes"], flow["edges"]
    assert any("does not exist" in m for m in flow_errors(edges=edges + [{"from": "end", "to": "nowhere"}]))
    assert any("one yes arrow and exactly one no arrow" in m for m in flow_errors(edges=[e for e in edges if e.get("when") != "no"]))
    assert any("exactly one Start" in m for m in flow_errors(nodes=nodes + [{"id": "second", "start": True}]))
    assert any("no agent 'ghost'" in m for m in flow_errors(nodes=[{**n, "agent": "ghost"} if n["id"] == "plan" else n for n in nodes]))
    assert any("used twice" in m for m in flow_errors(nodes=nodes + [dict(nodes[0])]))
    assert any("loop" in m for m in flow_errors(nodes=[{**n, "loop": 101} if n["id"] == "review" else n for n in nodes]))
    assert any("exactly one of" in m for m in flow_errors(nodes=[{**n, "end": True} if n["id"] == "plan" else n for n in nodes]))


def test_flow_save_changes_only_its_block(toml_file):
    before = toml_file.read_text()
    new = payload("flows", "build")
    new["spec"]["nodes"][1]["x"] = 60
    new["spec"]["nodes"][4]["loop"] = 2
    status, body = server.apply(toml_file, "flows", "edit", "build", new, dry=False)
    assert status == 200, body
    pairs = changed(before, toml_file.read_text())
    assert pairs == [('  { id = "plan", agent = "planner", model = "gpt-headroom", x = 80, y = 120 },\n', '  { id = "plan", agent = "planner", model = "gpt-headroom", x = 60, y = 120 },\n'),
                     ('  { id = "write", agent = "writer", model = "claude", gate = true, x = 660, y = 140 },\n',
                      '  { id = "write", agent = "writer", model = "claude", gate = true, loop = 2, x = 660, y = 140 },\n')]
    added = server.run_op(before, "flows", "add", "fix", {"name": "fix", "spec": {
        "nodes": [{"id": "a", "start": True, "x": 40, "y": 40}, {"id": "end", "end": True, "x": 240, "y": 40}],
        "edges": [{"from": "a", "to": "end"}]}, "comment": "fix flow"})
    assert added.ok, added.errors
    head = before.split("[skills]")[0] + "[flows.fix] # fix flow\nnodes = [\n"
    assert added.text.startswith(head + '  { id = "a", start = true, x = 40, y = 40 },')
    assert server.parse_text(added.text).blocks["flows"].keys() == {"build", "fix"}


def test_a_real_flows_table_is_never_touched():
    text = MOCK + "\n[flows]\nbuild2 = { council = true }\n"
    parsed = server.parse_text(text)
    assert parsed.problem is None and edit("flows", "build", text).text == text  # the inline table is not a flow
    other = text.replace("[flows]\n", "[flows.pr]\nmax_rounds = 3\n").replace("build2 = { council = true }\n", "")
    assert server.run_op(other, "flows", "edit", "pr", {"spec": {"nodes": [], "edges": []}}).status == 404


# --- files, the old shape, the API --------------------------------------------------------------------------
def test_the_old_shape_gives_a_clear_error():
    old = '[agents]\nclaude = { cli = "claude", model = "m" }\n\n[roles]\nwrite = "claude"\n'
    assert "mush migrate" in server.parse_text(old).problem
    assert "mush migrate" in server.parse_text("[roles]\nwrite = 1\n").problem
    result = server.run_op(old, "models", "add", "x", {"name": "x", "spec": {"cli": "claude", "model": "m"}})
    assert not result.ok and result.status == 422


def test_crlf_and_bom_are_kept(tmp_path):
    path = tmp_path / "mush.toml"
    original = server.BOM + MOCK.replace("\n", "\r\n").encode()
    path.write_bytes(original)
    status, body = server.apply(path, "models", "edit", "claude", payload("models", "claude", effort="high"), dry=False)
    assert status == 200 and body["ok"], body
    after = path.read_bytes()
    assert after.startswith(server.BOM) and b"\n" not in after.replace(b"\r\n", b"")
    status, _ = server.apply(path, "agents", "add", "neo", {"name": "neo", "spec": {"model": "gpt-headroom", "prompt": "builtin:judge"}}, dry=False)
    assert status == 200 and b"\n" not in path.read_bytes().replace(b"\r\n", b"")
    assert path.with_name("mush.toml.bak").read_bytes().startswith(server.BOM)


def test_an_old_problem_does_not_block_other_edits_but_a_new_one_does(toml_file):
    text = MOCK.replace('prompt = "builtin:judge"', 'prompt = "builtin:nope"')
    assert server.check(server.parse_text(text).data)  # the file is already wrong
    assert edit("models", "gpt-headroom", text, effort="high").ok
    before = toml_file.read_bytes()
    status, body = server.apply(toml_file, "models", "edit", "claude", payload("models", "claude", cli="cursor"), dry=False)
    assert status == 422 and toml_file.read_bytes() == before  # the writer would use a cursor model


@pytest.fixture
def live(toml_file):
    httpd = server.make_server(toml_file, 0)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    port = httpd.server_address[1]

    def call(method: str, path: str, body: dict | None = None, headers: dict | None = None):
        conn = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
        head = {"Content-Type": "application/json"} if body is not None else {}
        conn.request(method, path, json.dumps(body) if body is not None else None, {**head, **(headers or {})})
        response = conn.getresponse()
        raw = response.read()
        conn.close()
        return response.status, (json.loads(raw) if response.getheader("Content-Type", "").startswith("application/json") else raw)

    yield call, toml_file
    httpd.shutdown()
    httpd.server_close()


def test_api_state_and_writes(live):
    call, path = live
    status, state = call("GET", "/api/state")
    assert status == 200 and state["path"] == str(path) and state["project"]
    assert [t for t in ("models", "agents", "flows") if state[t]] == ["models", "agents", "flows"]
    assert "builtin:planner" in state["prompts"] and "lean-code" in state["skills"] and state["style"]["info"]["to_agents"]["kind"] == "plain"
    status, page = call("GET", "/")
    assert status == 200 and b'id="tabs"' in page and all(f'data-tab="{t}"'.encode() in page for t in ("models", "agents", "prompts", "flow"))
    assert b'id="sec-style"' in page
    assert call("GET", "/api/version")[1]["version"]
    assert call("GET", "/api/prompt?path=builtin:planner")[1]["kind"] == "builtin"
    new = {"name": "neo", "spec": {"model": ["gpt-headroom", "cursor"], "prompt": "builtin:review", "tools": "read"}, "base": state["base"]}
    status, body = call("POST", "/api/agents?dry=1", new)
    assert status == 200 and body["dry"] and "[agents.neo]" in body["preview"] and "neo" not in path.read_text()
    status, body = call("POST", "/api/agents", new)
    assert status == 200 and any(a["name"] == "neo" for a in body["state"]["agents"])
    base = body['state']['base']
    assert call("DELETE", "/api/agents/writer", {'base': base})[0] == 409
    assert call("DELETE", "/api/agents/neo", {'base': base})[0] == 200 and path.read_text() == MOCK
    base = server.digest(path.read_bytes())
    assert call("PUT", "/api/style", {"spec": {"to_agents": "none"}, 'base': base})[0] == 200
    base = server.digest(path.read_bytes())
    assert call("PUT", "/api/flows/none", {"spec": {"nodes": []}, 'base': base})[0] == 404


def test_state_gives_the_jobs_of_each_skill_and_warns_of_an_api_step_with_no_job(live):
    call, path = live
    status, state = call("GET", "/api/state")
    review = next(k for k in state["skill_items"] if k["ref"] == "review")
    assert [j["ref"] for j in review["jobs"]] == ["review#break", "review#pr", "review#recheck", "review#reuse",
                                                 "review#security", "review#task"]
    assert all(j["when"] for j in review["jobs"]) and next(k for k in state["skill_items"] if k["ref"] == "lean-code")["jobs"] == []
    assert not [w for w in state["warnings"] if w["field"] == "jobs"]
    text = path.read_text(encoding="utf-8").replace('[models.claude]', '[models.api]\napi = "anthropic"\nmodel = "m"\n\n[models.claude]', 1)
    text = text.replace('jobs = ["critique", ""], merge = "all"', 'merge = "all"').replace(
        'model = ["claude", "cursor"], merge', 'model = ["api", "cursor"], merge')
    path.write_text(text, encoding="utf-8")
    warned = [w for w in call("GET", "/api/state")[1]["warnings"] if w["field"] == "jobs"]
    assert [w["message"] for w in warned] == ["node 'critique' runs on an api model, which cannot open a job file, and "
                                              "names no job; pick one of plan#critique, plan#interview, plan#risks, "
                                              "plan#steps"]


def test_an_agent_with_jobs_is_refused_with_the_new_place():
    result = add("agents", "old", {"prompt": "builtin:planner", "jobs": {"a": "text"}})
    assert not result.ok and "'jobs' is not an agent key any more" in result.errors[0]["message"]


def test_api_refuses_foreign_requests(live):
    call, _ = live
    assert call("GET", "/api/state", headers={"Host": "evil.example"})[0] == 403
    assert call("GET", "/api/state", headers={"Origin": "https://evil.example"})[0] == 403
    assert call("POST", "/api/agents", {"name": "x"}, headers={"Content-Type": "text/plain"})[0] == 415
    assert call("GET", "/nothing")[0] == 404


def test_global_skills_read_two_roots_and_the_first_hides_the_second(tmp_path, monkeypatch):
    agents_root, claude_root = tmp_path / "agents", tmp_path / "claude"
    for root, names in ((agents_root, ["news", "only-a"]), (claude_root, ["news", "only-c"])):
        for name in names:
            (root / name).mkdir(parents=True)
            (root / name / "SKILL.md").write_text(f"---\nname: {name}\ndescription: from {root.name}\n---\n", encoding="utf-8")
    monkeypatch.setenv("MUSH_GLOBAL_SKILLS", f"{agents_root}{server.os.pathsep}{claude_root}")
    (a_label, _), (c_label, _) = server.global_skills_roots()
    items = {(i["root"], i["name"]): i for i in server.skill_list(tmp_path) if i["source"] == "global"}
    assert len(items) == 4 and items[(a_label, "news")]["hidden_by"] == ""
    assert items[(c_label, "news")]["hidden_by"] == a_label
    assert items[(c_label, "only-c")]["hidden_by"] == ""
    folder, _ = server.skill_dir("global:news", tmp_path)  # the reference resolves in the first root
    assert folder == agents_root / "news"
    folder, _ = server.skill_dir("global:only-c", tmp_path)
    assert folder == claude_root / "only-c"
    monkeypatch.setenv("MUSH_GLOBAL_SKILLS", str(agents_root))  # one root: no sub-group by root
    assert {i["root"] for i in server.skill_list(tmp_path) if i["source"] == "global"} == {""}


def test_api_base_is_the_hash_of_the_file_only(live):
    call, path = live
    base = call("GET", "/api/state")[1]["base"]
    assert call("GET", "/api/base")[1] == {"ok": True, "base": base}
    path.write_text(path.read_text(encoding="utf-8") + "\n# changed outside the page\n", encoding="utf-8")
    assert call("GET", "/api/base")[1]["base"] == call("GET", "/api/state")[1]["base"] != base


def test_storage_page_reports_sizes_and_saves_rules_into_the_file(live):
    call, toml_file = live
    status, body = call("GET", "/api/storage")
    assert status == 200 and body["ok"] and {i["id"] for i in body["items"]} >= {"runs", "steps", "notes", "clones"}
    assert body["plan"] == [] and "total" in body
    base = call("GET", "/api/base")[1]["base"]
    status, body = call("PUT", "/api/storage/runs?dry=1", {"rules": {"keep_days": 30, "archive": False}, "base": base})
    assert status == 200 and "+[storage.runs]" in body["diff"] and "[storage.runs]" not in toml_file.read_text(encoding="utf-8")
    status, body = call("PUT", "/api/storage/runs", {"rules": {"keep_days": 30, "archive": False}, "base": base})
    assert status == 200 and "keep_days = 30" in toml_file.read_text(encoding="utf-8")
    base = call("GET", "/api/base")[1]["base"]
    status, body = call("PUT", "/api/storage/runs", {"rules": {"keep_days": 0}, "base": base})
    assert status == 422 and "a whole number" in body["errors"][0]["message"]
    status, body = call("PUT", "/api/storage/clones", {"rules": {"keep_days": 3}, "base": base})
    assert status == 404
