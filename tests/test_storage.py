"""The storage registry: real sizes, the [storage] rules, archive with a summary line in the index, and search."""

import json
import os
import time
import zipfile

from mush import storage
from mush.config import Config, validate
from mush.workspace import Workspace


def run(root, name, status="done", days_old=0, plan="# Plan\n\nAdd retry to the upload job.\n"):
    folder = root / ".mush" / "runs" / name
    (folder / "blobs").mkdir(parents=True)
    (folder / "state.json").write_text(json.dumps({"id": name, "flow": "build", "task": "add retry", "status": status}),
                                       encoding="utf-8")
    (folder / "plan.md").write_text(plan, encoding="utf-8")
    (folder / "steps.jsonl").write_text('{"n": 1}\n', encoding="utf-8")
    (folder / "marks.json").write_text('{"1": "drift"}', encoding="utf-8")
    old = time.time() - days_old * 86400
    for p in [folder, *folder.rglob("*")]:
        os.utime(p, (old, old))
    return folder


def space(tmp_path, data=None):
    (tmp_path / "mush.toml").write_text("", encoding="utf-8")
    return Workspace(tmp_path, Config(tmp_path / "mush.toml", data or {}))


def test_the_report_has_every_item_with_its_real_size_and_rules(tmp_path):
    ws = space(tmp_path)
    run(tmp_path, "r1")
    report = storage.report(ws)
    items = {i["id"]: i for i in report["items"]}
    assert items["runs"]["count"] == 1 and items["runs"]["bytes"] > 0
    assert items["runs"]["rules_now"] == {"keep_days": 90, "archive": True, "summarize": True}
    assert not items["chat"]["planned"] and items["memory-log"]["group"] == "memory" and items["notes"]["scope"] == "committed"
    assert report["total"] >= items["runs"]["bytes"]


def test_old_runs_are_archived_with_an_index_line_and_running_runs_are_never_touched(tmp_path):
    ws = space(tmp_path, {"storage": {"runs": {"keep_days": 10}}})
    old = run(tmp_path, "20261101-build-old", days_old=40)
    run(tmp_path, "20261101-build-live", status="waiting", days_old=40)
    run(tmp_path, "20261216-build-new")
    actions = storage.plan(ws)
    assert [(a.item, a.what, a.path.replace("\\", "/")) for a in actions] == [
        ("runs", "archive", ".mush/runs/20261101-build-old")]
    done = storage.apply(ws, actions)
    assert done["freed"] > 0 and not old.exists()
    zip_path = tmp_path / ".mush" / "archive" / "runs" / "20261101-build-old.zip"
    assert "20261101-build-old/plan.md" in zipfile.ZipFile(zip_path).namelist()
    line = json.loads((tmp_path / ".mush" / "archive" / "index.jsonl").read_text(encoding="utf-8"))
    assert line["task"] == "add retry" and "retry to the upload job" in line["summary"]
    assert line["zip"] == ".mush/archive/runs/20261101-build-old.zip"
    assert storage.search(ws, "UPLOAD retry")[0]["id"] == "20261101-build-old"
    assert storage.search(ws, "nothing-like-this") == []


def test_keep_last_and_delete_without_archive(tmp_path):
    ws = space(tmp_path, {"storage": {"runs": {"keep_last": 1, "archive": False, "keep_days": 1000}}})
    run(tmp_path, "20261201-a", days_old=3)
    run(tmp_path, "20261202-b", days_old=2)
    actions = storage.plan(ws)
    assert [(a.what, a.path.replace("\\", "/")) for a in actions] == [("delete", ".mush/runs/20261201-a")]
    storage.apply(ws, actions)
    assert not (tmp_path / ".mush" / "archive").exists()


def test_step_logs_go_by_age_but_the_drift_marks_stay(tmp_path):
    ws = space(tmp_path, {"clean": {"steps_days": 5}})
    folder = run(tmp_path, "20261201-a", days_old=8)
    actions = storage.plan(ws)
    assert sorted(a.path.replace("\\", "/").split("/")[-1] for a in actions if a.item == "steps") == ["blobs", "steps.jsonl"]
    storage.apply(ws, [a for a in actions if a.item == "steps"])
    assert (folder / "marks.json").exists() and not (folder / "steps.jsonl").exists()


def test_a_stale_poll_lock_is_cleaned(tmp_path):
    ws = space(tmp_path)
    lock = tmp_path / ".mush" / "poll" / "triage.lock"
    lock.parent.mkdir(parents=True)
    lock.write_text("", encoding="utf-8")
    old = time.time() - 3 * 86400
    os.utime(lock, (old, old))
    assert [a.reason for a in storage.plan(ws)] == ["a stale lock (older than a day)"]


def test_storage_rules_are_checked():
    errors = validate({"storage": {"runs": {"keep_days": 0, "archive": "yes", "colour": 1}, "nope": {}, "clones": {"keep_days": 3}}})
    text = "\n".join(errors)
    assert "storage.runs.keep_days: a whole number, 1 or more" in text and "storage.runs.archive: true or false" in text
    assert "storage.runs.colour: not a rule of this item" in text and "storage.nope: unknown item" in text
    assert "storage.clones.keep_days: not a rule of this item; its rules: none" in text
    assert validate({"storage": {"runs": {"keep_days": 30, "keep_last": 50, "archive": True, "summarize": False}}}) == []
