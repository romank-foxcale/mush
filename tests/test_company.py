"""Company knowledge (plans/core.md, step 8): the contract the person's routines write to, and its way to a step."""

import pytest

from mush import company, notes, recall
from mush import config as cfg
from mush.team import Team
from mush.workspace import Workspace


def space(tmp_path):
    (tmp_path / "memory").mkdir()
    (tmp_path / "mush.toml").write_text("", encoding="utf-8")
    return Workspace(tmp_path, cfg.Config(tmp_path / "mush.toml", {"areas": {"web": {}}}))


def test_a_routine_output_is_saved_and_reaches_the_search(tmp_path):
    ws = space(tmp_path)
    first = company.save(ws, "The customer wants CSV exports with a BOM.", "https://notion.example/page-1", "2026-12-18", "web",
                         "Said in the weekly meeting; Excel opens UTF-8 CSV wrong without it.")
    assert first == "memory/company/the-customer-wants-csv-exports-with-a-bom.md"
    found = notes.load(ws)
    assert notes.validate(ws, found) == []
    rules, others = recall.split(found, [])
    chosen, _ = recall.pick(rules, others, [], "Add a CSV export to the report page", 300)
    assert [n.path for n in chosen] == [first]
    second = company.save(ws, "The customer wants CSV exports with a BOM and a semicolon.", "slack:C123/p456", "2026-12-20",
                          replaces=first)
    assert notes.validate(ws, notes.load(ws)) == []
    old = next(n for n in notes.load(ws) if n.path == first)
    assert old.get("status") == "superseded" and old.get("superseded_by") == second
    assert "company" in (tmp_path / "memory" / "log.md").read_text(encoding="utf-8")


def test_it_refuses_copies_and_facts_without_a_source(tmp_path):
    ws = space(tmp_path)
    with pytest.raises(company.CompanyError):
        company.save(ws, "Long.", "https://x", body="x" * 5000)
    with pytest.raises(company.CompanyError):
        company.save(ws, "No source.", " ")
    bad = notes.parse("memory/company/x.md", "---\nkind: company\nstatus: active\nsummary: S.\nsince: 18 Dec\n---\nx\n")
    errors = notes.validate(ws, [bad])
    assert any("needs its source" in e for e in errors) and any("since: <YYYY-MM-DD>" in e for e in errors)
    assert Team({}).areas == {}
