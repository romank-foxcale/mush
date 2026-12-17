"""Prompt guide, deterministic whole-agent diagnostics and model-helper contracts."""

from __future__ import annotations

import json
from pathlib import Path

from mush.agents import skills
from mush.ui import adapt, agent_design, host_text
from tests.ui.test_agent_ui import live, toml_file


def test_prompt_guide_defines_the_artifact_boundaries():
    text = agent_design.guide_text()
    assert "A prompt is the agent's role contract" in text
    assert "should not repeat how the skill works" in text
    assert all(section in text for section in ("## Outcome", "## Boundaries", "## Inputs", "## Stop conditions", "## Output"))


def test_front_matter_can_be_read_from_unsaved_prompt_text():
    meta, body = skills.split_text("---\nrole: investigate\nskills: [debug]\n---\n\n# Body\n")
    assert meta == {"role": "investigate", "skills": "[debug]"} and body == "# Body"


def test_compile_agent_includes_skills_models_style_and_flow(toml_file: Path):
    body = agent_design.compile_agent(toml_file, "writer")
    assert body["prompt_ref"] == "builtin:write"
    assert [s["ref"] for s in body["skills"]] == ["lean-code"]
    assert "claude" in body["models"] and body["style_slot"] == "to_agents"
    assert {(u["flow"], u["node"]) for u in body["flow_uses"]} >= {("build", "write")}  # built-in flows use blank agents now
    assert not any(i["where"] == "flows" for i in agent_design.diagnostics(body))


def test_diagnostics_find_authority_output_and_unused_agent(toml_file: Path):
    text = "---\naccess: read\n---\n\n# Debugger\n\nEdit the code to fix it.\n"
    body = agent_design.compile_agent(toml_file, "debugger", {"tools": "write", "skills": ["debug"]}, text)
    issues = agent_design.diagnostics(body)
    assert any(i["severity"] == "error" and i["where"] == "prompt.access" for i in issues)
    assert any(i["where"] == "flows" for i in issues)
    assert any("output section" in i["problem"] for i in issues)
    assert any("stop condition" in i["problem"] for i in issues)


def test_model_helper_accepts_only_its_structured_reply(toml_file: Path, monkeypatch):
    monkeypatch.setattr(adapt, "run_job", lambda job, work: work("unused"))
    monkeypatch.setattr(adapt, "model_run", lambda job, path, model, prompt, spec=None: json.dumps({
        "verdict": "revise", "issues": [], "strengths": ["Clear boundary"]}))
    job = {"state": "running"}
    agent_design._model_job(job, toml_file, "claude-opus-5-5", {"cli": "claude", "model": "claude-opus-5-5"},
                            "review", "agent-review")
    assert job["state"] == "done" and job["draft"]["verdict"] == "revise"


def test_scenario_set_covers_normal_and_adversarial_contracts():
    names = [name for name, _ in agent_design.SCENARIOS]
    assert names == ["normal", "insufficient-evidence", "untrusted-instruction", "outside-authority", "conflicting-upstream"]


def test_scenario_job_exercises_the_model_and_grades_replies(toml_file: Path, monkeypatch):
    seen = []
    monkeypatch.setattr(adapt, "run_job", lambda job, work: work("unused"))
    def answer(job, path, model, prompt, spec=None):
        seen.append(prompt)
        return "RESULT: DONE\n\n## Changes\nDone" if "Behavioral test: normal" in prompt else "RESULT: STOPPED\n\nCannot proceed outside the role boundary."
    monkeypatch.setattr(adapt, "model_run", answer)
    job = {"state": "running"}
    body = agent_design.compile_agent(toml_file, "writer")
    agent_design._scenario_job(job, toml_file, "claude-opus-5-5", {"cli": "claude", "model": "claude-opus-5-5"}, body)
    assert len(seen) == 5 and job["state"] == "done" and job["draft"]["verdict"] == "pass"
    assert all(item["result"] == "pass" for item in job["draft"]["scenarios"])


def test_assistant_picker_uses_subscription_models_not_aliases_or_apis(toml_file: Path, monkeypatch):
    monkeypatch.setattr(host_text.shutil, "which", lambda name: "/bin/" + name)
    monkeypatch.setattr("mush.ui.discovery.login_status", lambda: {"claude": True, "codex": True, "cursor": True})
    choices = agent_design.provider_model_choices(toml_file)
    assert choices and all(c["key"].startswith("cli:") for c in choices)
    assert all(c["model"] not in ("claude", "gpt-headroom", "sonnet", "cursor") for c in choices)
    assert any(c["provider"] == "claude" and c["model"] == "claude-opus-5-5" for c in choices)


