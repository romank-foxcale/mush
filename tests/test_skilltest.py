"""The blind test of a skill change (plans/skills.md, "The blind test"): the saved steps that used the skill, the old
version from git HEAD, the rebuilt prompts, the A/B labels, the record, `mush skills compare` and the UI endpoint."""

import json
import random
import subprocess
import time
from pathlib import Path

import pytest

from mush import cli, skilltest, storage
from mush.config import Config
from mush.flows import prompts

SKILL = "---\nname: demo\ndescription: Use when you demo. Returns a demo.\n---\n\n# Demo\n\n{rule}\n"
JOB = "---\nwhen: you demo\ninput: text\nreturns: {returns}\n---\n\n## Goal\n\n{goal}\n"
TOML = '[models]\nm = { cli = "claude", model = "x" }\nj = { cli = "claude", model = "y" }\n'


def git(root: Path, *args: str) -> None:
    subprocess.run(["git", "-C", str(root), *args], check=True, capture_output=True)


@pytest.fixture
def ws(tmp_path, monkeypatch):
    """A workspace in git with the project skill `demo` committed, then edited in the working tree."""
    monkeypatch.chdir(tmp_path)
    (tmp_path / "mush.toml").write_text(TOML, encoding="utf-8")
    folder = tmp_path / "skills" / "demo"
    (folder / "jobs").mkdir(parents=True)
    (folder / "SKILL.md").write_text(SKILL.format(rule="OLD RULE"), encoding="utf-8")
    (folder / "jobs" / "make.md").write_text(JOB.format(returns="a demo", goal="OLD GOAL"), encoding="utf-8")
    git(tmp_path, "init", "-q")
    git(tmp_path, "add", ".")
    git(tmp_path, "commit", "-qm", "demo")
    (folder / "SKILL.md").write_text(SKILL.format(rule="NEW RULE"), encoding="utf-8")
    (folder / "jobs" / "make.md").write_text(JOB.format(returns="a short demo", goal="NEW GOAL"), encoding="utf-8")
    return tmp_path


def saved_prompt(root: Path) -> str:
    """A prompt as the engine saves it: the skills marker unresolved, the job text inline (here the old one)."""
    conf = Config(root / "mush.toml", {})
    text = prompts.build("investigate", [("Task", "Add retry to uploads.")], config=conf, jobs=("project:demo#make",))
    return text.replace("NEW GOAL", "OLD GOAL")


def add_run(root: Path, run: str, prompts_: list[tuple[str, str]], blob: int | None = None) -> None:
    import gzip
    folder = root / ".mush" / "runs" / run
    folder.mkdir(parents=True)
    (folder / "state.json").write_text(json.dumps({"id": run, "task": "Add retry\nmore", "status": "done"}))
    lines = []
    for n, (agent, text) in enumerate(prompts_, 1):
        line = {"n": n, "time": f"2026-12-1{n}T10:00:00Z", "kind": "prompt", "node": "Judge judge", "agent": agent,
                "model": "x", "output": text}
        if n == blob:
            (folder / "blobs").mkdir()
            (folder / "blobs" / f"{n}.json.gz").write_bytes(gzip.compress(json.dumps({"output": text}).encode()))
            line.update(output=text[:10], blob=True)
        lines += [json.dumps(line), json.dumps({"n": n + 100, "kind": "reply", "output": "x"})]
    (folder / "steps.jsonl").write_text("\n".join(lines) + "\n")


def test_the_candidates_are_the_saved_prompts_that_used_the_skill_newest_first(ws):
    prompt = saved_prompt(ws)
    other = prompts.build("judge", [("Task", "x")], jobs=())   # names `judge`, not the demo skill
    add_run(ws, "20261201-fix-aaaa", [("m", prompt), ("m", other), ("j", prompt)], blob=3)
    found = skilltest.candidates(ws, "project:demo")
    assert [c["id"] for c in found] == ["20261201-fix-aaaa/3", "20261201-fix-aaaa/1"]
    assert found[0]["prompt"] == prompt and found[0]["task"] == "Add retry"   # the full prompt from the blob
    assert skilltest.uses("[[mush-skills: judge, project:demo]]\n\n---\nx", "project:demo")
    assert [c["id"] for c in skilltest.pick(ws, "project:demo", [])] == ["20261201-fix-aaaa/3", "20261201-fix-aaaa/1"]
    assert [c["id"] for c in skilltest.pick(ws, "project:demo", ["20261201-fix-aaaa/1"])] == ["20261201-fix-aaaa/1"]
    with pytest.raises(skilltest.CompareError, match="not a saved step"):
        skilltest.pick(ws, "project:demo", ["20261201-fix-aaaa/2"])
    with pytest.raises(skilltest.CompareError, match="no saved step used the skill 'project:other'"):
        skilltest.pick(ws, "project:other", [])


