"""Accounts, sources and models of the person (mush/connections.py), and the window that edits them (mush/app/connect.py)."""

import json
import os
import tomllib

import pytest

from mush import apps, cards, config, connections, inbox, keys, pick, sources, team, workspace
from mush.app import connect, setup
from mush.apps import slack, trello
from mush.tomledit import digest
from mush.ui import providers, state, usage_api

KEYS = {"NEWS_SLACK_TOKEN": "tok-default", "NEWS_TRELLO_KEY": "k0", "NEWS_TRELLO_TOKEN": "t0", "WORK_SLACK": "tok-work",
        "WORK_TK": "k1", "WORK_TT": "t1", "WORK_TW": "w1"}
OWN = '[models.m]\ncli = "claude"\nmodel = "x"\n'


@pytest.fixture(autouse=True)
def fake_keys(monkeypatch):
    for name in list(os.environ):
        if name.startswith(("NEWS_", "MUSH_")) or name in ("ANTHROPIC_API_KEY", "OPENAI_API_KEY"):
            monkeypatch.delenv(name)
    monkeypatch.setattr(keys, "stored", lambda name: None)
    for name, value in KEYS.items():
        monkeypatch.setenv(name, value)


def project(tmp_path, name, text=OWN):
    folder = tmp_path / name
    folder.mkdir()
    (folder / "mush.toml").write_text(text, encoding="utf-8")
    return folder


def shared(text):
    connections.file().write_text(text, encoding="utf-8")


def accounts(a, b):
    return f"""[accounts.work]
app = "slack"
token = "WORK_SLACK"
me = "Aki"
teams = ["@ai"]
[accounts.tw]
app = "trello"
key = "WORK_TK"
token = "WORK_TT"
write_token = "WORK_TW"
[sources.chat]
kind = "slack"
account = "work"
channels = ["#dev"]
projects = [{json.dumps(str(a))}]
[sources.board]
kind = "trello"
account = "tw"
board = "https://trello.com/b/x"
projects = [{json.dumps(str(a))}, {json.dumps(str(b))}]
[sources.plain]
kind = "slack"
channels = ["#gen"]
projects = [{json.dumps(str(a))}]
"""


def load(folder):
    return config.load(folder / "mush.toml")


def test_without_the_file_the_old_key_names_work(tmp_path):
    assert apps.key("slack") == "tok-default" and apps.ready("trello") and not apps.key("trello_write")
    assert load(project(tmp_path, "a")).sources == {}


def test_each_project_gets_its_sources_and_the_accounts_send_their_own_keys(tmp_path):
    a, b = project(tmp_path, "a"), project(tmp_path, "b")
    shared(accounts(a, b))
    one, two = workspace.load(a), workspace.load(b)
    assert list(one.config.sources) == ["chat", "board", "plain"] and list(two.config.sources) == ["board"]
    assert "projects" not in one.config.sources["chat"]
    assert inbox.person(one) == ("Aki", ["@ai"])
    sent = []

    def send(method, url, label, head, params=None, *rest):
        sent.append(head["Authorization"])
        return {"ok": True, "user_id": "U", "url": "https://x/"}
    slack.Slack(send, "work")
    slack.Slack(send)
    assert sent == ["Bearer tok-work", "Bearer tok-default"]
    assert "w1" in trello.Writer(send, cards.account(two)).head["Authorization"] and cards.can_write(two)
    with pytest.raises(apps.AppError, match="write token"):
        trello.Writer(send)


def test_a_source_in_mush_toml_wins(tmp_path):
    a, b = project(tmp_path, "a"), project(tmp_path, "b", OWN + '[sources.board]\nkind = "trello"\nboard = "own"\n')
    shared(accounts(a, b))
    assert load(b).sources["board"] == {"kind": "trello", "board": "own"}


def test_a_missing_key_is_an_error_and_never_the_connector(tmp_path, monkeypatch):
    a = project(tmp_path, "a")
    shared(accounts(a, a))
    monkeypatch.delenv("WORK_SLACK")
    ws, asked = workspace.load(a), []
    result = sources.collect(ws, lambda *x: asked.append(x), "chat", ws.config.sources["chat"], team.whoami({}))
    assert not asked and "WORK_SLACK" in result.errors[0]
    with pytest.raises(Exception, match="account"):
        sources.post_message(ws, None, "chat", ws.config.sources["chat"], "#dev", "x")


