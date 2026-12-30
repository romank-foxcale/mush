"""What a run reached (mush/outcome.py): the color on the pages does not depend on how the run ended."""

import pytest

from mush import outcome, recap
from mush.flows import runs
from test_free import make

ASKED = "the agent says the task is done and every check passed; accept the change? Resume with `mush do --resume x`"
WORK = {"free": {"turns": [{"n": 1, "files": ["a.py"]}], "gate": "passed"}}


def closed(space, data, last="", flow="do", how=recap.CLOSED):
    run = runs.new(space, flow, "x", None, data)
    if last:
        run.event("waiting", last)
        run.event("event", "run.wait: " + last)
    run.finish("stopped", how)
    run.event("stopped", how)
    return run


@pytest.mark.parametrize("data, last, result", [
    (WORK, ASKED, "done"),
    (WORK, "asking 2 agent(s) in parallel", "partial"),
    (WORK, "stuck: the check failed. The person decides: resume", "failed"),
    ({"free": {"turns": [{"n": 1, "files": ["a.py"]}], "gate": "failed"}}, "", "failed"),
    ({"calls": [{"role": "write", "ok": True}]}, "", "partial"),
    ({}, "turn 1 of at most 30 (claude)", "none"),
])
def test_a_run_that_the_person_closed(tmp_path, data, last, result):
    run = closed(make(tmp_path), data, last)
    assert outcome.of(run.folder, run.data)[0] == result
    assert runs.shown_status(run.folder, run.data)[0] == "stopped"   # only the color changes


def test_an_interrupted_run_follows_the_same_rule(tmp_path, monkeypatch):
    space = make(tmp_path)
    run = runs.new(space, "do", "x", None, WORK)
    assert outcome.of(run.folder, run.data)[0] == "running"
    monkeypatch.setattr(runs, "shown_status", lambda folder, data: ("interrupted", "mush ended"))
    assert outcome.of(run.folder, run.data)[0] == "partial"


def test_a_review_and_a_stop_by_mush_or_by_a_no(tmp_path):
    space = make(tmp_path)
    review = closed(space, {}, "these checks did not run: a. Accept the change without them?", "review")
    assert outcome.of(review.folder, review.data)[0] == "none"
    (review.folder / "review.md").write_text("VERDICT: CLEAN", encoding="utf-8")
    review.event("note", "")   # a changed run is read again
    assert outcome.of(review.folder, review.data) == ("partial", "it wrote its result, but some checks did not run")
    left = closed(space, WORK, how="2 finding(s) still open after 3 review round(s)")
    assert outcome.of(left.folder, left.data)[0] == "failed"
    no = closed(space, WORK, how="not approved: approve and continue?")
    assert outcome.of(no.folder, no.data)[0] == "none"


def test_the_events_say_how_the_last_check_ended(tmp_path):
    space = make(tmp_path)
    failed = {"free": {"turns": [{"n": 1, "files": ["a.py"]}], "gate": "failed"}}
    assert outcome.of(*_run(closed(space, failed, "gate-on-done: done: code changed (app)")))[0] == "partial"   # the state is older
    assert outcome.of(*_run(closed(space, WORK, "review-on-done: failed: group C: 3 finding(s)")))[0] == "failed"


def _run(run):
    return run.folder, run.data
