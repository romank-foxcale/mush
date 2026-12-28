"""Events on the timeline (mush/events.py), and the inbox topics that become work or events (mush/inbox.py)."""

import json
import re
from datetime import date, timedelta

import pytest

from mush import debts, events, inbox, tasks, timeline
from mush.apps import AppError, Unit
from mush.config import load
from mush.ui import inbox_api, timeline_api
from mush.workspace import Workspace


def day(n):
    return (date.today() + timedelta(n)).isoformat()


@pytest.fixture
def ws(tmp_path):
    (tmp_path / "mush.toml").write_text('[models.c]\ncli = "claude"\nmodel = "m"\n[sources.s]\nkind = "slack"\nme = "Ann B"\n'
                                        'channels = ["#a", "#b", "#bad"]\n', encoding="utf-8")
    (tmp_path / ".mush").mkdir()
    return Workspace(tmp_path, load(tmp_path / "mush.toml"))


def put(ws, *topics):
    base = {"source": "slack", "channel": "#a", "people": [], "link": "https://x/", "latest": "1798000000", "who": "me", "who_why": "", "why": "",
            "suggest": "task", "area": "", "docs": [], "status": "new", "made": [], "you": True, "summary": "s", "due": ""}
    with inbox.change(ws, "slack") as data:
        data["items"] = [{**base, "id": f"slack:C/{n}", "title": f"T{n}", **t} for n, t in enumerate(topics)]


def item(ws, n):
    return inbox.load(ws, "slack")["items"][n]


def test_an_event_moves_on_the_timeline(ws):
    name = events.add(ws, title="AWS", day=day(3), time="15:00")
    shown = [i for i in timeline.items(ws) if i["id"] == name][0]
    assert (shown["state"], shown["from"], shown["to"]) == ("event", day(3), day(3))
    timeline.set_dates(ws, name, {"due": day(5)})
    assert events.load_all(ws)[0]["end"] == day(5)
    timeline.set_dates(ws, name, {"start": day(4), "due": day(4)})
    assert (events.load_all(ws)[0]["day"], events.load_all(ws)[0]["end"]) == (day(4), "")
    for wrong in ({"start": "", "due": ""}, {"start": day(9)}, {"due": "2027-02-30"}):
        with pytest.raises(events.EventError):
            timeline.set_dates(ws, name, wrong)
    for wrong in ({"time": "25:00"}, {"link": "javascript:alert(1)"}, {"title": " "}):
        with pytest.raises(events.EventError):
            events.edit(ws, name, **wrong)


def test_an_id_is_not_used_again(ws):
    first = events.add(ws, title="old", day=day(-3))
    assert [i["state"] for i in timeline.items(ws) if i["id"] == first] == ["done"]
    events.remove(ws, first)
    assert events.add(ws, title="new", day=day(1)) != first


def test_a_broken_events_file_is_not_overwritten(ws):
    (ws.state / "events.json").write_text("{bad", encoding="utf-8")
    status, body = timeline_api.report(ws.root / "mush.toml")
    assert status == 422 and "events.json" in body["errors"][0]["message"]
    with pytest.raises(events.EventError):
        events.add(ws, title="x", day=day(1))
    assert (ws.state / "events.json").read_text(encoding="utf-8") == "{bad"


def test_mush_decides_between_work_and_an_event(ws):
    when = {"day": day(3), "end": "", "time": "10:00"}
    put(ws, {"due": day(5)}, {"suggest": "event", "event": when}, {"suggest": "event"}, {"event": when, "due": day(2)}, {})
    plans = [inbox.plan(item(ws, n)) for n in range(5)]
    assert [(p["as"], p["day"]) for p in plans] == [("task", day(5)), ("event", day(3)), ("event", ""), ("task", day(2)), ("task", "")]