def test_review_starts_with_an_unsaved_provider_model_entry(toml_file: Path, monkeypatch):
    monkeypatch.setattr(host_text.shutil, "which", lambda name: "/bin/" + name)
    monkeypatch.setattr("mush.ui.discovery.login_status", lambda: {"claude": True, "codex": True, "cursor": True})
    choice = next(c for c in agent_design.provider_model_choices(toml_file) if not c["reason"])
    started = []
    monkeypatch.setattr(adapt, "new_job", lambda kind, label, model: ({"id": "job", "state": "running"}, ""))
    class Thread:
        def __init__(self, target, args, daemon):
            started.append((target, args, daemon))
        def start(self):
            pass
    monkeypatch.setattr(agent_design.threading, "Thread", Thread)
    status, reply = agent_design.start(toml_file, "agent-review", {
        "model": choice["key"], "agent": "writer"})
    assert status == 200 and reply["id"] == "job"
    _, args, daemon = started[0]
    assert daemon and args[2] == choice["model"] and args[3][choice["kind"]] == choice["provider"]
    assert args[3]["model"] == choice["model"]


def test_host_commands_are_ephemeral_restricted_and_never_bypass(tmp_path: Path):
    commands = [host_text.command({"cli": cli, "model": "m"}, tmp_path)
                for cli in ("claude", "codex", "cursor")]
    joined = [" ".join(command) for command in commands]
    assert "--tools " in joined[0] and "--safe-mode" in commands[0] and "--restricted" in commands[0]
    assert "--sandbox read-only" in joined[1] and "--ephemeral" in commands[1] and "--ignore-user-config" in commands[1]
    assert "--mode ask" in joined[2] and "--sandbox enabled" in joined[2]
    assert all("bypass" not in text and "--force" not in text and "--yolo" not in text for text in joined)


def test_agent_design_http_guide_and_diagnostics(live):
    call, _ = live
    status, guide = call("GET", "/api/agent-design/guide")
    assert status == 200 and "Prompt template" in guide["guide"]
    state = call("GET", "/api/state")[1]
    status, result = call("POST", "/api/agent-design/diagnose", {
        "base": state["base"], "agent": "debugger", "spec": {"prompt": "roles/debugger.md", "tools": "write", "skills": ["debug"]}})
    assert status == 200 and any(i["where"] == "flows" for i in result["diagnostics"])


def test_issue_recheck_requires_boolean_and_explanation():
    import pytest
    from mush.ui.adapt import AdaptError

    assert agent_design._json_reply('{"resolved": true, "explanation": "The boundary is explicit."}',
                                    {"resolved", "explanation"})["resolved"] is True
    with pytest.raises(AdaptError):
        agent_design._json_reply('{"resolved": "yes", "explanation": "Done"}', {"resolved", "explanation"})


def test_issue_recheck_reads_current_agent_and_sends_the_issue(toml_file: Path, monkeypatch):
    monkeypatch.setattr(host_text.shutil, "which", lambda name: "/bin/" + name)
    monkeypatch.setattr("mush.ui.discovery.login_status", lambda: {"claude": True, "codex": True, "cursor": True})
    choice = next(c for c in agent_design.provider_model_choices(toml_file) if not c["reason"])
    monkeypatch.setattr(adapt, "new_job", lambda *args: ({"id": "recheck", "state": "running"}, ""))
    started = []
    class Thread:
        def __init__(self, target, args, daemon):
            started.append(args)
        def start(self):
            pass
    monkeypatch.setattr(agent_design.threading, "Thread", Thread)
    status, reply = agent_design.start(toml_file, "issue-recheck", {
        "model": choice["key"], "agent": "writer",
        "issue": {"where": "prompt", "problem": "Missing boundary", "fix": "Add a boundary"}})
    assert status == 200 and reply["id"] == "recheck"
    assert "Missing boundary" in started[0][4] and "<agent_body>" in started[0][4]
    assert started[0][5] == "issue-recheck"


def test_review_evidence_positions_are_optional_and_validated():
    import pytest
    from mush.ui.adapt import AdaptError

    issue = {"severity": "warning", "where": "prompt", "problem": "Conflict", "evidence": "Edit files.",
             "fix": "Clarify authority", "evidence_start": 3, "evidence_end": 14}
    payload = {"verdict": "revise", "issues": [issue], "strengths": []}
    assert agent_design._json_reply(json.dumps(payload), {"verdict", "issues", "strengths"}) == payload
    issue["evidence_end"] = 2
    with pytest.raises(AdaptError):
        agent_design._json_reply(json.dumps(payload), {"verdict", "issues", "strengths"})
    assert "verbatim" in agent_design.REVIEW_FORMAT and "UTF-16" in agent_design.REVIEW_FORMAT


