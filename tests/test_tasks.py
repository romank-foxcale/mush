"""Tasks (plans/core.md, A): ids, files, the index, how a run gets its task, share on/off, migrate."""

import tomllib

import pytest

from mush import config as cfg
from mush import notes, tasks
from mush.flows import runs
from mush.workspace import Workspace


def space(tmp_path, data=None):
    (tmp_path / "memory").mkdir(exist_ok=True)
    path = tmp_path / "mush.toml"
    if not path.exists():
        path.write_text("# my settings\n[workspace]\nlead = \"me\"\n", encoding="utf-8")
    return Workspace(tmp_path, cfg.Config(path, data if data is not None else {}))


def run(ws, run_id, flow="do", task="Add the export button to the report page", trail=None, status="done", **extra):
    folder = ws.state / "runs" / run_id
    folder.mkdir(parents=True)
    data = {"id": run_id, "flow": flow, "task": task, "trail": trail, "status": status, "nodes": {}, "calls": [],
            "started": "2026-12-20T10:00:00", **extra}
    runs.Run(folder, data).save(touch=False)
    return data


def test_ids_have_no_dot_and_count_up_over_both_folders(tmp_path):
    ws = space(tmp_path)
    assert tasks.new(ws, "first").id == "T001"
    assert tasks.new(ws, "second").id == "T002"
    (tmp_path / "memory" / "tasks").mkdir()
    (tmp_path / "memory" / "tasks" / "T041.md").write_text("---\nid: T041\ntitle: old\n---\n", encoding="utf-8")
    assert tasks.next_id(ws) == "T042"
    assert tasks.is_id("T042") and not tasks.is_id("T-042") and not tasks.is_id("T42")


def test_local_by_default_and_the_file_round_trips(tmp_path):
    ws = space(tmp_path)
    task = tasks.new(ws, "Fix PR #12 title: keep the colon", "chat", "fe", ["web"])
    path = ws.state / "tasks" / "T001.md"
    assert path.is_file() and (ws.state / "tasks" / "index.md").is_file()
    again = tasks.get(ws, "T001")
    assert again.title == "Fix PR #12 title: keep the colon" and again.area == "fe"
    assert again.get("repos") == ["web"] and again.get("from") == ["chat"] and again.status == "open"
    task.add("debts", "T001-D1")
    tasks.save(ws, task)
    assert tasks.get(ws, "T001").get("debts") == ["T001-D1"]
    assert "T001 Fix PR #12" in (ws.state / "tasks" / "index.md").read_text(encoding="utf-8")


def test_share_moves_the_files_writes_the_setting_and_they_are_not_notes(tmp_path):
    ws = space(tmp_path)
    tasks.new(ws, "one")
    moved, where = tasks.set_share(ws, True)
    assert moved == 1 and where == tmp_path / "memory" / "tasks"
    assert (where / "T001.md").is_file() and not (ws.state / "tasks").exists()
    text = (tmp_path / "mush.toml").read_text(encoding="utf-8")
    assert "# my settings" in text and tomllib.loads(text)["tasks"]["share"] is True
    assert tasks.load_all(ws)[0].id == "T001"
    assert notes.load(ws) == []   # memory/tasks/*.md are not notes
    moved, where = tasks.set_share(ws, False)
    assert moved == 1 and (ws.state / "tasks" / "T001.md").is_file()


def test_settings_are_checked(tmp_path):
    assert tasks.problems({"tasks": {"share": "yes"}}) == ["[tasks] share must be true or false"]
    assert tasks.problems({"tasks": {"color": 1}})[0].startswith("[tasks] unknown key 'color'")
    assert cfg.validate({"tasks": {"share": True}}) == [] or all("tasks" not in e for e in cfg.validate({"tasks": {"share": True}}))


