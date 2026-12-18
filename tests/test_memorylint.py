"""The memory lint: the script check, when it may run, the agent review and the report."""

import json
import time

from mush import config as cfg
from mush import dictionary, memorylint, recall
from mush.flows import runs
from mush.workspace import Workspace


def fact(path, kind="rule", summary="S.", extra=""):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f"---\nkind: {kind}\nstatus: active\nsummary: {summary}\n{extra}---\n\nWhy.\n", encoding="utf-8")


def space(tmp_path, data=None):
    (tmp_path / "memory").mkdir(exist_ok=True)
    return Workspace(tmp_path, cfg.Config(tmp_path / "mush.toml", data or {"areas": {"db": {}}}))


def ended(ws, n, flow="fix", status="done"):
    for i in range(n):
        folder = ws.root / ".mush" / "runs" / f"r-{flow}-{status}-{i}"
        folder.mkdir(parents=True)
        runs.Run(folder, {"id": folder.name, "flow": flow, "status": status, "nodes": {}, "calls": []}).save()


def test_the_script_finds_duplicates_links_evidence_and_dictionary_problems(tmp_path):
    ws = space(tmp_path)
    m = tmp_path / "memory"
    fact(m / "a.md", summary="Run database migrations only in the deploy job.", extra="evidence: [x.md]\n")
    (tmp_path / "x.md").write_text("x", encoding="utf-8")
    fact(m / "b.md", summary="Database migrations run only in the deploy job.", extra="evidence: [x.md]\nrelated: [memory/old.md]\n")
    (m / "old.md").write_text("---\nkind: rule\nstatus: superseded\nsuperseded_by: memory/a.md\nsummary: Old.\n---\n\nWhy.\n",
                              encoding="utf-8")
    fact(m / "c.md", "decision", "We use Postgres.")
    (m / "dictionary.md").write_text(dictionary.TEMPLATE + "| zone map | a | db | |\n| zone map | b | db | |\n| pg | c | ui | |\n",
                                     encoding="utf-8")
    (m / "napkin.md").write_text("- [abcdef] Run migrations only in the deploy job, never by hand. (seen 1, last 2026-12-10, "
                                 "from a gate)\n", encoding="utf-8")
    found = {(f.kind, f.where) for f in memorylint.check(ws)}
    assert ("duplicate", "napkin [abcdef], memory/a.md") in found
    assert ("duplicate", "memory/a.md, memory/b.md") in found
    assert ("link", "memory/b.md") in found and ("evidence", "memory/c.md") in found
    texts = [str(f) for f in memorylint.check(ws) if f.kind == "dictionary"]
    assert texts == ["dictionary: memory/dictionary.md: 'zone map' has two meanings in area db",
                     "dictionary: memory/dictionary.md: 'pg': unknown area 'ui'"]


def test_unused_facts_only_when_the_use_log_covers_the_window(tmp_path):
    ws = space(tmp_path)
    fact(tmp_path / "memory" / "d.md", "decision", "We use Postgres.", "evidence: []\n")
    recall.record(tmp_path, "r1", "a", [])
    assert not [f for f in memorylint.check(ws) if f.kind == "unused"]       # the log is one day old
    later = time.time() + 100 * 86400
    assert [f.where for f in memorylint.check(ws, now=later) if f.kind == "unused"] == ["memory/d.md"]
    memorylint.trim_uses(tmp_path, now=later)
    assert (tmp_path / recall.USE_LOG).read_text(encoding="utf-8") == ""


def test_on_demand_needs_more_than_lint_min_work_runs_and_auto_waits_for_lint_every(tmp_path):
    ws = space(tmp_path)
    ended(ws, 5)
    ended(ws, 3, flow="learn")                 # system flows do not count
    ended(ws, 2, status="running")             # nor do runs that did not end
    ok, why = memorylint.can_start(ws)
    assert not ok and why.startswith("only 5 work run(s) ended since the last lint") and "(1 more)" in why
    ended(ws, 1, flow="build")
    assert memorylint.can_start(ws)[0] and not memorylint.due(ws)
    ended(ws, 14, flow="plan")
    assert memorylint.due(ws)
    small = Workspace(tmp_path, cfg.Config(tmp_path / "mush.toml", {"memory": {"lint_every": 30, "lint_min": 2}}))
    assert not memorylint.due(small) and memorylint.settings(small.config.data) == (30, 2)


def test_a_lint_writes_its_report_and_resets_the_count(tmp_path):
    ws = space(tmp_path)
    fact(tmp_path / "memory" / "c.md", "decision", "We use Postgres.")
    ended(ws, 6)
    prompts = []

    def call(prompt):
        prompts.append(prompt)
        return "Some talk.\nFINDINGS: 1\n\n1. memory/c.md: no reason given."
    report, findings, text = memorylint.run(ws, call)
    assert text.startswith("FINDINGS: 1") and "BEGIN FACTS" in prompts[0] and "We use Postgres." in prompts[0]
    assert "## Agent review" in report.read_text(encoding="utf-8") and "evidence: memory/c.md" in report.read_text(encoding="utf-8")
    state, shown = memorylint.latest(tmp_path)
    assert state["status"] == "done" and state["findings"] == len(findings) and shown.startswith("# Memory lint")
    time.sleep(1.1)
    assert memorylint.runs_since(ws) == 0 and not memorylint.can_start(ws)[0]


def test_auto_marks_started_before_it_starts_the_background_lint(tmp_path, monkeypatch):
    ws = space(tmp_path)
    started = []
    monkeypatch.setattr(memorylint.subprocess, "Popen", lambda *a, **k: started.append(a[0]))
    assert memorylint.start_auto(ws) is False and started == []
    ended(ws, 20)
    assert memorylint.start_auto(ws) is True and started[0][-3:] == ["memory", "lint", "--auto"]
    assert json.loads((tmp_path / memorylint.STATE).read_text(encoding="utf-8"))["status"] == "started"
    time.sleep(1.1)
    assert memorylint.start_auto(ws) is False and len(started) == 1     # the next run does not start a second one


def test_a_real_work_run_starts_the_due_lint_and_a_system_flow_does_not(tmp_path, monkeypatch):
    from dataclasses import replace
    from mush.agents import Reply
    from mush.flows import engine
    from mush.flows.engine import Options
    from test_graph_engine import runtime, space as graph_space
    from test_memory import line

    workspace = graph_space(tmp_path, line({"id": "a", "agent": "reader"}))
    asked = []
    monkeypatch.setattr(memorylint, "start_auto", lambda ws: asked.append(ws.root) or True)
    rt = runtime(workspace, lambda m, r: Reply(m, "ANSWER: ok", "", None, 0, 0, []), confirm=lambda q: True)
    engine.start(rt, "plan", "a task", Options())
    assert asked == []                                  # a test runtime (lint=False) never starts it
    engine.start(replace(rt, lint=True), "plan", "another task", Options())
    assert asked == [workspace.root]
