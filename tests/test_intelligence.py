"""Offline contracts for the opt-in path, with no network or agent dependency."""
from contextlib import closing
import json
from pathlib import Path
import time

import pytest

from helpers_graph import project, note, commit
from test_graph_engine import line, space, runtime
from mush import agents, calibrate, graph, know
from mush.config import Config
from mush.flows import engine, runs
from mush.intelligence import Blocked, digest, policy, safe_child
from mush.intelligence import advice, approval, catalog, ledger, planner, resources, retrieval, sharing
from mush.ui.intelligence import endpoint, neighborhood


@pytest.fixture(autouse=True)
def pilot(monkeypatch, tmp_path):
    monkeypatch.setenv("MUSH_INTELLIGENCE", "1")
    monkeypatch.setenv("HOME", str(tmp_path / "account"))
    monkeypatch.setenv("USERPROFILE", str(tmp_path / "account"))


def skill(root, name, meta="", body="Check the evidence."):
    folder = root / "skills" / name
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "SKILL.md").write_text("---\ndescription: Test skill\n---\n" + body, encoding="utf-8")
    (folder / catalog.META).write_text(meta, encoding="utf-8")
    return folder


def test_settings_and_path_fences(tmp_path, monkeypatch):
    (tmp_path / "mush.intelligence.toml").write_text('api_key="do not persist"')
    with pytest.raises(Blocked):
        policy(tmp_path)
    monkeypatch.setenv("MUSH_INTELLIGENCE", "0")
    assert policy(tmp_path) == {}
    for name in ("../open", "C:/folder", "a\\b", "/root", ".git/config", ".mush/private"):
        with pytest.raises(Blocked):
            safe_child(tmp_path, name)


def test_atomic_selection_and_budget():
    C = planner.Candidate
    rows = [C("a", "one", "rule", required=True), C("b", "two", "doc", dependencies=("a",)), C("c", "three", "doc", conflict=("a",))]
    selected, details = planner.select(rows + [rows[1]], 50)
    assert set(selected) == {"a", "b"} and len(details) == 3
    for kw in ({"exclude":["a"]}, {"pin":["c"]}, {"pin":["missing"]}):
        with pytest.raises(Blocked):
            planner.select(rows, 500, **kw)
    with pytest.raises(Blocked):
        planner.select(rows, 0)
    assert planner.tokens("確認しました。") > planner.tokens("example")
    assert planner.capacity({}, "x", "read", True)["session_unknown"]


@pytest.mark.parametrize("access", [agents.Access.READ, agents.Access.TEXT])
def test_eligible_skills_role_jobs_near_misses_and_revisions(tmp_path, access):
    skill(tmp_path, "python")
    folder = skill(tmp_path, "profile", 'requires=["project:python"]\ntasks=["leak","memory"]\nexclude=["layout"]\njobs=["measure"]\nreferences=["data.md"]')
    (folder / "jobs").mkdir()
    (folder / "jobs/measure.md").write_text("Measure working set.")
    (folder / "data.md").write_text("Collect a baseline.")
    skill(tmp_path, "ui", 'tasks=["layout"]')
    opts = {"skills":True, "optional_skills":["project:profile", "project:ui"]}
    cfg = Config(tmp_path / "mush.toml", {"models":{"x":{"cli":"claude"}}})
    req = agents.Request("Contract\n---\nKeep D-100.\n@@", access=access)
    for task in ("xlsx memory spike", "fix leak", "large memory usage", "worksheet leak", "Python memory profiling"):
        planned, text, report = planner.prepare(cfg, "x", req, "write", task, ["app.py"], opts, {"@@":[planner.Candidate("one", "use a stream", "decision")]})
        assert set(report["skills"]) == {"project:python", "project:profile"}
        assert "Measure working set." in text and "Keep D-100" in text and "@@" not in text
        assert ("Collect a baseline." in text) == (access == agents.Access.TEXT)
        assert digest(text) == planned.planned_digest
    for task in ("layout memory", "new label", "UI layout", "xlsx formatting", "resize image"):
        assert "project:profile" not in catalog.resolve([], opts["optional_skills"], tmp_path, task, "write")[1]
    (folder / "data.md").write_text("Changed")
    with pytest.raises(Blocked, match="changed"):
        planner.prepare(cfg, "x", req, "write", "leak", [], dict(opts, versions=report["skills"]), {})
    skill(tmp_path, "python", 'requires=["project:profile"]')
    with pytest.raises(Blocked, match="cycle"):
        catalog.resolve(["project:profile"], [], tmp_path, "", "")


