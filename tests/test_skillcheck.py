"""The skill check (plans/skills.md, "The skill check"): part 1, the script, one test per rule; the agent review in
the system flow `skill-check`; `mush skills check` and its exit codes; the skill checks of `mush doctor`."""

from pathlib import Path

import pytest

from mush import cli, doctor, skillcheck
from mush.config import Config

SKILL = """---
name: demo
description: Use when you demo a thing. Skip when you only read.
---

# Demo

Rules for every job. See `notes.md`.

## Jobs

- alpha: use when you start a new demo from nothing. Returns the demo plan.
- beta: use when you review a finished demo for errors. Returns findings.
"""

JOB = """---
when: {when}
input: the demo text
returns: the plan
---

## Goal

Do the work, for a reason.

## Steps

1. Read the text. Done when you can name its parts.
2. Write the plan. Done when each part has a line.

## Stop

Stop when each part has a line. Return none when there is no text.

## Report

The plan, one line per part.

Skipped: each step not done, with the reason, or `Skipped: none`.
"""


FLOW = """{"nodes": [{"id": "in", "kind": "input", "label": "The demo text"},
           {"id": "s1", "kind": "step", "step": 1, "label": "Read the text"},
           {"id": "d1", "kind": "decision", "label": "Any text?", "detail": "Return none when there is no text."},
           {"id": "s2", "kind": "step", "step": 2, "label": "Write the plan"},
           {"id": "e1", "kind": "end", "label": "Report: the plan"},
           {"id": "f1", "kind": "fail", "side": true, "label": "None"}],
 "edges": [["in", "s1"], ["s1", "d1"], ["d1", "s2", "yes"], ["d1", "f1", "no"], ["s2", "e1"]]}
"""


def make(tmp_path: Path, skill: str = SKILL, jobs: dict[str, str] | None = None, name: str = "demo") -> Path:
    folder = tmp_path / name
    (folder / "jobs").mkdir(parents=True)
    (folder / "SKILL.md").write_text(skill, encoding="utf-8")
    (folder / "notes.md").write_text("notes\n", encoding="utf-8")
    jobs = {"alpha": JOB.format(when="you start a new demo from nothing"),
            "beta": JOB.format(when="you review a finished demo for errors")} if jobs is None else jobs
    for job, text in jobs.items():
        (folder / "jobs" / f"{job}.md").write_text(text, encoding="utf-8")
        (folder / "jobs" / f"{job}.flow.json").write_text(FLOW, encoding="utf-8")
    return folder


def messages(folder: Path, level: str | None = None) -> list[str]:
    return [str(p) for p in skillcheck.check(folder) if level in (None, p.level)]


def test_a_good_skill_has_no_problem(tmp_path):
    assert skillcheck.check(make(tmp_path)) == []


def test_a_folder_without_skill_md_is_an_error(tmp_path):
    (tmp_path / "x").mkdir()
    assert messages(tmp_path / "x") == ["error: SKILL.md: no SKILL.md in the folder"]


def test_the_front_matter_needs_name_and_description(tmp_path):
    folder = make(tmp_path, SKILL.replace("name: demo\n", "").replace("description: Use when you demo a thing. Skip when you only read.\n", ""))
    assert messages(folder, "error") == ["error: SKILL.md: no 'name' in the front matter",
                                         "error: SKILL.md: no 'description' in the front matter"]


def test_the_name_is_the_folder_name(tmp_path):
    folder = make(tmp_path, name="other")
    assert messages(folder) == ["error: SKILL.md: the name 'demo' is not the folder name 'other'"]


def test_a_description_that_does_not_start_with_use_when_is_a_warning(tmp_path):
    folder = make(tmp_path, SKILL.replace("description: Use when", "description: For when"))
    assert messages(folder) == ["warning: SKILL.md: the description does not start with 'Use when'"]


def test_a_job_file_needs_its_line_and_a_line_needs_its_file(tmp_path):
    folder = make(tmp_path, SKILL.replace("- beta:", "- gamma:"))
    assert messages(folder) == ["error: SKILL.md: jobs/beta.md has no line '- beta: use when ... Returns ...'",
                                "error: SKILL.md:13: the job line 'gamma' has no file jobs/gamma.md"]


