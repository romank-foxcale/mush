"""Agent adapters without a container: parsers on real CLI streams, commands, access rules, api, diff."""

import json
import re
import tomllib
from pathlib import Path

import pytest

from mush import agents
from mush import config as cfg
from mush.agents import Access, AgentError, api
from mush.agents.events import Transcript, Usage, parse_claude, parse_codex, parse_cursor, strip_fence
from mush.workspace import git

FIXTURES = Path(__file__).parent / "fixtures" / "agents"


def replay(name: str) -> Transcript:
    cli = name.split("-")[0]
    transcript = Transcript(cli)
    for line in (FIXTURES / f"{name}.jsonl").read_text(encoding="utf-8").splitlines():
        transcript.feed(line)
    return transcript


# Each fixture is a real stream recorded in the sandbox on 2026-11-26 (claude 2.1.319, codex 0.163.0,
# cursor-agent 2026.11.22): a reader read hello.txt ("mush fixture 42"); a writer created written.txt.
@pytest.mark.parametrize("name, reply, tokens", [
    ("claude-read", "mush fixture 42", Usage(6035, 5057, 65)),
    ("codex-read", "mush fixture 42", Usage(13764, 13312, 50)),
    ("cursor-read", "mush fixture 42", Usage(5526, 13696, 87)),
    ("claude-write", "DONE", Usage(6580, 5575, 82)),
    ("codex-write", "DONE", Usage(13796, 13312, 60)),
])
def test_real_streams(name, reply, tokens):
    transcript = replay(name)
    assert transcript.reply() == reply
    assert transcript.used == tokens
    assert transcript.tool_calls == 1
    assert transcript.error == ""


def test_codex_sums_turns_and_takes_the_last_message():
    t = Transcript("codex")
    for event in [{"type": "item.completed", "item": {"type": "agent_message", "text": "first"}},
                  {"type": "turn.completed", "usage": {"input_tokens": 100, "cached_input_tokens": 40, "output_tokens": 5}},
                  {"type": "item.started", "item": {"type": "command_execution", "command": "ls"}},
                  {"type": "item.completed", "item": {"type": "agent_message", "text": "final"}},
                  {"type": "turn.completed", "usage": {"input_tokens": 50, "cached_input_tokens": 50, "output_tokens": 1}}]:
        t.feed(json.dumps(event))
    assert (t.reply(), t.used, t.tool_calls) == ("final", Usage(60, 90, 6), 1)


def test_cursor_reply_is_what_it_said_after_the_last_tool_call():
    t = Transcript("cursor")
    say = lambda text: json.dumps({"type": "assistant", "message": {"content": [{"type": "text", "text": text}]}})
    for line in [say("Let me look."), json.dumps({"type": "tool_call", "subtype": "started",
                 "tool_call": {"readToolCall": {"args": {"path": "a.py"}}}}), say("The answer"), say(" is 4."),
                 json.dumps({"type": "result", "result": "Let me look.The answer is 4."})]:
        t.feed(line)
    assert t.reply() == "The answer\n\n is 4." and t.activity[1] == "tool: read a.py"


def test_errors_are_reported():
    claude = Transcript("claude")
    claude.feed(json.dumps({"type": "result", "subtype": "error_max_turns", "is_error": True, "result": ""}))
    codex = Transcript("codex")
    codex.feed(json.dumps({"type": "turn.failed", "error": {"message": "quota"}}))
    assert claude.error == "error_max_turns" and "quota" in codex.error


@pytest.mark.parametrize("parse", [parse_claude, parse_codex, parse_cursor])
def test_non_json_lines_are_activity_not_crashes(parse):
    assert parse("plain warning text\n") == ({}, "plain warning text")
    assert parse("[1, 2]") == ({}, "[1, 2]")


@pytest.mark.parametrize("text, expected", [
    ("```json\n{\"a\": 1}\n```", '{"a": 1}'),
    ("  ```\nNOTE: NONE\n```\n", "NOTE: NONE"),
    ("text\n```\ncode\n```", "text\n```\ncode\n```"),  # not one block: kept
    ("plain", "plain"),
])
def test_strip_fence(text, expected):
    assert strip_fence(text) == expected


CONFIG = """
[defaults]
base_url = "http://localhost:8787"
[models.claude]
cli = "claude"
model = "m"
[models.gpt]
cli = "codex"
model = "m"
base_url = "http://localhost:8787/v1"
[models.grok]
cli = "cursor"
model = "m"
[models.glm]
api = "openai"
model = "m"
key_env = "ZAI_API_KEY"
"""


