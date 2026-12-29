"""The inbox (mush/inbox.py): what is kept, when the time of a place moves, and the person's answers."""

import json
from types import SimpleNamespace

import pytest

from mush import inbox, tasks
from mush.apps import AppError, Doc, Unit
from mush.config import Config
from mush.workspace import Workspace

NOW = 1_796_000_000.0
CH = "C0123456789"


def space(tmp_path, **extra):
    source = {"kind": "slack", "channels": {"#dev": "", "#ops": ""}, "me": "Ann", "teams": ["@ai-team: ranking"], **extra}
    (tmp_path / "mush.toml").write_text("", encoding="utf-8")
    return Workspace(tmp_path, Config(tmp_path / "mush.toml", {"models": {"c": {"cli": "claude", "model": "m"}}, "defaults": {"model": "c"}, "sources": {"slack": source}}))


def topic(ts, latest=None, **extra):
    """A unit that code found, and what the model says about it."""
    unit = Unit(f"slack:{CH}/{ts:.6f}", "#dev", "Limit?", f"https://x.slack.com/archives/{CH}/p1", latest or ts, "[NEW] Bo: which limit?", people=["Bo"],
                docs=extra.pop("files", []), force=extra.pop("force", False))
    return unit, {"id": unit.id, "title": "Upload limit", "summary": "Bo asks for a limit.", "who": "me", "suggest": "task", "why": "", "area": None, **extra}


def check(ws, topics, now=NOW, broken=(), kind="slack"):
    asked, since = [], {}

    class Gather:
        def place(self, spec, place, place_id, start, now, known, first, tell):
            since[place] = start
            if place in broken:
                raise AppError("HTTP 500")
            return [u for u, _ in topics if u.place == place and (u.force or u.id not in known or u.latest > float(known[u.id]["latest"]))], CH, []

    def call(agent, request):
        asked.append(request)
        return SimpleNamespace(ok=True, text=json.dumps({"topics": [t for _, t in topics], "skipped": []}), error="")
    return inbox.run(ws, kind, call, lambda s: None, now, Gather()), asked, since


def test_a_check_gives_the_model_only_text_and_keeps_the_topics(tmp_path):
    ws = space(tmp_path)
    result, asked, _ = check(ws, [topic(NOW - 100)])
    assert (result["new"], result["errors"]) == (1, [])
    assert "\nAnn\n" in asked[0].prompt and "- @ai-team: ranking" in asked[0].prompt and "Bo: which limit?" in asked[0].prompt
    assert asked[0].access.value == "text" and not asked[0].allowed_tools
    assert "which limit?" not in (tmp_path / ".mush/inbox/slack.json").read_text(encoding="utf-8")   # never the message


def test_a_new_reply_brings_a_handled_topic_back_and_a_known_one_is_not_asked_again(tmp_path):
    ws, t = space(tmp_path), topic(NOW - 100)
    check(ws, [t])
    inbox.act(ws, t[0].id, "done")
    result, asked, since = check(ws, [t], NOW + 60)
    assert (result["updated"], asked, since["#dev"]) == (0, [], NOW)
    assert check(ws, [topic(NOW - 100, NOW + 90)], NOW + 120)[0]["updated"] == 1
    assert inbox.counts(ws)["me"] == 1


def test_the_time_of_a_place_stays_when_it_failed_or_a_topic_is_missing(tmp_path):
    ws = space(tmp_path)
    good, bad = topic(NOW - 100), topic(NOW - 50, who="everyone")
    result, _, _ = check(ws, [good, bad], broken=("#ops",))
    assert result["new"] == 1 and len(result["errors"]) == 2   # the place, and the item with no good topic
    assert inbox.load(ws, "slack")["channels"] == {}
    assert check(ws, [good, topic(NOW - 50)])[0]["new"] == 1   # only the missing one is new
    assert set(inbox.load(ws, "slack")["channels"]) == {"slack/#dev", "slack/#ops"}


