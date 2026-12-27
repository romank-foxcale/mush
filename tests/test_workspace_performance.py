"""Regression checks for bounded reads, incremental indexing and context sharing."""

import lzma
from contextlib import closing

import pytest

from helpers_graph import commit, hub, note, project, write
from mush import codemap, graph, know, recall, storage
from mush.flows import engine, runs, scan
from mush.ui import activity, knowledge_api


def test_activity_does_not_replay_outputs_and_keeps_wall_time(tmp_path):
    folder = tmp_path / ".mush/runs/r1"
    folder.mkdir(parents=True)
    run = runs.Run(folder, {"id": "r1", "status": "done"})
    run.save()
    run.step({"kind": "tool", "call": "a", "id": "t", "node_id": "read", "time": "2026-12-01T00:00:00Z"})
    run.step({"kind": "tool", "call": "b", "id": "t", "node_id": "read", "time": "2026-12-01T00:00:05Z"})
    poll = lambda n: activity.run_steps(tmp_path, "r1", since=n)[1]
    assert poll(0)["last"] == 2
    run.step({"kind": "output", "call": "b", "id": "t", "output": "ok"})
    next_page = poll(2)
    assert next_page["outputs"] == [{"n": 2, "failed": False, "output": "ok"}]
    assert next_page["last"] == 3 and next_page["steps"] == []
    assert not poll(3)["outputs"]
    assert poll(3)["usage"]["nodes"]["read"]["wall"] == 5
    assert poll(2)["outputs"] == next_page["outputs"]  # another reader with a different cursor
    with (folder / "steps.jsonl").open("ab") as log:
        raw = b'{"kind":"output","id":"t","call":"a","n":4,"output":"later"}\n'
        log.write(raw[:14])
        log.flush()
        assert poll(3)["last"] == 3
        log.write(raw[14:])
    assert poll(3)["outputs"][0]["n"] == 1
    assert [s["output"] for s in poll(0)["steps"]] == ["later", "ok"]


def test_summary_is_small_and_follows_pack_and_resume(tmp_path, monkeypatch):
    run = runs.Run(tmp_path, {"id": "r", "status": "done", "trigger_of": "parent", "event": {"event": "work", "body": "x" * 5000},
                               "calls": [{}], "nodes": {"a": {}}, "diff": "text", "proposed_lessons": ["keep"]})
    run.save()
    assert runs.pack(tmp_path, 0) > 0
    first = runs.summary(tmp_path)
    assert not set(first) & {"calls", "nodes", "diff"}
    assert first["event"] == {"event": "work"}
    first["proposed_lessons"].clear()
    with monkeypatch.context() as m:
        m.setattr(runs, "read_state", lambda _: pytest.fail("decoded unchanged state"))
        assert runs.summary(tmp_path)["proposed_lessons"] == ["keep"]
    run.data["status"] = "waiting"
    run.save()
    assert runs.summary(tmp_path)["status"] == "waiting"
    assert runs.read_state(tmp_path)["diff"] == "text"


def test_broken_and_growing_usage_logs_and_newest_ten(tmp_path):
    log = tmp_path / recall.USE_LOG
    log.parent.mkdir(parents=True)
    log.write_text('null\n[]\n{"ids":[{}]}\n{"ids":"wrong"}\n{\n', encoding="utf-8")
    assert recall.uses(tmp_path) == {}
    for i in range(12):
        recall.record(tmp_path, str(i), "review", ["a"])
    assert recall.uses(tmp_path)["a"]["count"] == 12
    assert [x["run"] for x in recall.recent(tmp_path, "a")] == [str(i) for i in range(11, 1, -1)]
    log.write_text('{"ids":["b"]}\n', encoding="utf-8")
    assert set(recall.uses(tmp_path)) == {"b"}


def test_cleanup_skips_a_resumed_run_and_damaged_state(tmp_path):
    from test_storage import run, space
    ws = space(tmp_path)
    old = run(tmp_path, "old", days_old=130)
    stale = storage.plan(ws)
    assert stale
    write(old, {"state.json": '{"status":"running"}'})
    assert storage.apply(ws, stale)["done"] == []
    assert (old / "plan.md").exists()
    (old / "state.json").unlink()
    (old / runs.PACKED).write_bytes(lzma.compress(b'{"status":"done"}')[:-2])
    assert runs.read_state(old) is None
    assert storage.plan(ws) == []


