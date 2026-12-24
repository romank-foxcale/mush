import tomllib
from pathlib import Path

import pytest

from mush import config as cfg

SPEC_EXAMPLE = """
[defaults]
base_url = "http://localhost:8787"

[models.claude]
cli    = "claude"
model  = "claude-opus-5-5"
effort = "high"
escalate = { effort = "max" }
fallback = [{ cli = "codex", model = "gpt-6.1-sol", base_url = "http://localhost:8787/v1" }]

[models.gpt]
cli      = "codex"
model    = "gpt-6.1-sol"
base_url = "http://localhost:8787/v1"

[models.grok]
cli   = "cursor"
model = "grok-4.7-high"

[models.glm]
api      = "openai"
model    = "glm"
base_url = "https://example.invalid/v1"
key_env  = "ZAI_API_KEY"

[models.luna]
cli   = "codex"
model = "luna"

[agents.propose]
prompt = "builtin:propose"
tools  = "read"
model  = ["claude", "gpt", "grok"]

[agents.judge]
prompt = "builtin:judge"
tools  = "read"
model  = "luna"

[agents.writer]
prompt = "builtin:write"
tools  = "write"
model  = "winner"

[agents.review]
prompt = "builtin:review"
tools  = "read"
model  = ["claude", "gpt", "grok"]

[agents.assess]
prompt = "builtin:assess"
tools  = "read"
model  = ["claude", "gpt"]

[agents.triage]
prompt = "builtin:triage"
tools  = "read"
model  = "glm"

[flows.plan]
council = true

[flows.fix]
council    = false
solo_model = "gpt"

[repos]
backend = { url = "github.com/acme/backend" }
web     = { url = "github.com/acme/web", after = ["backend"] }

[mushers]
roman = { github = "romank-foxcale" }
a     = { github = "a" }

[areas]
backend = { repo = "backend", lead = "a" }
db      = { in = "backend", paths = ["db/"], lead = "roman" }

[sources.trello]
via   = "claude"
board = "pv"

[sandbox]
engine = "docker"

[gate]
env   = "docker"
image = "Dockerfile.test"
check = "pytest -q"
"""


def errors_of(text: str) -> list[str]:
    return cfg.validate(tomllib.loads(text))


def test_spec_example_is_valid():
    assert errors_of(SPEC_EXAMPLE) == []


def test_empty_config_is_valid():
    assert errors_of("") == []


def test_every_problem_is_reported_at_once():
    errors = errors_of("""
[models]
a = { cli = "vim", model = "x" }
b = { cli = "claude" }
[agents.judge]
prompt = "builtin:judge"
model = "nobody"
[tools]
x = 1
""")
    assert errors == [
        "unknown section [tools]",
        "models.a.cli: 'vim' is not one of ['claude', 'codex', 'cursor']",
        "models.b.model: 'model' is required",
        "agents.judge.model: unknown model 'nobody'",
    ]


def test_model_needs_exactly_one_kind():
    assert errors_of('[models]\nx = { cli = "claude", api = "openai", model = "m" }') == [
        "models.x.api: set exactly one of 'cli' or 'api'"]


def test_api_model_only_for_text_agents():
    text = ('[models.glm]\napi = "openai"\nmodel = "m"\n[agents.propose]\nprompt = "builtin:propose"\n'
            'model = ["glm"]\n[agents.judge]\nprompt = "builtin:judge"\nmodel = "glm"\n')
    errors = errors_of(text)
    assert len(errors) == 1 and errors[0].startswith("agents.propose.model: api model 'glm' has no file access")


def test_review_comments_language_only_on_the_review_flow():
    assert errors_of('[flows.review]\ncomments = "Japanese"\n') == []
    assert errors_of('[flows.review]\ncomments = " "\n') == [
        "flows.review.comments: the language of the drafted review comments, e.g. \"Japanese\""]
    assert errors_of('[flows.build]\ncomments = "Japanese"\n') == ["flows.build.comments: unknown key 'comments'"]


def test_cursor_cannot_be_the_fixed_writer():
    text = '[models.g]\ncli = "cursor"\nmodel = "m"\n[agents.writer]\nprompt = "builtin:write"\ntools = "write"\nmodel = "g"\n'
    assert errors_of(text) == [
        "agents.writer.model: a Read and write agent needs a claude or codex model; 'g' cannot write"]