def test_items_missing_in_the_reply_are_asked_for_once_more_alone(tmp_path):
    units = [topic(NOW - n)[0] for n in (30, 20, 10)]
    good = {k: v for k, v in topic(NOW)[1].items() if k != "id"}
    asked, replies = [], iter([{"topics": [{**good, "id": "1"}, {}, {**good, "id": "notion:wrong"}]}, {"topics": [{**good, "id": 1}], "skipped": [2]}])

    def ask_for(some):
        asked.append([u.id for u in some])
        return next(replies)
    topics, handled, problem = inbox.summaries(units, ask_for, "s", {}, set())
    assert asked == [[u.id for u in units], [u.id for u in units[1:]]]
    assert [t["id"] for t in topics] == [units[0].id, units[1].id] and handled == {u.id for u in units} and problem == ""
    replies = iter([{"topics": []}, {"topics": []}])
    problem = inbox.summaries(units[:1], ask_for, "s", {}, set())[2]
    assert units[0].link in problem and units[0].title not in problem   # never the message


def test_a_secret_is_masked_and_a_reply_that_is_not_json_is_asked_once_more(tmp_path):
    ws, secret = space(tmp_path), "ghp_" + "a1B2" * 9
    _, asked, _ = check(ws, [topic(NOW - 100, summary="key " + secret)])
    assert "ghp_" not in (tmp_path / ".mush/inbox/slack.json").read_text(encoding="utf-8")
    replies = iter(["not json", '{"topics": []}'])
    assert inbox.ask(ws, "slack-inbox", "light", lambda a, r: SimpleNamespace(ok=True, text=next(replies), error=""), "p") == {"topics": []}


def test_a_document_that_the_key_could_not_open_is_read_later(tmp_path):
    ws, closed = space(tmp_path), Doc("design.html", "https://f", "https://m", why="no permission", retry=True)
    check(ws, [topic(NOW - 100, files=[closed])])
    inbox.act(ws, topic(NOW - 100)[0].id, "done")
    read = Doc("design.html", "https://f", "https://m", "Rank all.", "all")
    check(ws, [topic(NOW - 100, files=[read], force=True, docs=[{"number": 1, "points": ["Rank all documents."]}])], NOW + 60)
    item = inbox.load(ws, "slack")["items"][0]
    assert (item["status"], item["docs"][0]["read"], item["docs"][0]["points"]) == ("new", "all", ["Rank all documents."])
    made = tasks.get(ws, inbox.act(ws, item["id"], "task", "Do it"))
    assert "Document: design.html https://f\n- Rank all documents." in made.summary


def test_two_checks_cannot_run_at_the_same_time(tmp_path):
    ws = space(tmp_path)
    with inbox._locked(inbox.folder(ws) / "slack.run.lock", 0):
        assert inbox.running(ws, "slack")
        with pytest.raises(inbox.InboxError):
            check(ws, [])
    assert not inbox.running(ws, "slack")


def test_the_person_makes_a_task_a_lesson_a_debt_and_an_issue(tmp_path):
    ws, t = space(tmp_path), topic(NOW - 100)
    check(ws, [t])
    task_id = inbox.act(ws, t[0].id, "task", "Set the limit")
    assert t[0].link in tasks.get(ws, task_id).summary
    assert inbox.act(ws, t[0].id, "issue", "Uploads fail", task_id).startswith(task_id + "-I")
    assert inbox.act(ws, t[0].id, "debt", "No limit yet").startswith("T000-D")
    assert inbox.act(ws, t[0].id, "lesson", "Ask before a limit changes") == "lesson"
    assert len(inbox.load(ws, "slack")["items"][0]["made"]) == 4
    with pytest.raises(inbox.InboxError):
        inbox.act(ws, t[0].id, "task", " ")


