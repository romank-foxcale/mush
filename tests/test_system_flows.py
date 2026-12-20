"""note, triage, digest and learn as built-in flows: the command takes its agent's model, task, role, skills and style
from the flow (built-in or customized), and its save step writes the memory log."""

import json
import tomllib

from mush import storage
from mush.config import Config, agent_defaults
from mush.flows import graph, prompts, system
from mush.workspace import Workspace


def test_the_system_flows_are_valid_built_ins_with_fetch_agent_approve_and_save():
    for name in system.SYSTEM:
        flow = system.definition(Config(None, {}), name)
        assert graph.flow_problems(flow, agent_defaults({})) == [], name
        assert system.agent_node(Config(None, {}), name)["type"] == name
        assert any(n.get("approve") for n in flow["nodes"]), name
        if name not in ("skill-check", "memory-lint", "calibrate"):   # these keep nothing in the memory log
            assert "memory log" in system.steps(Config(None, {}), name, "memory")


def test_the_skill_check_flow_is_script_agent_approve_and_picks_the_check_job():
    config = Config(None, {})
    flow = system.definition(config, "skill-check")
    kinds = [graph.kind(n) for n in flow["nodes"]]
    assert kinds == ["start", "connect", "agent", "approve", "end"]
    assert system.steps(config, "skill-check", "skills") == ["skill files", "script check"]
    assert not system.steps(config, "skill-check", "memory")
    assert system.agent_node(config, "skill-check")["jobs"] == ["skill#check"]
    text = system.prompt(config, "skill-check", [("Skill", "x")])
    assert "## Your job\n\nskill#check\n\n## Goal" in text
    assert prompts.from_header("skill-check", "Read.\nFINDINGS: 2\n### a") == "FINDINGS: 2\n### a"


def test_a_customized_learn_flow_changes_the_prompt_model_and_style():
    flow = system.definition(Config(None, {}), "learn")
    node = next(n for n in flow["nodes"] if n.get("type") == "learn")
    node.update({"task": "Only keep comments about {{comments}} security.", "role": "A strict editor.",
                 "skills": ["review"], "model": "m2", "style": "user"})
    config = Config(None, {"models": {"m1": {"cli": "claude"}, "m2": {"cli": "codex"}}, "flows": {"learn": flow}})
    text = system.prompt(config, "learn", [("Comments", "BEGIN COMMENT\nx\nEND COMMENT")])
    assert text.startswith(prompts.role_text("learn").splitlines()[0])   # the contract of the type stays first
    assert "## Your role\n\nA strict editor." in text and "Only keep comments about `COMMENTS` (above) security." in text
    assert "review" in text.split("---")[0].split("[[mush-skills: ")[1]   # the node's skill is named in the skills line
    assert system.model(config, "learn", "judge") == "m2"
    assert system.style(config, "learn") == "to_user"


def test_without_a_custom_flow_the_built_in_task_is_used_and_the_model_falls_back():
    config = Config(None, {"models": {"m1": {"cli": "claude"}}})
    text = system.prompt(config, "note", [("Input", "x")])
    assert "Draft one note (a rule, a decision or a debt)" in text
    assert system.model(config, "note", "judge") == "m1"


def test_the_memory_log_is_written_listed_and_searched(tmp_path):
    system.remember(tmp_path, "learn", "2 rule note(s) from merged PR comments", {"notes": ["notes/db/migrations.md"]})
    line = json.loads((tmp_path / ".mush" / "memory" / "learn.jsonl").read_text(encoding="utf-8"))
    assert line["kind"] == "learn" and line["notes"] == ["notes/db/migrations.md"]
    ws = Workspace(tmp_path, Config(tmp_path / "mush.toml", {}))
    assert storage.search(ws, "migrations")[0]["kind"] == "learn"
    item = next(i for i in storage.report(ws)["items"] if i["id"] == "memory-log")
    assert item["count"] == 1 and item["bytes"] > 0


def test_a_flow_without_the_memory_log_step_keeps_nothing_in_the_log():
    flow = system.definition(Config(None, {}), "note")
    for n in flow["nodes"]:
        if n.get("connect") == "memory":
            n["write"] = ["notes"]
    assert "memory log" not in system.steps(Config(None, {"flows": {"note": flow}}), "note", "memory")


def test_the_memory_lint_flow_is_script_agent_approve_with_its_own_contract():
    config = Config(None, {})
    flow = system.definition(config, "memory-lint")
    assert [graph.kind(n) for n in flow["nodes"]] == ["start", "connect", "agent", "approve", "end"]
    assert system.steps(config, "memory-lint", "memory") == ["facts", "lint check"]
    text = system.prompt(config, "memory-lint", [("Memory", "x")])
    assert text.startswith("# Memory reviewer") and "Contradictions" in text
    assert prompts.from_header("memory-lint", "Read.\nFINDINGS: 0") == "FINDINGS: 0"
