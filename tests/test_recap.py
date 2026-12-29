"""The recap of an unfinished run (mush/recap.py)."""

import pytest

from mush import recap, tasks
from mush.config import Config
from mush.flows import runs
from mush.workspace import Workspace


def waiting(tmp_path):
    ws = Workspace(tmp_path, Config(tmp_path / "mush.toml", {}))
    run = runs.new(ws, "build", "Read PLAN.md and build it", "t1", {})
    run.complete("draft", {"draft": "## Goal\n\nAdd the CSV export.\n\n## Steps\n\n1. Write it"})
    run.finish("waiting", f"approve and continue? Resume with `mush build --resume {run.id}` in a terminal, or add --yes")
    return ws, run


def test_a_waiting_run_says_its_goal_and_what_it_needs(tmp_path):
    ws, run = waiting(tmp_path)
    found = recap.of(ws, run.id)
    assert found["goal"] == "Add the CSV export." and found["so_far"] == "It wrote a plan. It changed no code."
    assert "your yes to the plan" in found["stopped"] and found["later"] == [] and found["done_later"] is None


def test_a_later_run_on_the_same_trail_that_is_done(tmp_path):
    ws, run = waiting(tmp_path)
    folder = run.folder.parent / "99999999-000000-do-ffff"
    folder.mkdir()
    runs.Run(folder, {**run.data, "id": folder.name, "flow": "do", "status": "done"}).save()
    assert recap.of(ws, run.id)["done_later"]["id"] == "99999999-000000-do-ffff"


def test_close_stops_an_unfinished_run_only(tmp_path):
    ws, run = waiting(tmp_path)
    recap.close(ws, run.id)
    data = runs.load(ws, run.id).data
    assert (data["status"], data["reason"]) == ("stopped", recap.CLOSED)
    with pytest.raises(ValueError):
        recap.close(ws, run.id)
    with pytest.raises(KeyError):
        recap.close(ws, "no-such-run")
    assert tasks.load_all(ws) == []


def test_clip_keeps_whole_sentences():
    assert recap.clip("One sentence here. " * 40, 100).endswith("here.")
    assert recap.clip("word " * 100, 50).endswith("word…")


def made(tmp_path, *states):
    """Runs on one trail, oldest first: (flow, status, name)."""
    return [runs.Run(tmp_path / f"r{n}", {"id": f"r{n}", "flow": flow, "status": status, "name": name, "trail": "t", "task": name})
            for n, (flow, status, name) in enumerate(states)]


def grouped(found, status="open"):
    task = tasks.Task("T001", "x", status, lists={"runs": [r.id for r in found]})
    return recap.group(task, {r.id: r for r in found}, recap.links(found))[0]


def test_the_group_of_a_task(tmp_path):
    waits, done = ("build", "waiting", "a"), ("do", "done", "b")
    assert grouped([]) == "open"
    assert grouped(made(tmp_path, waits)) == "open"
    assert grouped(made(tmp_path, done)) == "review"   # only the person closes a task
    assert grouped(made(tmp_path, done), "hold") == "hold"
    assert grouped(made(tmp_path, waits, done)) == "review"
    assert grouped(made(tmp_path, done, waits)) == "open"
    assert grouped(made(tmp_path, done, ("build", "stopped", "a"))) == "review"
    assert grouped(made(tmp_path, waits), "done") == "closed"


def test_a_done_fix_replaces_only_a_fix_with_the_same_name(tmp_path):
    other = made(tmp_path, ("fix", "waiting", "a"), ("fix", "done", "b"))
    same = made(tmp_path, ("fix", "waiting", "a"), ("fix", "done", "a"))
    assert not recap.links(other)["r0"]["replaced"] and recap.links(same)["r0"]["replaced"]