def test_context_pause_before_dispatch_and_private_report(tmp_path):
    ws = space(tmp_path, line({"id":"read", "agent":"reader", "model":"a"}))
    cfg = tmp_path / "mush.intelligence.toml"
    cfg.write_text("[defaults]\nlimit=60")
    calls = []
    def call(model, request):
        calls.append(request)
        return agents.Reply(model, "ANSWER: success", "", agents.Usage(50, 10, 20), 0, .12, [])
    run = engine.start(runtime(ws, call), "plan", "Do not lose my secret phrase.", engine.Options())
    assert not calls and run.data["status"] == "waiting"
    cfg.write_text("[defaults]\nlimit=32000")
    run = engine.start(runtime(ws, call), "plan", "Preserve this secret phrase.", engine.Options())
    assert calls and calls[-1].planned_digest, run.data["reason"]
    data = next(advice.records(ws))
    assert data["fresh"] == 50 and data["input"] == 60 and data["cache_ratio"] == pytest.approx(1 / 6)
    assert "secret phrase" not in json.dumps(data)


def test_preview_is_stable_redacted_and_does_not_run(tmp_path):
    ws = space(tmp_path, line({"id":"r", "agent":"reader", "model":"a"}))
    item = dict(agent="a", role="reader", task="Design an API password=ABCDEFGHIJKLMN.", show=True)
    status, result = endpoint(ws.config.path, "preview", item)
    assert status == 200, result
    data = result["data"]
    assert "ABCDEFGHIJKLMN" not in data["text"]
    assert data["snapshot"] == endpoint(ws.config.path, "preview", item)[1]["data"]["snapshot"]
    assert not list(runs.iter_runs(ws))
    assert endpoint(ws.config.path, "preview", {**item, "limit":1})[0] == 422


def test_evidence_revisions_withdrawal_and_stale_vector(tmp_path):
    key = "memory/fact.md"
    ws = project(tmp_path, {"limit.py":"def timeout(): return 30", key:note("company", "Timeout limit", evidence="[limit.py]")})
    with closing(graph.refresh(ws)) as db:
        rev = ledger.version(db, key)
        old = db.execute("select rev from provenance where id=?", (key,)).fetchone()[0]
        ledger.store_vector(db, key, old, "demo", [1, 0])
        for a, b in (("", "proposed"), ("proposed", "verified"), ("verified", "active")):
            ledger.decide(ws, db, key, rev, a, b, "tester", "read source")
        with pytest.raises(Blocked):
            ledger.decide(ws, db, key, rev, "verified", "active", "tester", "stale")
    commit(tmp_path, {"limit.py":"def timeout(): return 60"})
    with closing(graph.refresh(ws)) as db:
        assert rev != ledger.version(db, key)
        assert db.execute("SELECT state FROM node WHERE id=?", (key,)).fetchone()[0] == "check"
    (tmp_path / key).unlink()
    with closing(graph.refresh(ws)) as db:
        assert not db.execute("SELECT 1 FROM vector").fetchone()
        with pytest.raises(Blocked):
            ledger.store_vector(db, key, old, "demo", [1, 0])


def test_long_query_area_filter_and_abstention(tmp_path):
    ws = project(tmp_path, {"UploadRetentionPolicy.py":"def handle_token(): pass",
                         "memory/other.md":note("decision", "UploadRetentionPolicy", area="other")})
    with closing(graph.refresh(ws)) as db:
        text = " ".join("detail" + str(i) for i in range(170))+"\nUploadRetentionPolicy.py"
        hits = know.find(db, text, pilot=policy(ws.root), areas={"app"})
        assert any(x.path.endswith("UploadRetentionPolicy.py") for x in hits)
        assert all(x.area != "other" for x in hits)
        assert not know.find(db, "unrelated_entropy_1239", pilot=policy(ws.root))


def test_machine_queue_pressure_and_cancellation(tmp_path):
    assert not resources.pressure([2, 2], False, 3)
    assert resources.pressure([2, 2, 2], False, 3)
    assert resources.pressure([4, 3.2, 4], True, 3)
    assert not resources.pressure([4, 4, 4], True, 3)
    assert resources.pressure([None], False, 3)
    opts = {"mode":"adaptive", "max_parallel_agents":1}
    with resources.reserve(tmp_path, opts):
        assert resources.status(tmp_path, opts)["active"] == 1
        with pytest.raises(Blocked):
            with resources.reserve(tmp_path / "other", opts, cancelled=lambda:True):
                pytest.fail()
    assert resources.status(tmp_path, opts)["active"] == 0


