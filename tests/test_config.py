import tomllib
from pathlib import Path

import pytest

from mush import config as cfg

SPEC_EXAMPLE = """
[defaults]
base_url = "http://localhost:8787"

[agents]
claude = { cli = "claude", model = "claude-opus-5-5" }
gpt    = { cli = "codex",  model = "gpt-6.1-sol", base_url = "http://localhost:8787/v1" }
grok   = { cli = "cursor", model = "grok-4.7-high" }
glm    = { api = "openai", model = "glm", base_url = "https://example.invalid/v1", key_env = "ZAI_API_KEY" }
luna   = { cli = "codex",  model = "luna" }

[roles]
propose = ["claude", "gpt", "grok"]
judge   = "luna"
write   = "winner"
review  = ["claude", "gpt", "grok"]
assess  = ["claude", "gpt"]
triage  = "glm"

[flows]
plan   = { council = true }
fix    = { council = false, agent = "gpt" }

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
[agents]
a = { cli = "vim", model = "x" }
b = { cli = "claude" }
[roles]
judge = "nobody"
[tools]
x = 1
""")
    assert errors == [
        "unknown section [tools]",
        "agents.a.cli: 'vim' is not one of ['claude', 'codex', 'cursor']",
        "agents.b: 'model' is required",
        "roles.judge: unknown agent 'nobody'",
    ]


def test_agent_needs_exactly_one_kind():
    assert errors_of('[agents]\nx = { cli = "claude", api = "openai", model = "m" }') == [
        "agents.x: set exactly one of 'cli' or 'api'"]


def test_api_agent_only_in_text_roles():
    text = '[agents]\nglm = { api = "openai", model = "m" }\n[roles]\npropose = ["glm"]\njudge = "glm"\n'
    assert errors_of(text) == [
        "roles.propose: api agent 'glm' has no file access; api agents may only be ['digest', 'judge', 'learn', 'note', 'triage']"]


def test_review_comments_language_only_on_the_review_flow():
    assert errors_of('[flows]\nreview = { comments = "Japanese" }\n') == []
    assert errors_of('[flows]\nreview = { comments = " " }\nbuild = { comments = "Japanese" }\n') == [
        "flows.review.comments: the language of the drafted review comments, e.g. \"Japanese\"",
        "flows.build: unknown key 'comments'"]


def test_cursor_cannot_be_the_fixed_writer():
    text = '[agents]\ng = { cli = "cursor", model = "m" }\n[roles]\nwrite = "g"\n'
    assert errors_of(text) == ["roles.write: agent 'g' cannot write; use a claude or codex agent, or \"winner\""]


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


def test_source_via_must_be_an_agent_with_tools():
    text = '[agents]\nglm = { api = "openai", model = "m" }\n[sources.slack]\nvia = "glm"\n[sources.notion]\n'
    assert errors_of(text) == [
        "sources.slack.via: api agent 'glm' has no connector tools",
        "sources.notion: 'via' is required",
    ]


def test_base_url_falls_back_to_default(tmp_path: Path):
    (tmp_path / "mush.toml").write_text(SPEC_EXAMPLE, encoding="utf-8")
    config = cfg.load(tmp_path / "mush.toml")
    assert config.base_url("claude") == "http://localhost:8787"
    assert config.base_url("gpt") == "http://localhost:8787/v1"


def test_bom_is_accepted(tmp_path: Path):
    (tmp_path / "mush.toml").write_bytes(b"\xef\xbb\xbf" + SPEC_EXAMPLE.encode())
    assert cfg.load(tmp_path / "mush.toml").agents["claude"]["model"] == "claude-opus-5-5"


def test_find_walks_up(tmp_path: Path):
    (tmp_path / "mush.toml").write_text("", encoding="utf-8")
    deep = tmp_path / "a" / "b"
    deep.mkdir(parents=True)
    assert cfg.find(deep) == tmp_path / "mush.toml"


def test_invalid_toml_is_one_error(tmp_path: Path):
    (tmp_path / "mush.toml").write_text("[agents", encoding="utf-8")
    with pytest.raises(cfg.ConfigError) as caught:
        cfg.load(tmp_path / "mush.toml")
    assert len(caught.value.errors) == 1 and caught.value.errors[0].startswith("not valid TOML")


def test_the_config_example_in_the_spec_is_valid():
    import re
    spec = (Path(__file__).parents[1] / "SPEC.md").read_text(encoding="utf-8")
    example = re.search(r"## Config: `mush.toml`\n\n```toml\n(.*?)```", spec, re.S)
    assert example, "SPEC.md has no mush.toml example"
    assert cfg.validate(tomllib.loads(example.group(1))) == []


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