def test_a_topic_for_the_person_keeps_its_reason_when_a_newer_reply_is_for_others(tmp_path):
    ws = space(tmp_path)
    check(ws, [topic(NOW - 100, who_why="Bo asks Ann.")])
    check(ws, [topic(NOW - 100, NOW + 90, who="other", who_why="")], NOW + 120)
    item = inbox.load(ws, "slack")["items"][0]
    assert (item["who"], item["who_why"], item["updated"]) == ("me", "Bo asks Ann.", True)


PARTS = {"todo": {"text": "Set the limit", "detail": "Bo waits."}, "parts": [{"name": "Limit", "text": "Bo proposes 200 MB.", "points": ["It times out."]}, "bad", {"name": "", "text": "x"}],
         "dates": [{"day": "2026-12-31", "what": "Due"}, {"day": "soon", "what": "x"}]}


class Again:
    """The source of a topic, read again."""
    def __init__(self, unit):
        self.unit = unit

    def one(self, item):
        return self.unit


def test_a_topic_has_what_to_do_the_parts_and_the_days(tmp_path):
    ws, t = space(tmp_path), topic(NOW - 100, **PARTS)
    check(ws, [t])
    [item] = inbox.load(ws, "slack")["items"]
    assert item["todo"] == PARTS["todo"] and [p["name"] for p in item["parts"]] == ["Limit"] and item["dates"] == [{"day": "2026-12-31", "what": "Due"}]
    made = inbox.act(ws, item["id"], "task", "Set the limit")
    assert "To do: Set the limit Bo waits." in tasks.get(ws, made).summary


def test_a_question_keeps_only_the_note(tmp_path):
    ws, t = space(tmp_path), topic(NOW - 100)
    check(ws, [t])
    asked = []

    def call(agent, request):
        asked.append(request.prompt)
        return SimpleNamespace(ok=True, text=json.dumps({"answer": "It is 200 MB.", "note": "Ann wants 300 MB."}), error="")
    found = inbox.question(ws, t[0].id, "how large?", [], call, Again(t[0]))
    assert found == {"answer": "It is 200 MB.", "note": "Ann wants 300 MB.", "unread": ""} and "Bo: which limit?" in asked[0]
    stored = (tmp_path / ".mush/inbox/slack.json").read_text(encoding="utf-8")
    assert "Ann wants 300 MB." in stored and "how large?" not in stored and "It is 200 MB." not in stored
    inbox.drop_note(ws, t[0].id, "Ann wants 300 MB.")
    assert inbox.topic(ws, t[0].id)["notes"] == []


def test_before_an_agent_starts_the_source_is_read_and_a_model_only_when_it_is_needed(tmp_path):
    ws, t, calls = space(tmp_path), topic(NOW - 100, **PARTS), []
    check(ws, [t])

    def call(agent, request):
        calls.append(request)
        return SimpleNamespace(ok=True, text=json.dumps({"topics": [{**t[1], "id": "1", "title": "Newer"}], "skipped": []}), error="")
    t[0].text = "[NEW] Bo: see https://x.example/doc?sk=SECRET"
    assert inbox.prepare(ws, t[0].id, call, Again(t[0])) == (False, "") and calls == []
    assert inbox.topic(ws, t[0].id)["links"] == ["https://x.example/doc"]   # a query can hold a key
    newer, _ = topic(NOW - 100, NOW + 5)
    newer.text = t[0].text
    assert inbox.prepare(ws, t[0].id, call, Again(newer)) == (True, "") and len(calls) == 1
    assert inbox.topic(ws, t[0].id)["title"] == "Newer"
    made = inbox.add(ws, t[0].id, kind="task")["id"]
    text = inbox.handoff(ws, tasks.get(ws, made), inbox.topic(ws, t[0].id))
    assert "Set the limit" in text and "https://x.example/doc" in text and f"mush tasks source {made}" in text
    assert "Bo: see" in inbox.source_text(ws, made, Again(t[0]))
