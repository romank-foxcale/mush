"""How each model did each job class (mush.records, plans/models.md step 3), from run records."""

from __future__ import annotations

from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

from mush import records
from mush.config import Config
from mush.flows import runs

NOW = datetime(2026, 12, 18, 12, 0)
MODELS = {"claude": {"cli": "claude", "model": "claude-opus-5-5"}, "gpt": {"cli": "codex", "model": "gpt-6.1-sol"},
          "claude-max": {"cli": "claude", "model": "claude-opus-5-5", "effort": "max"},
          "cursor": {"cli": "cursor", "model": "grok-4.7-high-fast"}}


def space(tmp_path: Path, states: list[dict]):
    workspace = SimpleNamespace(root=tmp_path, state=tmp_path / ".mush", config=Config(tmp_path / "mush.toml", {"models": MODELS}))
    for n, data in enumerate(states):
        folder = runs.folder(workspace) / f"2026121{n}-000000-build-{n:04x}"
        folder.mkdir(parents=True)
        runs.Run(folder, {"id": folder.name, "status": "done", **data}).save()
    return workspace


def call(role, agent, ok=True, **extra):
    return {"role": role, "agent": agent, "ok": ok, "seconds": 10, "tokens": {"input": 5, "cached": 3, "output": 2}, **extra}


def test_the_numbers_per_model_and_job_class(tmp_path):
    started = (NOW - timedelta(days=1)).isoformat()
    workspace = space(tmp_path, [
        {"started": started,
         "calls": [call("investigate", "claude"), call("investigate", "gpt"), call("judge", "gpt"),
                   call("write", "claude"), call("write", "claude/escalate"),
                   call("check", "cursor", ok=False, error="usage limit"), call("check", "gpt", instead_of="cursor")],
         "nodes": {"judge": {"result": {"pick": "claude"}}},
         "attempts": {"write": [{"n": 1, "gate": "ok   app linux\nFAIL app windows (1s)"}]}},
        {"started": started, "calls": [call("write", "gpt")], "attempts": {"write": [{"n": 1, "gate": "ok   app linux"}]}},
        {"started": (NOW - timedelta(days=40)).isoformat(), "calls": [call("write", "gpt")]},
    ])
    found = records.collect(workspace, now=NOW)
    opus, gpt, cursor = "claude:claude-opus-5-5", "codex:gpt-6.1-sol", "cursor:grok-4.7-high-fast"
    assert found[("plan", opus)].picked == 1 and found[("plan", opus)].proposed == 1
    assert found[("plan", gpt)].proposed == 1 and found[("plan", gpt)].picked == 0
    assert found[("write", opus)].first == 1 and found[("write", opus)].first_passed == 0
    assert found[("write", opus)].escalated == 1
    assert found[("write", gpt)].calls == 1 and found[("write", gpt)].first_passed == 1  # the 40-day-old run is out
    assert found[("review", cursor)].failed == 1 and found[("review", cursor)].switched == 1
    assert found[("review", gpt)].tokens == 10
    text = "\n".join(records.lines(workspace, now=NOW))
    assert "write:" in text and "0/1" in text and "1/1" in text and "picked" in text


def test_success_means_the_same_for_every_model(tmp_path):
    started, docker = (NOW - timedelta(days=1)).isoformat(), "SandboxError: docker build failed"
    slow = {**call("write", "claude", ok=False, error="timed out after 900 s", node="w"), "tokens": None}
    workspace = space(tmp_path, [
        {"started": started, "task_id": "T001", "calls": [slow, call("write", "gpt", instead_of="claude", node="w"), call("write", "claude", node="x")],
         "attempts": {"write": [{"n": 1, "gate": "FAIL app"}]}},
        {"started": started, "task_id": "T001", "calls": [call("write", "gpt"), call("write", "gpt", ok=False, error=docker, node="y")]},
        {"started": started, "task_id": "T002", "calls": [call("write", "gpt", node="z"), call("write", "cursor", instead_of="gpt", node="z")]},
        {"started": started, "calls": [call("write", "cursor", ok=False, error="usage limit reached")]}])
    found = records.collect(workspace, now=NOW)
    claude, gpt, cursor = (found[("write", records.label(workspace.config, n))] for n in ("claude", "gpt", "cursor"))
    assert claude.score("write") == 0.5 and claude.quality("write") == (0, 1)   # the replaced call counts once
    assert (claude.uncounted, claude.per_task()) == (1, (7, 3))
    assert (gpt.calls, gpt.outside, gpt.gave_up) == (4, 1, 1) and round(gpt.score("write"), 2) == 0.67   # Docker is not its fault; stuck is
    assert gpt.per_task() == (14, 6) and len(gpt.tasks) == 2   # 4 calls with a count, 2 tasks
    assert cursor.score("write") == 1.0
    assert records.Stats(calls=1, failed=1, outside=1).score("review") is None


def test_two_models_are_compared_by_the_same_measure(tmp_path):
    workspace = space(tmp_path, [])
    few = {("write", "claude:claude-opus-5-5"): records.Stats(calls=20, first=6, first_passed=3), ("write", "codex:gpt-6.1-sol"): records.Stats(calls=20)}
    assert records.better(workspace, few) == []   # 3 of 6 first tries is not compared with 100% success
    many = {("write", "claude:claude-opus-5-5"): records.Stats(calls=20, first=10, first_passed=5),
            ("write", "codex:gpt-6.1-sol"): records.Stats(calls=20, first=10, first_passed=9)}
    assert [(x["better"], x["of"]) for x in records.better(workspace, many)] == [("gpt", "first try passed the checks")]


def test_a_lower_model_that_does_clearly_better_is_proposed(tmp_path):
    started = (NOW - timedelta(days=1)).isoformat()
    states = [{"started": started, "calls": [call("check", "gpt", ok=n % 2 == 0)] + [call("check", "claude")]}
              for n in range(12)]
    workspace = space(tmp_path, states)
    ideas = records.proposals(workspace, records.collect(workspace, now=NOW))
    assert ideas and ideas[0].startswith("review: claude:claude-opus-5-5 does better than codex:gpt-6.1-sol")


def test_no_calls(tmp_path):
    assert records.lines(space(tmp_path, []), now=NOW) == ["no calls in the last 30 days"]
