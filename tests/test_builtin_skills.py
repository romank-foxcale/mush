"""The built-in skills: the 14 master skills pass the skill check (mush.skillcheck), and every built-in role still
gets its method inline."""

import tomllib

import pytest

from mush import config as cfg, skillcheck
from mush.agents import skills
from mush.flows import graph, prompts

# the guard: a new built-in skill is added here on purpose (plans/skills-coverage.md, section C)
FOLDERS = ["cleanup", "debug", "design", "docs", "explain", "judge", "lean-code", "learn", "plan", "review", "ship",
           "skill", "test", "verify"]


def test_the_builtin_skills_are_the_master_skills():
    assert sorted(p.name for p in skills.SKILLS.iterdir() if p.is_dir()) == FOLDERS


@pytest.mark.parametrize("name", FOLDERS)
def test_a_builtin_skill_passes_the_skill_check(name):
    """The format rules live in mush.skillcheck (part 1): a built-in skill has no error and no warning."""
    assert [str(p) for p in skillcheck.check(skills.SKILLS / name)] == []


def test_every_builtin_job_has_a_valid_flow_and_lean_code_has_a_skill_flow():
    """The logic graph of the Skills tab draws each built-in job from its flow file (SPEC: Skills, flow files)."""
    jobs = sorted(skills.SKILLS.glob("*/jobs/*.md"))
    assert len(jobs) >= 64   # plans/skills-coverage.md, section C: 64 jobs at least
    assert {j.parent.parent.name for j in jobs} == set(FOLDERS) - {"lean-code"}   # lean-code has no jobs
    for job in jobs:
        flow = job.with_suffix(".flow.json")
        assert flow.is_file(), flow
        steps = len(skillcheck.steps(job.read_text(encoding="utf-8")))
        assert skillcheck.flow_check(flow.name, flow.read_text(encoding="utf-8"), steps) == [], flow
    lean = skills.SKILLS / "lean-code"
    assert skillcheck.flow_check("SKILL.flow.json", (lean / "SKILL.flow.json").read_text(encoding="utf-8"),
                                 len(skillcheck.steps((lean / "SKILL.md").read_text(encoding="utf-8")))) == []


def test_the_licences_move_with_their_text():
    for name, licence in (("lean-code", "LICENSE-ponytail"), ("plan", "LICENSE-grilling"),
                          ("debug", "LICENSE-superpowers"), ("test", "LICENSE-superpowers"),
                          ("design", "LICENSE-codebase-design")):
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


@pytest.mark.parametrize("role", ["learn", "digest", "note"])
def test_the_learning_roles_get_the_learn_skill_inline(role):
    """Their method moved into the skill learn: an inline call (no files) gets its rules, and learn its job too."""
    text, _ = skills.resolve(prompts.build(role, [("Input", "x")]), False)
    assert "# Skill: learn\n" in text and "Never record secrets" in text
    assert ("learn#rules\n\n## Goal" in text) == (role == "learn")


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
