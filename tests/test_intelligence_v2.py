"""Pilot upgrade regression tests. No live provider required."""
from contextlib import closing, contextmanager
import sqlite3
import threading
import time

import pytest

from helpers_graph import note, project
from test_graph_engine import line, space, runtime
from mush import agents, calibrate, graph
from mush.flows import engine, runs
from mush.intelligence import Blocked, digest, policy
from mush.intelligence import advice, dependencies, ledger, overrides, planner, resources, retrieval, sharing
from mush.ui.intelligence import endpoint, impact


@pytest.fixture(autouse=True)
def pilot(monkeypatch, tmp_path):
    monkeypatch.setenv("MUSH_INTELLIGENCE", "1")
    monkeypatch.setenv("HOME", str(tmp_path / "account"))
    monkeypatch.setenv("USERPROFILE", str(tmp_path / "account"))


def test_real_step_matches_call_and_never_creates_a_run(tmp_path):
    ws = space(tmp_path, line(dict(id="selected", agent="reader", model="a", task="Read {{task}} now.")))
    args = dict(agent="a", flow="plan", node="selected", task="queue storage", show=True)
    status, body = endpoint(ws.config.path, "preview", args)
    assert status == 200, body
    data = body["data"]
    assert data["step"]["role"] == "reader" and "Read `TASK` (below) now." in data["text"]
    assert not list(runs.iter_runs(ws))
    for change in (dict(flow="../plan"), dict(node="start"), dict(diff="x"*64001)):
        assert endpoint(ws.config.path, "preview", args | change)[0] == 422
    calls = []

    def call(agent, request):
        calls.append(request)
        return agents.Reply(agent, "ANSWER: ok", "", None, 0, 0, [])

    engine.start(runtime(ws, call), "plan", args["task"], engine.Options())
    assert calls[0].planned_digest == data["prompt"]


def test_preview_missing_inputs_and_job(tmp_path):
    ws = project(tmp_path, {})
    args = dict(flow="build", node="review", job=1, task="inspect", show=True)
    status, body = endpoint(ws.config.path, "preview", args)
    assert status == 200, body
    data = body["data"]
    assert set(data["missing"]) == {"draft", "diff"}
    assert "## Your job" in data["text"] and "break" in data["job"]
    assert endpoint(ws.config.path, "preview", args | {"job":3})[0] == 422
    assert endpoint(ws.config.path, "preview", args | {"node":"write"})[0] == 422


def test_step_pin_claim_is_scoped(tmp_path):
    ws = project(tmp_path, {})
    args = dict(task="read", snapshot="s", pin=["x"])
    report = dict(snapshot="s", step=dict(flow="plan", node="first"), role="reader", job="j", model="a",
                  sources=[dict(id="x", revision="r")])
    overrides.enqueue(ws, args, report)
    assert not overrides.claim(ws, "read", [], "fix")
    item = overrides.claim(ws, "read", [], "plan")
    slots = {"@@":[planner.Candidate("x", "evidence", "doc", revision="r")]}
    assert not overrides.resolve(item, "a", "reader", slots, "@@", "other", "j")
    assert not overrides.resolve(item, "a", "reader", slots, "@@", "first", "other")
    assert overrides.resolve(item, "a", "reader", slots, "@@", "first", "j")["pin"] == ["x"]


def test_admission_blocks_new_rules_even_without_prior_notes(tmp_path, monkeypatch):
    ws = space(tmp_path, line(dict(id="read", agent="reader", model="a")))
    dispatched = []

    @contextmanager
    def change(*args):
        (tmp_path / "memory").mkdir(exist_ok=True)
        (tmp_path / "memory/new.md").write_text(note("rule", "Never skip validation"))
        yield 1

    monkeypatch.setattr(resources, "reserve", change)
    run = engine.start(runtime(ws, lambda *args: dispatched.append(args)), "plan", "read", engine.Options())
    assert not dispatched and run.data["status"] == "waiting"
    assert "Evidence changed" in run.data["reason"]


def test_removed_evidence_rejected_without_review_database(tmp_path):
    ws = project(tmp_path, {"memory/one.md":note("decision", "Save records")})
    with closing(graph.refresh(ws)) as db:
        key = db.execute("SELECT id FROM node WHERE kind='decision'").fetchone()[0]
        rows = [dict(id=key, selected=True, kind="decision", guard=ledger.guard(db, key))]
    assert ledger.allowed(ws, rows)
    (tmp_path / "memory/one.md").unlink()
    assert not ledger.allowed(ws, rows)


def test_stuck_encoder_is_bounded_and_cannot_queue():
    finish, started = threading.Event(), threading.Event()

    class Stuck:
        def encode(self, text, deadline):
            started.set()
            finish.wait(2)
            return [1.]

    try:
        start = time.monotonic()
        with pytest.raises(TimeoutError):
            retrieval._encode(Stuck(), "a", start+.1)
        assert started.is_set()
        with pytest.raises(TimeoutError):
            retrieval._encode(Stuck(), "b", start+2)
        assert time.monotonic() - start < 1
    finally:
        finish.set()
        assert retrieval._worker.acquire(timeout=2)
        retrieval._worker.release()


