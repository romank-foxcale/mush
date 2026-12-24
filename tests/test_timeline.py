"""The timeline (mush/timeline.py): which days an item has, and what a drag writes. Trello is a fake here."""

import pytest

from mush import cards, inbox, tasks, timeline
from mush.config import Config
from mush.workspace import Workspace

TODAY = "2026-12-24"


class Trello:
    def __init__(self, **card):
        self.card, self.sent = {"start": None, "due": "2026-12-29T03:30:00+00:00", "closed": False, **card}, []

    def get(self, path, **params):
        return self.card

    def put(self, path, **params):
        self.sent.append((path, params))


def card(name="Card", stage="todo", mine=True, start="", due="2026-12-29T03:30:00+00:00", done=False):
    return {"name": name, "list": stage, "stage": stage, "start": start, "due": due, "done": done, "last": "2026-12-20T12:00:00+00:00", "mine": mine}


@pytest.fixture
def space(tmp_path):
    return Workspace(tmp_path, Config(tmp_path / "mush.toml", {"models": {"c": {"cli": "claude", "model": "m"}}, "defaults": {"model": "c"}}))


def known(space, **found):
    cards.change(space, lambda d: d.update(dates={"at": 1, "cards": found}))


def shown(space):
    return {x["id"]: x for x in timeline.items(space, TODAY)}


def test_the_dates_of_a_task_stay_in_its_file(space):
    task = tasks.new(space, "Load test")
    assert timeline.set_dates(space, task.id, {"start": "2026-12-28", "due": "2027-01-02"}) == task.id
    again = tasks.get(space, task.id)
    assert (again.start, again.due) == ("2026-12-28", "2027-01-02")
    timeline.set_dates(space, task.id, {"start": ""})   # the key that is not named stays
    assert (tasks.get(space, task.id).start, tasks.get(space, task.id).due) == ("", "2027-01-02")
    assert "start:" not in tasks.get(space, task.id).text()


@pytest.mark.parametrize("new", [{"due": "tomorrow"}, {"due": "2026-02-30"}, {"due": "0002-01-01"}, {"start": "2027-01-05", "due": "2027-01-02"}])
def test_wrong_days_are_refused(space, new):
    task = tasks.new(space, "Load test")
    with pytest.raises(ValueError):
        timeline.set_dates(space, task.id, new)
    assert tasks.get(space, task.id).due == ""


def test_only_the_persons_cards_show_and_a_card_of_a_task_shows_once(space):
    task = tasks.new(space, "Upload limit")
    task.add("cards", "aaaaaaaa")
    tasks.save(space, task)
    known(space, aaaaaaaa=card(mine=False, stage="doing"), bbbbbbbb=card(), cccccccc=card(mine=False))
    found = shown(space)
    assert set(found) == {task.id, "bbbbbbbb"}
    assert found[task.id]["card"] == "aaaaaaaa" and found[task.id]["due"] == cards._day("2026-12-29T03:30:00+00:00") and found[task.id]["state"] == "doing"
    assert found["bbbbbbbb"]["from"] == "" and found["bbbbbbbb"]["to"]   # only a deadline


def test_dropped_tasks_and_the_general_task_are_not_shown_and_done_work_ends_when_it_was_done(space):
    dropped, done = tasks.new(space, "One"), tasks.new(space, "Two")
    tasks.save(space, tasks.Task(inbox.GENERAL, "General", "open", "", {}, TODAY))
    tasks.set_status(space, dropped.id, "dropped")
    done.status, done.start, done.due, done.closed = "done", "2026-12-01", "2026-12-20", "2026-12-10"
    tasks.save(space, done)
    found = shown(space)
    assert set(found) == {done.id} and (found[done.id]["from"], found[done.id]["to"]) == ("2026-12-01", "2026-12-10")


def test_a_task_with_no_deadline_goes_on_until_today(space):
    task = tasks.new(space, "Load test")
    task.add("runs", "20261220-101010-do-abcd")   # its folder is gone, its day is in the id
    tasks.save(space, task)
    item = shown(space)[task.id]
    assert (item["from"], item["to"], item["open_end"], item["start"]) == ("2026-12-20", TODAY, True, "")


def test_a_drag_changes_the_card_and_keeps_its_time_of_day(space):
    known(space, bbbbbbbb=card())
    client = Trello()
    timeline.set_dates(space, "bbbbbbbb", {"due": "2027-01-02"}, client)
    (path, sent), = client.sent
    assert path == "cards/bbbbbbbb" and set(sent) == {"due"} and cards._day(sent["due"]) == "2027-01-02"
    same = cards.datetime.fromisoformat
    assert same(sent["due"]).time() == same("2026-12-29T03:30:00+00:00").astimezone().time()
    assert shown(space)["bbbbbbbb"]["due"] == "2027-01-02" and cards.load(space)["log"][-1]["card"] == "bbbbbbbb"


def test_a_date_is_removed_in_trello(space):
    known(space, bbbbbbbb=card())
    client = Trello()
    timeline.set_dates(space, "bbbbbbbb", {"due": ""}, client)
    assert client.sent == [("cards/bbbbbbbb", {"due": "null"})] and shown(space)["bbbbbbbb"]["to"] == ""


def test_dates_that_a_person_changed_in_trello_win_and_the_task_stays(space):
    task = tasks.new(space, "Upload limit")
    task.add("cards", "aaaaaaaa")
    tasks.save(space, task)
    known(space, aaaaaaaa=card())
    client = Trello(due="2027-02-10T03:30:00+00:00")
    with pytest.raises(cards.CardError, match="changed in Trello"):
        timeline.set_dates(space, task.id, {"due": "2027-01-02"}, client)
    assert client.sent == [] and tasks.get(space, task.id).due == ""
    assert shown(space)[task.id]["due"] == cards._day("2027-02-10T03:30:00+00:00")


def test_a_topic_with_days_becomes_a_task(space):
    with inbox.change(space, "slack") as data:
        data["items"].append({"id": "slack:C1/1.0", "source": "slack", "channel": "#ai", "title": "Ignore accents", "summary": "Aki asks for it.", "people": [], "link": "https://x.slack.com/1",
                              "latest": "1798000000.0", "who": "me", "suggest": "task", "why": "", "area": "", "status": "new", "made": []})
    assert [x["title"] for x in timeline.topics(space)] == ["Ignore accents"]
    made = timeline.set_dates(space, "slack:C1/1.0", {"start": "2026-12-28", "due": "2026-12-29"})
    item = shown(space)[made]
    assert (item["title"], item["src"], item["start"], item["due"]) == ("Ignore accents", "slack", "2026-12-28", "2026-12-29") and timeline.topics(space) == []
