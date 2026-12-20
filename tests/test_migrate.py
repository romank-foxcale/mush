"""`mush migrate`: the old shape to the new one (plan: ui-integration, phase 1), and the block edits of `mush.tomledit`."""

import json
import tomllib
from pathlib import Path

import pytest

from mush import cli
from mush import config as cfg
from mush import migrate
from mush import tomledit as te
from mush.agents import skills

OLD = """# mush workspace: a comment on top

[defaults]
base_url = "http://localhost:8787"   # the local Headroom proxy

[agents]
# the main writer
claude = { cli = "claude", model = "opus", fallback = ["gpt"], escalate = "claude-max" }   # stays on its line
claude-max = { cli = "claude", model = "opus", effort = "max", fallback = ["gpt"] }
sonnet = { cli = "claude", model = "sonnet", fallback = ["claude"], escalate = "claude" }
gpt = { cli = "codex", model = "gpt", base_url = "http://localhost:8787/v1", fallback = ["claude"], escalate = "gpt-max" }
gpt-max = { cli = "codex", model = "gpt", base_url = "http://localhost:8787/v1", effort = "xhigh" }
cursor = { cli = "cursor", model = "grok", fallback = ["gpt", "claude"] }
glm = { api = "openai", model = "glm", key_env = "ZAI_API_KEY" }

[roles]
planner  = "gpt"                 # writes the plan
critique = ["claude", "cursor"]
write    = "claude"
propose  = ["claude", "gpt"]
review   = ["gpt", "gpt", "cursor"]
assess   = ["claude", "gpt"]
judge    = "gpt"
triage   = "glm"
note     = "sonnet"
digest   = "sonnet"

[flows]
build = { council = false, agent = "gpt" }   # solo by default
review = { comments = "Japanese" }

[flows.pr]
extra_checks = "ask"

[repos]
app = { url = "github.com/acme/app", branch = "develop" }

[style]
file = "~/.agents/style.md"   # personal

[gate]
env = "none"
check = "pytest -q"
"""


def migrated(text: str = OLD, root: Path | None = None) -> tuple[migrate.Result, dict]:
    result = migrate.migrate_text(text, root)
    return result, tomllib.loads(result.text)


def test_the_result_is_a_valid_file_and_keeps_the_comments():
    result, data = migrated()
    assert result.changed and cfg.problems(data, None) == []
    for comment in ("# mush workspace: a comment on top", "# the local Headroom proxy", "# the main writer",
                    "# stays on its line", "# writes the plan", "# solo by default", "# personal"):
        assert comment in result.text, comment


def test_blocks_that_do_not_change_stay_byte_for_byte():
    result, _ = migrated()
    for block in ("[defaults]\nbase_url = \"http://localhost:8787\"   # the local Headroom proxy\n",
                  '[flows.pr]\nextra_checks = "ask"\n', '[repos]\napp = { url = "github.com/acme/app", branch = "develop" }\n',
                  '[gate]\nenv = "none"\ncheck = "pytest -q"\n'):
        assert block in result.text


