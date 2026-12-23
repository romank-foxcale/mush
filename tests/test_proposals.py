"""Lessons and debts that an agent proposed with nobody to ask (mush/proposals.py)."""

import pytest

from mush import debts, napkin, proposals, tasks
from mush.config import Config
from mush.flows import runs
from mush.workspace import Workspace


def asked(tmp_path):
    ws = Workspace(tmp_path, Config(tmp_path / "mush.toml", {}))
    task = tasks.new(ws, "Export the report")
    run = runs.new(ws, "do", "Export the report", None, {"task_id": task.id, "proposed_lessons": ["Lock the file first.", "Second lesson."],
                                                         "proposed_debts": ["No test on Linux", "T000-D2 left: not in this task"]})
    run.finish("done")
    return ws, task, run


def test_keep_and_refuse(tmp_path):
    ws, task, run = asked(tmp_path)
    assert proposals.of_run(run) == [("lesson", "Lock the file first."), ("lesson", "Second lesson."), ("debt", "No test on Linux")]
    proposals.answer(ws, run.id, "lesson", "Lock the file first.", True)
    proposals.answer(ws, run.id, "lesson", "Second lesson.", False)
    made = proposals.answer(ws, run.id, "debt", "No test on Linux", True, "before the release")
    assert [x.text for x in napkin.load(ws)] == ["Lock the file first."]
    assert made == f"{task.id}-D1" and debts.load(ws, made).get("fix_when") == "before the release"
    assert proposals.of_run(runs.load(ws, run.id)) == []
    with pytest.raises(KeyError):
        proposals.answer(ws, run.id, "debt", "No test on Linux", True)


def test_an_answer_does_not_touch_the_step_log(tmp_path):
    ws, _, run = asked(tmp_path)
    log = run.folder / "steps.jsonl"
    before = log.read_bytes() if log.is_file() else None
    proposals.answer(ws, run.id, "lesson", "Second lesson.", False)
    assert (log.read_bytes() if log.is_file() else None) == before


def test_a_line_about_an_existing_item_is_not_a_new_one():
    assert debts.repeats("T000-D2 left: not here", "debt") == "T000-D2"
    assert debts.repeats("`T005-I1` left", "issue") == "T005-I1"
    assert debts.repeats("T005-I1: carry it", "debt") == ""   # an issue the agent asks to carry as a debt
    assert debts.repeats("The old name of T005-I1 stays") == ""
