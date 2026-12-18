"""The Memory page API: the report, one fact, save, retire, lessons, the dictionary, the lint and the migration."""

import json

from mush import memorylint
from mush.flows import runs
from mush.ui import memory_api


def setup(tmp_path, folder="memory"):
    (tmp_path / "mush.toml").write_text('[areas]\ndb = { lead = "ann" }\n', encoding="utf-8")
    (tmp_path / folder).mkdir()
    (tmp_path / folder / "pg.md").write_text("---\nkind: decision\narea: db\nstatus: active\nsummary: We use Postgres.\n"
                                             "evidence: []\n---\n\nWhy.\n", encoding="utf-8")
    (tmp_path / folder / "napkin.md").write_text("- [abcdef] Retry with backoff. (seen 2, last 2026-12-10, from a gate)\n",
                                                 encoding="utf-8")
    return tmp_path / "mush.toml"


def test_the_report_lists_facts_lessons_words_uses_and_the_lint(tmp_path):
    path = setup(tmp_path)
    from mush import recall
    recall.record(tmp_path, "r1", "plan", ["memory/pg.md"])
    status, body = memory_api.report(path)
    assert status == 200 and body["folder"] == "memory" and body["migrated"] and not body["can_migrate"]
    assert body["facts"] == [{"path": "memory/pg.md", "kind": "decision", "area": "db", "status": "active",
                              "summary": "We use Postgres.", "evidence": [], "links": [], "uses": 1,
                              "last_used": body["facts"][0]["last_used"]}]
    assert body["lessons"][0]["id"] == "abcdef" and body["lessons"][0]["uses"] == 0
    assert body["lint"]["can"] is False and body["lint"]["min"] == 5 and body["recall"] == {"mode": "search", "budget": 300}
    status, one = memory_api.fact(path, "memory/pg.md")
    assert status == 200 and one["text"].startswith("---") and one["runs"][0]["run"] == "r1"


def test_save_checks_the_fact_and_the_path(tmp_path):
    path = setup(tmp_path)
    good = "---\nkind: rule\nstatus: active\nsummary: Never push on Friday.\nevidence: []\n---\n\nWhy.\n"
    status, body = memory_api.save_fact(path, {"path": "notes/friday.md", "text": good})   # a notes/ path lands in memory/
    assert status == 200 and (tmp_path / "memory" / "friday.md").is_file()
    assert "memory/friday.md" in (tmp_path / "memory" / "index.md").read_text(encoding="utf-8")
    assert "ui | 1 fact(s)" in (tmp_path / "memory" / "log.md").read_text(encoding="utf-8")
    assert memory_api.save_fact(path, {"path": "memory/x.md", "text": "---\nkind: law\n---\n"})[0] == 422
    for bad in ("../mush.toml", "memory/../../x.md", "memory/index.md", "other/x.md", "memory/x.txt"):
        assert memory_api.save_fact(path, {"path": bad, "text": good})[0] == 422, bad
    assert memory_api.fact(path, "memory/../mush.toml")[0] == 404


def test_retire_drop_and_dictionary(tmp_path):
    path = setup(tmp_path)
    status, body = memory_api.retire(path, {"path": "memory/pg.md"})
    assert status == 200 and body["facts"][0]["status"] == "retired" and body["problems"] == []
    status, body = memory_api.drop_lesson(path, "abcdef")
    assert status == 200 and body["lessons"] == [] and memory_api.drop_lesson(path, "abcdef")[0] == 404
    status, body = memory_api.save_dictionary(path, {"entries": [{"word": "zone map", "means": "the a|b set", "area": "db"},
                                                                 {"word": "", "means": ""}]})
    assert status == 200 and body["dictionary"]["entries"] == [{"word": "zone map", "means": "the a|b set", "area": "db", "not": ""}]
    assert memory_api.save_dictionary(path, {"entries": [{"word": "x", "means": "y", "area": "ui"}]})[0] == 422
    assert memory_api.save_dictionary(path, {"entries": [{"word": "x"}]})[0] == 422


def test_the_lint_waits_for_the_runs_and_the_migration_moves_notes(tmp_path):
    path = setup(tmp_path, folder="notes")
    assert memory_api.report(path)[1]["can_migrate"]
    status, body = memory_api.lint(path, {"script": True})
    assert status == 409 and body["errors"][0]["message"].startswith("not now: only 0 work run(s)")
    for i in range(6):
        folder = tmp_path / ".mush" / "runs" / f"r{i}"
        folder.mkdir(parents=True)
        runs.Run(folder, {"id": f"r{i}", "flow": "fix", "status": "done", "nodes": {}, "calls": []}).save()
    status, body = memory_api.lint(path, {"script": False}, call_for=lambda ws: lambda prompt: "FINDINGS: 0")
    assert status == 200 and "FINDINGS: 0" in body["lint"]["report"] and body["lint"]["can"] is False
    status, body = memory_api.migrate(path)
    assert status == 200 and body["folder"] == "memory" and "move notes/ to memory/" in body["done"]
    assert json.loads((tmp_path / memorylint.STATE).read_text(encoding="utf-8"))["status"] == "done"