def test_model_evidence_counts_distinct_tasks(tmp_path, monkeypatch):
    from mush import health, pick
    ws = space(tmp_path, line(dict(id="read", agent="reader", model="a")))
    monkeypatch.setattr(pick, "able", lambda *args: ["a","b"])
    monkeypatch.setattr(pick, "blocked", lambda *args: False)
    monkeypatch.setattr(health, "down", lambda *args: False)
    rows = [dict(role="reader", access="read", model=m, first=True, model_revision=digest(ws.config.models[m]),
                 gate=m=="a", task=str(i), run=str(i), seconds=1, advice=dict(profile="small"))
            for i in range(10) for m in "ab"]

    def rank(rows):
        return advice.models(ws.config, "reader", agents.Access.READ, rows, "small")

    assert rank(rows[:2]*10)[0]["pass_rate"] is None
    assert rank(rows)[0]["preferred"]
    assert not rank(rows[:-1])[0]["preferred"]


def test_configured_prices_do_not_double_charge_writes(tmp_path):
    path = tmp_path / "mush.intelligence.toml"
    path.write_text("[usd_per_million.a]\nfresh=2\ncached=0.5\nwrite=4\noutput=6")
    row = dict(rates=policy(tmp_path)["usd_per_million"]["a"], fresh=100, cached=20, output=10)
    planner.price(row)
    assert "net_cost" not in row
    row.update(cache_writes=40)
    planner.price(row)
    assert row["net_cost"] == pytest.approx((120+10+160+60)/1e6)
    path.write_text(path.read_text().replace("write=4", "write=inf"))
    with pytest.raises(Blocked):
        policy(tmp_path)


def test_approved_shared_gate_is_scoped_and_revocable(tmp_path):
    ws = project(tmp_path / "one", {})
    other = project(tmp_path / "two", {"mush.toml":'[areas.app]\npaths=["src/**"]\n'})
    args = ws.root, other.root, "editor", "dependency", "bad-lib", "", "app", "v1"
    with pytest.raises(Blocked):
        sharing.draft(*args)
    logs = {k:[dict(gate_signatures=["FAIL forbidden dependency: bad-lib"], run=k)] for k in ("a","b")}
    proposal, = dependencies.proposals(ws, logs)
    calibrate.save_pending(ws, [proposal])
    calibrate.decide(ws, proposal.id, True)
    item = sharing.draft(*args)
    sharing.publish(item)
    assert not sharing.checks(other.root, ["app"])
    sharing.change(other.root, item["id"], "accept")
    assert not sharing.checks(other.root, ["other"])
    (other.root / "mush.intelligence.toml").write_text("sharing=true")
    opts = runs.new(other, "plan", "check", None, {"areas":["app"]}).data["intelligence"]
    opts["denied_dependencies"] = ["local"]
    assert sharing.denied(other.root, ["app"], opts) == ["bad-lib", "local"]
    sharing.change(other.root, item["id"], "withdraw")
    assert sharing.denied(other.root, ["app"], opts) == ["local"]
    assert sharing.outbox(ws.root)[0]["body"] == ""


def test_impact_cycle_scope_and_large_workspace():
    with closing(sqlite3.connect(":memory:")) as db:
        db.row_factory = sqlite3.Row
        db.executescript(graph.SCHEMA)
        db.executemany("INSERT INTO node(id,area) VALUES(?,?)", ((str(i),"a" if i!=4 else "b") for i in range(10000)))
        db.executemany("INSERT INTO edge VALUES(?,'imports',?)", [("0","1"),("1","2"),("2","0"),("2","3"),("2","4")])
        result = impact(db, "0", "a", 0)
        assert {x["id"]:len(x["links"]) for x in result["rows"]} == {"1":1,"2":1,"3":2}
        db.executemany("INSERT INTO edge VALUES('0','refs',?)", ((str(i),) for i in range(5,10000)))
        assert impact(db, "0", "a", 0)["truncated"]


