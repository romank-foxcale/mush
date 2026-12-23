"""Short names of runs and tasks (mush/names.py), and the status of a run whose process is gone."""

import time

from mush import names, tasks
from mush.config import Config
from mush.flows import runs
from mush.sandbox import clean
from mush.workspace import Workspace


def space(tmp_path):
    return Workspace(tmp_path, Config(tmp_path / "mush.toml", {}))


def test_a_short_name_is_the_first_sentence_with_words():
    assert names.short("WP3 of the ai-core-first plan, in the ai repo only: RAG engines. Read PLAN.md") == "WP3 of the ai-core-first plan, in the ai repo only"
    assert names.short("Plan: where DI runs the RAG LLM (G-step), with numbers.") == "Plan: where DI runs the RAG LLM"
    assert names.short("Review PR #32 of ai: RAG: the core（src/models）") == "Review PR #32 of ai: RAG: the core"
    long = names.short("word " * 100)
    assert len(long) <= names.SHORT_MAX and long.endswith("word…")
    assert names.short("") == ""


def test_a_named_run_names_its_new_task_and_later_runs_still_match(tmp_path):
    ws = space(tmp_path)
    text = "Add the export button to the report page of the admin tool"
    task, how = tasks.link_run(ws, {"id": "r1", "flow": "do", "task": text, "name": "CSV export"})
    assert how == "new" and task.title == "CSV export" and tasks.get(ws, task.id).prompt == text
    again, how = tasks.link_run(ws, {"id": "r2", "flow": "do", "task": text})
    assert (again.id, how) == (task.id, "title match")


def test_a_rename_and_an_empty_name(tmp_path):
    ws = space(tmp_path)
    task = tasks.new(ws, "Fix the login page. It fails on Safari.")
    assert tasks.rename(ws, task.id, " Login  on Safari ") == "Login on Safari"
    assert tasks.rename(ws, task.id, "") == names.short(task.title) and tasks.get(ws, task.id).title == task.title
    run = runs.new(ws, "do", "Fix the login page of the shop", None, {"name": "Login"})
    assert names.of_run(run.folder, run.data) == "Login"
    tasks.rename(ws, run.id, "Shop login")
    run.save()   # the process of the run writes its state: the rename stays
    assert names.of_run(run.folder, runs.load(ws, run.id).data) == "Shop login"


def test_a_running_run_without_its_process_is_interrupted(tmp_path, monkeypatch):
    run = runs.new(space(tmp_path), "do", "Fix it", None, {})
    monkeypatch.setattr(clean, "alive", lambda token: token == run.data["owner"])
    assert runs.shown_status(run.folder, run.data)[0] == "running"
    status, reason = runs.shown_status(run.folder, {**run.data, "owner": "0" * 12})
    assert status == "interrupted" and f"mush do --resume {run.id}" in reason
    old = {k: v for k, v in run.data.items() if k != "owner"} | {"updated": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(0))}
    assert runs.shown_status(run.folder, old)[0] == "interrupted"