def test_area_rules():
    text = """
[mushers]
r = { github = "r" }
[areas]
x = { in = "y", lead = "r" }
y = { in = "x", lead = "r" }
z = { lead = "ghost" }
"""
    assert errors_of(text) == [
        "areas.z: needs 'repo', 'in' or 'paths'",
        "areas.z.lead: unknown musher 'ghost'",
        "areas.x: 'in' forms a loop",
        "areas.y: 'in' forms a loop",
    ]


def test_source_via_must_be_a_model_with_tools():
    text = '[models.glm]\napi = "openai"\nmodel = "m"\n[sources.slack]\nvia = "glm"\n[sources.notion]\n'
    assert errors_of(text) == [
        "sources.slack.via: api model 'glm' has no connector tools",
    ]


def test_base_url_falls_back_to_default(tmp_path: Path):
    (tmp_path / "mush.toml").write_text(SPEC_EXAMPLE, encoding="utf-8")
    config = cfg.load(tmp_path / "mush.toml")
    assert config.base_url("claude") == "http://localhost:8787"
    assert config.base_url("gpt") == "http://localhost:8787/v1"
    assert config.base_url("claude/fallback1") == "http://localhost:8787/v1"


def test_bom_is_accepted(tmp_path: Path):
    (tmp_path / "mush.toml").write_bytes(b"\xef\xbb\xbf" + SPEC_EXAMPLE.encode())
    assert cfg.load(tmp_path / "mush.toml").models["claude"]["model"] == "claude-opus-5-5"


def test_find_walks_up(tmp_path: Path):
    (tmp_path / "mush.toml").write_text("", encoding="utf-8")
    deep = tmp_path / "a" / "b"
    deep.mkdir(parents=True)
    assert cfg.find(deep) == tmp_path / "mush.toml"


def test_invalid_toml_is_one_error(tmp_path: Path):
    (tmp_path / "mush.toml").write_text("[models", encoding="utf-8")
    with pytest.raises(cfg.ConfigError) as caught:
        cfg.load(tmp_path / "mush.toml")
    assert len(caught.value.errors) == 1 and caught.value.errors[0].startswith("not valid TOML")


def test_the_config_example_in_the_spec_is_valid():
    import re
    spec = (Path(__file__).parents[1] / "SPEC.md").read_text(encoding="utf-8")
    example = re.search(r"## Config: `mush.toml`\n\n```toml\n(.*?)```", spec, re.S)
    assert example, "SPEC.md has no mush.toml example"
    data = tomllib.loads(example.group(1))
    assert cfg.validate(data) == []
    assert cfg.problems(data, None) == []  # the built-in prompts and skills it names exist


# --- the new shape: models, agents, skills, hooks, style, repos --------------------------------------------
def test_models_and_agents_are_two_tables():
    config = cfg.Config(None, tomllib.loads(SPEC_EXAMPLE))
    assert config.models["claude"]["cli"] == "claude" and "prompt" not in config.models["claude"]
    assert config.agents["writer"]["prompt"] == "builtin:write" and "claude" not in config.agents
    with pytest.raises(KeyError):  # an agent is not a model: a wrong use fails at once
        config.models["writer"]


def test_inline_fallback_and_escalate_are_models_of_their_own():
    config = cfg.Config(None, tomllib.loads(SPEC_EXAMPLE))
    assert config.fallbacks("claude") == ["claude/fallback1"]
    assert config.models["claude/fallback1"]["cli"] == "codex"
    assert config.escalation("claude") == "claude/escalate"
    assert config.models["claude/escalate"] == {"cli": "claude", "model": "claude-opus-5-5", "effort": "max"}
    assert config.escalation("gpt") is None and config.fallbacks("gpt") == []


def test_the_default_model_of_an_agent():
    config = cfg.Config(None, tomllib.loads(SPEC_EXAMPLE))
    assert config.model_of("judge") == "luna" and config.model_of("critique") is None
    assert config.model_of("critique", "judge") == "luna"
    assert config.default_model("note", "judge") == "luna"
    assert config.default_model("triage") == "glm"
    assert config.default_model("note") == "claude"  # no agent has a model: the first model of the file
    assert config.default_model("writer") == "claude"  # "winner" is not a model