def test_a_run_gets_the_given_task_the_trail_task_a_title_match_or_a_new_one(tmp_path):
    ws = space(tmp_path)
    first = run(ws, "r1", trail="do-export-1a2b")
    task, how = tasks.link_run(ws, first)
    assert (task.id, how) == ("T001", "new") and task.title == "Add the export button to the report page"
    same_trail = run(ws, "r2", task="Fix the review findings", trail="do-export-1a2b")
    assert tasks.link_run(ws, same_trail)[1] == "same trail"
    similar = run(ws, "r3", task="Add the export button to the report page, part 2")
    assert tasks.link_run(ws, similar) [0].id == "T001"
    other = run(ws, "r4", task="Speed up the nightly import job")
    assert tasks.link_run(ws, other)[0].id == "T002"
    given = run(ws, "r5", task="anything")
    assert tasks.link_run(ws, given, "T002")[0].id == "T002"
    assert tasks.get(ws, "T001").get("runs") == ["r1", "r2", "r3"]
    with pytest.raises(tasks.TaskError):
        tasks.link_run(ws, run(ws, "r6"), "T099")


def test_system_flows_and_hook_runs_get_no_task(tmp_path):
    ws = space(tmp_path)
    assert tasks.link_run(ws, run(ws, "s1", flow="memory-lint"))[0] is None
    assert tasks.link_run(ws, run(ws, "s2", flow="gate-hook", trigger_of="r1"))[0] is None
    assert tasks.load_all(ws) == []


def test_match_can_be_turned_off(tmp_path):
    ws = space(tmp_path, {"tasks": {"match": False}})
    tasks.link_run(ws, run(ws, "r1"))
    assert tasks.link_run(ws, run(ws, "r2"))[0].id == "T002"


def test_move_close_and_the_pr_of_a_trail(tmp_path):
    ws = space(tmp_path)
    tasks.link_run(ws, run(ws, "r1", trail="t1"))
    tasks.new(ws, "other")
    tasks.move_run(ws, "r1", "T002")
    assert tasks.get(ws, "T001").get("runs") == [] and tasks.get(ws, "T002").get("runs") == ["r1"]
    assert runs.load(ws, "r1").data["task_id"] == "T002"
    assert tasks.add_pr_for_trail(ws, "t1", "web#118").id == "T002"
    assert tasks.get(ws, "T002").get("prs") == ["web#118"]
    done = tasks.set_status(ws, "T002", "done", "Added the button; CSV only.")
    assert done.closed and tasks.get(ws, "T002").summary == "Added the button; CSV only."
    assert tasks.lines(tasks.load_all(ws)) == ["T001  open    Add the export button to the report page  runs 0"]


def test_migrate_groups_old_runs_by_trail(tmp_path):
    ws = space(tmp_path)
    run(ws, "20261201-1000-do-aaaa", trail="t1", task="Goal: Add the export button\nDone when: it shows")
    run(ws, "20261201-1100-fix-bbbb", flow="fix", trail="t1", task="Fix it")
    run(ws, "20261202-1000-plan-cccc", flow="plan", task="Plan the import", status="waiting")
    run(ws, "20261202-1100-learn-dddd", flow="learn", task="learn")
    assert [m[0] for m in tasks.migrate(ws, dry_run=True)] == ["T001", "T002"]
    assert tasks.load_all(ws) == []
    made = tasks.migrate(ws)
    assert made[0] == ("T001", "Add the export button", ["20261201-1000-do-aaaa", "20261201-1100-fix-bbbb"])
    assert tasks.get(ws, "T001").status == "done" and tasks.get(ws, "T002").status == "open"
    assert runs.load(ws, "20261201-1100-fix-bbbb").data["task_id"] == "T001"
    assert tasks.migrate(ws) == []   # a second run makes nothing


def test_the_tasks_page_api(tmp_path):
    from mush.ui import tasks_api
    path = tmp_path / "mush.toml"
    path.write_text('[workspace]\nlead = "me"\n', encoding="utf-8")
    status, body = tasks_api.report(path)
    assert status == 200 and body["tasks"] == [] and body["folder"] == ".mush/tasks" and body["settings"]["share"] is False
    status, body = tasks_api.act(path, "new", {"title": "Add the export button"})
    assert status == 200 and body["id"] == "T001" and body["counts"]["open"] == 1
    assert tasks_api.act(path, "new", {"title": " "})[0] == 422
    status, body = tasks_api.act(path, "status", {"id": "T001", "status": "done", "summary": "Done; CSV only."})
    assert status == 200 and body["tasks"][0]["status"] == "done" and body["tasks"][0]["summary"] == "Done; CSV only."
    assert tasks_api.act(path, "status", {"id": "T009", "status": "done"})[0] == 422
    status, one = tasks_api.one(path, "T001")
    assert status == 200 and one["task"]["id"] == "T001" and one["runs"] == []
    status, body = tasks_api.act(path, "share", {"share": True})
    assert status == 200 and body["moved"] == 1 and body["folder"] == "memory/tasks" and body["settings"]["share"] is True
    assert tasks_api.act(path, "share", {"share": "yes"})[0] == 422
    assert tasks_api.act(path, "nothing", {})[0] == 404