def test_editing_notes_preserves_code_edges_without_reparsing(tmp_path, monkeypatch):
    ws = hub(tmp_path, {"api": {"a.py": "import b\n", "b.py": "def read(): pass\n"}})
    with closing(graph.refresh(ws)) as db:
        edges = list(map(tuple, db.execute("SELECT * FROM edge WHERE kind='uses'")))
        assert edges
    write(tmp_path, {"memory/new.md": note("decision", "Use the queue.", evidence="[api/b.py]")})
    with monkeypatch.context() as m:
        m.setattr(codemap, "link", lambda _: pytest.fail("rebuilt code links on note edit"))
        with closing(graph.refresh(ws)) as db:
            assert list(map(tuple, db.execute("SELECT * FROM edge WHERE kind='uses'"))) == edges
            assert db.execute("SELECT 1 FROM edge WHERE kind='evidence' AND dst='code:api/b.py'").fetchone()
    commit(ws.repos()["api"], {"a.py": "pass\n"})
    with closing(graph.refresh(ws)) as db:
        assert not db.execute("SELECT 1 FROM edge WHERE kind='uses'").fetchone()
        assert db.execute("SELECT count(*) FROM blob").fetchone()[0] == 2


def test_graph_readers_use_the_indexed_commit_and_do_not_write(tmp_path, monkeypatch):
    ws = project(tmp_path / "app", {"a.py": "def old(): pass\n"})
    graph.refresh(ws).close()
    commit(ws.root, {"a.py": "def new(): pass\n"})
    with closing(graph.connect(ws)) as db:
        assert db.total_changes == 0
        db.execute("PRAGMA query_only=ON")
        assert graph._code_data(db)["app"]["a.py"]["symbols"][0]["name"] == "old"
    with monkeypatch.context() as m:
        m.setattr(codemap, "link", lambda _: (_ for _ in ()).throw(RuntimeError("interrupted rebuild")))
        with pytest.raises(RuntimeError, match="interrupted rebuild"):
            graph.rebuild(ws)
    with closing(graph.connect(ws)) as db:
        assert graph._code_data(db)["app"]["a.py"]["symbols"][0]["name"] == "old"
    with closing(graph.refresh(ws)) as db:
        assert graph._code_data(db)["app"]["a.py"]["symbols"][0]["name"] == "new"


def test_many_code_matches_do_not_crowd_out_a_decision(tmp_path):
    ws = project(tmp_path / "app", {})
    with closing(graph.connect(ws)) as db:
        db.execute("BEGIN")
        part = graph.Part(db, "code:app")
        for i in range(650):
            part.node(f"file{i}", "code", "queue", "queue")
        graph.Part(db, "memory").node("choice", "decision", "Queue policy", "Retry on timeout.")
        found = know.find(db, " ".join(str(i) for i in range(200)) + " queue", job="plan", top=3)
        assert found[0].id == "choice"


def test_agents_share_a_search_but_both_get_source_attribution(tmp_path, monkeypatch):
    from mush.agents import Reply
    from test_graph_engine import line, runtime, space
    ws = space(tmp_path, line(*({"id": n, "agent": "reader", "role": "propose"} for n in ("a", "b"))))
    commit(ws.root, {"docs/queue.md": "# Queue\n\nThe queue uses Postgres."})
    calls, real = [], know.pack
    def count(*args, **kwargs):
        calls.append(kwargs["job"])
        return real(*args, **kwargs)
    monkeypatch.setattr(know, "pack", count)
    rt = runtime(ws, lambda m, r: Reply(m, "ANSWER: ok", "", None, 0, 0, []), confirm=lambda q: True)
    run = engine.start(rt, "plan", "move the queue to Postgres", engine.Options())
    assert run.data["status"] == "done"
    assert calls == ["plan"]
    steps = knowledge_api.run(ws.root / "mush.toml", run.id)[1]["steps"]
    assert {s["step"] for s in steps if any(i["id"].endswith("docs/queue.md") for i in s["items"])} == {"a", "b"}


def test_diff_paths_match_the_full_parser_for_renames_deletes_and_hunk_text():
    diff = ("diff --git a/foo b/foo\n--- a/foo\n+++ /dev/null\n@@ -1 +0,0 @@\n--- old\n"
            "diff --git a/b b/c\n--- a/b\n+++ b/c\n@@ -1 +1 @@\n+++ text\n"
            "diff --git a/binary b/binary\nBinary files differ\n")
    assert scan.files(diff) == sorted(c.path for c in scan.changes(diff)) == ["binary", "c", "foo"]
