import json

from mush.agents import events
from mush.flows import runs
from mush.ui import activity


def line(obj):
    return json.dumps(obj)


def test_claude_steps_tool_output_and_outside():
    call = line({"type": "assistant", "message": {"content": [
        {"type": "text", "text": "Let me read it."},
        {"type": "tool_use", "id": "t1", "name": "Read", "input": {"file_path": "api.py"}},
        {"type": "tool_use", "id": "t2", "name": "mcp__trello__move_card", "input": {"card": "8f2a", "list": "Done"}}]}})
    steps = events.steps("claude", call)
    assert [s["kind"] for s in steps] == ["say", "tool", "tool"]
    assert steps[1]["title"] == "Read api.py" and "outside" not in steps[1]
    assert steps[2]["outside"] is True
    out = events.steps("claude", line({"type": "user", "message": {"content": [
        {"type": "tool_result", "tool_use_id": "t1", "content": [{"type": "text", "text": "x = 1"}]}]}}))
    assert out == [{"kind": "output", "id": "t1", "output": "x = 1"}]
    assert events.steps("claude", "not json") == []


def test_codex_and_cursor_steps():
    started = events.steps("codex", line({"type": "item.started", "item": {"id": "c1", "type": "command_execution", "command": "git push origin x"}}))
    assert started[0]["tool"] == "shell" and started[0]["outside"] is True
    done = events.steps("codex", line({"type": "item.completed", "item": {"id": "c1", "type": "command_execution", "aggregated_output": "ok", "exit_code": 1}}))
    assert done == [{"kind": "output", "id": "c1", "output": "ok", "failed": True}]
    cur = events.steps("cursor", line({"type": "tool_call", "subtype": "started", "call_id": "k1",
                                       "tool_call": {"readToolCall": {"args": {"path": "a.py"}}}}))
    assert cur[0]["tool"] == "read" and cur[0]["title"] == "read a.py"


def make_run(tmp_path, run_id="r1", status="running"):
    folder = tmp_path / ".mush" / "runs" / run_id
    folder.mkdir(parents=True)
    run = runs.Run(folder, {"id": run_id, "flow": "fix", "task": "t", "status": status, "nodes": {}, "calls": []})
    run.save()
    return run


def test_long_text_keeps_a_preview_and_the_whole_text(tmp_path):
    run = make_run(tmp_path)
    long_out = "line\n" * 3000                       # 15,000 characters
    run.step({"call": "c", "kind": "tool", "tool": "Write", "id": "t1", "input": {"file_path": "a.py", "content": "x" * 9000}})
    run.step({"call": "c", "kind": "output", "id": "t1", "output": long_out})
    raw = (run.folder / "steps.jsonl").read_text(encoding="utf-8")
    assert len(raw) < 12000 and "more characters; open the step" in raw   # only previews in the log
    status, body = activity.run_steps(tmp_path, "r1")
    step = body["steps"][0]
    assert step["blob_in"] == 1 and step["blob_out"] == 2 and len(step["output"]) < len(long_out)
    assert activity.blob(tmp_path, "r1", "2")[1]["output"] == long_out
    assert activity.blob(tmp_path, "r1", "1")[1]["input"]["content"] == "x" * 9000
    assert activity.blob(tmp_path, "r1", "9")[0] == 404 and activity.blob(tmp_path, "r1", "../x")[0] == 404


def test_secrets_are_masked_before_saving(tmp_path):
    run = make_run(tmp_path)
    secret = "sk-ant-api03-" + "A" * 40
    run.step({"call": "c", "kind": "output", "id": "t", "output": f"ANTHROPIC_API_KEY={secret}\nok"})
    run.step({"kind": "tool", "tool": "Bash", "input": {"command": "curl -H 'Authorization: Bearer abcdefghijklmnopqrstuvwxyz123456' x"}})
    run.step({"kind": "output", "output": "x" * 5000 + " ghp_" + "b" * 36})   # in the compressed full text too
    text = (run.folder / "steps.jsonl").read_text(encoding="utf-8")
    assert secret not in text and "abcdefghijklmnopqrstuvwxyz123456" not in text and "****" in text
    assert "b" * 36 not in activity.blob(tmp_path, "r1", "3")[1]["output"]


def test_redact_keeps_normal_text():
    from mush import redact
    assert redact.text("def token_version(user): return 3") == "def token_version(user): return 3"
    assert redact.text("password = hunter22") == "password = hunt****"
    assert redact.text("key: AKIAABCDEFGHIJKLMNOP") == "key: AKIA****"