def test_japanese_titles_match_by_character_pairs(tmp_path):
    ws = space(tmp_path)
    tasks.link_run(ws, run(ws, "r1", task="ログカレンダーを管理画面に追加する"))
    assert tasks.link_run(ws, run(ws, "r2", task="ログカレンダーを管理画面に追加する（続き）"))[0].id == "T001"
    assert tasks.link_run(ws, run(ws, "r3", task="インストーラーにログビューアを同梱する"))[0].id == "T002"


def test_migrate_keeps_the_end_time_of_a_run(tmp_path):
    ws = space(tmp_path)
    run(ws, "r1", trail="t1", updated="2026-12-01T10:00:00")
    tasks.migrate(ws)
    assert runs.load(ws, "r1").data["updated"] == "2026-12-01T10:00:00"


def test_reviews_of_one_pr_are_one_task(tmp_path):
    ws = space(tmp_path)
    first = run(ws, "r1", flow="review", task="Review PR #12 of web: Add the export")
    assert tasks.link_run(ws, first)[0].get("prs") == ["web#12"]
    again = run(ws, "r2", flow="review", task="Review PR #12 of web: Add the export (v2)", pr_ref="web#12")
    assert tasks.link_run(ws, again) [1] == "same PR"
    run(ws, "r3", flow="review", task="Review PR #13 of web: Other")
    run(ws, "r4", flow="review", task="Review PR #13 of web: Other")
    made = tasks.migrate(ws)
    assert [(m[0], m[2]) for m in made] == [("T002", ["r3", "r4"])]


def test_the_page_shows_what_each_step_knew(tmp_path):
    from mush import context
    from mush.ui import tasks_api
    path = tmp_path / "mush.toml"
    path.write_text("", encoding="utf-8")
    ws = Workspace(tmp_path, cfg.Config(path, {}))
    data = run(ws, "r1", known_before="Known before the start: 0 open debt(s)")
    tasks.link_run(ws, data)
    context.save(ws.state / "runs" / "r1", "work", "free", [("Task", "do it")])
    status, one = tasks_api.one(path, "T001")
    assert one["runs"][0]["context"] == ["work-free.md"] and one["runs"][0]["known"].startswith("Known before")
    status, body = tasks_api.pack(path, "r1", "work-free.md")
    assert status == 200 and body["text"].startswith("## Task")
    assert tasks_api.pack(path, "r1", "../state.json")[0] == 404


def test_a_task_on_hold_keeps_its_deadline_until_the_person_or_new_work_ends_it(tmp_path):
    from mush import timeline
    from mush.config import Config
    from mush.flows import runs
    from mush.workspace import Workspace
    ws = Workspace(tmp_path, Config(tmp_path / "mush.toml", {}))
    task = tasks.new(ws, "Review the edge token design")
    run = runs.folder(ws) / "20261228-100000-chat-aaaa"
    run.mkdir(parents=True)
    runs.Run(run, {"id": run.name, "flow": "chat", "status": "done", "task": "x", "task_id": task.id, "nodes": {}, "calls": [], "started": "2026-12-28T10:00:00Z"}).save()
    task.due = "2027-01-08"
    task.add("runs", run.name)
    tasks.save(ws, task)
    shown = lambda: next((x["state"], x["to"]) for x in timeline.items(ws, "2026-12-29") if x["id"] == task.id)  # noqa: E731
    assert shown() == ("review", "2027-01-08")   # a closed terminal does not close the task
    held = tasks.set_status(ws, task.id, "hold", why="the proposal")
    assert shown() == ("hold", "2027-01-08") and tasks.get(ws, task.id).hold == "the proposal" and held.held
    again, _ = tasks.link_run(ws, {"id": "20261229-100000-do-bbbb", "flow": "do", "task": "Review the edge token design"})
    assert (again.id, again.status, again.hold) == (task.id, "open", "")
