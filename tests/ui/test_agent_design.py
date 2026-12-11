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
    assert {(u["flow"], u["node"]) for u in body["flow_uses"]} >= {("build", "write"), ("fix", "write")}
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
