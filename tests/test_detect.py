"""Detectors (plans/core.md, C and E): each source gives a finding; two of them save an issue at the end of a run."""

import os
import time

from mush import config as cfg
from mush import debts, detect, tasklog, tasks
from mush.workspace import Workspace


def space(tmp_path):
    (tmp_path / "memory").mkdir(exist_ok=True)
    (tmp_path / "mush.toml").write_text("", encoding="utf-8")
    return Workspace(tmp_path, cfg.Config(tmp_path / "mush.toml", {}))


def log(ws, task_id, run_id, **line):
    base = {"run": run_id, "flow": "do", "status": "done", "started": "2026-12-20T10:00:00",
            "ended": time.strftime("%Y-%m-%dT%H:%M:%S"), "steps": {}, "hooks": [], "person": 0}
    tasklog.write(ws, task_id, {**base, **line})


def test_the_gate_signature_ignores_times_numbers_and_hashes():
    one = tasklog.signature("ok a (1.0s)\nFAIL web linux (docker): npm test (12.3s) at 3fa9c21")
    two = tasklog.signature("FAIL web linux (docker): npm test (40.1s) at 77bb0e1\nmore")
    assert one == two == "FAIL web linux (docker): npm test at <hash>"


def test_a_repeated_gate_failure_becomes_one_issue(tmp_path):
    ws = space(tmp_path)
    tasks.new(ws, "one")
    tasks.new(ws, "two")
    log(ws, "T001", "r1", gate_signatures=["FAIL web: npm test"])
    log(ws, "T002", "r2", gate_signatures=["FAIL web: npm test"])
    found = detect.gate_repeats(detect.all_logs(ws))
    assert len(found) == 1 and found[0].task == "T002" and found[0].number["value"] == 2
    assert detect.on_run_end(ws, {"id": "r2", "task_id": "T002"}) == ["T002-I1"]
    assert detect.on_run_end(ws, {"id": "r2", "task_id": "T002"}) == []   # once
    note = debts.load(ws, "T002-I1")
    assert note.get("source") == "gate" and "run:r1" in note.body


def test_a_fix_of_files_that_a_done_task_changed_is_a_bug_after_push(tmp_path):
    ws = space(tmp_path)
    tasks.new(ws, "add export")
    tasks.set_status(ws, "T001", "done")
    tasks.new(ws, "fix export")
    log(ws, "T001", "r1", files=["web/export.py", "web/x.py"])
    log(ws, "T002", "r2", flow="fix", files=["web/export.py"], started=time.strftime("%Y-%m-%dT%H:%M:%S"))
    found = detect.bugs_after_push(ws, detect.all_logs(ws))
    assert [(f.task, f.detector) for f in found] == [("T001", "bug after push")] and "web/export.py" in found[0].text
    assert detect.on_run_end(ws, {"id": "r2", "task_id": "T002"}) == ["T001-I1"]


def test_asks_drift_models_hooks_and_words(tmp_path):
    ws = space(tmp_path)
    for title in ("Fix the zonemap loader", "Speed up the zonemap index", "Show the zonemap in the UI"):
        tasks.new(ws, title)
    log(ws, "T001", "r1", person=3, asks=["What does zonemap mean here?"], goals_not_met=1, outside=["infra/x.tf"],
        steps={"work": {"calls": 4, "failed": 3, "models": ["opus"], "skills": ["test"]}},
        hooks=[{"event": "agent.done", "flow": "gate-on-done", "status": "done"}] * 10)
    found = detect.findings(ws)
    kinds = {f.detector for f in found}
    assert {"asks", "drift", "model", "hooks", "words"} <= kinds
    assert any(f.detector == "words" and "'zonemap'" in f.text and f.propose == "word" for f in found)
    assert any(f.detector == "model" and f.part == "model:opus" for f in found)
    assert any(f.detector == "hooks" and "never failed" in f.text for f in found)
    assert len({f.id for f in found}) == len(found)
    assert detect.lines([])[0] == "nothing found"


def test_old_debts_and_waiting_issues(tmp_path):
    ws = space(tmp_path)
    tasks.new(ws, "one")
    debt = debts.add(ws, "debt", debts.Item("old gap"), "T001")
    issue = debts.add(ws, "issue", debts.Item("old problem"), "T001", "gate")
    old = time.time() - 40 * 86400
    for item in (debt, issue):
        os.utime(debts.path_of(ws, item), (old, old))
    found = detect.old_debts(ws)
    assert [f.propose for f in found] == ["decide", "decide"] and "open for 40 days" in found[0].text
