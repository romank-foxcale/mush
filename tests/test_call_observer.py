"""A1 can measure the request, but must never change it."""

import json
import threading
from pathlib import Path

import pytest

from mush import agents, call_report, health, observe, sandbox
from mush.agents import Access, Request, skills
from mush.config import Config
from mush.flows import engine, runs
from test_graph_engine import fork, line, runtime, space

SECRET = "fake-private-input-あいう"


@pytest.fixture
def captured(monkeypatch):
    requests = []
    monkeypatch.delenv("MUSH_OBSERVE_CALLS", raising=False)
    monkeypatch.setattr(sandbox, "network_for", lambda *args: sandbox.Network([], [], "http://localhost", {}))

    def dispatch(call, eng):
        requests.append((call.stdin.encode(), call.command, call.timeout, call.kind))
        if call.on_line:
            event = {"type": "result", "result": "ANSWER: ok", "usage": {"input_tokens": 20, "output_tokens": 6,
                     "cache_creation_input_tokens": 3, "cache_read_input_tokens": 40}}
            call.on_line(json.dumps(event))
            call.on_line(json.dumps(event))
        response = {"choices": [{"message": {"content": "ok"}}], "usage": {"prompt_tokens": 63,
                    "prompt_tokens_details": {"cached_tokens": 40}, "completion_tokens": 6}}
        return sandbox.Result(0, json.dumps(response), "", .25, False)

    monkeypatch.setattr(sandbox, "run", dispatch)
    return requests


def records(folder):
    files = list(folder.glob("*.json"))
    assert all(f.stat().st_size <= observe.MAX_BYTES and SECRET not in f.read_text() for f in files)
    return [json.loads(f.read_bytes()) for f in files]


@pytest.mark.parametrize("mode", ["read", "api", "collect", "resume"])
def test_dispatch_identical_with_final_skills_and_style(tmp_path, monkeypatch, captured, mode):
    spec = {"api": "openai"} if mode == "api" else {"cli": "claude"}
    config = Config(tmp_path / "mush.toml", {"models": {"a": {**spec, "model": SECRET, "timeout": 123}}})
    access = {"api": Access.TEXT, "collect": Access.COLLECT}.get(mode, Access.READ)
    session = {"cli": "claude", "id": SECRET, "resume": True, "dir": tmp_path / "session"} if mode == "resume" else None
    prompt = "Role\n" + skills.marker(["lean-code"]) + "\n---\n" + SECRET
    request = Request(prompt, tmp_path, access, session=session, allowed_tools=["List"] if mode == "collect" else [],
                      env={"TEST": SECRET})
    folder = tmp_path / ".mush/observations"
    baseline = agents.call(config, None, "", "a", request)
    assert not folder.exists()
    monkeypatch.setenv("MUSH_OBSERVE_CALLS", "1")
    observed = agents.call(config, None, "", "a", request)
    assert captured[0] == captured[1] and observed == baseline
    row, = records(folder)
    rendered = captured[0][0].decode()
    if mode == "api":
        rendered = json.loads(rendered)["messages"][0]["content"]
    assert row["request_bytes"] == len(rendered.encode()) == row["base_bytes"] + row["skill_bytes"] + row["style_bytes"]
    assert row["stdin_bytes"] == len(captured[0][0])
    assert row["request_chars"] == len(rendered) and row["skill_bytes"] > 0
    assert (row["style_bytes"] > 0) == (mode != "collect")
    assert row["resumed"] == (mode == "resume") and row["session_tokens"] is None
    assert row["timeout_seconds"] == 123
    assert row["usage"] == {"input": 23, "cached": 40, "output": 6, "cache_write": None if mode == "api" else 3}
    monkeypatch.delenv("MUSH_OBSERVE_CALLS")
    agents.call(config, None, "", "a", request)
    assert records(folder) == [row]


def test_turn_usage_and_missing_provider_data(tmp_path):
    obs = observe.Observation(tmp_path, {})
    transcript = agents.Transcript("codex")
    transcript.observation = obs
    transcript.feed('{"type":"turn.completed"}')
    assert obs.usage is None
    for turn in ("first", "first", "second"):
        transcript.feed(json.dumps({"type": "turn.completed", "turn_id": turn,
                                    "usage": {"input_tokens": 20, "cached_input_tokens": 5, "output_tokens": 1}}))
    assert obs.usage == {"input": 30, "cached": 10, "output": 2, "cache_write": None}


def test_parallel_observations_and_report(tmp_path, captured, monkeypatch):
    ws = space(tmp_path, fork({"id": "left", "agent": "reader", "model": "a"}, {"id": "right", "agent": "reader", "model": "a"}))
    monkeypatch.setenv("MUSH_OBSERVE_CALLS", "1")
    barrier = threading.Barrier(2)

    def call(name, request):
        barrier.wait(timeout=5)
        return agents.call(ws.config, None, "", name, request)

    run = engine.start(runtime(ws, call), "plan", SECRET, engine.Options())
    assert run.data["status"] == "done", run.data["reason"]
    folder = run.folder / "context/calls"
    observed = records(folder)
    assert {r["step_id"] for r in observed} == {observe.identifier(k) for k in ("left", "right")}
    assert {r["id"] for r in observed} == {c["observation"] for c in run.data["calls"]}
    assert all(r["plan"] and r["plan"]["graph_budget"] == 900 for r in observed)
    assert "Calls 2" in call_report.report(folder, run.folder)[0]
    next(folder.glob("*.json")).unlink()
    result = "\n".join(call_report.report(folder, run.folder))
    assert "files 1" in result and SECRET not in result