def test_the_old_shape_is_refused_and_names_migrate():
    old = ('[agents]\nclaude = { cli = "claude", model = "m" }\n[roles]\njudge = "claude"\n'
           '[style]\nfile = "plain"\n[flows]\nfix = { council = false, agent = "claude" }\n')
    errors = errors_of(old)
    assert len(errors) == 4 and all("mush migrate" in e for e in errors), errors
    assert any(e.startswith("agents.claude: [agents.claude] is a model now") for e in errors)


@pytest.mark.parametrize("text, error", [
    ('[models.a]\ncli = "claude"\nmodel = "m"\nkey_env = "K"', "models.a.key_env: 'key_env' is only for API key models"),
    ('[models.a]\napi = "openai"\nmodel = "m"\nkey_env = "sk-abc"', "this looks like a key"),
    ('[models.a]\napi = "openai"\nmodel = "m"\nkey_env = "$(rm -rf /)"', "the name of an environment variable"),
    ('[models.a]\ncli = "claude"\nmodel = "m"\nlogin = ""', "models.a.login"),
    ('[models.a]\ncli = "claude"\nmodel = "m"\neffort = "turbo"', "models.a.effort: 'turbo' is not one of"),
    ('[models.a]\ncli = "claude"\nmodel = "m"\nfallback = [{ cli = "codex", model = "n", escalate = {} }]',
     "models.a.fallback[0].escalate: unknown key 'escalate'"),
    ('[models.winner]\ncli = "claude"\nmodel = "m"', "reserved word"),
    ('[models."a/b"]\ncli = "claude"\nmodel = "m"', "a model name has no '/'"),
])
def test_model_checks(text, error):
    assert any(error in e for e in errors_of(text)), errors_of(text)


def agent_text(body: str, extra: str = "") -> str:
    return ('[models.a]\ncli = "claude"\nmodel = "m"\n[models.b]\ncli = "codex"\nmodel = "m"\n'
            f'{extra}[agents.x]\nprompt = "builtin:write"\n{body}')


@pytest.mark.parametrize("body, extra, error", [
    ('tools = "admin"\n', "", "agents.x.tools: one of ['read', 'write']"),
    ('style = "me"\n', "", "agents.x.style: agents or user"),
    ('output = ""\n', "", "agents.x.output"),
    ('skills = ["project:mine"]\n', "", "agent 'x' uses skill 'project:mine', which is not in [skills].use"),
    ('skills = ["a:b"]\n', "", "a skill reference is"),
    ('skills = ["global:../x"]\n', "", "no '..'"),
    ('colour = "red"\n', "", "agents.x.colour: unknown key 'colour'"),
    ('model = "zz"\n', "", "agents.x.model: unknown model 'zz'"),
    ('model = "winner"\n', "", "\"winner\" is only for a Read and write agent"),
    ('tools = "write"\nmodel = ["a", "b"]\n', "", "has one model, or \"winner\""),
    ('jobs = { ok = "t" }\n', "", "agents.x.jobs: 'jobs' is not an agent key any more: a job is a file jobs/<job>.md"),
])
def test_agent_checks(body, extra, error):
    assert any(error in e for e in errors_of(agent_text(body, extra))), errors_of(agent_text(body, extra))


def test_a_prompt_is_a_builtin_name_or_a_path_inside_the_folder():
    for prompt in ("../x.md", "/etc/x.md", "C:/x.md", "~/x.md"):
        text = f'[agents.x]\nprompt = "{prompt}"\n'
        assert any("a path inside the folder" in e for e in errors_of(text)), prompt
    assert errors_of('[agents.x]\nprompt = "roles/debugger.md"\n') == []
    assert errors_of('[agents.x]\n') == []  # a container agent: its nodes set their type
    assert errors_of('[agents.x]\nskills = ["lean-code"]\n') == []  # a built-in skill needs no [skills].use
    assert errors_of('[agents.x]\nprompt = ""\n')[0].startswith('agents.x.prompt: "builtin:<name>" or a file path')


def test_a_judge_agent_takes_one_model():
    text = agent_text("", "").replace('[agents.x]\nprompt = "builtin:write"\n',
                                      '[agents.judge]\nprompt = "builtin:judge"\nmodel = ["a", "b"]\n')
    assert errors_of(text) == ["agents.judge.model: this agent takes one model, not a list"]


