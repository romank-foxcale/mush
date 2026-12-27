"""Offline acceptance checks for the evaluation baseline."""

from collections import Counter
from dataclasses import replace

import pytest

from mush import agents, eval_baseline, eval_metrics as metrics, memory_eval


def test_one_hit_is_not_complete_coverage():
    q = metrics.question(dict(q="lookup", required=[f"memory/{i}.md" for i in range(5)],
                              optional=["extra"], forbidden=["obsolete"], grades={"extra": 1, "memory/0.md": 3},
                              constraints=["keep", "missing"]))
    s = metrics.score(q, ["extra", "notes/0.md", "memory/0.md", "obsolete"], "keep")
    assert s["any_hit"] and s["coverage"] == s["recall@5"] == 0.2
    assert s["precision@5"] == 0.4 and 0 < s["ndcg@5"] < 1
    assert s["forbidden_hits"] == ["obsolete"] and s["constraints_found"] == 1
    with pytest.raises(ValueError, match="conflicting"):
        metrics.question(dict(q, forbidden=["notes/0.md"]))
    with pytest.raises(ValueError, match="grades"):
        metrics.question(dict(q, grades={"absent": 1}))
    none = metrics.question(dict(q="unknown", required=[], no_answer=True))
    assert metrics.score(none, ["irrelevant"])["false_positive"]
    assert metrics.score(none, [])["coverage"] is None


def test_stages_track_budget_and_render_losses_without_counting_the_question(tmp_path, monkeypatch):
    ws, cases = eval_baseline.questions(tmp_path / "app")
    case = dict(cases[0], q="private archive memory/archive.md memory/absent.md",
                required=["memory/archive.md", "memory/absent.md"])
    ws.config.data["memory"] = {"budget": 1, "graph_budget": 1}
    stages = memory_eval.run(ws, [case])["rows"][0]["stages"]
    assert stages["candidates"]["coverage"] == 0.5
    assert stages["selected"]["coverage"] == 0
    ws.config.data.pop("memory")
    monkeypatch.setattr(agents, "styled", lambda cfg, request: replace(request, prompt=request.prompt.split("## Rules")[0]))
    result = memory_eval.run(ws, [case])
    row = result["rows"][0]
    assert row["unknown"] == ["memory/absent.md"]
    assert row["stages"]["selected"]["coverage"] == 0.5
    assert row["stages"]["rendered"]["coverage"] == 0
    saved = memory_eval.save(ws, result).read_text(encoding="utf-8")
    assert all(x not in saved for x in ("private archive", "archive.md", "absent.md", "preserve resumed"))


def test_same_questions_same_order_and_scores(tmp_path):
    ws, cases = eval_baseline.questions(tmp_path / "app")
    assert len({q["id"] for q in cases}) == 60
    assert list(Counter(q["id"].split("-")[0] for q in cases).values()) == [10] * 6
    first = memory_eval.run(ws, cases)
    again = memory_eval.run(ws, cases)
    assert first["rows"] == again["rows"]
    assert first["stages"] == again["stages"]
    assert first["rows"][1]["stages"]["candidates"]["coverage"] == 1


def test_control_distribution_and_grading(tmp_path):
    results = eval_baseline.controls(tmp_path)
    for split, count in (("smoke", 4), ("holdout", 1)):
        group = Counter(r["profile"] for r in results if r["split"] == split)
        assert group == dict.fromkeys(metrics.PROFILES, count)
    for row in results:
        assert row["passed"] and not row["eligible"], row
        if row["profile"] != "research":
            assert row["base_failed"] and row["reference_passed"]


def test_partial_section_only_credits_surviving_bullets(tmp_path, monkeypatch):
    ws, cases = eval_baseline.questions(tmp_path / "app")
    case = dict(cases[0], q="archive queue", required=["memory/archive.md", "memory/queue.md"])

    def clip(config, request):
        lines = [line for line in request.prompt.splitlines() if "memory/queue.md" not in line]
        return replace(request, prompt="\n".join(lines))

    monkeypatch.setattr(agents, "styled", clip)
    stages = memory_eval.run(ws, [case])["rows"][0]["stages"]
    assert stages["selected"]["coverage"] == 1
    assert stages["rendered"]["coverage"] == 0.5