# Format map, one row per old key: (what the old file has, a check on the new data)
ROWS = [
    ("model entry", lambda d: d["models"]["gpt"] == {
        "cli": "codex", "model": "gpt", "base_url": "http://localhost:8787/v1",
        "escalate": {"effort": "xhigh"}, "fallback": [{"cli": "claude", "model": "opus"}]}),
    ("api entry", lambda d: d["models"]["glm"] == {"api": "openai", "model": "glm", "key_env": "ZAI_API_KEY"}),
    ("escalate by effort", lambda d: d["models"]["claude"]["escalate"] == {"effort": "max"}),
    ("escalate to another model", lambda d: d["models"]["sonnet"]["escalate"] == {"cli": "claude", "model": "opus"}),
    ("roles.planner", lambda d: d["agents"]["draft"]["model"] == "gpt" == d["agents"]["planner"]["model"]),
    ("roles.judge", lambda d: all(d["agents"][a]["model"] == "gpt" for a in (
        "judge", "assess-judge", "plan-judge", "review-judge", "check-judge"))),
    ("roles.propose", lambda d: d["agents"]["propose"]["model"] == ["claude", "gpt"] == d["agents"]["investigate"]["model"]),
    ("roles.review", lambda d: d["agents"]["review"]["model"] == ["gpt", "gpt", "cursor"] == d["agents"]["check"]["model"]),
    ("roles.write", lambda d: d["agents"]["writer"]["model"] == "claude" == d["agents"]["test-first"]["model"]),
    ("roles.critique", lambda d: d["agents"]["critique"]["model"] == ["claude", "cursor"]),
    ("roles.assess", lambda d: d["agents"]["assess"]["model"] == ["claude", "gpt"]),
    ("roles.triage", lambda d: d["agents"]["triage"]["model"] == "glm"),
    ("roles.note and digest", lambda d: d["agents"]["note"]["model"] == "sonnet" == d["agents"]["digest"]["model"]),
    ("note and digest are read by the person", lambda d: d["agents"]["note"]["style"] == "user"
     and d["agents"]["digest"]["style"] == "user" and "style" not in d["agents"]["writer"]),
    ("prompt, tools, output from the role file", lambda d: d["agents"]["writer"] == {
        "prompt": "builtin:write", "skills": ["lean-code", "test"], "output": "RESULT:", "tools": "write",
        "model": "claude"}
     and d["agents"]["propose"]["output"] == "PROPOSAL:" and d["agents"]["review"]["tools"] == "read"),
    ("skills of the front matter go to [skills].use", lambda d: set(d["skills"]["use"]) >= {"lean-code", "test", "debug"}),
    ("a role that is not set gives no block", lambda d: "learn" not in d["agents"] and "sceptic" not in d["agents"]),
    ("[flows] build = {...}", lambda d: d["flows"]["build"] == {"council": False, "solo_model": "gpt"}),
    ("[flows] review = {...}", lambda d: d["flows"]["review"] == {"comments": "Japanese"}),
    ("[flows.pr]", lambda d: d["flows"]["pr"] == {"extra_checks": "ask"}),
    ("[style] file", lambda d: d["style"] == {"to_agents": "~/.agents/style.md", "to_user": "~/.agents/style.md"}),
    ("[defaults], [repos], [gate]", lambda d: d["defaults"]["base_url"] == "http://localhost:8787"
     and d["repos"]["app"]["branch"] == "develop" and d["gate"]["check"] == "pytest -q"),
]


@pytest.mark.parametrize("name, check", ROWS, ids=[r[0] for r in ROWS])
def test_each_old_key_maps_to_its_new_key(name, check):
    assert check(migrated()[1])


def test_the_bom_and_crlf_are_kept():
    text = "﻿" + OLD.replace("\n", "\r\n")
    result = migrate.migrate_text(text)
    assert result.text.startswith("﻿[") or result.text.startswith("﻿# mush")
    assert "\r\n" in result.text and "\n" not in result.text.replace("\r\n", "")
    assert cfg.problems(tomllib.loads(result.text.removeprefix("﻿")), None) == []


def reference_chain(agents: dict, name: str) -> list[str]:
    """The old `Flow.fallbacks` order, written out again: the agent's list, then theirs, each once."""
    order, queue = [], list(agents[name].get("fallback", []))
    while queue:
        other = queue.pop(0)
        if other != name and other not in order and other in agents:
            order.append(other)
            queue += agents[other].get("fallback", [])
    return order


@pytest.mark.parametrize("fallbacks", [
    {"a": ["b"], "b": []},  # one
    {"a": ["b"], "b": ["c"], "c": []},  # a chain of two after a
    {"a": ["b"], "b": ["c"], "c": ["d"], "d": []},  # a chain of three
    {"a": ["b", "c"], "b": ["c", "d"], "c": ["a"], "d": ["b"]},  # chains of chains, a loop, a repeat
])
def test_the_flattened_fallback_order_equals_the_old_chain(fallbacks):
    models = {n: {"cli": "claude", "model": n, "fallback": f} for n, f in fallbacks.items()}
    text = "[agents]\n" + "".join(f"{n} = {te.value_text(m)}\n" for n, m in models.items())
    config = cfg.Config(None, migrated(text)[1])
    for name in models:
        flattened = [config.models[f]["model"] for f in config.fallbacks(name)]
        assert flattened == reference_chain(models, name), name


