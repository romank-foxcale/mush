"""The built-in skills: the 7 master skills keep the skill format (plans/skills.md, "The format"), and every built-in
role still gets its method inline."""

import re
import tomllib

import pytest

from mush import config as cfg
from mush.agents import skills
from mush.flows import graph, prompts

FOLDERS = ["debug", "judge", "lean-code", "plan", "review", "skill", "test"]
BOOSTERS = re.compile(r"\b(MUST|IMPORTANT|CRITICAL|NEVER)\b|Iron Law")
PARTS = ["## Goal", "## Steps", "## Stop", "## Report"]


def jobs():
    return [(folder.name, name, path) for folder in sorted(skills.SKILLS.iterdir())
            for name, path in skills.job_files(folder.name).items()]


def test_the_builtin_skills_are_the_seven_master_skills():
    assert sorted(p.name for p in skills.SKILLS.iterdir() if p.is_dir()) == FOLDERS


@pytest.mark.parametrize("name", FOLDERS)
def test_a_skill_md_keeps_the_format(name):
    path = skills.SKILLS / name / "SKILL.md"
    meta, body = skills.split(path)
    assert meta["name"] == name and meta["description"].startswith("Use when")
    assert len(path.read_text(encoding="utf-8").splitlines()) <= 120
    assert not BOOSTERS.search(path.read_text(encoding="utf-8"))
    lines = re.findall(r"^- ([\w-]+): use when .+ Returns .+$", body, re.M)
    assert sorted(lines) == sorted(skills.job_files(name))   # one line per job file, and a file for each line


@pytest.mark.parametrize("skill, name, path", jobs(), ids=[f"{s}#{j}" for s, j, _ in jobs()])
def test_a_job_keeps_the_format(skill, name, path):
    text = path.read_text(encoding="utf-8")
    meta, body = skills.split(path)
    assert {"when", "input", "returns"} <= set(meta) and all(meta[k].strip() for k in ("when", "input", "returns"))
    assert len(text.splitlines()) <= 150 and not BOOSTERS.search(text)
    places = [body.find(f"\n{part}\n") if not body.startswith(f"{part}\n") else 0 for part in PARTS]
    assert -1 not in places and places == sorted(places), places   # Goal, Steps, Stop, Report, in this order
    steps = body.split("## Steps\n", 1)[1].split("\n## ", 1)[0]
    numbered = re.split(r"^\d+\. ", steps, flags=re.M)[1:]
    assert numbered and all("Done when" in s for s in numbered), [s[:60] for s in numbered if "Done when" not in s]
    report = body.split("## Report\n", 1)[1]
    assert "Skipped:" in report   # from-source names why it has no list


def test_the_licences_move_with_their_text():
    for name, licence in (("lean-code", "LICENSE-ponytail"), ("plan", "LICENSE-grilling"),
                          ("debug", "LICENSE-superpowers"), ("test", "LICENSE-superpowers")):
        assert (skills.SKILLS / name / licence).is_file()
        assert f"see {licence}" in (skills.SKILLS / name / "SKILL.md").read_text(encoding="utf-8")


@pytest.mark.parametrize("role, jobs", sorted(prompts.ROLE_JOB.items()))
def test_every_builtin_role_gets_its_method_inline(role, jobs):
    prompt = prompts.build(role, [("Task", "do it")])
    text, _ = skills.resolve(prompt, False)   # an inline call: the method must be in the prompt itself
    mine = text.split("\n## Your job\n", 1)[1]
    for job in jobs:
        assert f"{job}\n\n## Goal" in mine, job
        assert f"# Skill: {job.partition('#')[0]}\n" in text, job
    assert text.count("\n## Your job\n") == 1


def test_a_caller_job_and_a_your_job_section_replace_the_role_job():
    assert "judge#security\n\n## Goal" in prompts.build("judge", [], jobs=("judge#security",))
    assert "\n## Your job\n" not in prompts.build("investigate", [], jobs=())
    given = prompts.build("critique", [("Your job", "plan#critique")])
    assert given.count("\n## Your job\n") == 1


def test_a_judge_agent_picks_its_job_by_what_it_judges(tmp_path):
    agents = prompts.agent_defaults({})
    agents["judge"] = {**agents["judge"], prompts.JOB: "judge#diagnoses"}
    conf = cfg.Config(tmp_path / "mush.toml", {"agents": agents})
    assert prompts.role_jobs("judge", conf) == ("judge#diagnoses",)
    assert prompts.role_jobs("check-judge", conf) == ("judge#findings",)   # only the judge role reads it


@pytest.mark.parametrize("name", ["plan", "build", "fix", "review"])
def test_the_builtin_flows_validate(name):
    flow = tomllib.loads((prompts.ROLES.parent / "flows" / "builtin" / f"{name}.toml").read_text(encoding="utf-8"))
    assert cfg.validate({"flows": {name: flow}}) == []
    agents = cfg.agent_defaults({})
    assert all(not graph.job_problems(n, agents) for n in flow["nodes"] if "agent" in n)


@pytest.mark.parametrize("old, new", [("judge-risks", "the skill 'judge' and pick its job 'judge#risks'"),
                                      ("tdd", "'test'"), ("review-bar", "'review'")])
def test_an_old_builtin_skill_name_is_an_error_that_names_the_new_one(old, new):
    errors = cfg.validate({"agents": {"x": {"skills": [old]}}})
    assert any(f"'{old}' is an old built-in skill; use {new}" in e for e in errors), errors


def test_an_old_job_reference_is_an_error_that_names_the_new_one():
    node = {"id": "w", "agent": "reviewer", "jobs": ["review-bar#break"]}
    assert graph.job_problems(node, cfg.agent_defaults({})) == [
        "'review-bar#break' is an old built-in skill; use the skill 'review' and pick its job 'review#break' on the step"]
