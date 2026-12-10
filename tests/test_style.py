from pathlib import Path

import pytest

from mush import agents, notes, style
from mush import config as cfg
from mush import workspace as ws
from mush.agents import Access, Request
from mush.sandbox.call import Result
from mush.team import Team

PLAIN_MARKER = "Short by default. Give details only when the reader asks for them"


def config(tmp_path: Path, text: str = "") -> cfg.Config:
    (tmp_path / "mush.toml").write_text(text, encoding="utf-8")
    return cfg.Config(tmp_path / "mush.toml", cfg.tomllib.loads(text))


def test_the_default_is_the_built_in_plain_style(tmp_path: Path):
    text = style.load(config(tmp_path))
    assert text.startswith("# How to write") and PLAIN_MARKER in text
    assert "Keep every \"not\", \"never\", \"no\" and \"only\"" in text


def test_none_turns_the_style_off(tmp_path: Path):
    c = config(tmp_path, '[style]\nto_agents = "none"\n')
    assert style.load(c) == "" and style.section(style.safe(c)) == ""


def test_a_file_from_the_workspace_or_the_home_folder(tmp_path: Path, monkeypatch):
    (tmp_path / "our-style.md").write_bytes("﻿# Ours\r\n\r\n- Be brief.\r\n".encode())
    assert style.load(config(tmp_path, '[style]\nto_agents = "our-style.md"\n')) == "# Ours\n\n- Be brief."
    home = tmp_path / "home"
    (home / ".agents").mkdir(parents=True)
    (home / ".agents" / "style.md").write_text("# Mine\n", encoding="utf-8")
    monkeypatch.setenv("USERPROFILE", str(home))
    monkeypatch.setenv("HOME", str(home))
    assert style.load(config(tmp_path, '[style]\nto_agents = "~/.agents/style.md"\n')) == "# Mine"


@pytest.mark.parametrize("value, error", [
    ("missing.md", "style file missing.md does not exist"),
    ("fancy", "style 'fancy' is not built in; built-in styles: plain, or none"),
    ("http://example.com/s.md", "style http://example.com/s.md: only https URLs"),
])
def test_a_broken_style_is_an_error_but_agents_get_the_built_in_style(tmp_path: Path, value: str, error: str):
    c = config(tmp_path, f'[style]\nto_agents = "{value}"\n')
    with pytest.raises(style.StyleError, match=error.replace("(", r"\(")):
        style.load(c)
    assert PLAIN_MARKER in style.safe(c)


def test_a_style_above_the_size_limit_is_refused(tmp_path: Path):
    (tmp_path / "big.md").write_text("x" * (style.MAX_BYTES + 1), encoding="utf-8")
    with pytest.raises(style.StyleError, match="more than 8192 bytes"):
        style.load(config(tmp_path, '[style]\nto_agents = "big.md"\n'))


def test_a_url_is_fetched_once_and_read_from_the_copy(tmp_path: Path):
    url = "https://github.com/acme/style/blob/main/style.md"
    c = config(tmp_path, f'[style]\nto_agents = "{url}"\n')
    asked = []
    fetcher = lambda u: asked.append(u) or "# Shared\n"
    assert style.load(c, fetcher=fetcher) == "# Shared"
    assert (tmp_path / style.CACHE).read_text(encoding="utf-8") == "# Shared\n"
    assert style.load(c, fetcher=fetcher) == "# Shared" and len(asked) == 1  # the copy, no second fetch
    style.load(c, refresh=True, fetcher=fetcher)
    assert len(asked) == 2
    assert style.raw_url(url) == "https://raw.githubusercontent.com/acme/style/main/style.md"


def test_a_failed_fetch_names_the_url(tmp_path: Path):
    def offline(url):
        raise OSError("no network")
    c = config(tmp_path, '[style]\nto_agents = "https://example.com/s.md"\n')
    with pytest.raises(style.StyleError, match="https://example.com/s.md: cannot fetch it: OSError: no network"):
        style.load(c, fetcher=offline)


def test_config_refuses_an_empty_style(tmp_path: Path):
    assert cfg.validate({"style": {"to_agents": ""}}) == ['style.to_agents: "plain", "none", a path or an https URL']
    assert cfg.validate({"style": {"to_agents": "plain", "other": 1}}) != []


