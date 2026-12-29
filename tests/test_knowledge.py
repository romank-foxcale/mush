"""Facts from the inbox (mush/knowledge.py): proposals stay in the topic, and only a yes writes to the memory."""

import json
from types import SimpleNamespace

import pytest

from mush import company, inbox, knowledge, notes
from mush.config import Config
from mush.workspace import Workspace

LINK, DOC = "https://x.slack.com/archives/C0123456789/p1", "https://x.slack.com/files/U1/F1/design.html"
ID = "slack:C0123456789/1796000000.000100"


@pytest.fixture
def ws(tmp_path):
    (tmp_path / "mush.toml").write_text("", encoding="utf-8")
    (tmp_path / "memory").mkdir()
    space = Workspace(tmp_path, Config(tmp_path / "mush.toml", {"models": {"c": {"cli": "claude", "model": "m"}}, "defaults": {"model": "c"}, "areas": {"ai": {}}}))
    with inbox.change(space, "slack") as data:
        data["items"].append({"id": ID, "source": "slack", "channel": "#dev", "title": "Design", "summary": "s", "people": [], "link": LINK,
                              "latest": "1796000000.000100", "who": "me", "suggest": "lesson", "status": "new", "made": [],
                              "docs": [{"name": "design.html", "link": DOC, "message": LINK + "?thread_ts=1", "read": "all", "points": ["Rank all."], "why": ""}]})
    return space


def propose(ws, *facts, none=()):
    asked = []
    text = json.dumps({"facts": list(facts), "none": list(none)})
    done = knowledge.propose(ws, "slack", [], lambda a, r: (asked.append(r.prompt), SimpleNamespace(ok=True, text=text, error=""))[1], lambda s: None)
    return done, asked[0]


def test_a_changed_fact_replaces_the_old_one_and_keeps_its_sources(ws):
    old = company.save(ws, "Only documents with no batch get a rank.", LINK)
    done, prompt = propose(ws, {"topic": ID, "summary": "Every document gets a rank.", "body": "Phase 2 needs it.", "document": "design.html",
                                "area": "ai", "since": "2026-12-22", "replaces": old}, {"topic": "slack:other", "summary": "x"})
    assert done == {"topics": 1, "facts": 1, "failed": 0} and old in prompt and "Rank all." in prompt
    assert len(notes.load(ws)) == 1   # nothing is written before a yes
    path = knowledge.decide(ws, ID, 0, "save")
    by_path = {n.path: n for n in notes.load(ws)}
    assert by_path[old].get("status") == "superseded" and by_path[old].get("superseded_by") == path
    new = by_path[path]
    assert (new.get("source"), new.get("since"), new.area) == (DOC, "2026-12-22", "ai")
    assert LINK in new.body and LINK + "?thread_ts=1" in new.body and not notes.validate(ws, list(by_path.values()))
    with pytest.raises(KeyError):
        knowledge.decide(ws, ID, 0, "save")   # once


def test_a_skipped_fact_writes_nothing_and_a_topic_is_asked_once(ws):
    propose(ws, {"topic": ID, "summary": "A fact.", "replaces": "memory/none.md"})
    assert inbox.load(ws, "slack")["items"][0]["facts"][0]["replaces"] == ""   # an unknown path replaces nothing
    assert knowledge.decide(ws, ID, 0, "skip") == "" and notes.load(ws) == []
    with pytest.raises(inbox.InboxError):
        propose(ws)