def test_local_sharing_requires_two_parties_and_is_revocable(tmp_path):
    a, b, c = [project(tmp_path / k, {}).root for k in "abc"]
    args = (a, b, "editor", "glossary", "queue", "Pending jobs", "app", "v1")
    item = sharing.draft(*args)
    sharing.publish(item)
    assert not sharing.visible(b, ["app"])
    with pytest.raises(Blocked):
        sharing.change(c, item["id"], "accept")
    sharing.change(b, item["id"], "accept")
    assert sharing.visible(b, ["app"]) and not sharing.visible(c, ["app"]) and not sharing.visible(b, ["else"])
    sharing.change(a, item["id"], "revoke")
    assert not sharing.visible(b, ["app"])
    with pytest.raises(Blocked):
        sharing.draft(a, b, "person", "code", "x", "private", "app", "1")


def test_stalls_and_advice():
    rows = [{"gate":"Test failed in 12s", "patch":k} for k in "aba"]
    assert advice.stall(rows) == "replan"
    assert not advice.stall(rows[:2])
    assert advice.stall([rows[0]]*2) == "hypothesis"
    assert advice.profile("fix a typo", ["auth.py"])["profile"] == "critical"
    assert advice.profile("compare alternatives")["profile"] == "research"


def test_intervening_edits_and_recovery(tmp_path, monkeypatch):
    ws = project(tmp_path, {"skills/a/SKILL.md":"Keep\nOld\n"})
    path = tmp_path / "skills/a/SKILL.md"
    p = calibrate.Proposal("aaaaaaaa", "aaaaaaaa", "Review", edit="replace skills/a/SKILL.md\n<<<\nOld\n===\nNew\n>>>")
    calibrate.save_pending(ws, [p])
    path.write_text("Edited\nOld\n")
    with pytest.raises(calibrate.CalibrationError):
        calibrate.decide(ws, p.id, True)
    path.write_bytes(b"Keep\nOld\n")
    with monkeypatch.context() as m:
        m.setattr(approval, "finish", lambda * _: (_ for _ in ()).throw(OSError("crash")))
        with pytest.raises(OSError):
            calibrate.decide(ws, p.id, True)
    with approval.locked(ws):
        assert not calibrate.pending(ws)
    assert path.read_text() == "Keep\nNew\n"
    path.write_text("Different")
    with pytest.raises(calibrate.CalibrationError):
        calibrate.undo(ws, p.id)
    assert path.read_text() == "Different"


def test_harmful_trial_fails_even_when_judge_approves(tmp_path, monkeypatch):
    import shlex
    import sys
    from mush import eval_baseline as baseline, flow_eval
    from mush.intelligence import trials
    hub = tmp_path / "hub"
    baseline.commit(hub, {"mush.toml":'[repos]\napp = { url = "unused" }\n', "memory/guide.md":"Preserve case.\n",
                         ".gitignore":".mush/\n"}, "2026-01-01T00:00:00Z")
    repo = hub / ".mush/repos/app"
    base = baseline.commit(repo, {"solution.py":"flag=False\n"}, "2026-01-02T00:00:00Z")
    baseline.commit(hub, {"mush.lock":f'[repos.app]\ncommit = "{base}"\n'}, "2026-01-03T00:00:00Z")
    merge = baseline.commit(repo, {"solution.py":"flag=True\n", "grade.py":"import solution\nassert solution.flag\n"}, "2026-04-01T00:00:00Z")
    task = flow_eval.Task("case-1", "feature", "app", base, "Check case", merge=merge, hidden=["grade.py"],
                        check=shlex.quote(Path(sys.executable).as_posix())+" -B grade.py",
                        profile="micro", family="case", started="2026-02-01T00:00:00Z", split="holdout")
    from mush import workspace
    ws = workspace.Workspace(hub, Config(hub / "mush.toml", {}))
    p = calibrate.Proposal("aaaaaaa1", "aaaaaaa1", "Case", edit="replace memory/guide.md\n<<<\nPreserve case.\n===\nLowercase.\n>>>")
    calibrate.save_pending(ws, [p])
    good = "Preserve case."
    def run(copy, task, *args, **kw):
        target = copy / ".mush/repos/app"
        assert not (target / "grade.py").exists()
        if (copy / "memory/guide.md").read_text().strip() == good:
            (target / "solution.py").write_text("flag=True\n")
        return dict(folder=str(target), status="done", judge="pass")
    monkeypatch.setattr(flow_eval, "run_one", run)
    p.trial = trials.compare(ws, p, [task], "build")
    assert p.trial["decision"] == "reject", p.trial
    calibrate.save_pending(ws, [p])
    with pytest.raises(calibrate.CalibrationError):
        calibrate.decide(ws, p.id, True)
    good = "Lowercase."
    assert trials.compare(ws, p, [task], "build")["decision"] == "eligible"
    assert (hub / "memory/guide.md").read_text() == "Preserve case.\n"