def test_a_job_line_says_what_it_returns(tmp_path):
    folder = make(tmp_path, SKILL.replace(" Returns findings.", ""))
    assert messages(folder) == ["warning: SKILL.md:13: the job line 'beta' does not say what it returns ('Returns ...')"]


def test_a_job_needs_when_input_and_returns(tmp_path):
    folder = make(tmp_path, jobs={"alpha": JOB.format(when="you start").replace("input: the demo text\n", ""),
                                  "beta": JOB.format(when="you review")})
    assert messages(folder) == ["error: jobs/alpha.md: no 'input' line in the front matter"]


def test_the_line_limits_are_120_for_skill_md_and_150_for_a_job(tmp_path):
    folder = make(tmp_path, SKILL + "x\n" * (120 - len(SKILL.splitlines())),
                  jobs={"alpha": JOB.format(when="you start") + "x\n" * (150 - len(JOB.splitlines())),
                        "beta": JOB.format(when="you review")})
    assert messages(folder) == []
    (folder / "SKILL.md").write_text(SKILL + "x\n" * (121 - len(SKILL.splitlines())), encoding="utf-8")
    (folder / "jobs" / "alpha.md").write_text(JOB.format(when="you start") + "x\n" * (151 - len(JOB.splitlines())), encoding="utf-8")
    assert messages(folder) == ["error: SKILL.md: 121 lines; the limit is 120",
                                "error: jobs/alpha.md: 151 lines; the limit is 150"]


def test_capital_boosters_and_iron_laws_are_warnings_with_their_line(tmp_path):
    folder = make(tmp_path, SKILL.replace("Rules for every job.", "You MUST do it. The Iron Law. Never mind, must."))
    assert messages(folder) == [
        "warning: SKILL.md:8: 'MUST': no capital boosters or laws; give the reason instead",
        "warning: SKILL.md:8: 'Iron Law': no capital boosters or laws; give the reason instead"]


def test_two_jobs_whose_when_lines_share_most_words_get_a_warning(tmp_path):
    folder = make(tmp_path, jobs={"alpha": JOB.format(when="you review a finished demo for errors"),
                                  "beta": JOB.format(when="you review a finished demo for bugs")})
    assert messages(folder) == ["warning: jobs/alpha.md: its 'when' line shares most words with jobs/beta.md; "
                                "a reader cannot pick one of them"]


def test_a_job_has_its_parts_a_done_when_in_each_step_and_the_skipped_list(tmp_path):
    bad = (JOB.format(when="you start").replace("## Stop\n\nStop when each part has a line. Return none when there is "
                                                "no text.\n\n", "")
           .replace(" Done when you can name its parts.", "").replace("Skipped: each step not done, with the reason, or `Skipped: none`.", "Done."))
    folder = make(tmp_path, jobs={"alpha": bad, "beta": JOB.format(when="you review")})
    assert messages(folder) == ["warning: jobs/alpha.md: no ## Stop part; a job has ## Goal, ## Steps, ## Stop, ## Report",
                                "warning: jobs/alpha.md:13: the step 'Read the text.' has no 'Done when' check",
                                "warning: jobs/alpha.md: the report does not end with the 'Skipped:' list"]
    swapped = JOB.format(when="you start").replace("## Goal", "## Tmp").replace("## Stop", "## Goal").replace("## Tmp", "## Stop")
    (folder / "jobs" / "alpha.md").write_text(swapped, encoding="utf-8")
    assert messages(folder) == ["warning: jobs/alpha.md: the parts are not in the order ## Goal, ## Steps, ## Stop, ## Report"]


def test_a_missing_link_is_an_error_and_an_orphan_file_a_warning(tmp_path):
    folder = make(tmp_path, SKILL.replace("`notes.md`", "`gone.md`"))
    assert messages(folder) == ["error: SKILL.md: links to gone.md, which does not exist",
                                "warning: notes.md: no file of the skill links to it"]


def test_a_repo_file_the_skill_only_names_is_not_a_missing_link(tmp_path):
    named = "`pyproject.toml`, `src/app.py`, `README.md`, `CHANGELOG.md`"
    folder = make(tmp_path, SKILL.replace("`notes.md`", f"`notes.md`, {named}, `jobs/gone.md`, `references/x.md`"))
    assert messages(folder, "error") == ["error: SKILL.md: links to jobs/gone.md, which does not exist",
                                         "error: SKILL.md: links to references/x.md, which does not exist"]