def conf() -> cfg.Config:
    data = tomllib.loads(CONFIG)
    assert cfg.validate(data) == []
    return cfg.Config(None, data)


def test_model_timeout_reaches_api_call(monkeypatch):
    config = cfg.Config(None, {"models": {"m": {"api": "openai", "model": "m", "timeout": 1800}}})
    monkeypatch.setattr(agents, "with_skills", lambda config, agent, request: (request, []))
    monkeypatch.setattr(agents, "styled", lambda config, request: request)
    monkeypatch.setattr(api, "call", lambda config, eng, image, agent, request: request.timeout)
    assert agents.call(config, object(), "image", "m", agents.Request("task", access=Access.TEXT)) == 1800


@pytest.mark.parametrize("agent, access, error", [
    ("glm", Access.READ, "api model"), ("glm", Access.WRITE, "api model"), ("glm", Access.COLLECT, "api model"),
    ("grok", Access.WRITE, "cannot write"), ("gpt", Access.COLLECT, "only through a claude model"),
    ("nobody", Access.READ, "unknown model"),
])
def test_access_rules(agent, access, error):
    with pytest.raises(AgentError, match=error):
        agents.check_access(conf(), agent, access)


@pytest.mark.parametrize("agent, access", [("glm", Access.TEXT), ("grok", Access.READ), ("claude", Access.COLLECT),
                                           ("gpt", Access.WRITE), ("claude", Access.TEXT)])
def test_allowed_access(agent, access):
    agents.check_access(conf(), agent, access)


def test_claude_commands_limit_tools_by_access():
    read = agents.command("claude", "m", Access.READ, None, [])
    write = agents.command("claude", "m", Access.WRITE, None, [])
    collect = agents.command("claude", "m", Access.COLLECT, None, ["mcp__x__read"])
    assert read[read.index("--tools") + 1:] == ["Read", "Grep", "Glob"] and "dontAsk" in read
    # a writer can delete a file and run a test in its container (Bash); a reader still only reads
    assert write[write.index("--tools") + 1:] == ["Read", "Grep", "Glob", "Edit", "Write", "Bash"]
    assert "bypassPermissions" in write and "--add-dir" not in write
    with_skills = agents.command("claude", "m", Access.READ, None, [], skills=True)
    assert with_skills[with_skills.index("--add-dir") + 1] == "/mush/skills"   # else Claude refuses to read them
    both = agents.command("claude", "m", Access.WRITE, None, [], skills=True, gate=True)
    assert [both[i + 1] for i, a in enumerate(both) if a == "--add-dir"] == ["/mush/skills", "/mush/gate"]
    assert collect[-2:] == ["--allowedTools", "mcp__x__read"] and "--tools" not in collect
    assert "--strict-mcp-config" not in collect  # collect needs the account's connectors
    for argv in (read, write, collect):
        assert argv[:4] == ["claude", "--print", "--model", "m"] and "disableAllHooks" in " ".join(argv)


def test_codex_command_routes_through_headroom():
    argv = agents.command("codex", "m", Access.READ, "http://host.docker.internal:8787/v1", [])
    assert 'openai_base_url="http://host.docker.internal:8787/v1"' in argv and argv[-1] == "-"


@pytest.mark.parametrize("kind, base, url", [
    ("openai", "http://h:8787/v1/", "http://h:8787/v1/chat/completions"),
    ("anthropic", "http://h:8787", "http://h:8787/v1/messages"),
])
def test_api_endpoint(kind, base, url):
    assert api.endpoint(kind, base) == url


def test_api_script_passes_the_key_by_name():
    assert '-H "authorization: Bearer ${ZAI_API_KEY}"' in api.script("openai", "http://x/v1/chat/completions", "ZAI_API_KEY")
    assert '-H "x-api-key: ${K}"' in api.script("anthropic", "http://x/v1/messages", "K")
    assert "authorization" not in api.script("openai", "http://x", None)
    assert json.loads(api.body("anthropic", "m", "hi"))["max_tokens"] == api.MAX_TOKENS


