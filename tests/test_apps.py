"""The API readers (mush/apps): what they send, what they read, and that they only read."""

import pytest

from mush import apps
from mush.apps import notion, slack, trello


@pytest.fixture(autouse=True)
def keys_(monkeypatch):
    for name in ("MUSH_SLACK_TOKEN", "MUSH_NOTION_TOKEN", "MUSH_TRELLO_KEY", "MUSH_TRELLO_TOKEN", "MUSH_TRELLO_WRITE_TOKEN"):
        monkeypatch.setenv(name, "k" + name)


def slack_with(messages, content=b""):
    def send(method, url, label, headers, params=None, body=None, raw=False):
        assert method == "GET" and "k" not in str(params or {}).partition("MUSH")[1]
        if raw:
            return content
        name = url.rpartition("/")[2]
        return {"ok": True, **{"auth.test": {"user_id": "UME", "url": "https://x.slack.com/"}, "conversations.replies": {"messages": messages},
                               "users.info": {"user": {"real_name": "Bo"}}, "usergroups.list": {"usergroups": [{"id": "S1", "handle": "ai"}]}}[name]}
    return slack.Slack(send)


def test_a_thread_marks_the_new_messages_and_names_people_groups_and_files():
    file = {"id": "F1", "name": "a.html", "mimetype": "text/html", "url_private": "https://f", "permalink": "https://p"}
    messages = [{"ts": "100.000100", "user": "U1", "text": "old"}, {"ts": "200.000100", "user": "U1", "text": "<@UME> and <!subteam^S1> see <https://a.b|this>", "files": [file]}]
    unit = slack_with(messages, b"<html><style>x</style><p>Rank all.</p></html>").unit("C1", "#dev", "100.000100", 150)
    assert "NEW] Bo: @Bo and @ai see this (https://a.b)" in unit.text and " NEW] Bo: old" not in unit.text
    assert unit.facts == ["Bo mentions the person", "Bo mentions the group @ai"] and unit.latest == 200.0001
    assert (unit.docs[0].read, unit.docs[0].text) == ("all", "Rank all.")


def test_the_login_page_of_slack_is_not_a_document_and_own_messages_are_not_news():
    file = {"id": "F1", "name": "a.html", "url_private": "https://f"}
    client = slack_with([{"ts": "200.000100", "user": "U1", "text": "x", "files": [file]}], b'<!DOCTYPE html><html lang="en-US" data-cdn="x">')
    doc = client.unit("C1", "#dev", "200.000100", 150).docs[0]
    assert (doc.read, doc.retry) == ("no", True)
    assert slack_with([{"ts": "200.000100", "user": "UME", "text": "mine"}]).unit("C1", "#dev", "200.000100", 150) is None


def test_the_readers_refuse_to_write():
    with pytest.raises(apps.AppError):
        slack_with([]).call("chat.postMessage", text="x")
    with pytest.raises(apps.AppError):
        list(notion.Notion(lambda *a, **k: {}).post("pages"))
    assert not hasattr(trello.Trello(lambda *a: {}), "put")


def test_a_label_filter_keeps_the_label_and_the_cards_of_the_person():
    card = lambda label, *members: {"labels": [{"name": label}], "idMembers": list(members)}  # noqa: E731
    assert [trello.in_scope(c, ["ai"], "ME") for c in (card("AI"), card("FE"), card("FE", "ME"))] == [True, False, True]
    assert trello.in_scope(card("FE"), [], "ME")   # no filter: every card


def test_a_card_link_can_have_the_short_or_the_full_id():
    full = "6b093028851e67681d964c72"
    board = trello.Board("b", "b", "u", {}, {}, {}, {"AbCd1234": {"id": full, "shortLink": "AbCd1234"}})
    assert board.named(f"https://trello.com/c/{full} https://trello.com/c/AbCd1234/5-x https://trello.com/c/zzzzzzzz") == ["AbCd1234"]


CARD = {"name": "Edge tokens", "desc": "One token for each device", "shortUrl": "https://trello.com/c/AbCd1234", "list": {"name": "Doing"},
        "checklists": [{"name": "Open", "checkItems": [{"name": "renewal", "state": "incomplete"}]}], "attachments": [{"name": "d.pdf"}],
        "actions": [{"date": "2026-12-28T01:00:00Z", "memberCreator": {"fullName": "Mika"}, "data": {"text": "The old token?"}}]}


def test_a_message_with_a_card_link_brings_the_card():
    board = trello.Trello(lambda *a, **k: CARD)
    message = [{"ts": "200.000100", "user": "U1", "text": "see <https://trello.com/c/AbCd1234/5-x> and <https://trello.com/c/AbCd1234>"}]
    [doc] = slack_with(message).unit("C1", "#dev", "200.000100", 150, trello=board).docs
    assert (doc.name, doc.read) == ("Trello card: Edge tokens", "all")
    assert all(x in doc.text for x in ("One token for each device", "- [ ] renewal", "d.pdf", "Mika: The old token?"))
    [doc] = slack_with(message).unit("C1", "#dev", "200.000100", 150).docs
    assert (doc.read, doc.why) == ("no", "There is no Trello key.")