def test_old_step_logs_are_pruned(tmp_path):
    import os
    import time
    from types import SimpleNamespace
    old = make_run(tmp_path, "old", "done")
    old.step({"kind": "say", "title": "hi"})
    (old.folder / "blobs").mkdir()
    (old.folder / "blobs" / "1.json.gz").write_bytes(b"x")
    live = make_run(tmp_path, "live", "running")
    live.step({"kind": "say", "title": "hi"})
    past = time.time() - 40 * 86400
    for f in [old.folder / "steps.jsonl", old.folder / "blobs", old.folder / "blobs" / "1.json.gz", live.folder / "steps.jsonl"]:
        os.utime(f, (past, past))
    ws = SimpleNamespace(state=tmp_path / ".mush")
    assert runs.prune_steps(ws, 30, dry_run=True)[0] == ["old"] and (old.folder / "steps.jsonl").exists()
    gone, freed = runs.prune_steps(ws, 30)
    assert gone == ["old"] and freed > 0
    assert not (old.folder / "steps.jsonl").exists() and not (old.folder / "blobs").exists()
    assert (old.folder / "state.json").exists() and (live.folder / "steps.jsonl").exists()   # the run stays; a live run is kept


def test_run_steps_numbered_joined_and_since(tmp_path):
    folder = tmp_path / ".mush" / "runs" / "r1"
    folder.mkdir(parents=True)
    run = runs.Run(folder, {"id": "r1", "flow": "fix", "task": "t", "status": "running", "nodes": {}, "calls": []})
    run.save()
    run.event("1 fix", "asking 1 agent(s)")
    run.step({"node": "1 fix", "agent": "opus", "call": "c", "kind": "tool", "tool": "Read", "title": "Read a.py", "id": "t1"})
    status, body = activity.run_steps(tmp_path, "r1")
    assert status == 200 and [s["n"] for s in body["steps"]] == [1, 2] and body["last"] == 2
    assert body["steps"][1].get("output") is None
    run.step({"node": "1 fix", "agent": "opus", "call": "c", "kind": "output", "id": "t1", "output": "x = 1"})
    run.step({"node": "1 fix", "agent": "opus", "call": "c", "kind": "say", "title": "done"})
    status, body = activity.run_steps(tmp_path, "r1", since=2)
    assert [s["n"] for s in body["steps"]] == [4]   # the output line is not a step of its own
    assert body["outputs"] == [{"n": 2, "output": "x = 1", "failed": False}]   # it fills in step 2
    assert activity.list_runs(tmp_path)[0] == {**activity.list_runs(tmp_path)[0], "id": "r1", "flow": "fix", "detailed": True}


def test_old_run_without_steps_shows_events(tmp_path):
    folder = tmp_path / ".mush" / "runs" / "old"
    folder.mkdir(parents=True)
    (folder / "state.json").write_text(json.dumps({"id": "old", "status": "done"}), encoding="utf-8")
    (folder / "events.jsonl").write_text(line({"time": "2026-12-10T03:56:08Z", "step": "1 assess", "text": "asking"}) + "\n", encoding="utf-8")
    status, body = activity.run_steps(tmp_path, "old")
    assert body["run"]["detailed"] is False and body["steps"][0]["title"] == "asking" and body["steps"][0]["node"] == "1 assess"


def test_marks_and_bad_ids(tmp_path):
    folder = tmp_path / ".mush" / "runs" / "r2"
    folder.mkdir(parents=True)
    (folder / "state.json").write_text("{}", encoding="utf-8")
    assert activity.mark(tmp_path, "r2", 3, True) == (200, {"ok": True, "marks": {"3": "drift"}})
    assert activity.run_steps(tmp_path, "r2")[1]["marks"] == {"3": "drift"}
    assert activity.mark(tmp_path, "r2", 3, False)[1]["marks"] == {}
    assert activity.mark(tmp_path, "r2", "x", True)[0] == 422
    assert activity.run_steps(tmp_path, "../etc")[0] == 404