@pytest.mark.parametrize("kind, text, expected", [
    ("openai", '{"choices":[{"message":{"content":" hi "}}],"usage":{"prompt_tokens":10,"completion_tokens":2,'
               '"prompt_tokens_details":{"cached_tokens":4}}}', ("hi", Usage(6, 4, 2), "")),
    ("anthropic", '{"content":[{"type":"text","text":"a"},{"type":"text","text":"b"}],"usage":{"input_tokens":3,'
                  '"output_tokens":1}}', ("ab", Usage(3, 0, 1), "")),
    ("openai", '{"error":{"message":"bad key"}}', ("", None, "bad key")),
    ("openai", "<html>502</html>", ("", None, "not JSON: <html>502</html>")),
])
def test_api_parse(kind, text, expected):
    assert api.parse(kind, text) == expected


def test_key_env_must_be_a_variable_name():
    data = tomllib.loads('[models]\na = { api = "openai", model = "m", key_env = "$(rm -rf /)" }')
    assert cfg.validate(data) == [f"models.a.key_env: {cfg.KEY_HINT}"]


def test_diff_has_new_changed_and_deleted_files_and_leaves_the_index_alone(tmp_path: Path):
    git(tmp_path, "init", "--quiet")
    (tmp_path / "keep.txt").write_text("a\n", encoding="utf-8")
    (tmp_path / "gone.txt").write_text("x\n", encoding="utf-8")
    (tmp_path / ".gitignore").write_text("ignored/\n", encoding="utf-8")
    git(tmp_path, "add", "-A")
    git(tmp_path, "commit", "--quiet", "-m", "one")
    (tmp_path / "keep.txt").write_text("b\n", encoding="utf-8")
    (tmp_path / "gone.txt").unlink()
    (tmp_path / "new.txt").write_text("new\n", encoding="utf-8")
    (tmp_path / "ignored").mkdir()
    (tmp_path / "ignored" / "x.txt").write_text("no\n", encoding="utf-8")
    changed = agents.diff(tmp_path)
    files = sorted(line[4:] for line in changed.splitlines() if line.startswith("+++ "))
    assert files == ["/dev/null", "b/keep.txt", "b/new.txt"] and "deleted file mode" in changed
    assert "ignored" not in changed
    assert git(tmp_path, "status", "--porcelain").stdout.splitlines() == [" D gone.txt", " M keep.txt", "?? new.txt"]


# Skills: a list for a call that can read files, the full bodies for every other call.
SKILL_AGENTS = """[models.claude]
cli = "claude"
model = "m"
[models.gpt]
api = "openai"
model = "g"
key_env = "K"
"""


STAGED: dict[int, list[str] | None] = {}  # what a call mounted at /mush/skills (the folder is gone after the call)


def sent_calls(tmp_path: Path, monkeypatch, agent: str, access: Access, prompt: str, extra: str = ""):
    from mush.sandbox.call import Result

    c = cfg.Config(tmp_path / "mush.toml", tomllib.loads(SKILL_AGENTS + extra + '[style]\nto_agents = "none"\nto_user = "none"\n'))
    seen = []

    def fake_run(call, eng):
        STAGED[id(call)] = sorted(p.relative_to(call.skills).as_posix() for p in call.skills.rglob("*")) if call.skills else None
        seen.append(call)
        return Result(0, "{}", "", 0.1, False)

    monkeypatch.setattr(agents.sandbox, "run", fake_run)
    monkeypatch.setattr(agents.sandbox, "network_for", lambda *a: type("N", (), {
        "base_url": "http://x/v1", "hosts": [], "ports": [], "env": {}})())
    trail = tmp_path if access in (Access.READ, Access.WRITE) else None
    agents.call(c, object(), "img", agent, agents.Request(prompt, trail, access))
    return seen[-1]


def role_prompt(role: str = "draft") -> str:
    from mush.flows import prompts

    return prompts.build(role, [("Task", "do it")])


@pytest.mark.parametrize("access", [Access.READ, Access.WRITE])
def test_a_cli_call_that_reads_files_gets_the_skill_list(tmp_path, monkeypatch, access):
    from mush.agents import skills

    call = sent_calls(tmp_path, monkeypatch, "claude", access, role_prompt())
    assert [n for n in STAGED[id(call)] if n.count("/") == 0] == ["lean-code", "plan", "test"]  # only the chosen skills
    assert "lean-code/SKILL.md" in STAGED[id(call)] and "debug" not in STAGED[id(call)]
    assert "# Skills\n" in call.stdin and "- lean-code: Use when" in call.stdin
    assert "File: /mush/skills/test/SKILL.md" in call.stdin
    assert "# Skill: " not in call.stdin and "[[mush-skills" not in call.stdin
    assert call.stdin.index("# Skills") < call.stdin.index("\n# Input")