def test_auto_moves_to_the_next_model_when_a_limit_stops_the_first(tmp_path, monkeypatch):
    from mush import health, pick
    from mush.agents import Access, Request
    monkeypatch.setattr(health, "STATE", tmp_path)
    models = {"sonnet": {"cli": "claude", "model": "claude-sonnet-5-5"}, "opus": {"cli": "claude", "model": "claude-opus-5-5"},
              "gpt": {"cli": "codex", "model": "gpt-6.1-sol"}}
    config, asked = Config(tmp_path / "mush.toml", {"models": models, "defaults": {"model": "auto"}}), []

    def call(name, request):
        asked.append(name)
        bad = models[name]["cli"] == "claude"
        return SimpleNamespace(ok=not bad, text="{}", error="You've hit your limit · resets 11pm" if bad else "")

    name, reply = pick.ask(config, "light", call, Request("p", None, Access.TEXT))
    assert (name, reply.ok, asked) == ("gpt", True, ["sonnet", "gpt"])   # opus has the same subscription: not asked
    asked.clear()
    assert pick.ask(config, "light", call, Request("p", None, Access.TEXT))[0] == "gpt" and asked == ["gpt"]   # marked as down
    assert pick.able(config, "light", Access.COLLECT) == ["sonnet", "opus"]   # only claude has the connectors


def states(ws):
    return [f["state"] for f in inbox.load(ws, "slack")["items"][0]["facts"]]


def active(ws):
    return sorted(n.get("summary") for n in notes.load(ws) if n.get("status") == "active")


def test_only_decided_facts_that_replace_nothing_are_saved_alone_and_not_while_a_run_waits(ws, monkeypatch):
    old = company.save(ws, "A token is for a company.", LINK)
    propose(ws, {"topic": ID, "summary": "Nine shots.", "decided": True}, {"topic": ID, "summary": "Short tokens.", "decided": False},
            {"topic": ID, "summary": "A token is for a device.", "decided": True, "replaces": old}, {"topic": ID, "summary": "Not said."})
    with monkeypatch.context() as patch:
        patch.setattr(knowledge, "held", lambda ws: ["a run"])
        assert knowledge.auto_save(ws) == 0
    assert knowledge.auto_save(ws) == 1 and states(ws) == ["saved", "waiting", "open", "waiting"]
    assert active(ws) == ["A token is for a company.", "Nine shots."]


def test_a_fact_that_is_not_right_goes_comes_back_and_can_be_corrected(ws):
    old = company.save(ws, "A token is for a company.", LINK)
    propose(ws, {"topic": ID, "summary": "A token is for a device.", "decided": True, "replaces": old})
    knowledge.decide(ws, ID, 0, "save")
    knowledge.wrong(ws, ID, 0)
    assert active(ws) == ["A token is for a company."] and states(ws) == ["wrong"]
    knowledge.right(ws, ID, 0)
    assert active(ws) == ["A token is for a device."] and states(ws) == ["saved"]
    knowledge.wrong(ws, ID, 0, "A token is for a person.")
    assert active(ws) == ["A token is for a person."] and not notes.validate(ws, notes.load(ws))


def test_a_later_topic_settles_an_open_proposal(ws):
    propose(ws, {"topic": ID, "summary": "Short tokens.", "decided": False})
    later = "slack:C0123456789/1796000001.000100"
    with inbox.change(ws, "slack") as data:
        data["items"].append({**{k: v for k, v in data["items"][0].items() if k != "facts"}, "id": later, "latest": "1796000001.000100"})
    _, prompt = propose(ws, {"topic": later, "summary": "Tokens are short.", "decided": True, "settles": "u1"})
    assert "not decided yet, u1: Short tokens." in prompt and states(ws) == ["settled"]


def test_a_clear_replacement_is_saved_and_a_risky_or_older_one_is_asked(ws):
    old = [company.save(ws, text, LINK, since="2026-12-10") for text in ("A token is for a company.", "Backups stay 30 days.", "Logs are in English.")]
    fact = {"topic": ID, "decided": True, "since": "2026-12-22", "ask": None}
    propose(ws, {**fact, "summary": "A token is for a device.", "replaces": old[0]}, {**fact, "summary": "Backups are deleted at once.", "replaces": old[1], "ask": "It deletes data."},
            {**fact, "summary": "Logs are in Japanese.", "replaces": old[2], "since": "2026-12-01"})
    assert knowledge.auto_save(ws) == 1 and states(ws) == ["saved", "open", "open"]
    assert active(ws) == ["A token is for a device.", "Backups stay 30 days.", "Logs are in English."]
