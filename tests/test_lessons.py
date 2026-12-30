"""plans/flows.md step 7: each review records what the reviewers reported and what the judge kept; a finding kept
in two tasks becomes a proposed rule, or a proposed check when a rule already says it; calibration measures the
reviewer precision."""

from __future__ import annotations

from mush import calibrate, detect, tasklog
from mush.flows import engine
from mush.flows.engine import Options
from test_flows import Agents, gate_on
from test_free import BUG, DONE, free, make
from test_team_build import LGTM, finder_judge
from test_flows import runtime


def test_finding_title():
    assert engine.finding_title("### F1 [BREAK] feature.txt:1 · The Bug\nImpact: x") == "the bug"
    assert engine.finding_title("### [TASK] Missing  check") == "missing check"


def test_a_review_records_the_reported_and_the_kept_findings(tmp_path):
    space = make(tmp_path)
    agents = Agents(free=free(("feature.txt", "done", DONE), ("feature.txt", "done ", DONE)),
                    check=lambda a, r, n: BUG if n == 1 else LGTM, **{"check-judge": finder_judge()})
    run = engine.start(runtime(space, agents, gate=gate_on(lambda f: (True, "ok"))), "do", "write done",
                       Options(yes=True))
    assert run.data["status"] == "done", run.data["reason"]
    assert run.data["reviews"][0] == {"raw": 1, "kept": 1, "group": "NC", "titles": ["the bug"]}
    line = tasklog.summarize(run.data)
    assert (line["review_raw"], line["review_kept"], line["finding_titles"]) == (1, 1, ["the bug"])


def logs(*tasks):
    return {t: [{"run": f"r-{t}", "finding_titles": titles, "review_raw": raw, "review_kept": kept}]
            for t, titles, raw, kept in tasks}


def test_a_finding_in_two_tasks_is_a_lesson_and_a_known_one_is_a_check(tmp_path):
    space = make(tmp_path)
    two = logs(("T001", ["the bug"], 1, 1), ("T002", ["the bug"], 1, 1), ("T003", ["other"], 1, 1))
    found = detect.repeated_findings(space, two)
    assert [(f.detector, f.propose) for f in found] == [("repeated finding", "lesson")]
    (space.root / "memory").mkdir(exist_ok=True)
    (space.root / "memory" / "napkin.md").write_text("- never ship the bug again\n", encoding="utf-8")
    known = detect.repeated_findings(space, logs(("T001", ["never ship the bug"], 1, 1),
                                                 ("T002", ["never ship the bug"], 1, 1)))
    assert [(f.detector, f.propose) for f in known] == [("rule broken", "change"), ("old cases", "task")]


def test_reviewer_precision_number_and_finding():
    noisy = logs(*[(f"T{n:03}", [], 3, 1) for n in range(1, 5)])
    assert calibrate.metric(noisy, "reviewer precision") == round(4 / 12, 3)
    assert [f.detector for f in detect.reviewer_precision(noisy)] == ["reviewer precision"]
    assert detect.reviewer_precision(logs(("T001", [], 3, 3))) == []   # too few findings to judge