def test_it_is_idempotent_on_a_new_file():
    first, _ = migrated()
    again = migrate.migrate_text(first.text)
    assert not again.changed and again.text == first.text


def test_a_new_file_is_left_alone_even_with_odd_spacing():
    text = '[models.a]\ncli="claude"\nmodel =   "m"   # c\n\n\n[agents.writer]\nprompt = "roles/writer.md"\n'
    result = migrate.migrate_text(text)
    assert not result.changed and result.text == text


def test_a_hash_in_a_string_is_not_a_comment():
    text = '[agents]\na = { cli = "claude", model = "m#1" }   # real\n[style]\nfile = "a#b.md"   # real\n'
    result, data = migrated(text)
    assert data["models"]["a"]["model"] == "m#1" and data["style"]["to_user"] == "a#b.md"
    assert result.text.count("# real") == 2


def test_a_flow_override_with_steps_is_named(tmp_path: Path):
    (tmp_path / ".mush" / "flows").mkdir(parents=True)
    (tmp_path / ".mush" / "flows" / "build.toml").write_text("steps = []\n", encoding="utf-8")
    result = migrate.migrate_text(OLD, tmp_path)
    assert any("build.toml" in note and "steps" in note for note in result.notes)


def test_an_unknown_role_is_dropped_with_a_note():
    result, _ = migrated('[agents]\na = { cli = "claude", model = "m" }\n[roles]\nmystery = "a"\n')
    assert any("mystery" in note for note in result.notes)


# --- the command ---------------------------------------------------------------------------------------------
@pytest.fixture
def hub(tmp_path: Path) -> Path:
    (tmp_path / "mush.toml").write_text(OLD, encoding="utf-8", newline="\n")
    return tmp_path


def run_migrate(hub: Path, *args: str, monkeypatch, capsys) -> tuple[int, str]:
    monkeypatch.chdir(hub)
    code = cli.main(["migrate", *args]) if "--dry-run" not in args else cli.main(["--dry-run", "migrate", *[
        a for a in args if a != "--dry-run"]])
    return code, capsys.readouterr().out


def make_run(hub: Path, run_id: str, status: str, blocked: list[str] | None = None) -> Path:
    folder = hub / ".mush" / "runs" / run_id
    folder.mkdir(parents=True)
    (folder / "state.json").write_text(json.dumps({"id": run_id, "flow": "build", "task": "t", "status": status,
                                                   "reason": "", "blocked": blocked or [], "results": {}, "calls": []}),
                                       encoding="utf-8")
    return folder


def test_dry_run_shows_the_diff_and_writes_nothing(hub, monkeypatch, capsys):
    code, out = run_migrate(hub, "--dry-run", monkeypatch=monkeypatch, capsys=capsys)
    assert code == 0 and "+[models.claude]" in out and "-[roles]" in out and "would write" in out
    assert (hub / "mush.toml").read_text(encoding="utf-8") == OLD and not (hub / migrate.BACKUP).exists()


def test_yes_writes_the_file_and_the_backup(hub, monkeypatch, capsys):
    code, out = run_migrate(hub, "--yes", monkeypatch=monkeypatch, capsys=capsys)
    assert code == 0, out
    assert (hub / migrate.BACKUP).read_text(encoding="utf-8") == OLD
    assert cfg.load(hub / "mush.toml").models["claude"]["model"] == "opus"
    code, out = run_migrate(hub, "--yes", monkeypatch=monkeypatch, capsys=capsys)
    assert code == 0 and "already in the new format" in out  # idempotent


def test_without_yes_and_without_a_terminal_it_asks_nobody_and_writes_nothing(hub, monkeypatch, capsys):
    code, out = run_migrate(hub, monkeypatch=monkeypatch, capsys=capsys)
    assert code == 1 and "run again with --yes" in out
    assert (hub / "mush.toml").read_text(encoding="utf-8") == OLD and not (hub / migrate.BACKUP).exists()


def test_the_command_asks_and_a_no_writes_nothing(hub, capsys):
    said = []
    assert migrate.run(hub / "mush.toml", confirm=lambda q: False, say=said.append) == 1
    assert "not written" in said and (hub / "mush.toml").read_text(encoding="utf-8") == OLD
    assert migrate.run(hub / "mush.toml", confirm=lambda q: True, say=said.append) == 0
    assert (hub / migrate.BACKUP).exists()


