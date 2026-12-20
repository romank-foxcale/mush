"""The Home page API (plans/core.md, F): needs, tasks, debts and issues with their actions, health, parts."""

import time

from mush import debts, tasklog, tasks
from mush import config as cfg
from mush.flows import runs
from mush.ui import dashboard_api
from mush.workspace import Workspace


def setup(tmp_path):
    path = tmp_path / "mush.toml"
    path.write_text("", encoding="utf-8")
    (tmp_path / "memory").mkdir()
    return path, Workspace(tmp_path, cfg.Config(path, {}))


def test_the_report_and_the_item_actions(tmp_path):
    path, ws = setup(tmp_path)
    tasks.new(ws, "Add the export")
    debts.add(ws, "debt", debts.Item("No paging", [], "a list has 1000 rows"), "T001")
    debts.add(ws, "issue", debts.Item("Flaky test"), "T001", "gate")
    folder = ws.state / "runs" / "r1"
    folder.mkdir(parents=True)
    runs.Run(folder, {"id": "r1", "flow": "do", "task": "x", "status": "waiting", "reason": "the agent asks: CSV or Excel?",
                      "task_id": "T001", "nodes": {}, "calls": [], "proposed_lessons": ["Read the README first."]}).save()
    now = time.strftime("%Y-%m-%dT%H:%M:%S")
    tasklog.write(ws, "T001", {"run": "r0", "flow": "do", "status": "done", "started": now, "ended": now, "person": 2,
                               "gate_fails": 1, "proof_fails": 0, "review_findings": 1, "seconds": 120,
                               "tokens": {"input": 10, "cached": 20, "output": 5},
                               "steps": {"work": {"calls": 1, "failed": 0, "skills": ["test"], "models": ["sol"]}},
                               "models": {"sol": {"calls": 1, "failed": 0, "seconds": 30}},
                               "hooks": [{"event": "agent.done", "flow": "gate-on-done", "status": "failed"}]})
    status, body = dashboard_api.report(path)
    assert status == 200
    assert [(n["kind"], n["run"]) for n in body["needs"]] == [("run", "r1"), ("lesson", "r1")]
    assert body["tasks"][0]["id"] == "T001" and body["tasks"][0]["person"] == 2 and body["open_tasks"] == 1
    assert [x["id"] for x in body["items"]] == ["T001-I1", "T001-D1"] and body["counts"] == {"debts": 1, "issues": 1}
    week = body["health"][0]
    assert week["tasks"] == 1 and week["person_per_task"] == 2.0 and week["first_try_gate"] == 0.0 and week["tokens_per_task"] == 35
    assert body["parts"]["skills"] == [{"name": "test", "runs": 1, "failed": 0}]
    assert body["parts"]["hooks"] == [{"name": "gate-on-done", "runs": 1, "failed": 1}]
    status, body = dashboard_api.act(path, {"id": "T001-I1", "action": "debt", "fix_when": "before the release"})
    assert status == 200 and [x["id"] for x in body["items"]] == ["T001-D1", "T001-D2"]
    status, body = dashboard_api.act(path, {"id": "T001-D1", "action": "fixed", "task": "T001"})
    assert status == 200 and [x["id"] for x in body["items"]] == ["T001-D2"]
    assert dashboard_api.act(path, {"id": "T001-D1", "action": "drop"})[0] == 422
    assert dashboard_api.act(path, {"id": "T001-D2", "action": "x"})[0] == 404