def test_add_edit_and_undo(ws):
    put(ws, {"due": day(5)}, {"suggest": "event"})
    made = inbox.add(ws, "slack:C/0")
    assert tasks.get(ws, made["id"]).due == day(5) and item(ws, 0)["status"] == "done"
    with pytest.raises(Exception, match="handled already"):
        inbox.add(ws, "slack:C/0")
    inbox.add(ws, "slack:C/0", "Better", "task", {"day": day(9)}, True)
    assert (tasks.get(ws, made["id"]).title, tasks.get(ws, made["id"]).due) == ("Better", day(9))
    inbox.add(ws, "slack:C/0", "A meeting", "event", {"day": day(1), "time": "09:00"}, True)
    assert tasks.get(ws, made["id"]).status == "dropped" and events.load_all(ws)[-1]["day"] == day(1)
    inbox.undo(ws, "slack:C/0")
    assert not events.load_all(ws) and (item(ws, 0)["status"], item(ws, 0)["made"]) == ("new", [])
    with pytest.raises(Exception, match="needs a day"):
        inbox.add(ws, "slack:C/1")


def test_a_task_with_a_run_is_not_undone(ws):
    put(ws, {}, {"suggest": "event"})
    status, body = inbox_api.plan(ws.root / "mush.toml", "add", {"ids": ["slack:C/0", "slack:C/1"]})
    assert status == 200 and len(body["added"]) == 1 and len(body["problems"]) == 1  # one bad topic does not stop the other
    task = tasks.get(ws, body["added"][0]["id"])
    task.add("runs", "r1")
    tasks.save(ws, task)
    assert inbox_api.plan(ws.root / "mush.toml", "undo", {"ids": ["slack:C/0"]})[0] == 422
    assert tasks.get(ws, task.id).status == "open"


def test_a_topic_comes_back_when_what_it_made_is_gone(ws):
    put(ws, {}, {}, {}, {})
    task = tasks.get(ws, inbox.act(ws, "slack:C/0", "task", "A"))
    assert item(ws, 0)["status"] == "done"
    for status, want in (("done", "done"), ("dropped", "new"), ("open", "done")):
        task.status = status
        tasks.save(ws, task)
        assert item(ws, 0)["status"] == want
    event = inbox.act(ws, "slack:C/1", "event", "B", when={"day": day(2)})
    events.remove(ws, event)
    debt = inbox.act(ws, "slack:C/2", "debt", "D")
    debts.close(ws, debt, "dropped", "", "no")
    inbox.act(ws, "slack:C/3", "done")
    assert [item(ws, n)["status"] for n in (1, 2, 3)] == ["new", "new", "done"]


@pytest.mark.parametrize("text, want", [
    ("the person must compare gzip", "you must compare gzip"), ("Bo asked the person to test. The person agreed.", "Bo asked you to test. You agreed."),
    ("with the person's own method", "with your own method"), ("The person is late", "You are late"), ("the person who wrote it", "the person who wrote it"),
    ("the personal key", "the personal key")])
def test_an_old_topic_says_you(text, want):
    assert inbox.to_you(text) == want


def test_a_task_says_who_you_is(ws):
    put(ws, {"summary": "Bo asked you."})
    assert '"you" is Ann B, not an agent' in tasks.get(ws, inbox.act(ws, "slack:C/0", "task", "Test")).summary


def test_the_first_check_of_a_place_is_named(ws, monkeypatch):
    now, days, running = 1_798_000_000.0, [], []

    class Gather:
        def place(self, spec, place, place_id, since, at, known, first, tell):
            days.append(round((at - since) / 86400))
            if place == "#bad":
                raise AppError("no access")
            return [Unit(f"slack:{place}/{i}", place, "t", "https://x/", at - 50 + i, "x") for i in range(3 if place == "#a" else 1)], "C", []

    def ask(space, flow, reads, call, prompt, spec, say):
        running.append(inbox.progress(space, "slack").get("first"))
        found = re.findall(r"^### (\d+)$", prompt, re.M)   # the prompt gives each item a number
        return {"topics": [{"id": i, "title": "t", "summary": "s", "who": "me", "suggest": "info"} for i in found], "skipped": []}
    monkeypatch.setattr(inbox, "ask", ask)
    inbox.run(ws, "slack", None, lambda s: None, now, Gather())
    assert running[0] == ["#a", "#b", "#bad"] and inbox.load(ws, "slack")["last"]["places"] == {"#a": 3, "#b": 1}
    inbox.run(ws, "slack", None, lambda s: None, now + 60, Gather())
    assert inbox.load(ws, "slack")["last"]["first"] == ["#bad"] and days[3:] == [0, 0, 7]  # a failed place is still a first one