def make_skill(folder: Path, name: str, text: str) -> None:
    (folder / name).mkdir(parents=True)
    (folder / name / "SKILL.md").write_text(f"---\nname: {name}\ndescription: about {name}\n---\n\n{text}\n",
                                            encoding="utf-8")


def test_an_agent_names_builtin_project_and_global_skills(tmp_path, monkeypatch):
    """The agent's `skills` replace the skills of the prompt file; the skill of the role's job (plan#steps) joins
    them. A call mounts one folder with only those."""
    make_skill(tmp_path / "skills", "mine", "PROJECT-BODY")
    make_skill(tmp_path / "home", "news", "GLOBAL-BODY")
    make_skill(tmp_path / "home", "unused", "NOT-SENT")
    monkeypatch.setenv("MUSH_GLOBAL_SKILLS", str(tmp_path / "home"))
    extra = ('[agents.draft]\nprompt = "builtin:draft"\nskills = ["lean-code", "project:mine", "global:news"]\n'
             '[skills]\nuse = ["lean-code", "project:mine", "global:news"]\n')
    from mush.flows import prompts

    text = SKILL_AGENTS + extra
    conf_ = cfg.Config(tmp_path / "mush.toml", tomllib.loads(text))
    prompt = prompts.build("draft", [("Task", "do it")], config=conf_)
    call = sent_calls(tmp_path, monkeypatch, "claude", Access.READ, prompt, extra)
    assert sorted(n for n in STAGED[id(call)] if "/" not in n) == ["global-news", "lean-code", "plan", "project-mine"]
    assert "- project:mine: about mine File: /mush/skills/project-mine/SKILL.md" in call.stdin
    assert "- global:news: about news File: /mush/skills/global-news/SKILL.md" in call.stdin
    assert "test/SKILL.md" not in call.stdin and "NOT-SENT" not in call.stdin and "PROJECT-BODY" not in call.stdin
    text_call = sent_calls(tmp_path, monkeypatch, "claude", Access.TEXT, prompt, extra)
    assert "PROJECT-BODY" in text_call.stdin and "GLOBAL-BODY" in text_call.stdin and text_call.skills is None


def test_an_unknown_skill_is_an_error_not_a_crash(tmp_path, monkeypatch):
    extra = '[agents.draft]\nprompt = "builtin:draft"\nskills = ["project:gone"]\n[skills]\nuse = ["project:gone"]\n'
    from mush.flows import prompts

    prompt = prompts.build("draft", [("Task", "x")], config=cfg.Config(tmp_path / "mush.toml", tomllib.loads(
        SKILL_AGENTS + extra)))
    with pytest.raises(AgentError, match="unknown skill 'project:gone'"):
        sent_calls(tmp_path, monkeypatch, "claude", Access.READ, prompt, extra)


def test_a_text_call_gets_the_skill_bodies(tmp_path, monkeypatch):
    call = sent_calls(tmp_path, monkeypatch, "claude", Access.TEXT, role_prompt())
    assert call.skills is None
    assert "# Skill: lean-code\n\n# Lean code" in call.stdin and "# Skill: test\n" in call.stdin
    assert "# Skills\n" not in call.stdin and "/mush/skills" not in call.stdin and "[[mush-skills" not in call.stdin


def test_an_api_call_gets_the_skill_bodies(tmp_path, monkeypatch):
    call = sent_calls(tmp_path, monkeypatch, "gpt", Access.TEXT, role_prompt())
    sent = json.loads(call.stdin)["messages"][0]["content"]
    assert call.skills is None and "# Skill: lean-code\n" in sent and "[[mush-skills" not in sent


def test_a_collect_call_mounts_nothing(tmp_path, monkeypatch):
    call = sent_calls(tmp_path, monkeypatch, "claude", Access.COLLECT, role_prompt("collect"))
    assert call.skills is None and call.trail is None


def test_a_prompt_without_skills_is_unchanged(tmp_path, monkeypatch):
    call = sent_calls(tmp_path, monkeypatch, "claude", Access.READ, role_prompt("triage"))
    assert call.skills is None and "# Skills" not in call.stdin