def test_the_planner_is_not_the_writer():
    text = ('[models.a]\ncli = "claude"\nmodel = "m"\n[agents.draft]\nprompt = "builtin:draft"\nmodel = "a"\n'
            '[agents.test-first]\nprompt = "builtin:test-first"\ntools = "write"\nmodel = "a"\n')
    assert errors_of(text) == [
        "agents.test-first.model: 'a' is the model of agent 'draft'; the writer must be another model"]


def test_style_slots_and_skills_use():
    assert errors_of('[style]\nto_agents = "plain"\nto_user = "~/.agents/style.md"\n') == []
    assert errors_of('[style]\nto_user = "http://x"\n') == ["style.to_user: a URL must start with https://"]
    assert errors_of('[style]\nto_agents = ""\n') == ['style.to_agents: "plain", "none", a path or an https URL']
    assert errors_of('[style]\nto_agents = "../x.md"\n') == [
        "style.to_agents: a relative path must stay inside the folder of the toml file"]
    assert errors_of('[style]\nother = "x"\n') == ["style.other: unknown key 'other'"]
    assert errors_of('[skills]\nuse = ["lean-code", "project:x", "global:a/b"]\n') == []
    assert errors_of('[skills]\nuse = "lean-code"\n') == [
        'skills.use: a list of skill references: "name", "project:name" or "global:path"']
    assert errors_of('[skills]\nuse = ["x:y"]\n') == [
        "skills.use: 'x:y': a skill reference is \"name\", \"project:name\" or \"global:path\""]


def test_hook_checks():
    ok = '[repos]\napp = { url = "u" }\n[hooks.format]\nrun = "ruff format ."\nrepo = "app"\ntimeout = 120\n'
    assert errors_of(ok) == []
    for body, error in [('run = ""', "run is the command"), ('run = "a\\nb"', "run is one line"),
                        ('run = "x"\ntimeout = 0', "timeout is a whole number of seconds from 1 to 3600"),
                        ('run = "x"\nrepo = "zz"', "repo 'zz' is not a repo of [repos]"),
                        ('run = "x"\nshell = "sh"', "unknown key 'shell'")]:
        assert any(error in e for e in errors_of(f"[hooks.h]\n{body}\n")), body
    assert any("a name of letters" in e for e in errors_of('[hooks."a b"]\nrun = "x"\n'))


def test_repo_checks_protect_and_after_cycles():
    assert errors_of('[repos]\na = { url = "u", protect = [".env", "migrations/", "*.pem"] }\n') == []
    for value, error in [('["/abs"]', "a path inside the repo"), ('["../x"]', "no '..'"), ('[".env", ".env"]', "listed twice"),
                         ('[""]', "a path is empty"), ('"x"', "a list of paths"), ('["a\\\\b"]', "use '/'"),
                         ("[" + ", ".join(f'"p{n}"' for n in range(51)) + "]", "at most 50 paths")]:
        assert any(error in e for e in errors_of(f'[repos]\na = {{ url = "u", protect = {value} }}\n')), value
    cycle = '[repos]\na = { url = "u", after = ["b"] }\nb = { url = "u", after = ["a"] }\n'
    assert errors_of(cycle) == ["repos.a.after: a cycle through a, b; a repo cannot wait for itself"]
    assert errors_of('[repos]\na = { url = "u", after = ["a"] }\n') == ["repos.a.after: a repo cannot come after itself"]


def test_a_flow_with_nodes_is_checked_and_a_flow_without_must_be_built_in():
    assert errors_of('[flows.mine]\ncouncil = true\n') == [
        "flows.mine: unknown flow; flows are ['build', 'calibrate', 'digest', 'do', 'fix', 'learn', 'memory-lint', 'note', 'notion-inbox', 'plan', 'review', 'skill-check', 'slack-inbox', 'trello-inbox', 'triage'], or a flow with `nodes`"]
    assert errors_of('[flows.build]\nsolo_model = "zz"\n') == ["flows.build.solo_model: unknown model 'zz'"]


def test_problems_object_names_the_item_and_the_field():
    data = tomllib.loads('[models.a]\ncli = "claude"\nmodel = "m"\neffort = "turbo"\n')
    (problem,) = cfg.problems(data, None)
    assert (problem.where, problem.item, problem.field) == ("models.a.effort", "a", "effort")
    data = tomllib.loads('[models.a]\ncli = "claude"\nmodel = "m"\nfallback = [{ cli = "x", model = "m" }]\n')
    assert cfg.problems(data, None)[0].fb == 0