def test_the_old_version_comes_from_git_head(ws, tmp_path_factory):
    old = tmp_path_factory.mktemp("old")
    v = skilltest.versions(ws / "skills" / "demo", old)
    assert "OLD RULE" in (old / "SKILL.md").read_text() and "OLD GOAL" in (old / "jobs" / "make.md").read_text()
    assert v.rel == "skills/demo" and v.revert[-3:] == ["HEAD", "--", "skills/demo"] and len(v.head) == 40
    git(ws, "checkout", "--", "skills/demo")
    with pytest.raises(skilltest.CompareError, match="no change against git HEAD"):
        skilltest.versions(ws / "skills" / "demo", tmp_path_factory.mktemp("old2"))
    outside = tmp_path_factory.mktemp("global") / "g"
    outside.mkdir()
    with pytest.raises(skilltest.CompareError, match="not in a git repo"):
        skilltest.versions(outside, tmp_path_factory.mktemp("old3"))


def test_the_prompt_is_rebuilt_with_each_version_and_says_nothing_of_a_test(ws, tmp_path_factory):
    v = skilltest.versions(ws / "skills" / "demo", tmp_path_factory.mktemp("old"))
    prompt = saved_prompt(ws)
    old, new = (skilltest.rebuild(prompt, "project:demo", f, ws) for f in (v.old, v.new))
    assert "OLD RULE" in old and "OLD GOAL" in old and "NEW" not in old
    assert "NEW RULE" in new and "NEW GOAL" in new and "OLD" not in new
    assert "[[mush-skills" not in new and "# Skill: debug" in new   # the other skills stay, inline
    assert not any(w in new.lower() for w in ("blind test", "old version", "new version", "skill-compare"))


def run_test(ws, tmp_path_factory, seed: int, runs: int = 2, control: str = "A"):
    v = skilltest.versions(ws / "skills" / "demo", tmp_path_factory.mktemp("old"))
    add_run(ws, "20261201-fix-aaaa", [("m", saved_prompt(ws))])
    calls = []

    def call(model, prompt):
        calls.append((model, prompt))
        if "BEGIN OUTPUT A\nold output" in prompt and "BEGIN OUTPUT B\nold output" in prompt:   # the negative control
            return f"WINNER: {control}\nSCORES A: 2 2 2 2 2\nSCORES B: 2 2 2 2 2"
        if "BEGIN OUTPUT A" in prompt:
            return "Read it.\nWINNER: A\nSCORES A: 2 2 2 2 2\nSCORES B: 2 1 1 2 2\nB cites nothing.\n\nSkipped: none"
        return "new output" if "NEW GOAL" in prompt else "old output"
    conf = Config(ws / "mush.toml", {"models": {"m": {}, "j": {}}, "agents": {"judge": {"model": "j"}}})
    steps = skilltest.pick(ws, "project:demo", [])
    return skilltest.run(conf, "project:demo", steps, v, call, rng=random.Random(seed), runs=runs), calls