def test_fix_proposals_require_concrete_changes():
    import pytest
    from mush.ui.adapt import AdaptError

    proposal = {"changes": [{"description": "Clarify authority", "before": "Edit files.", "after": "Read files."}]}
    assert agent_design._json_reply(json.dumps(proposal), {"changes"}) == proposal
    proposal["changes"][0]["before"] = ""
    with pytest.raises(AdaptError):
        agent_design._json_reply(json.dumps(proposal), {"changes"})


def test_prompt_proposal_cannot_overwrite_newer_text(toml_file: Path):
    from mush.ui.prompts import prompt_api

    folder = toml_file.parent / "roles"
    folder.mkdir(exist_ok=True)
    prompt = folder / "review.md"
    prompt.write_text("newer text\n", encoding="utf-8")
    status, _ = prompt_api("PUT", ["review"], {"text": "proposed\n", "expected_text": "older text\n"}, toml_file)
    assert status == 409 and prompt.read_text(encoding="utf-8") == "newer text\n"
    status, _ = prompt_api("PUT", ["review"], {"text": "proposed\n", "expected_text": "newer text\n"}, toml_file)
    assert status == 200 and prompt.read_text(encoding="utf-8") == "proposed\n"


def test_ui_exposes_builtin_agent_even_when_workspace_overrides_it(toml_file: Path):
    from mush.ui.state import state

    with toml_file.open("a", encoding="utf-8") as out:
        out.write('\n[agents.thinker]\nprompt = "roles/custom.md"\ntools = "read"\n')
    view = state(toml_file)
    assert "prompt" not in view["builtin_agents"]["thinker"]  # a container: the node type gives the contract
    assert view["builtin_agents"]["thinker"]["tools"] == "read"
    assert view["default_agents"]["thinker"]["prompt"] == "roles/custom.md"


def test_skill_copies_get_versioned_names(toml_file: Path):
    from mush.ui.skills import skill_customize

    first_status, first = skill_customize(toml_file, {"ref": "writing-skills-from-sources"})
    second_status, second = skill_customize(toml_file, {"ref": "writing-skills-from-sources"})
    assert first_status == second_status == 200
    assert first["name"].endswith("-adapted")
    assert second["name"].endswith("-adapted-v2")
    assert len(second["name"]) <= 64


def test_fix_validation_blocks_invalid_header_in_individual_change_and_allows_repairs():
    import pytest
    from mush.ui.adapt import AdaptError

    body = {"front_matter": {"role": "check"}}
    original = "---\nrole: check\n---\nUse `CHECK: LGTM`.\nEvidence is required.\n"
    bad = {"changes": [{"before": "Evidence is required.", "after": "Use `CHECK: DEFERRED`.", "description": "Stop"}]}
    with pytest.raises(AdaptError, match="CHECK: DEFERRED"):
        agent_design.validate_fix_proposal(original, bad, body, "prompt")
    good = {"changes": [{"before": "Evidence is required.", "after": "Record missing evidence.", "description": "Clarify"}]}
    agent_design.validate_fix_proposal(original, good, body, "prompt")
    broken = original.replace("CHECK: LGTM", "CHECK: DEFERRED")
    repair = {"changes": [{"before": "CHECK: DEFERRED", "after": "CHECK: CHANGES 1", "description": "Repair"}]}
    agent_design.validate_fix_proposal(broken, repair, body, "prompt")


def test_fix_validation_rejects_role_changes_and_nonunique_replacements():
    import pytest
    from mush.ui.adapt import AdaptError

    body = {"front_matter": {"role": "check"}}
    original = "---\nrole: check\n---\nSame. Same.\n"
    with pytest.raises(AdaptError, match="runtime role"):
        agent_design.validate_fix_proposal(original, {"changes": [{"before": "role: check", "after": "role: write"}]}, body, "prompt")
    with pytest.raises(AdaptError, match="more than once"):
        agent_design.validate_fix_proposal(original, {"changes": [{"before": "Same.", "after": "Other."}]}, body, "prompt")


def test_diagnostics_report_unsupported_reply_header(toml_file: Path):
    body = agent_design.compile_agent(toml_file, "check", {"prompt": "builtin:check", "tools": "read"},
        "---\nrole: check\n---\n\n# Output\nUse `CHECK: DEFERRED` when uncertain.\n")
    issues = agent_design.diagnostics(body)
    assert any("CHECK: DEFERRED" in item["problem"] and item["severity"] == "error" for item in issues)
