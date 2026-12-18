"""`mush memory eval`: recall and prompt size of today's memory and of BM25 on a question set."""

import json

import pytest

from mush import config as cfg
from mush import memory_eval
from mush.workspace import Workspace


def note(root, name, kind, summary, body, area=None):
    head = f"---\nkind: {kind}\nstatus: active\nsummary: {summary}\n" + (f"area: {area}\n" if area else "") + "---\n\n"
    (root / "notes" / name).write_text(head + body + "\n", encoding="utf-8")


@pytest.fixture
def ws(tmp_path):
    (tmp_path / "notes").mkdir()
    (tmp_path / "plans" / "active").mkdir(parents=True)
    note(tmp_path, "trail-names.md", "rule", "Never put '/' in a trail name.", "Why: git refs.")
    note(tmp_path, "level-climb.md", "decision", "The level climb replaces both probes.",
         "The learner level comes from one climb.", area="app")
    (tmp_path / "notes" / "napkin.md").write_text(
        "- [5fb1c6] Count expected literals from fixture strings by hand. (seen 1, last 2026-12-10, from a gate)\n",
        encoding="utf-8")
    (tmp_path / "plans" / "active" / "big.md").write_text("# Move the db\n\n## Goal\n\nMove db to Postgres.\n\n"
                                                         + "trail level climb " * 2000, encoding="utf-8")
    data = {"areas": {"app": {"lead": "ann"}}}
    return Workspace(tmp_path, cfg.Config(tmp_path / "mush.toml", data))


def test_current_memory_gives_rules_decisions_and_lessons(ws):
    result = memory_eval.run(ws, [
        {"q": "can a trail name have a slash?", "areas": [], "expect": ["notes/trail-names.md"]},
        {"q": "how does the app find the learner level?", "areas": ["app"], "expect": ["notes/level-climb.md"]},
        {"q": "test literal from the fixture is wrong", "areas": [], "expect": ["napkin:5fb1c6"]},
    ])
    rows = result["rows"]
    assert [r["all"]["hit"] for r in rows] == [True, True, True]
    assert [r["bm25@5"]["hit"] for r in rows] == [True, True, True]
    assert rows[1]["bm25@5"]["rank"] == 1
    assert result["total"]["all"]["hit"] == 3 and result["total"]["bm25@5"]["hit"] == 3


def test_bm25_gives_one_summary_line_per_item_not_the_whole_plan(ws):
    row = memory_eval.run(ws, [{"q": "move the db to postgres", "areas": [], "expect": ["plans/active/big.md"]}])["rows"][0]
    assert row["bm25@5"]["hit"] and row["bm25@5"]["tokens"] < 200


def test_unknown_ids_are_reported_and_questions_are_checked(ws, tmp_path):
    row = memory_eval.run(ws, [{"q": "x y", "areas": [], "expect": ["notes/gone.md"]}])["rows"][0]
    assert row["unknown"] == ["notes/gone.md"]
    bad = tmp_path / "q.jsonl"
    bad.write_text('# a comment\n{"q": "no expect"}\n', encoding="utf-8")
    with pytest.raises(ValueError, match="q.jsonl:2"):
        memory_eval.load_questions(bad)


def test_the_result_is_saved_and_reported(ws):
    result = memory_eval.run(ws, [{"q": "trail slash", "areas": [], "expect": ["notes/trail-names.md"]}])
    path = memory_eval.save(ws, result)
    assert json.loads(path.read_text(encoding="utf-8"))["questions"] == 1
    lines = memory_eval.report(result)
    assert lines[0] == "1 questions, 4 memory items" and lines[-1].startswith("Columns:")