def test_archive_handoff_preserves_decision_and_latest_save(tmp_path, monkeypatch):
    """The same archive/resume scenario across context, retrieval, scheduling and grading."""
    from helpers_graph import commit
    from mush import know
    from mush.intelligence import trials
    from test_handoffs import FIRST, SECOND, PLAN, WARNING
    import os

    ws = space(tmp_path, line(FIRST, SECOND))
    project(tmp_path, {"mush.toml":ws.config.path.read_text(encoding="utf-8"),
                       "memory/current.md":note("decision", "Preserve resumed runs", evidence="[archive.py]"),
                       "memory/old.md":note("decision", "Replace resumed runs").replace("status: active","status: retired"),
                       "archive.py":"def archive(): return 'initial'\n"})
    task = "再開すると最新の変更が失われる"
    args = dict(flow="plan", node="reviewer", agent="a", task=task, upstream={"draft":PLAN}, show=True)
    status, response = endpoint(ws.config.path, "preview", args)
    assert status == 200, response
    preview = response["data"]
    assert WARNING in preview["text"] and "Preserve the newest file." in preview["text"]
    assert preview["examples"] == ["draft"] and not preview["missing"]
    assert endpoint(ws.config.path, "preview", args | {"upstream":{"other":"wrong node"}})[0] == 422
    assert endpoint(ws.config.path, "apply", args)[0] == 422
    with closing(graph.refresh(ws)) as db:
        ids = {row.id for row in know.find(db, task, pilot={"retrieval":True})}
        assert "memory/current.md" in ids and "memory/old.md" not in ids
    commit(tmp_path, {"archive.py":"def archive(): return 'changed'\n"}, "2026-12-23")
    with closing(graph.refresh(ws)) as db:
        assert db.execute("SELECT state FROM node WHERE id='memory/current.md'").fetchone()[0] == "check"

    failure = dict(gate="new state lost", patch="repeat")
    assert advice.stall([failure, failure]) == "hypothesis"
    with resources.transaction() as db:
        opts = dict(mode="adaptive")
        for now in range(3):
            accepted = resources.admit(db, "i", "demo", "background", opts, now+1, 1.)
            db.execute("DELETE FROM lease")
        assert not accepted

    run = runs.new(ws, "plan", task, None, {})
    run.data.update(status="done", update="before", padding="0"*20000)
    run.save()
    original = runs.lzma.compress
    plain = run.folder / "state.json"

    def resume(raw, preset):
        stamp = plain.stat()
        run.data["update"] = "latest"
        run.save(touch=False)
        os.utime(plain, ns=(stamp.st_atime_ns, stamp.st_mtime_ns))
        assert plain.stat().st_size == len(raw)
        return original(raw, preset=preset)

    monkeypatch.setattr(runs.lzma, "compress", resume)
    assert runs.pack(run.folder, 0) == 0
    assert runs.read_state(run.folder)["update"] == "latest"
    assert not (run.folder / runs.PACKED).exists()
    rows = [dict(id="resume", valid=True, split="holdout", baseline=True, candidate=False)]
    assert trials.summarize(rows)["decision"] == "reject"


def test_queue_cancellation_rechecks_owner_and_admission(tmp_path):
    root = tmp_path / "a"
    space_id = digest(str(root.resolve()))
    with resources.transaction() as db:
        db.execute("INSERT INTO paused VALUES(?)", (space_id,))
        assert not resources.admit(db, "q", space_id, "agent", {}, time.time(), 4)
    assert resources.status(root, {})["waiting"][0]["ticket"] == "q"
    with pytest.raises(Blocked):
        resources.status(tmp_path / "b", {}, cancel="q")
    resources.status(root, {}, cancel="q")
    with resources.transaction() as db:
        with pytest.raises(Blocked, match="cancelled"):
            resources.admit(db, "q", space_id, "agent", {}, time.time(), 4)
        db.execute("DELETE FROM paused")
        assert resources.admit(db, "started", space_id, "agent", {}, time.time(), 4)
    with pytest.raises(Blocked):
        resources.status(root, {}, cancel="started")


def test_file_specific_request_prefers_exact_paths_and_warns_when_missing(tmp_path):
    ws = project(tmp_path / "demo", {"src/store.py":"def compress(): return 1",
                                      "memory/checks.md":note("decision","Run tests on Windows only"),
                                      "memory/resume.md":note("decision","Preserve resumed state during compression")})
    task = "Review src/store.py and tests/test_missing.py. Check whether compression loses resumed edits."
    with closing(graph.refresh(ws)) as db:
        assert retrieval.exact_files(db, ["src/store.py"], set(), set()) == ["demo/src/store.py"]
        db.execute("UPDATE node SET area='private' WHERE id='code:demo/src/store.py'")
        assert not retrieval.exact_files(db, ["src/store.py"], set(), set())
        db.execute("UPDATE node SET area='' WHERE id='code:demo/src/store.py'")
    args = dict(role="planner", task=task, show=True)
    status, response = endpoint(ws.config.path, "preview", args)
    assert status == 200, response
    row = response["data"]
    assert row["unmatched"] == ["tests/test_missing.py"]
    assert "Run tests on Windows only" not in row["text"]
    assert "Preserve resumed state" in row["text"]
    assert any(s["id"]=="code:demo/src/store.py" and s["selected"] for s in row["sources"])
    status, response = endpoint(ws.config.path, "preview", args | {"limit":1000})
    assert status == 422
    assert "reserved (output" in response["errors"][0]["message"]