def test_the_outputs_get_shuffled_labels_and_the_judge_never_sees_which_is_new(ws, tmp_path_factory):
    seen = set()
    for seed in range(6):
        record, calls = run_test(ws, tmp_path_factory, seed)
        (ws / ".mush" / "runs" / "20261201-fix-aaaa").rename(ws / f"gone{seed}")
        r = record["inputs"][0]
        assert sorted(r["labels"].values()) == ["new", "old"]
        assert r["outputs"][next(k for k, w in r["labels"].items() if w == "new")] == "new output"
        seen.add(r["labels"]["A"])
        judge_model, judge = calls[2]
        assert judge_model == "j" and [m for m, _ in calls[:2]] == ["m", "m"]
        assert "GOAL" not in judge and "RULE" not in judge and "judge#compare" in judge
        assert "- a demo\n- a short demo" in judge   # both returns lines, with no version name
        assert r["scores"] == {"A": [2, 2, 2, 2, 2], "B": [2, 1, 1, 2, 2]} and r["winner"] == "A"
        assert r["new_won"] == ("yes" if r["labels"]["A"] == "new" else "no")
        assert record["summary"]["new_wins"] + record["summary"]["old_wins"] == 2   # one per run
    assert seen == {"new", "old"}


def test_each_input_runs_k_times_and_a_negative_control_checks_the_judge(ws, tmp_path_factory):
    record, calls = run_test(ws, tmp_path_factory, 1, runs=3, control="TIE")
    assert [r["order"] for r in record["inputs"]] == [["old", "new"], ["new", "old"], ["old", "new"]]
    assert len({r["pair"] for r in record["inputs"]}) == 1
    assert [(r["id"], r["run"]) for r in record["inputs"]] == [("20261201-fix-aaaa/1", k) for k in (1, 2, 3)]
    assert len(calls) == 3 * 3 + 1   # old, new and judge per run; the control reuses two old outputs: one judge call
    control = record["control"]
    assert control["labels"] == {"A": "old", "B": "old"} and control["outputs"] == {"A": "old output", "B": "old output"}
    assert control["tie"] and record["judge_reliable"] and record["summary"]["judge_reliable"]
    assert record["runs_per_input"] == 3

    (ws / ".mush" / "runs" / "20261201-fix-aaaa").rename(ws / "gone-k")
    record, calls = run_test(ws, tmp_path_factory, 1, runs=1, control="B")
    assert len(calls) == 3 + 2   # one run; the control needs a second old output, then its judge call
    assert not record["control"]["tie"] and record["judge_reliable"] is False   # the judge picked one of two olds


def test_the_record_keeps_the_scores_and_the_decision_not_the_outputs(ws, tmp_path_factory):
    record, _ = run_test(ws, tmp_path_factory, 1)
    path = skilltest.save(ws, record)
    assert path.parent == ws / ".mush" / "skill-tests" / "project-demo"
    data = json.loads(path.read_text(encoding="utf-8"))
    assert "outputs" not in data["inputs"][0] and data["inputs"][0]["labels"] and data["decision"] == "undecided"
    assert data["inputs"][0]["id"] == "20261201-fix-aaaa/1" and data["rubric"] == "judge#compare"
    assert data["inputs"][0]["run"] == 1 and data["runs_per_input"] == 2 and "outputs" not in data["control"]
    assert data["judge_reliable"] is False and data["control"]["winner"] == "A"
    skilltest.decide(path, "keep")
    assert json.loads(path.read_text(encoding="utf-8"))["decision"] == "keep"
    with pytest.raises(skilltest.CompareError):
        skilltest.decide(path, "maybe")


def test_the_storage_registry_lists_the_records_and_cleans_old_ones(ws):
    item = storage.BY_ID["skill-tests"]
    assert item.paths == [".mush/skill-tests/*/*.json"] and item.scope == "local" and item.sample
    assert storage.rules(item, {}) == {"keep_days": 365}
    old = ws / ".mush" / "skill-tests" / "demo" / "20250101-000000.json"
    old.parent.mkdir(parents=True)
    old.write_text("{}")
    stamp = time.time() - 400 * 86400
    import os
    os.utime(old, (stamp, stamp))
    from mush.workspace import Workspace
    actions = storage.plan(Workspace(ws, Config(ws / "mush.toml", {})))
    assert [(a.item, a.what) for a in actions if a.item == "skill-tests"] == [("skill-tests", "delete")]