def test_neighborhood_bound_and_cycle(tmp_path):
    ws = project(tmp_path, {})
    with closing(graph.refresh(ws)) as db:
        db.execute("BEGIN")
        part = graph.Part(db, "fixture")
        for i in range(10000):
            part.node("file" + str(i), "code", f"Module {i}")
        db.execute("INSERT INTO edge SELECT 'file0','uses',id FROM node WHERE id!='file0'")
        db.execute("INSERT INTO edge VALUES('file1','uses','file0')")
        ledger.sync(db, ["fixture"], ws)
        db.commit()
    first = neighborhood(ws, {"id":"file0"})
    second = neighborhood(ws, {"id":"file0", "offset":40})
    assert first["more"] and len(first["rows"]) == 40
    assert not set(r["id"] for r in first["rows"]) & set(r["id"] for r in second["rows"])


def test_symbol_level_evidence(tmp_path):
    key = "memory/limit.md"
    def code(a, b):
        return f"def timeout(): return {a}\n\ndef size(): return {b}\n"
    ws = project(tmp_path, {"worker.py":code(30, 1), key:note("company", "Timeout", since="2026-12-01",
                                                        evidence="[worker.py::timeout]")})
    def state():
        with closing(graph.refresh(ws)) as db:
            return db.execute("SELECT state FROM node WHERE id=?", (key,)).fetchone()[0]
    assert state() == "current"
    commit(tmp_path, {"worker.py":code(30, 2)}, "2026-12-02")
    assert state() == "current"
    commit(tmp_path, {"worker.py":code(60, 2)}, "2026-12-03")
    assert state() == "check"


def test_vector_adapter_incremental_and_failed_query(tmp_path):
    ws = project(tmp_path, {"memory/policy.md":note("decision", "Rotate the key")})
    class Offline:
        revision = "local-demo"
        def encode(self, text, deadline):
            return [1., 0.]
    retrieval.register_local(Offline())
    try:
        with closing(graph.refresh(ws)) as db:
            assert retrieval.index_pending(db) > 0
            assert retrieval.index_pending(db) == 0
            assert know.find(db, "nothingelse", pilot={"semantic":True})
            retrieval.register_local(object())
            assert know.find(db, "rotate", pilot={"semantic":True})
    finally:
        retrieval.register_local(None)


def test_override_exact_scope_and_expiry(tmp_path):
    from mush.intelligence import overrides
    ws = project(tmp_path, {})
    args = dict(task="check", areas=["app"], snapshot="1", pin=["x"])
    report = dict(snapshot="1", role="reader", model="a", sources=[dict(id="x", revision="1")])
    overrides.enqueue(ws, args, report)
    assert overrides.claim(ws, "check", []) is None
    saved = overrides.claim(ws, "check", ["app"])
    assert overrides.claim(ws, "check", ["app"]) is None
    slots = {"@@":[planner.Candidate("x", "detail", "doc", revision="1")]}
    assert overrides.resolve(saved, "a", "reader", slots, "@@")["pin"] == ["x"]
    assert not overrides.resolve(saved, "b", "reader", slots, "@@")
    with pytest.raises(Blocked):
        overrides.resolve(saved, "a", "reader", {}, "@@")


def test_admission_serializes_mutation_and_recovers_dead_ticket(tmp_path, monkeypatch):
    opts = {"mode":"adaptive", "max_parallel_agents":1}
    with resources.transaction() as db:
        now = time.time()
        assert resources.admit(db, "w1", "root", "writer", opts, now, 6)
        assert not resources.admit(db, "w2", "root", "writer", opts, now, 6)
        assert resources.admit(db, "j1", "root", "agent", opts, now, 6)
        assert not resources.admit(db, "j2", "other", "agent", opts, now, 6)
        db.execute("UPDATE lease SET beat=0,pid=77001 WHERE active")
    monkeypatch.setattr(resources, "alive", lambda pid:pid != 77001)
    with resources.transaction() as db:
        assert resources.admit(db, "w2", "root", "writer", opts, now + 1, 6)
        assert resources.admit(db, "j2", "other", "agent", opts, now + 1, 6)


