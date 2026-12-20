"""Task logs (plans/core.md, C): one line per ended run, the sums, the skills from the snapshot, the rebuild."""

import json

from mush import config as cfg
from mush import tasklog, tasks
from mush.flows import runs
from mush.workspace import Workspace


def space(tmp_path):
    (tmp_path / "mush.toml").write_text("", encoding="utf-8")
    return Workspace(tmp_path, cfg.Config(tmp_path / "mush.toml", {}))


RUN = {
    "id": "r1", "flow": "fix", "status": "done", "reason": "", "task_id": "T001",
    "started": "2026-12-20T10:00:00", "updated": "2026-12-20T10:05:30",
    "calls": [
        {"node": "investigate", "agent": "sol", "ok": True, "seconds": 30.5, "tokens": {"input": 100, "cached": 900, "output": 50}},
        {"node": "write", "agent": "opus", "ok": False, "seconds": 10, "tokens": {}},
        {"node": "write", "agent": "sol", "ok": True, "seconds": 60, "tokens": {"input": 200, "cached": 0, "output": 80}},
    ],
    "attempts": {"write": [{"n": 1, "gate": "FAIL x", "gate_ok": False}, {"n": 2, "gate": "ok", "gate_ok": True}]},
    "triggers": [{"event": "agent.done", "triggers": [{"flow": "gate-on-done", "status": "done"}]}],
    "nodes": {"review": {"result": {"findings": [{"id": "F1"}, {"id": "F2"}]}}},
    "person": 2, "issues": ["T001-I1"], "debts": [], "fixes": ["T000-D1"], "switches": ["opus -> sol"],
}


def test_a_run_line_has_the_numbers(tmp_path):
    line = tasklog.summarize(RUN)
    assert line["seconds"] == 330.0 and line["calls"] == 3 and line["failed_calls"] == 1
    assert line["tokens"] == {"input": 300, "cached": 900, "output": 130}
    assert line["steps"]["write"] == {"calls": 2, "failed": 1, "seconds": 70.0, "input": 200, "output": 80,
                                      "models": ["opus", "sol"], "skills": []}
    assert line["models"]["sol"] == {"calls": 2, "failed": 0, "seconds": 90.5}
    assert line["gate_fails"] == 1 and line["review_findings"] == 2 and line["person"] == 2
    assert line["hooks"] == [{"event": "agent.done", "flow": "gate-on-done", "status": "done"}]
    assert line["issues"] == ["T001-I1"] and line["fixes"] == ["T000-D1"] and line["switches"] == 1


def test_old_runs_count_a_gate_fail_from_the_output():
    line = tasklog.summarize({"id": "r", "attempts": {"3": [{"n": 1, "gate": "ok a\nFAIL b (2s)"}, {"n": 2, "gate": "ok a"}]}})
    assert line["gate_fails"] == 1


def test_skills_come_from_the_snapshot(tmp_path):
    folder = tmp_path / "run"
    (folder / "snapshot").mkdir(parents=True)
    (folder / "snapshot" / "config.json").write_text(json.dumps({"agents": {}, "flows": {}}), encoding="utf-8")
    line = tasklog.summarize({"id": "r", "flow": "do", "calls": [{"node": "work", "agent": "sol", "ok": True}]}, folder)
    assert line["steps"]["work"]["skills"][:3] == ["lean-code", "test", "verify"] or \
        {"lean-code", "test", "verify"} <= set(line["steps"]["work"]["skills"])


def test_record_replaces_the_line_of_a_resumed_run_and_sums(tmp_path):
    ws = space(tmp_path)
    assert tasklog.record(ws, {**RUN, "status": "waiting"}) is None
    tasklog.record(ws, RUN)
    tasklog.record(ws, {**RUN, "person": 3})
    tasklog.record(ws, {**RUN, "id": "r2", "started": "2026-12-20T11:00:00", "status": "failed", "person": 1})
    lines = tasklog.read(ws, "T001")
    assert [x["run"] for x in lines] == ["r1", "r2"] and lines[0]["person"] == 3
    total = tasklog.total(lines)
    assert total["runs"] == 2 and total["done"] == 1 and total["person"] == 4 and total["gate_fails"] == 2
    assert tasklog.lines_for(ws, "T001")[0].startswith("T001: 2 run(s), 1 done")
    assert tasklog.record(ws, {**RUN, "task_id": None}) is None


def test_rebuild_after_migrate(tmp_path):
    ws = space(tmp_path)
    folder = ws.state / "runs" / "r1"
    folder.mkdir(parents=True)
    runs.Run(folder, {**RUN, "task_id": None, "trail": "t1", "task": "Fix the import"}).save()
    tasks.migrate(ws)
    assert tasklog.rebuild(ws) == 1 and tasklog.read(ws, "T001")[0]["run"] == "r1"