def test_run_steps_returns_the_graph_and_states(tmp_path):
    run = make_run(tmp_path, "g1")
    run.data["graph"] = {"nodes": [{"id": "start", "kind": "start", "label": "start", "title": "start"},
                                   {"id": "assess", "kind": "agent", "label": "1", "title": "assess"}],
                         "edges": [{"from": "start", "to": "assess"}]}
    run.data["nodes"] = {"start": {"status": "done", "seq": 1, "result": {}}}
    run.save()
    run.step({"kind": "node", "node": "1", "node_id": "assess", "state": "start"})
    run.step({"kind": "prompt", "node": "1 assess", "node_id": "assess", "call": "c1", "agent": "sonnet", "output": "do it"})
    body = activity.run_steps(tmp_path, "g1")[1]
    assert body["run"]["graph"]["edges"] == [{"from": "start", "to": "assess"}]
    assert body["run"]["states"] == {"start": "done"}
    assert [s["kind"] for s in body["steps"]] == ["node", "prompt"]


def test_usage_per_node_agent_and_total(tmp_path):
    run = make_run(tmp_path, "u1", "done")
    run.data.update({"started": "2026-12-15T07:00:00Z", "updated": "2026-12-15T07:02:30Z", "calls": [
        {"node": "assess", "agent": "sonnet", "ok": True, "seconds": 100.5, "tool_calls": 3, "tokens": {"input": 10, "cached": 100, "output": 5}},
        {"node": "assess", "agent": "opus", "ok": False, "seconds": 20, "tool_calls": 0, "tokens": None},
        {"node": "plan", "agent": "sonnet", "ok": True, "seconds": 9.5, "tool_calls": 1, "tokens": {"input": 1, "cached": 2, "output": 3}}]})
    run.save()
    run.step({"kind": "node", "node_id": "assess"})
    u = activity.run_steps(tmp_path, "u1")[1]["usage"]
    assert u["total"] == {**u["total"], "calls": 3, "failed": 1, "seconds": 130.0, "total": 121} and u["total"]["wall"] > 0
    assert u["nodes"]["assess"]["total"] == 115 and u["nodes"]["assess"]["wall"] == 0.0
    assert u["agents"]["sonnet"] == {**u["agents"]["sonnet"], "calls": 2, "input": 11, "output": 8, "seconds": 110.0}


def test_an_ended_run_is_packed_and_still_reads_lists_and_resumes(tmp_path):
    import os
    import time
    from types import SimpleNamespace
    base = tmp_path / ".mush" / "runs"
    made = {}
    for rid, status in (("done1", "done"), ("wait1", "waiting"), ("new1", "failed")):
        (base / rid).mkdir(parents=True)
        made[rid] = runs.Run(base / rid, {"id": rid, "flow": "fix", "task": "t " * 3000, "status": status,
                                          "nodes": {}, "calls": []})
        made[rid].save()
    past = time.time() - 2 * runs.PACK_AFTER
    for rid in ("done1", "wait1"):
        os.utime(base / rid / "state.json", (past, past))
    ws = SimpleNamespace(state=tmp_path / ".mush")
    count, saved = runs.pack_ended(ws)
    assert count == 1 and saved > 0          # only the old ended run: not the waiting one, not the new one
    assert (base / "done1" / runs.PACKED).is_file() and not (base / "done1" / "state.json").exists()
    assert (base / "wait1" / "state.json").is_file() and (base / "new1" / "state.json").is_file()
    assert runs.read_state(base / "done1")["task"] == "t " * 3000
    assert [r["id"] for r in activity.list_runs(tmp_path)] == ["wait1", "new1", "done1"]
    assert activity.run_folder(tmp_path, "done1") is not None
    again = runs.load(ws, "done1")             # a resume reads the packed state; its next save is plain again
    again.data["status"] = "running"
    again.save()
    assert (base / "done1" / "state.json").is_file() and not (base / "done1" / runs.PACKED).exists()


def test_a_save_during_a_pack_keeps_the_newer_plain_state(tmp_path, monkeypatch):
    import os
    import time
    folder = tmp_path / "r"
    folder.mkdir()
    run = runs.Run(folder, {"id": "r", "status": "done", "nodes": {}, "calls": []})
    run.save()
    past = time.time() - 2 * runs.PACK_AFTER
    os.utime(folder / "state.json", (past, past))
    real = runs.lzma.compress

    def compress_then_save(data, preset):   # a resume saves while the pack compresses
        run.data["status"] = "running"
        run.save()
        return real(data, preset=preset)
    monkeypatch.setattr(runs.lzma, "compress", compress_then_save)
    assert runs.pack(folder) == 0
    assert runs.read_state(folder)["status"] == "running" and not (folder / runs.PACKED).exists()