def test_the_cli_dry_run_lists_the_steps_and_calls_no_model(ws, capsys):
    add_run(ws, "20261201-fix-aaaa", [("m", saved_prompt(ws))])
    assert cli.main(["skills", "compare", "project:demo", "--dry-run"]) == 0
    out = capsys.readouterr().out
    assert "blind test of project:demo: old = skills/demo at " in out
    assert ("20261201-fix-aaaa/1 (Judge judge): 4 calls to m (old and new project:demo, 2 run(s) each), "
            "2 call(s) to the judge m") in out
    assert "negative control on 20261201-fix-aaaa/1: 1 call to the judge m (old vs old: must be a tie)" in out
    assert cli.main(["skills", "compare", "project:demo", "--runs-per-input", "1", "--dry-run"]) == 0
    assert "1 more call to m (old), 1 call to the judge" in capsys.readouterr().out
    assert "dry run: no model call" in out and not (ws / ".mush" / "skill-tests").exists()
    assert cli.main(["skills", "compare", "project:demo", "--runs", "nope/1", "--dry-run"]) == 1
    assert "not a saved step" in capsys.readouterr().err


def test_the_cli_runs_records_undecided_with_yes_and_never_reverts(ws, capsys, monkeypatch):
    add_run(ws, "20261201-fix-aaaa", [("m", saved_prompt(ws))])
    from mush import flows
    from mush.agents import Reply

    class Fake:
        def call(self, agent, request):
            text = ("WINNER: TIE\nSCORES A: 2 2 2 2 2\nSCORES B: 2 2 2 2 2" if "BEGIN OUTPUT A" in request.prompt
                    else "an output")
            return Reply(agent, text, "", None, 0, 0.0, [])
    monkeypatch.setattr(flows, "real_runtime", lambda *a, **k: Fake())
    assert cli.main(["skills", "compare", "project:demo", "--yes"]) == 0
    out = capsys.readouterr().out
    assert "--- output A ---\nan output" in out and "is the new version" in out and "decision: undecided" in out
    assert "to revert later: git -C" in out and "negative control (20261201-fix-aaaa/1, old vs old): tie" in out
    assert "NEW RULE" in (ws / "skills" / "demo" / "SKILL.md").read_text()
    assert len(list((ws / ".mush" / "skill-tests" / "project-demo").glob("*.json"))) == 1


def test_the_endpoint_lists_starts_shows_and_reverts_only_with_confirm(ws, monkeypatch):
    from mush.ui import adapt, skills as ui
    add_run(ws, "20261201-fix-aaaa", [("m", saved_prompt(ws))])
    path = ws / "mush.toml"
    status, body = ui.compare_api("GET", [], {}, "project:demo", path)
    assert status == 200 and body["problem"] == "" and [c["id"] for c in body["candidates"]] == ["20261201-fix-aaaa/1"]
    assert "prompt" not in body["candidates"][0]

    def fake(job, path, model, prompt):
        return "WINNER: B\nSCORES A: 1 1 1 1 1\nSCORES B: 2 2 2 2 2" if "BEGIN OUTPUT A" in prompt else "out"
    monkeypatch.setattr(adapt, "model_run", fake)
    status, body = ui.compare_api("POST", [], {"ref": "project:demo", "runs": []}, "", path)
    assert status == 200, body
    for _ in range(200):
        status, view = ui.compare_api("GET", [body["id"]], {}, "", path)
        if view["state"] != "running":
            break
        time.sleep(0.05)
    assert view["state"] == "done", view
    assert view["record"]["inputs"][0]["winner"] == "B" and view["file"].startswith(".mush/skill-tests/project-demo/")
    assert "_versions" not in view and view["revert"].endswith("checkout HEAD -- skills/demo")
    status, refused = ui.compare_api("POST", [body["id"], "decision"], {"decision": "revert"}, "", path)
    assert status == 422 and "confirm: true" in refused["errors"][0]["message"]
    assert "NEW RULE" in (ws / "skills" / "demo" / "SKILL.md").read_text()
    status, done = ui.compare_api("POST", [body["id"], "decision"], {"decision": "revert", "confirm": True}, "", path)
    assert status == 200 and done["decision"] == "revert"
    assert "OLD RULE" in (ws / "skills" / "demo" / "SKILL.md").read_text()
    assert json.loads((ws / view["file"]).read_text(encoding="utf-8"))["decision"] == "revert"
    status, _ = ui.compare_api("POST", [], {"ref": "project:demo"}, "", path)   # no change left to compare
    assert status == 422