def test_retry_fallback_and_failed_dispatch(tmp_path, monkeypatch, captured):
    first = {"id": "read", "agent": "reader", "model": "a"}
    graph = line(first)
    ws = space(tmp_path, graph)
    monkeypatch.setenv("MUSH_OBSERVE_CALLS", "1")
    monkeypatch.setattr(health, "TRANSIENT_WAIT", 0)
    monkeypatch.setattr(engine.Flow, "fallbacks", lambda *args: ["b"])
    run = runs.new(ws, "plan", "work", None, {"folder": str(tmp_path)})
    outcomes = iter(["503 service unavailable", "failed", ""])
    def dispatch(call, eng):
        error = next(outcomes)
        if error:
            raise RuntimeError(error + SECRET)
        return sandbox.Result(0, "", "", .1, False)
    monkeypatch.setattr(sandbox, "run", dispatch)
    rt = runtime(ws, lambda agent, req: agents.call(ws.config, None, "", agent, req), confirm=lambda q: True)
    flow = engine.Flow(rt, run, graph, engine.Options())
    flow.node, flow.agent_name = first, "reader"
    flow.rt.confirm("continue?")
    _, reply = flow.call("reader", "a", SECRET, Access.READ)
    assert reply.ok
    rows = sorted(records(run.folder / "context/calls"), key=lambda r: r["attempt"])
    assert [r["outcome"] for r in rows] == ["failed", "failed", "ok"]
    assert [r["previous_id"] for r in rows] == [None, rows[0]["id"], rows[1]["id"]]
    assert [r["fallback"] for r in rows] == [False, False, True]
    assert all(r["usage"] is None and r["run_wait_seconds"]["confirm"] >= 0 for r in rows)


@pytest.mark.parametrize("failure", [PermissionError("denied"), OSError(28, "disk full")])
def test_storage_failure_does_not_affect_call(tmp_path, captured, monkeypatch, failure, capsys):
    monkeypatch.setenv("MUSH_OBSERVE_CALLS", "1")
    def fail(*args):
        raise failure
    monkeypatch.setattr(observe, "_write", fail)
    config = Config(tmp_path / "mush.toml", {"models": {"a": {"cli": "claude", "model": "m"}}})
    reply = agents.call(config, None, "", "a", Request(SECRET, None, Access.TEXT))
    assert reply.ok and len(captured) == 1
    assert "observation unavailable" in capsys.readouterr().err


def test_interrupted_update_keeps_pending_record_and_report_survives_damage(tmp_path, monkeypatch):
    row = {"schema": 1, "id": "a" * 24, "outcome": "pending"}
    observe._write(tmp_path, row)
    def interrupt(*args):
        raise OSError("interrupted")
    monkeypatch.setattr(Path, "replace", interrupt)
    with pytest.raises(OSError):
        observe._write(tmp_path, {**row, "outcome": "ok"})
    assert records(tmp_path) == [row] and not list(tmp_path.glob("*.tmp"))
    (tmp_path / ("b" * 24 + ".json")).write_text("{")
    (tmp_path / ("c" * 24 + ".json")).write_bytes(b" " * (observe.MAX_BYTES + 1))
    text = "\n".join(call_report.report(tmp_path))
    assert "Pending 1" in text and "invalid 2" in text and "Fresh unknown" in text


def test_bounded_sections_and_source_order(tmp_path):
    config = Config(tmp_path / "mush.toml")
    recorder = observe.Recorder(tmp_path, "r")
    sources = [SECRET + str(i) for i in range(500)]
    recorder.sources(SECRET, "rules", sources)
    recorder.plan("prompt", [("Rules", SECRET), *[(SECRET, "body")] * 100], "write", config)
    observation = recorder.start("one", "step", "write", "a", 1, None, "prompt\n+ reminder")
    observation.finish(None)
    row, = records(tmp_path)
    plan = row["plan"]
    assert len(plan["sections"]) == observe.MAX_SECTIONS
    assert plan["sections_omitted"] == 101 - observe.MAX_SECTIONS
    assert plan["sections"][0]["sources"] == [observe.identifier(s) for s in sources[:observe.MAX_SOURCES]]
    assert plan["sources_omitted"] == 500 - observe.MAX_SOURCES
    assert len(call_report.report(tmp_path)) > 1


def test_anthropic_cache_and_unavailable_fields(tmp_path):
    from mush.agents import api
    obs = observe.Observation(tmp_path, {})
    data = {"usage": {"input_tokens": 10, "cache_creation_input_tokens": 4,
                      "cache_read_input_tokens": 8, "output_tokens": 3}}
    api.parse("anthropic", json.dumps(data), obs)
    assert obs.usage == {"input": 14, "cache_write": 4, "cached": 8, "output": 3}
    obs = observe.Observation(tmp_path, {})
    api.parse("openai", '{"usage":{"prompt_tokens":12}}', obs)
    assert obs.usage == {"input": 12, "cache_write": None, "cached": None, "output": None}


def test_legacy_run_without_metadata_and_local_cli(tmp_path, monkeypatch, capsys):
    import sys
    folder = tmp_path / ".mush/runs/legacy"
    folder.mkdir(parents=True)
    run = runs.Run(folder, {"id": "legacy", "status": "done", "calls": [{"id": SECRET}]})
    run.save()
    monkeypatch.setattr(sys, "argv", ["call_report", str(tmp_path), "--run", "legacy"])
    call_report.main()
    assert "No valid" in capsys.readouterr().out
    assert not (folder / "context").exists()
    obs = observe.Recorder(folder / "context/calls", "legacy").start("1", "a", "a", "a", 1, None, "test")
    obs.finish(None)
    monkeypatch.setattr(sys, "argv", ["call_report", str(tmp_path)])
    call_report.main()
    report = capsys.readouterr().out
    assert "Failed 1" in report and "unknown" in report and SECRET not in report