def flow_messages(folder: Path, flow) -> list[str]:
    import json
    (folder / "jobs" / "alpha.flow.json").write_text(flow if isinstance(flow, str) else json.dumps(flow), encoding="utf-8")
    return [m for m in messages(folder) if "alpha.flow.json" in m]


def test_a_flow_file_is_valid_json_with_known_kinds_unique_ids_and_real_edges(tmp_path):
    import json
    folder = make(tmp_path)
    assert flow_messages(folder, "{nodes") [0].startswith("error: jobs/alpha.flow.json: not valid JSON")
    assert flow_messages(folder, {"nodes": []}) == ['error: jobs/alpha.flow.json: a flow is {"nodes": [...], "edges": [...]}']
    good = json.loads(FLOW)
    bad = {"nodes": [*good["nodes"], {"id": "s1", "kind": "box", "label": "x"}], "edges": [*good["edges"], ["s2", "gone"], ["s1"]]}
    assert flow_messages(folder, bad) == [
        "error: jobs/alpha.flow.json: the node id 's1' is used twice",
        "error: jobs/alpha.flow.json: node 's1': the kind 'box' is not one of input, step, decision, end, fail",
        "error: jobs/alpha.flow.json: the edge s2 -> gone names a node that does not exist",
        "error: jobs/alpha.flow.json: the edge ['s1'] is not [from, to] or [from, to, label]"]


def test_a_flow_draws_every_step_with_one_input_an_end_and_short_labels(tmp_path):
    import json
    folder = make(tmp_path)
    flow = json.loads(FLOW)
    flow["nodes"][1]["step"] = 3   # the job has 2 steps
    flow["nodes"][0]["label"] = "x" * 33
    flow["nodes"] = [n for n in flow["nodes"] if n["kind"] != "end"] + [{"id": "in2", "kind": "input", "label": "More"}]
    flow["edges"] = [e for e in flow["edges"] if e[1] != "e1"]
    assert flow_messages(folder, flow) == [
        "error: jobs/alpha.flow.json: node 's1': step 3 is not a step of the file (it has 2)",
        "warning: jobs/alpha.flow.json: node 'in': the label has 33 characters; keep it at most 32",
        "warning: jobs/alpha.flow.json: no node draws step 1",
        "warning: jobs/alpha.flow.json: a flow has exactly one input node; this one has 2",
        "warning: jobs/alpha.flow.json: a flow has at least one end node"]


def test_a_job_without_a_flow_file_is_a_warning_and_skill_flow_json_is_checked(tmp_path):
    folder = make(tmp_path)
    (folder / "jobs" / "beta.flow.json").unlink()
    assert messages(folder) == ["warning: jobs/beta.md: no flow file jobs/beta.flow.json: the Skills tab cannot draw its "
                                "logic; make one with the skill#flow job (Draw flow on the Skills tab)"]
    (folder / "SKILL.flow.json").write_text('{"nodes": [], "edges": []}', encoding="utf-8")   # SKILL.md: no steps
    assert messages(folder)[1:] == ["warning: SKILL.flow.json: a flow has exactly one input node; this one has 0",
                                    "warning: SKILL.flow.json: a flow has at least one end node"]


def test_the_steps_of_a_file_are_its_steps_list_else_its_first_numbered_list():
    assert skillcheck.steps(JOB.format(when="x")) == ["Read the text. Done when you can name its parts.",
                                                      "Write the plan. Done when each part has a line."]
    assert skillcheck.steps("# T\n\n## Ladder\n\n1. **One?** Yes.\n2. Two.\n\nAfter.\n") == ["**One?** Yes.", "Two."]


def test_the_flow_drawer_prompt_and_its_reply(tmp_path):
    folder = make(tmp_path)
    prompt = skillcheck.flow_prompt(None, folder, "jobs/alpha.md")
    assert "BEGIN FILE jobs/alpha.md" in prompt and "1. Read the text." in prompt and "skill#flow\n\n## Goal" in prompt
    text = skillcheck.flow_reply("Here it is:\n```json\n" + FLOW + "```")
    assert text is not None and skillcheck.flow_check("x", text, 2) == [] and text.endswith("]\n}\n")
    assert skillcheck.flow_reply("no JSON here") is None