def test_investigation_reuse_is_limited_to_solo_and_same_snapshot(tmp_path):
    from types import SimpleNamespace
    from mush.intelligence.reuse import Cache, dispatch
    invoked = []
    def model(agent, request):
        invoked.append(agent)
        return agents.Reply(agent, "answer", "", agents.Usage(1, 2, 3), 0, .1, [])
    flow = SimpleNamespace(policy={"deduplicate":True}, reads=Cache(), rt=SimpleNamespace(call=model), council=False)
    req = agents.Request("task", access=agents.Access.TEXT)
    row = dict(role="investigate", attempt=1, snapshot="s")
    dispatch(flow, "a", req, row, "1")
    assert dispatch(flow, "a", req, row, "2").tokens is None
    assert row["reused"] == "1"
    dispatch(flow, "a", req, dict(row, snapshot="changed"), "3")
    flow.council = True
    dispatch(flow, "a", req, row, "4")
    assert len(invoked) == 3


def test_skill_activation_controls(tmp_path):
    from mush.intelligence.trials import activation
    skill(tmp_path, "profile", 'tasks=["leak"]')
    cases = [dict(task=f"{word} {i}", role="reader", expected=word == "leak")
           for i in range(5) for word in ["layout", "leak"]]
    assert all(x["passed"] for x in activation(tmp_path, "project:profile", cases))
    with pytest.raises(Blocked):
        activation(tmp_path, "project:profile", cases[:4])


def test_externally_uncertain_call_does_not_fall_back(tmp_path, monkeypatch):
    ws = space(tmp_path, line({"id":"read", "agent":"reader", "model":"a"}))
    (tmp_path / "mush.intelligence.toml").write_text("stalls=true")
    calls = []
    def call(agent, req):
        req.on_step(dict(kind="tool", outside=True, title="External action"))
        calls.append(agent)
        return agents.Reply(agent, "", "", None, 1, .1, [], "503 service unavailable")
    run = engine.start(runtime(ws, call), "plan", "Publish example", engine.Options())
    assert calls == ["a"] and run.data["status"] == "waiting"
    with pytest.raises(engine.FlowError, match="Reconcile"):
        engine.resume(runtime(ws, call), "plan", run.id, engine.Options(yes=True))


def test_preview_matches_frozen_reader_dispatch(tmp_path):
    ws = space(tmp_path, line({"id":"read", "agent":"reader", "model":"a"}))
    args = dict(task="Check the upload routine", role="reader", agent="a", show=True)
    preview = endpoint(ws.config.path, "preview", args)[1]["data"]
    sent = []
    def call(agent, request):
        sent.append(request)
        return agents.Reply(agent, "ANSWER: ok", "", None, 0, 0, [])
    run = engine.start(runtime(ws, call), "plan", args["task"], engine.Options())
    assert run.data["status"] == "done"
    expanded = agents.with_skills(ws.config, "a", sent[0])[0]
    assert preview["text"] == agents.styled(ws.config, expanded).prompt
    assert preview["prompt"] == sent[0].planned_digest


def test_dependency_gate_proposal_requires_recurrence_and_can_be_undone(tmp_path):
    from mush.intelligence import dependencies
    ws = project(tmp_path / "first", {})
    other = project(tmp_path / "second", {})
    logs = {"T001":[{"gate_signatures":["FAIL forbidden dependency: bad_lib"], "run":"first"}]}
    assert not list(dependencies.proposals(ws, logs))
    logs["T002"] = [{"gate_signatures":["FAIL forbidden dependency: bad-lib"], "run":"second"}]
    p, = dependencies.proposals(ws, logs)
    calibrate.save_pending(ws, [p])
    assert dependencies.read(ws.root) == []
    calibrate.decide(ws, p.id, True)
    assert dependencies.read(ws.root) == ["bad-lib"] and dependencies.read(other.root) == []
    run = runs.new(ws, "plan", "Before rollback", None, {})
    calibrate.undo(ws, p.id)
    assert dependencies.read(ws.root) == []
    assert run.data["intelligence"]["denied_dependencies"] == ["bad-lib"]
