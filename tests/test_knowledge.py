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
