"""Debts and issues (plans/core.md, B and B2): ids from the task, the files, close, issue to debt, the reply
sections, which items a task must know, and the move of old debt notes."""

import pytest

from mush import config as cfg
from mush import debts, notes, tasks
from mush.workspace import Workspace


def space(tmp_path, data=None):
    (tmp_path / "memory").mkdir(exist_ok=True)
    path = tmp_path / "mush.toml"
    path.write_text("[areas.db]\n", encoding="utf-8")
    return Workspace(tmp_path, cfg.Config(path, data if data is not None else {"areas": {"db": {}}}))


def test_ids_come_from_the_task_and_the_files_are_valid_notes(tmp_path):
    ws = space(tmp_path)
    tasks.new(ws, "Add the export")
    first = debts.add(ws, "debt", debts.Item("No CSV escaping", ["web/export/*.py"], "a customer exports commas"), "T001")
    second = debts.add(ws, "debt", debts.Item("No paging"), "T001", area="db")
    issue = debts.add(ws, "issue", debts.Item("The report test is flaky"), "T001", "gate")
    assert (first, second, issue) == ("T001-D1", "T001-D2", "T001-I1")
    assert (tmp_path / "memory" / "debts" / "T001-D1.md").is_file() and (tmp_path / "memory" / "issues" / "T001-I1.md").is_file()
    found = notes.load(ws)
    assert notes.validate(ws, found) == []
    task = tasks.get(ws, "T001")
    assert task.get("debts") == ["T001-D1", "T001-D2"] and task.get("issues") == ["T001-I1"]
    index = (tmp_path / "memory" / "index.md").read_text(encoding="utf-8")
    assert "debt T001-D1: No CSV escaping" in index and "issue T001-I1" in index
    assert "debt | 1 fact" in (tmp_path / "memory" / "log.md").read_text(encoding="utf-8") or \
        "memory/debts/T001-D1.md" in (tmp_path / "memory" / "log.md").read_text(encoding="utf-8")
    with pytest.raises(tasks.TaskError):
        debts.add(ws, "debt", debts.Item("x"), "T009")


def test_the_check_refuses_a_wrong_id(tmp_path):
    ws = space(tmp_path)
    (tmp_path / "memory" / "debts").mkdir()
    (tmp_path / "memory" / "debts" / "T001-D1.md").write_text(
        "---\nkind: debt\nid: T001.D1\nstatus: active\nsummary: x\nfrom_task: T001\nfix_when: y\n---\n", encoding="utf-8")
    (tmp_path / "memory" / "issues").mkdir()
    (tmp_path / "memory" / "issues" / "x.md").write_text("---\nkind: issue\nstatus: active\nsummary: x\n---\n", encoding="utf-8")
    errors = notes.validate(ws, notes.load(ws))
    assert any("a debt id is T<task>-D<n>" in e for e in errors)
    assert any("an issue needs its id" in e for e in errors)


def test_close_and_issue_to_debt(tmp_path):
    ws = space(tmp_path)
    tasks.new(ws, "one")
    tasks.new(ws, "two")
    debt = debts.add(ws, "debt", debts.Item("No paging"), "T001")
    issue = debts.add(ws, "issue", debts.Item("Slow import", ["etl/*.py"]), "T001", "gate")
    note = debts.close(ws, debt, "fixed", "T002", "paging added")
    assert note.get("status") == "retired" and note.get("fixed_by") == "T002" and "paging added" in note.body
    with pytest.raises(debts.DebtError):
        debts.close(ws, debt, "fixed")
    with pytest.raises(debts.DebtError):
        debts.close(ws, issue, "postponed")
    new = debts.to_debt(ws, issue, "the import takes more than 1 hour", "not now")
    assert new == "T001-D2"
    assert debts.load(ws, new).get("from_issue") == "T001-I1" and debts.load(ws, new).get("files") == ["etl/*.py"]
    assert debts.load(ws, issue).get("debt") == "T001-D2" and debts.load(ws, issue).get("closed").startswith("debt ")
    assert [n.get("id") for n in debts.all_items(ws, open_only=True)] == ["T001-D2"]
    assert notes.validate(ws, notes.load(ws)) == []


def test_reply_sections():
    found = debts.items("- No CSV escaping -- fix when: a customer exports commas -- files: web/a.py, web/b.py\n"
                        "- None\n* Second one\nnot a list line\n")
    assert [(i.summary, i.fix_when, i.files) for i in found] == [
        ("No CSV escaping", "a customer exports commas", ["web/a.py", "web/b.py"]), ("Second one", "", [])]
    assert debts.items("- None") == []
    assert debts.fixes("- T001-D1\n- T012-I3, and T001-D1 again\nNone") == ["T001-D1", "T012-I3"]


def test_a_task_gets_the_open_items_of_its_areas_and_files(tmp_path):
    ws = space(tmp_path)
    tasks.new(ws, "one")
    tasks.new(ws, "two")
    debts.add(ws, "debt", debts.Item("In db", []), "T001", area="db")
    debts.add(ws, "issue", debts.Item("In web", ["web/export/*"]), "T001", "gate")
    closed = debts.add(ws, "debt", debts.Item("Closed", ["web/*"]), "T001")
    debts.close(ws, closed, "dropped")
    ids = lambda found: [n.get("id") for n in found]  # noqa: E731
    assert ids(debts.open_for(ws, ["web/export/csv.py"], [], "T002")) == ["T001-I1"]
    assert ids(debts.open_for(ws, [], ["db"], "T002")) == ["T001-D1"]
    assert ids(debts.open_for(ws, ["web/export/csv.py"], ["db"], "T001")) == []   # never the task's own


def test_old_debt_notes_move_to_task_zero(tmp_path):
    ws = space(tmp_path)
    (tmp_path / "memory" / "old-hack.md").write_text(
        "---\nkind: debt\narea: db\nstatus: active\nsummary: A hack in the loader.\n---\n\nRemove when v2 ships.\n",
        encoding="utf-8")
    (tmp_path / "memory" / "rule.md").write_text(
        "---\nkind: rule\nstatus: active\nsummary: R.\nrelated: [memory/old-hack.md]\n---\n\nWhy.\n", encoding="utf-8")
    assert debts.migrate(ws, dry_run=True) == [("memory/old-hack.md", "T000-D1")]
    assert (tmp_path / "memory" / "old-hack.md").is_file()
    assert debts.migrate(ws) == [("memory/old-hack.md", "T000-D1")]
    note = debts.load(ws, "T000-D1")
    assert note.get("from_task") == "T000" and note.area == "db" and note.body == "Remove when v2 ships."
    assert "memory/debts/T000-D1.md" in (tmp_path / "memory" / "rule.md").read_text(encoding="utf-8")
    assert tasks.get(ws, "T000").get("debts") == ["T000-D1"]
    assert notes.validate(ws, notes.load(ws)) == []
    assert debts.migrate(ws) == []


def test_a_part_left_for_later_keeps_its_reason():
    found = debts.items("- Excel export -- why: the format is not chosen -- fix when: the customer chooses\n")
    assert (found[0].summary, found[0].why, found[0].fix_when) == ("Excel export", "the format is not chosen", "the customer chooses")