def test_every_agent_prompt_ends_with_the_style_except_collect(tmp_path: Path, monkeypatch):
    (tmp_path / "our-style.md").write_text("# OUR-STYLE-MARKER\n", encoding="utf-8")
    c = config(tmp_path, '[models]\nclaude = { cli = "claude", model = "m" }\n[style]\nto_agents = "our-style.md"\n')
    seen = []
    monkeypatch.setattr(agents.sandbox, "run", lambda call, eng: seen.append(call.stdin) or Result(0, "", "", 0.1, False))
    monkeypatch.setattr(agents.sandbox, "network_for", lambda *a: type("N", (), {
        "base_url": None, "hosts": [], "ports": [], "env": {}})())
    agents.call(c, object(), "img", "claude", Request("TASK", None, Access.TEXT))
    assert seen[-1].startswith("TASK") and seen[-1].rstrip().endswith("# OUR-STYLE-MARKER")
    assert agents.styled(c, Request("TASK", None, Access.COLLECT)).prompt == "TASK"
    assert agents.styled(c, Request(" \n", None, Access.TEXT)).prompt == " \n"  # the CLI still refuses it


def test_sync_writes_the_style_into_agents_md(tmp_path: Path):
    root = tmp_path / "ws"
    root.mkdir()
    ws.init(root, [])
    w = ws.load(root)
    result = notes.sync(w, Team(w.config.data), [])
    text = (root / "AGENTS.md").read_text(encoding="utf-8")
    assert result.errors == [] and "\n## How to write\n" in text and PLAIN_MARKER in text
    assert text.index("## Use mush first") < text.index("## How to write") < text.index("## Rules")


def test_sync_with_a_broken_style_warns_and_uses_the_built_in_one(tmp_path: Path):
    root = tmp_path / "ws"
    root.mkdir()
    ws.init(root, [])
    (root / "mush.toml").write_text('[style]\nto_agents = "gone.md"\n', encoding="utf-8")
    w = ws.load(root)
    result = notes.sync(w, Team(w.config.data), [])
    assert "style file gone.md does not exist; using the built-in style" in result.warnings
    assert PLAIN_MARKER in (root / "AGENTS.md").read_text(encoding="utf-8")


def test_an_agent_picks_the_style_slot_of_its_reply(tmp_path: Path, monkeypatch):
    (tmp_path / "for-agents.md").write_text("# AGENTS-SLOT\n", encoding="utf-8")
    (tmp_path / "for-user.md").write_text("# USER-SLOT\n", encoding="utf-8")
    c = config(tmp_path, '[models.claude]\ncli = "claude"\nmodel = "m"\n'
                         '[agents.note]\nprompt = "builtin:note"\nstyle = "user"\n[agents.judge]\nprompt = "builtin:judge"\n'
                         '[style]\nto_agents = "for-agents.md"\nto_user = "for-user.md"\n')
    assert c.style_slot("note") == "to_user" and c.style_slot("judge") == "to_agents" and c.style_slot(None) == "to_agents"
    assert style.load(c) == "# AGENTS-SLOT" and style.load(c, slot="to_user") == "# USER-SLOT"
    seen = []
    monkeypatch.setattr(agents.sandbox, "run", lambda call, eng: seen.append(call.stdin) or Result(0, "", "", 0.1, False))
    monkeypatch.setattr(agents.sandbox, "network_for", lambda *a: type("N", (), {
        "base_url": None, "hosts": [], "ports": [], "env": {}})())
    agents.call(c, object(), "img", "claude", Request("ONE", None, Access.TEXT, style=c.style_slot("note")))
    agents.call(c, object(), "img", "claude", Request("TWO", None, Access.TEXT))
    assert seen[0].rstrip().endswith("# USER-SLOT") and seen[1].rstrip().endswith("# AGENTS-SLOT")


def test_sync_writes_the_to_agents_style_and_keeps_the_user_slot_copy(tmp_path: Path):
    root = tmp_path / "ws"
    root.mkdir()
    ws.init(root, [])
    (root / "mush.toml").write_text('[style]\nto_agents = "none"\nto_user = "plain"\n', encoding="utf-8")
    w = ws.load(root)
    notes.sync(w, Team(w.config.data), [])
    assert PLAIN_MARKER not in (root / "AGENTS.md").read_text(encoding="utf-8")
    assert PLAIN_MARKER in style.load(w.config, slot="to_user")
