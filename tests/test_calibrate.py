"""Calibration (plans/core.md, E): findings to proposals, the person's yes or no, the edits, undo, the effect."""

import time
import tomllib

from mush import calibrate, detect, dictionary, napkin, tasklog, tasks
from mush import config as cfg
from mush.workspace import Workspace


def space(tmp_path, text="[memory]\nbudget = 300\n"):
    (tmp_path / "memory").mkdir(exist_ok=True)
    path = tmp_path / "mush.toml"
    path.write_text(text, encoding="utf-8")
    return Workspace(tmp_path, cfg.Config(path, tomllib.loads(text)))


def log(ws, task_id, run_id, ended=None, **line):
    ended = ended or time.strftime("%Y-%m-%dT%H:%M:%S")
    tasklog.write(ws, task_id, {"run": run_id, "flow": "do", "status": "done", "started": ended, "ended": ended,
                                "steps": {}, "hooks": [], "person": 0, **line})


def test_parse_the_model_reply():
    reply = ("PROPOSALS: 2\n\n### P1 [abcdef12] Turn off the hook\nPart: hook:review-on-done\nChange: It never fails.\n"
             "Edit: toml hooks.review-on-done.off = true\nNumber: runs of review-on-done\nWhy: 12 runs\n\n"
             "### P2 [12345678] Fix the skill\nPart: skill:test\nEdit: replace skills/test/SKILL.md\n<<<\nold\n===\nnew\n>>>\n"
             "Number: failed runs with test\n")
    found = calibrate.parse(reply)
    assert found[0] == {"finding": "abcdef12", "title": "Turn off the hook", "part": "hook:review-on-done",
                        "change": "It never fails.", "edit": "toml hooks.review-on-done.off = true",
                        "number": "runs of review-on-done", "why": "12 runs"}
    assert found[1]["edit"] == "replace skills/test/SKILL.md\n<<<\nold\n===\nnew\n>>>"


def test_run_with_a_model_then_yes_applies_a_toml_edit_and_undo_puts_it_back(tmp_path):
    ws = space(tmp_path)
    tasks.new(ws, "one")
    log(ws, "T001", "r1", person=4, asks=["Which file?"])
    finding = next(f for f in detect.findings(ws) if f.detector == "asks")
    prompts = []

    def call(prompt):
        prompts.append(prompt)
        return (f"PROPOSALS: 1\n\n### P1 [{finding.id}] Give the agents more memory\nPart: memory\n"
                "Change: More facts per prompt.\nEdit: toml memory.budget = 500\nNumber: person per task\nWhy: 4 asks\n")
    new, report = calibrate.run(ws, call)
    assert [p.id for p in new] == [finding.id] and report.is_file()
    assert "Task T001 asked the person 4 times" in prompts[0] and "PROPOSALS" in prompts[0]
    assert calibrate.run(ws, call)[0] == []   # waiting: not proposed again
    record = calibrate.decide(ws, finding.id, True)
    assert record["status"] == "applied" and record["before"] == 4.0
    text = (tmp_path / "mush.toml").read_text(encoding="utf-8")
    assert tomllib.loads(text)["memory"]["budget"] == 500
    assert calibrate.pending(ws) == []
    calibrate.undo(ws, finding.id)
    assert tomllib.loads((tmp_path / "mush.toml").read_text(encoding="utf-8"))["memory"]["budget"] == 300
    assert calibrate.changes(ws)[-1]["status"] == "undone"


def test_script_mode_words_lessons_no_and_invalid_edits(tmp_path):
    ws = space(tmp_path)
    for title in ("Fix the zonemap loader", "Speed up the zonemap index", "Show the zonemap view"):
        tasks.new(ws, title)
    new, _ = calibrate.run(ws, None)
    word = next(p for p in new if p.edit.startswith("word zonemap"))
    try:
        calibrate.decide(ws, word.id, True)
        raise AssertionError("a word needs its meaning")
    except calibrate.CalibrationError:
        pass
    assert calibrate.decide(ws, word.id, True, meaning="the zone-map data set")["status"] == "applied"
    assert any(e.word == "zonemap" and e.means == "the zone-map data set" for e in dictionary.load(tmp_path))
    lesson = calibrate.Proposal("aaaaaaaa", "aaaaaaaa", "A lesson", "lesson", "", "lesson Read the README first.")
    bad = calibrate.Proposal("bbbbbbbb", "bbbbbbbb", "Bad", "memory", "", "toml memory.budget = \"lots\"")
    other = calibrate.Proposal("cccccccc", "cccccccc", "No", "skill:test")
    calibrate.save_pending(ws, [lesson, bad, other])
    calibrate.decide(ws, "aaaaaaaa", True)
    assert any(x.text == "Read the README first." for x in napkin.load(ws))
    try:
        calibrate.decide(ws, "bbbbbbbb", True)
        raise AssertionError("an invalid setting is refused")
    except calibrate.CalibrationError as error:
        assert "invalid" in str(error)
    assert tomllib.loads((tmp_path / "mush.toml").read_text(encoding="utf-8"))["memory"]["budget"] == 300
    assert calibrate.decide(ws, "cccccccc", False, "not now")["status"] == "rejected"


def test_a_replace_outside_the_workspace_goes_upstream_and_inside_is_exact(tmp_path):
    ws = space(tmp_path)
    (tmp_path / "skills" / "x").mkdir(parents=True)
    (tmp_path / "skills" / "x" / "SKILL.md").write_text("Step 1.\nStep 2.\n", encoding="utf-8")
    inside = calibrate.Proposal("dddddddd", "dddddddd", "Clearer", "skill:x", "", "replace skills/x/SKILL.md\n<<<\nStep 2.\n===\nStep 2: run the test.\n>>>")
    outside = calibrate.Proposal("eeeeeeee", "eeeeeeee", "Built-in", "skill:test", "", "replace ../mush/roles/skills/test/SKILL.md\n<<<\na\n===\nb\n>>>")
    calibrate.save_pending(ws, [inside, outside])
    assert calibrate.decide(ws, "dddddddd", True)["status"] == "applied"
    assert (tmp_path / "skills" / "x" / "SKILL.md").read_text(encoding="utf-8") == "Step 1.\nStep 2: run the test.\n"
    record = calibrate.decide(ws, "eeeeeeee", True)
    assert record["status"] == "upstream" and (ws.state / "calibration" / "upstream" / "eeeeeeee.md").is_file()
    calibrate.undo(ws, "dddddddd")
    assert (tmp_path / "skills" / "x" / "SKILL.md").read_text(encoding="utf-8") == "Step 1.\nStep 2.\n"


def test_the_effect_after_ten_tasks(tmp_path):
    ws = space(tmp_path)
    tasks.new(ws, "zero")
    log(ws, "T001", "r0", ended="2026-01-01T00:00:00", person=1)
    calibrate.save_pending(ws, [calibrate.Proposal("ffffffff", "ffffffff", "x", "memory", "", "toml memory.budget = 400",
                                                   "person per task")])
    record = calibrate.decide(ws, "ffffffff", True)
    assert record["before"] == 1.0
    for i in range(10):
        tasks.new(ws, f"task {i}")
        log(ws, f"T{i + 2:03d}", f"r{i + 1}", person=2)
    items = calibrate.check_effects(ws)
    change = items[-1]
    assert change["after"] == 2.0 and change["worse"] is True and change["tasks_after"] == 10
    assert "WORSE" in "\n".join(calibrate.lines(ws))
    state = calibrate.state(ws)
    assert state["changes"][-1]["after"] == 2.0 and "undo" not in state["changes"][-1]
