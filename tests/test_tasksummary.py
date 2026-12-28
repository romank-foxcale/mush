"""The summary of a closed task (mush/tasksummary.py)."""

import json
import time
from types import SimpleNamespace

import pytest

from mush import inbox, proposals, tasks, tasksummary
from mush.flows import runs
from tests.test_chat import SESSION, keep_log, task_with_run, ws  # noqa: F401

ANSWER = {"summary": "Posted one of two comments.", "lessons": ["Check the proxy limit too."], "problems": ["api has no size test."]}


@pytest.fixture
def closed(ws, tmp_path, monkeypatch):  # noqa: F811
    task, run = task_with_run(ws)
    task.summary = ""
    tasks.save(ws, task)
    keep_log(tmp_path, SESSION, ws.root)
    monkeypatch.setattr(inbox, "ask", lambda *a, **k: json.loads(json.dumps(ANSWER)))
    return SimpleNamespace(ws=ws, id=task.id, run=run.id)


def test_the_summary_is_saved_and_the_rest_waits_for_a_yes(closed):
    tasksummary.write(closed.ws, closed.id, None)
    task = tasks.get(closed.ws, closed.id)
    assert task.summary == ANSWER["summary"] and tasksummary.by_mush(closed.ws, task)
    assert proposals.of_run(runs.load(closed.ws, closed.run)) == [("lesson", ANSWER["lessons"][0]), ("debt", ANSWER["problems"][0])]


def test_a_summary_of_the_person_stays(closed):
    tasks.set_status(closed.ws, closed.id, "done", "My words.")
    assert tasksummary.due(closed.ws) == []
    with pytest.raises(ValueError):
        tasksummary.write(closed.ws, closed.id, None)
    assert tasks.get(closed.ws, closed.id).summary == "My words."


def test_when_a_task_is_due(closed):
    tasksummary._change(closed.ws, "T999", at=1)
    state = closed.ws.state / tasksummary.STATE
    state.write_text(json.dumps({"since": time.time() - 3600}), encoding="utf-8")
    assert tasksummary.due(closed.ws) == []                                   # closed by itself: the chat is not quiet yet
    assert tasksummary.due(closed.ws, time.time() + 2 * 86400) == [closed.id]
    tasks.set_status(closed.ws, closed.id, "done")
    assert tasksummary.due(closed.ws) == [closed.id]                          # the person closed it: at once
    tasksummary.write(closed.ws, closed.id, None)
    assert tasksummary.due(closed.ws, time.time() + 2 * 86400) == []


def test_old_tasks_are_left_to_the_command(closed):
    state = closed.ws.state / tasksummary.STATE
    state.write_text(json.dumps({"since": time.time() + 3600}), encoding="utf-8")
    assert tasksummary.due(closed.ws, time.time() + 9 * 86400) == [] and tasksummary.without(closed.ws) == [closed.id]