@pytest.mark.parametrize("text, want", [
    ('[accounts.w]\napp = "slack"\ntoken = "xoxp-123-secret"\n', "NAME of a key"),
    ("[accounts.w]\ntoken = xoxp-123-secret\n", "cannot read"),
    ('[sources.s]\nkind = "slack"\naccount = "no"\nchannels = ["#a"]\n', "no slack account"),
    ('[sources.s]\nkind = "slack"\n', "missing"),
    ('[sources.s]\nkind = "slack"\nchannels = ["#a"]\nprojects = "x"\n', "list of project")])
def test_a_wrong_file_is_refused_without_showing_a_key(text, want):
    shared(text)
    with pytest.raises(connections.ConnectionsError, match=want) as error:
        connections.load()
    assert "secret" not in str(error.value)


def test_the_list_of_accounts_shows_no_value(tmp_path):
    a = project(tmp_path, "a")
    shared(accounts(a, a))
    text = "\n".join(connections.show())
    assert "WORK_SLACK" in text and "tok-" not in text


@pytest.fixture
def three(tmp_path):
    """a has its own `claude`; b names the shared `gpt`; c has nothing of its own."""
    a = project(tmp_path, "a", '[defaults]\nmodel = "auto"\n[models.claude]\ncli = "claude"\nmodel = "own"\n')
    b = project(tmp_path, "b", '[defaults]\nmodel = "auto"\n[agents.writer]\nmodel = "gpt"\n[rank]\nplan = ["gpt"]\n')
    c = project(tmp_path, "c", "")
    shared(f'[models.claude]\ncli = "claude"\nmodel = "claude-opus-5-5"\nall = true\n'
           f'[models.gpt]\ncli = "codex"\nmodel = "gpt-6.1-sol"\nprojects = [{json.dumps(str(b))}]\n')
    return a, b, c


def test_shared_models_join_and_the_own_model_wins(three):
    a, b, c = three
    assert load(a).data["models"] == {"claude": {"cli": "claude", "model": "own"}}
    assert load(b).data["models"] == {"claude": {"cli": "claude", "model": "claude-opus-5-5"}, "gpt": {"cli": "codex", "model": "gpt-6.1-sol"}}
    assert list(load(c).data["models"]) == ["claude"]
    assert pick.ranking(load(b), "plan")[0] == "gpt"
    assert config.problems(tomllib.loads((b / "mush.toml").read_text(encoding="utf-8")), b) == []
    page = state.state(b / "mush.toml")
    assert [(m["name"], m.get("shared")) for m in page["models"]] == [("claude", True), ("gpt", True)] and not page["errors"]


def test_one_order_for_every_project(three):
    c = three[2]
    status, _ = usage_api.set_rank(c / "mush.toml", {"class": "write", "names": ["claude"], "scope": "person",
                                                     "base": digest((c / "mush.toml").read_bytes())}, False)
    assert status == 200 and pick.user_rank() == {"write": ["claude"]}


def test_the_window_refuses_a_change_that_breaks_a_project(three):
    before = connections.file().read_bytes()
    base = connect.report(three)["base"]
    for change in (lambda: connect.remove({"what": "models", "name": "gpt", "base": base}),
                   lambda: connect.save_model({"name": "gpt", "by": "cli:codex", "model": "m", "projects": [], "base": base})):
        with pytest.raises(connections.ConnectionsError, match="b: "):
            change()
        assert connections.file().read_bytes() == before


def test_the_window_saves_a_model_with_its_own_key(three):
    c = three[2]
    def save(**body):
        connect.save_model({"base": connect.report(three)["base"], **body})
    save(new=True, name="work-api", by="api:openai", model="gpt-6.1-sol", key="OPENAI_WORK", all=False, projects=[str(c)])
    assert load(c).data["models"]["work-api"] == {"api": "openai", "model": "gpt-6.1-sol", "key_env": "OPENAI_WORK"}
    assert "OPENAI_WORK" in providers.key_names({}, "openai", c)
    before = connections.file().read_bytes()
    with pytest.raises(connections.ConnectionsError) as error:
        save(name="work-api", by="api:openai", model="x", key="sk-abc123secret")
    assert "abc123" not in str(error.value) and connections.file().read_bytes() == before
    with pytest.raises(connections.ConnectionsError):
        save(new=True, name="gpt", by="cli:codex", model="m")
    save(name="gpt", by="cli:codex", model="gpt-6.1-sol", effort="high", off=True, all=True)
    assert connections.load()["models"]["gpt"] == {"cli": "codex", "model": "gpt-6.1-sol", "effort": "high", "off": True, "all": True}


def test_a_wrong_shared_file_stops_a_run_but_opens_the_project(three):
    shared('[models.x]\ncli = "claude"\n')
    with pytest.raises(config.ConfigError, match="'model' is required"):
        load(three[2])
    assert setup.look(three[0])["ok"]