def test_the_skills_that_mush_toml_names():
    data = {"skills": {"use": ["a", "project:b"]}, "agents": {"x": {"skills": ["a", "c"]}},
            "flows": {"f": {"nodes": [{"id": "n", "agent": "x", "skills": ["global:d"]}, {"id": "e", "end": True}]}}}
    assert skillcheck.used(data) == ["a", "project:b", "c", "global:d"]


def test_a_reference_or_a_folder_finds_the_skill(tmp_path):
    folder = make(tmp_path / "skills")
    assert skillcheck.folder_of("project:demo", tmp_path) == folder
    assert skillcheck.folder_of(str(folder), None) == folder.resolve()
    assert skillcheck.folder_of("skill", None).name == "skill"
    assert skillcheck.folder_of("project:none", tmp_path) is None


def test_the_agent_review_gets_the_skill_the_script_result_and_the_check_job(tmp_path):
    folder = make(tmp_path, SKILL.replace("description: Use when", "description: For when"))
    problems = skillcheck.check(folder)
    seen = []

    def call(prompt: str) -> str:
        seen.append(prompt)
        return "I read it.\nFINDINGS: 0\nNone\n\nSkipped: none"

    before = sorted((p, p.read_bytes()) for p in folder.rglob("*") if p.is_file())
    assert skillcheck.review(Config(None, {}), folder, problems, call) == "FINDINGS: 0\nNone\n\nSkipped: none"
    prompt = seen[0]
    assert "BEGIN FILE SKILL.md\n---\nname: demo" in prompt and "BEGIN FILE jobs/beta.md" in prompt
    assert "## Script check\n\nwarning: SKILL.md: the description does not start with 'Use when'" in prompt
    assert "## Your job\n\nskill#check\n\n## Goal" in prompt
    assert sorted((p, p.read_bytes()) for p in folder.rglob("*") if p.is_file()) == before   # it never edits


# --- mush skills check
@pytest.fixture
def workspace(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    return tmp_path


def test_the_cli_prints_the_problems_and_fails_only_on_an_error(workspace, capsys):
    assert cli.main(["skills", "check", "skill"]) == 0
    assert capsys.readouterr().out.strip() == "skill: ok"
    folder = make(workspace, SKILL.replace("description: Use when", "description: For when"))
    assert cli.main(["skills", "check", str(folder)]) == 0   # a warning does not fail
    (folder / "jobs" / "beta.md").unlink()
    assert cli.main(["skills", "check", str(folder)]) == 1
    out = capsys.readouterr().out
    assert "error: SKILL.md:13: the job line 'beta' has no file jobs/beta.md" in out
    assert out.strip().endswith(": 1 error(s), 1 warning(s)")


def test_the_cli_refuses_a_bad_call_and_an_unknown_skill(workspace, capsys):
    assert cli.main(["skills", "check"]) == 2
    assert cli.main(["skills", "check", "no-such-skill"]) == 1
    assert "no skill 'no-such-skill'" in capsys.readouterr().err


def test_the_review_needs_a_model_and_a_dry_run_calls_none(workspace, capsys):
    assert cli.main(["skills", "check", "skill", "--review"]) == 1
    assert "needs a workspace with a model" in capsys.readouterr().err
    (workspace / "mush.toml").write_text('[models]\nm = { cli = "claude", model = "x" }\n', encoding="utf-8")
    assert cli.main(["--dry-run", "skills", "check", "skill", "--review"]) == 0
    assert "would ask m to review the skill; nothing is written" in capsys.readouterr().out


# --- mush doctor
def test_doctor_checks_each_skill_that_mush_toml_names(tmp_path):
    good, bad = make(tmp_path / "skills", name="good"), make(tmp_path / "skills", name="bad")
    (good / "SKILL.md").write_text(SKILL.replace("name: demo", "name: good"), encoding="utf-8")
    (bad / "jobs" / "beta.md").unlink()
    data = {"skills": {"use": ["project:good", "project:bad", "project:gone", "review"]}}
    checks = {c.name: c for c in doctor.skill_checks(Config(tmp_path / "mush.toml", data))}
    assert list(checks) == ["skill project:good", "skill project:bad", "skill review"]   # gone: the files check
    assert checks["skill project:good"].ok and checks["skill project:good"].detail == "ok"
    assert not checks["skill project:bad"].ok
    assert checks["skill project:bad"].detail.startswith("2 error(s), 0 warning(s): error: SKILL.md:")
