"""The context pack (plans/core.md, D): profiles per role, open debts and issues, related tasks, the debt check."""

from mush import config as cfg
from mush import context, debts, tasks
from mush.workspace import Workspace


def space(tmp_path, data=None):
    (tmp_path / "memory").mkdir(exist_ok=True)
    (tmp_path / "mush.toml").write_text("", encoding="utf-8")
    data = data if data is not None else {"areas": {"backend": {}, "db": {"parent": "backend"}}}
    return Workspace(tmp_path, cfg.Config(tmp_path / "mush.toml", data))


def test_profiles_and_settings():
    assert context.profile({}, "planner") == (True, 3)
    assert context.profile({}, "free") == (True, 3)
    assert context.profile({}, "check") == (True, 0)
    assert context.profile({}, "triage") == (False, 0)
    data = {"context": {"related": 5, "write": {"related": 0}, "check": {"debts": False}}}
    assert context.profile(data, "planner") == (True, 5)
    assert context.profile(data, "write") == (True, 0)
    assert context.profile(data, "check") == (False, 0)
    assert context.problems(data) == []
    bad = {"context": {"color": 1, "related": -1, "write": {"debts": "yes", "x": 1}}}
    assert [m for _, m in context.problems(bad)] == [
        "[context] unknown key 'color'; keys: related, or a [context.<role>] table",
        "[context] related must be a number, 0 or more",
        "[context.write] debts must be true or false", "[context.write] unknown key 'x'; keys: debts, related"]
    assert any("context" in str(e) for e in cfg.problems({"context": {"color": 1}}))


def test_a_debt_of_task_a_reaches_task_c(tmp_path):
    """The example of the vision: a debt recorded in task A must reach task C before C is planned."""
    ws = space(tmp_path)
    tasks.new(ws, "Add the export button")            # T001: task A
    tasks.new(ws, "Speed up the nightly import")      # T002: task B
    debts.add(ws, "debt", debts.Item("The CSV export does not escape commas", ["web/export/*"],
                                     "a customer exports text with commas"), "T001")
    debts.add(ws, "issue", debts.Item("The import retries forever on a bad row"), "T002", "gate", area="db")
    tasks.new(ws, "Export the report as Excel")       # T003: task C
    by_text = context.open_items(ws, "T003", [], [], "Export the report as CSV and Excel files")
    assert [n.get("id") for n in by_text] == ["T001-D1"]
    by_area = context.open_items(ws, "T003", ["db"], [], "something else")
    assert [n.get("id") for n in by_area] == ["T002-I1"]
    by_parent = context.open_items(ws, "T003", ["backend"], [], "x", ["backend"])
    assert by_parent == []   # an item of a child area is not one of the parent
    by_file = context.open_items(ws, "T003", [], ["web/export/excel.py"], "x")
    assert [n.get("id") for n in by_file] == ["T001-D1"]
    text = context.render_items(by_text)
    assert text.startswith("- T001-D1 (debt): The CSV export does not escape commas (fix when: a customer exports")
    assert "files: web/export/*" in text
    summary = context.summary(ws, "T003", [], "Export the report as CSV and Excel files", [])
    assert summary.startswith("Known before the start: 1 open debt(s), 0 open issue(s), 0 related task(s) (T001-D1)")


def test_related_tasks_and_the_check(tmp_path):
    ws = space(tmp_path)
    tasks.new(ws, "Add the export button to the report page")
    tasks.set_status(ws, "T001", "done", "Added a CSV export; Excel was left out.")
    tasks.new(ws, "Speed up the nightly import")
    found = context.related(ws, "T003", "Export the report page as Excel", 3)
    assert [t.id for t in found] == ["T001"]
    assert "T001 (done): Add the export button" in context.render_related(found) and "Excel was left out" in context.render_related(found)
    items = context.open_items(ws, "T003", [], [], "")
    assert context.unanswered(items, "") == []
    debts.add(ws, "debt", debts.Item("No paging"), "T001", area="db")
    items = context.open_items(ws, "T003", ["db"], [], "")
    assert context.unanswered(items, "## Fixes\n- none") == ["T001-D1"]
    assert context.unanswered(items, "Left T001-D1: not in this task") == []
    assert context.check_on({}) and not context.check_on({"hooks": {"debts-on-done": {"off": True}}})


def test_the_pack_is_saved(tmp_path):
    path = context.save(tmp_path, "work", "free", [("Task", "do it"), (context.DEBT_TITLE, "- T001-D1 (debt): x")])
    assert path == tmp_path / "context" / "work-free.md"
    assert path.read_text(encoding="utf-8").startswith("## Task\n\ndo it\n\n## Open debts and issues")
