"""The steps of a run on the map of a task (mush/flowsteps.py)."""

from mush import flowsteps
from mush.flows import runs
from test_free import make

TURN = ("1 work", "turn 1 of at most 30 (claude)")
CHECKS = [("trigger", "gate-on-done runs on agent.done"), ("1 work", "running the gate of ai"), ("1 work", "gate passed"),
          ("trigger", "gate-on-done: done: code changed (ai)"), ("trigger", "proof-on-done: done: the run has no test goals"), ("trigger", "review-on-done runs on agent.done")]
LGTM, ASK = ("trigger", "review-on-done: done: group C: LGTM"), ("waiting", "every check passed; accept the change? Resume with x")


def seen(lines, status):
    return [(s["name"], s["state"]) for s in flowsteps.read([{"step": a, "text": b} for a, b in lines], status)]


def test_a_failed_review_and_the_work_after_it_are_steps():
    lines = [TURN, *CHECKS, ("trigger", "review-on-done: failed: group C: 1 finding(s)"), ("1 work", "turn 2 of at most 30 (claude)"), *CHECKS, LGTM, ASK]
    first, second = [("work", "done"), ("gate", "done"), ("review", "failed")], [("work", "done"), ("gate", "done"), ("review", "done")]
    assert seen(lines, "waiting") == [*first, *second, ("your yes", "waiting")]
    assert seen(lines, "stopped")[-1] == ("your yes", "none")   # nobody answered
    repeat = [("1 work", "turn 3 of at most 30 (claude)"), *CHECKS, LGTM]
    assert seen([*lines, *repeat], "done") == [*first, *second, ("your yes", "done")]   # the checks after the yes are not shown again


def test_the_steps_of_a_build_and_of_a_run_that_stopped():
    build = [("1 draft", "gpt wrote the plan; group C"), ("2 critique", "1 valid reply"), ("waiting", "approve and continue? Resume with x"), ("3 approve", "approve and continue? yes"),
             ("4 write", "attempt 1 of 3"), ("4 write", "running the gate"), ("4 write", "gate failed"), ("4 write", "the gate failed"), ("4 write", "attempt 2 of 3")]
    assert seen(build, "running") == [("draft", "done"), ("plan review", "done"), ("your yes", "done"), ("write", "done"), ("gate", "failed"), ("write", "running")]
    assert seen(build, "interrupted")[-1] == ("write", "none")
    assert seen([TURN, ("blocked", "a secret in the diff: a.py:1")], "stopped") == [("work", "done"), ("secret check", "failed")]
    assert seen([("5 test-first", "attempt 1 of 1"), ("5 test-first", "running the gate"), ("5 test-first", "gate failed")], "running")[-1] == ("test fails first", "done")


def test_a_run_reads_its_own_events_and_a_long_one_is_folded(tmp_path):
    run = runs.new(make(tmp_path), "do", "x", None, {})
    run.event(*TURN)
    assert [s["state"] for s in flowsteps.of(run.folder)] == ["running"]
    folded = flowsteps.fold([{"name": str(n), "state": "done", "note": ""} for n in range(30)])
    assert len(folded) == flowsteps.MOST and folded[flowsteps.HEAD]["name"] == "17 more steps" and folded[-1]["name"] == "29"