def test_a_dash_line_in_a_fenced_template_does_not_end_the_role_part():
    from mush.agents import skills

    assert skills.pending("Role.\n```\n---\nkind: rule\n---\n```\n\n[[mush-skills: learn]]\n---\n# Input\n")
    assert not skills.pending("Role.\n---\n# Input\n\n[[mush-skills: learn]]\n")   # a marker in the input is data


def test_the_marker_sits_before_the_input_in_every_role():
    from mush.agents import skills
    from mush.flows import prompts

    for role in prompts.HEADERS:
        prompt = prompts.build(role, [("Task", "[[mush-skills: test]]")])
        found = skills.pending(prompt)
        names = prompts.role_text(role).count("[[mush-skills")
        assert bool(found) == bool(names), role
        resolved, _ = skills.resolve(prompt, True)
        assert not skills.pending(resolved), role
        assert resolved.count("[[mush-skills: test]]") == 1, role


def test_every_listed_skill_has_a_description():
    from mush.agents import skills

    for folder in sorted(skills.SKILLS.iterdir()):
        meta, body = skills.split(folder / "SKILL.md")
        assert meta["name"] == folder.name and meta["description"].strip() and body


def test_every_job_of_a_builtin_skill_has_its_front_matter_and_a_line_in_skill_md():
    from mush.agents import skills

    for folder in sorted(skills.SKILLS.iterdir()):
        text = (folder / "SKILL.md").read_text(encoding="utf-8")
        for name in skills.job_files(folder.name):
            meta, body = skills.job(f"{folder.name}#{name}")
            assert {"when", "input", "returns"} <= set(meta) and body, (folder.name, name)
            assert f"- {name}: use when" in text, (folder.name, name)


def test_a_job_resolves_by_its_full_or_its_short_name_and_its_text_names_it():
    from mush.agents import skills

    assert skills.find_job("break", ["lean-code", "review"]) == "review#break"
    assert skills.find_job("review#task", ["review"]) == "review#task"
    valid = ", ".join(skills.jobs_of(["skill"]))
    assert valid.startswith("skill#check, ")
    with pytest.raises(ValueError, match=re.escape(f"unknown job 'review#task' (jobs of the skills of this step: {valid})")):
        skills.find_job("review#task", ["skill"])   # the skill is not a skill of the step
    with pytest.raises(ValueError, match=r"job 'risks' is in more than one skill; name one of plan#risks, judge#risks"):
        skills.find_job("risks", ["plan", "judge"])
    with pytest.raises(ValueError, match=r"jobs of the skills of this step: none"):
        skills.find_job("break", ["lean-code"])
    text = skills.job_text("review#recheck")
    assert text.startswith("review#recheck\n\n## Goal") and "when:" not in text


def test_an_inline_skill_does_not_list_its_job_files_as_missing():
    from mush.agents import skills

    text = skills.inline(["review"])
    assert "# Skill: review" in text and "jobs/" not in text and "- break: use when" in text


def test_a_cli_call_sends_each_step_to_on_step(tmp_path, monkeypatch):
    from mush.sandbox.call import Result
    import json as _json

    c = cfg.Config(tmp_path / "mush.toml", tomllib.loads(SKILL_AGENTS + '[style]\nto_agents = "none"\nto_user = "none"\n'))
    lines = [_json.dumps({"type": "assistant", "message": {"content": [{"type": "tool_use", "id": "t1", "name": "Read", "input": {"file_path": "a.py"}}]}}),
             _json.dumps({"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": "t1", "content": "x"}]}}),
             _json.dumps({"type": "result", "result": "done"})]

    def fake_run(call, eng):
        for text in lines:
            call.on_line(text)
        return Result(0, "\n".join(lines), "", 0.1, False)

    monkeypatch.setattr(agents.sandbox, "run", fake_run)
    monkeypatch.setattr(agents.sandbox, "network_for", lambda *a: type("N", (), {"base_url": "", "hosts": [], "ports": [], "env": {}})())
    got = []
    reply = agents.call(c, object(), "img", "claude", agents.Request("p", tmp_path, Access.READ, on_step=got.append))
    assert [s["kind"] for s in got] == ["tool", "output", "result"] and reply.text == "done"

    def broken(step):
        raise RuntimeError("feed is down")
    assert agents.call(c, object(), "img", "claude", agents.Request("p", tmp_path, Access.READ, on_step=broken)).text == "done"