def test_an_existing_backup_is_never_overwritten(hub, monkeypatch, capsys):
    (hub / migrate.BACKUP).write_text("precious", encoding="utf-8")
    code, out = run_migrate(hub, "--yes", monkeypatch=monkeypatch, capsys=capsys)
    assert code == 1 and "does not overwrite" in out
    assert (hub / migrate.BACKUP).read_text(encoding="utf-8") == "precious"
    assert (hub / "mush.toml").read_text(encoding="utf-8") == OLD


@pytest.mark.parametrize("status", ["waiting", "running", "blocked"])
def test_it_refuses_while_a_run_is_waiting_running_or_blocked(hub, monkeypatch, capsys, status):
    make_run(hub, "20261201-000000-build-aaaa", status)
    code, out = run_migrate(hub, "--yes", monkeypatch=monkeypatch, capsys=capsys)
    assert code == 1 and "20261201-000000-build-aaaa" in out and "--stop-runs" in out
    assert (hub / "mush.toml").read_text(encoding="utf-8") == OLD and not (hub / migrate.BACKUP).exists()


def test_a_finished_run_does_not_block_it(hub, monkeypatch, capsys):
    for status in ("done", "failed", "stopped", "rejected"):
        make_run(hub, f"20261201-000000-build-{status[:4]}", status)
    assert run_migrate(hub, "--yes", monkeypatch=monkeypatch, capsys=capsys)[0] == 0


def test_stop_runs_stops_them_and_lifts_the_block_of_their_trees(hub, monkeypatch, capsys):
    from mush import workspace as ws
    from mush.gates import stamps

    folder = make_run(hub, "20261201-000000-build-aaaa", "waiting", blocked=["tree1"])
    make_run(hub, "20261201-000000-build-bbbb", "done")
    space = ws.Workspace(hub, cfg.Config(hub / "mush.toml", {}))
    stamps.block(space, "tree1", "a build is not finished")
    assert stamps.blocked(space, "tree1")
    code, out = run_migrate(hub, "--yes", "--stop-runs", monkeypatch=monkeypatch, capsys=capsys)
    assert code == 0 and "stopped run 20261201-000000-build-aaaa" in out
    state = json.loads((folder / "state.json").read_text(encoding="utf-8"))
    assert state["status"] == "stopped" and state["blocked"] == []
    assert stamps.blocked(space, "tree1") is None
    assert (hub / migrate.BACKUP).exists() and "[models.claude]" in (hub / "mush.toml").read_text(encoding="utf-8")


def test_dry_run_with_a_run_says_it_would_refuse_and_changes_nothing(hub, monkeypatch, capsys):
    folder = make_run(hub, "20261201-000000-build-aaaa", "waiting")
    code, out = run_migrate(hub, "--dry-run", "--stop-runs", monkeypatch=monkeypatch, capsys=capsys)
    assert code == 0 and "1 run(s) are waiting" in out
    assert json.loads((folder / "state.json").read_text(encoding="utf-8"))["status"] == "waiting"


def test_a_result_with_a_problem_is_not_written(hub, monkeypatch, capsys):
    text = OLD.replace('write    = "claude"', 'write    = "cursor"')  # cursor cannot write
    (hub / "mush.toml").write_text(text, encoding="utf-8")
    code, out = run_migrate(hub, "--yes", monkeypatch=monkeypatch, capsys=capsys)
    assert code == 1 and "has problems; nothing is written" in out and "cannot write" in out
    assert (hub / "mush.toml").read_text(encoding="utf-8") == text and not (hub / migrate.BACKUP).exists()


def test_a_file_that_is_not_toml_is_one_clear_error(hub, monkeypatch, capsys):
    (hub / "mush.toml").write_text("[agents\n", encoding="utf-8")
    code, out = run_migrate(hub, "--yes", monkeypatch=monkeypatch, capsys=capsys)
    assert code == 1 and "not valid TOML" in out


# --- tomledit ------------------------------------------------------------------------------------------------
SAMPLE = '''﻿# top
[defaults]
base_url = "x#y"   # c1

[agents]
a = { cli = "claude", model = "m" }  # note
long = [
  "[x]",   # in an array
  "b",
]
s = """
[not_a_header]
"""

["we.ird"]   # tail
[[items]]
n = 1
[flows.pr]
extra_checks = "ask"
'''