def test_the_disk_checks_are_in_problems_not_in_validate(tmp_path: Path):
    text = ('[skills]\nuse = ["lean-code", "project:mine", "global:nope"]\n'
            '[agents.x]\nprompt = "roles/x.md"\nskills = ["project:mine"]\n'
            '[agents.y]\nprompt = "builtin:nonesuch"\n')
    data = tomllib.loads(text)
    assert cfg.validate(data) == []
    found = [str(p) for p in cfg.problems(data, tmp_path)]
    assert "agents.x.prompt: no prompt file 'roles/x.md' next to mush.toml" in found
    assert "agents.y.prompt: no built-in prompt 'builtin:nonesuch'" in found
    assert "skills.use: unknown skill 'project:mine'" in found and "skills.use: unknown skill 'global:nope'" in found
    assert "agents.x.skills: unknown skill 'project:mine'" in found
    assert not any("lean-code" in line for line in found)
    (tmp_path / "roles").mkdir()
    (tmp_path / "roles" / "x.md").write_text("# x\n", encoding="utf-8")
    (tmp_path / "skills" / "mine").mkdir(parents=True)
    (tmp_path / "skills" / "mine" / "SKILL.md").write_text("---\nname: mine\n---\nhi\n", encoding="utf-8")
    now = [str(p) for p in cfg.problems(data, tmp_path)]
    assert now == ["agents.y.prompt: no built-in prompt 'builtin:nonesuch'", "skills.use: unknown skill 'global:nope'"]


def test_a_global_skill_is_read_from_the_global_roots(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    root = tmp_path / "global"
    (root / "group" / "deep").mkdir(parents=True)
    (root / "group" / "deep" / "SKILL.md").write_text("x", encoding="utf-8")
    monkeypatch.setenv("MUSH_GLOBAL_SKILLS", str(root))
    data = tomllib.loads('[skills]\nuse = ["global:group/deep", "global:group/none"]\n')
    assert [str(p) for p in cfg.problems(data, tmp_path)] == ["skills.use: unknown skill 'global:group/none'"]


@pytest.mark.parametrize("text, errors", [
    ('[gate]\ncheck = ["ruff check .", "pytest -q"]\n[gate.windows]\nenv = "mise"\ncheck = "pytest -q"', []),
    ('[gate.linux]\nenv = "docker"\nimage = "Dockerfile.test"\ncheck = "pytest"\n[gate.macos]\ncheck = "pytest"', []),
    ('[gate]\nenv = "mise"', ["gate.check: a command, or a list of commands that must all pass"]),
    ('[gate]\ncheck = []', ["gate.check: a command, or a list of commands that must all pass"]),
    ('[gate]\nenv = "docker"\ncheck = "x"', [
        "gate.image: a docker gate needs an image: a Dockerfile in the repo or a pinned image"]),
    ('[gate]\ncheck = "x"\nservices = "c.yml"', ['gate.services: only for env = "docker"']),
    ('[gate]\ncheck = "x"\n[gate.linux]\ncheck = "y"', [
        "gate: target 'linux' is set twice (the table and [gate.linux])"]),
    ('[gate.solaris]\ncheck = "x"', ["gate.solaris: unknown target; targets are ['linux', 'macos', 'windows']",
                                     "gate: needs 'check' or a target table such as [gate.linux]"]),
    ('[gate]\ncheck = "x"\nenv = "docker"\nimage = "i"\ntarget = "windows"', [
        "gate: a docker gate runs Linux containers; its target is linux"]),
    ('[gates.api]\ncheck = "x"', ["[gates.<repo>] is for a hub with [repos]; use [gate]"]),
    ('[notes]\nmax_summary_chars = 0\nmax_body_bytes = "big"', [
        "notes.max_summary_chars: a whole number, 1 or more", "notes.max_body_bytes: a whole number, 1 or more"]),
    ('[notes]\nmax_summary_chars = 120\nmax_body_bytes = 4096', []),
    ('[repos]\napi = { url = "u" }\n[gates.web]\ncheck = "x"', ["gates.web: unknown repo 'web'"]),
])
def test_gate_config(text, errors):
    assert errors_of(text) == errors