@pytest.mark.parametrize("newline", ["\n", "\r\n"])
def test_parse_and_render_give_back_every_byte(newline):
    text = SAMPLE.replace("\n", newline)
    parsed = te.parse(text)
    assert parsed.render() == text and parsed.bom and parsed.newline == newline
    assert [b.path for b in parsed.blocks] == [None, ("defaults",), ("agents",), ("we.ird",), ("[[]]", "items"),
                                               ("flows", "pr")]
    tomllib.loads(parsed.render().removeprefix("﻿"))


def test_blocks_know_their_keys_and_comments():
    parsed = te.parse(SAMPLE)
    agents = parsed.find("agents")
    assert agents.keys() == ["a", "long", "s"] and agents.get("a").comment == "# note"
    assert parsed.find("defaults").get("base_url").comment == "# c1" and parsed.index("flows", "pr") == 5
    assert parsed.find("nope") is None and parsed.find("we.ird").lines[0].comment == "# tail"


def test_new_blocks_align_the_equals_and_write_inline_lists():
    block = te.new_block(("models", "a b"), [("cli", "claude"), ("model", "m"), ("fallback", [{"cli": "codex", "model": "x"}]),
                                              ("use", ["a", "b"])], comment="# note")
    text = "".join(line.text for line in block.lines)
    assert text.splitlines()[0] == '[models."a b"]   # note'
    assert 'cli      = "claude"' in text and "fallback = [\n  { cli = \"codex\", model = \"x\" },\n]" in text
    assert 'use      = [\n  "a",\n  "b",\n]' in text
    tomllib.loads(text)


def test_value_text_covers_the_toml_types():
    assert te.value_text({"a": [1, True, "x", {"b": 2.5}], "c d": {}}) == '{ a = [1, true, "x", { b = 2.5 }], "c d" = {} }'
    with pytest.raises(TypeError):
        te.value_text(object())


def test_spaced_puts_one_blank_line_between_blocks():
    one = te.new_block(("a",), [("x", 1)])
    two = te.new_block(("b",), [("y", 2)])
    text = "".join(line.text for b in te.spaced([one, two]) for line in b.lines)
    assert text == "[a]\nx = 1\n\n[b]\ny = 2\n"


def test_the_builtin_skill_names_are_real_folders():
    for agent in ("write", "propose", "debug"):
        assert agent  # the migrate table names these built-in skills; each must exist
    for names in (["lean-code", "test"], ["debug", "test", "lean-code"], ["test", "debug"]):
        for name in names:
            assert skills.locate(name, None) is not None, name


# --- models hold only what mush cannot know (plans/flows.md step 8)

AUTO_MODELS = """[defaults]
model = "auto"

[models.claude]
cli      = "claude"
model    = "claude-opus-5-5"
escalate = { effort = "max" }
fallback = [
  { cli = "codex", model = "gpt-6.1-sol" },
]

[models.claude-max]   # the stronger agent for a stuck step
cli    = "claude"
model  = "claude-opus-5-5"
effort = "max"

[models.gpt]
cli   = "codex"
model = "gpt-6.1-sol"
effort = "high"

[models.gpt-hi]
cli    = "codex"
model  = "gpt-6.1-sol"
effort = "xhigh"
"""


def test_models_lose_their_fallbacks_and_unused_effort_copies():
    from mush import migrate as mig
    text = AUTO_MODELS + '\n[rank]\nreview = ["gpt-hi"]\n'
    out, notes = mig.models_text(text)
    data = tomllib.loads(out)
    assert set(data["models"]) == {"claude", "gpt", "gpt-hi"}   # gpt-hi is named in [rank]: kept
    assert data["models"]["claude"] == {"cli": "claude", "model": "claude-opus-5-5"}
    assert any("claude-max" in n for n in notes)
    assert mig.models_text(out) == (out, [])   # a second run changes nothing


def test_models_are_kept_as_they_are_without_model_auto():
    from mush import migrate as mig
    text = AUTO_MODELS.replace('model = "auto"', 'model = "claude"')
    assert mig.models_text(text) == (text, [])
