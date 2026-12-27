"""The built-in build flow: one planner, critics by group, a final plan, another writer, the review loop with fresh
reviewers (one job each, LGTM without a judge, the writer fixes the confirmed findings) and the napkin."""

import re
from pathlib import Path

import pytest

from conftest import make_remote
from helpers import MODELS, by_role, config_text, set_flow
from mush import cli, napkin, notes
from mush import workspace as ws
from mush.config import validate
from mush.flows import engine, prompts
from mush.flows.engine import Options
from mush.workspace import git
from test_flows import CLEAN, Agents, gate_on, runtime, writer

ROLES = {"planner": "b", "critique": ["a", "c"], "judge": "c", "review": ["a", "b", "c"]}
# the team shape (planner, writer, reviewers as different agents) is a council; councils are off by default
CONFIG = config_text(MODELS, by_role(ROLES), "[flows.build]\ncouncil = true\n")


@pytest.fixture
def space(tmp_path: Path) -> ws.Workspace:
    remote = make_remote(tmp_path / "remotes" / "app.git", {"README.md": "hi\n", "mush.toml": CONFIG})
    git(tmp_path, "clone", "--quiet", str(remote), str(tmp_path / "app"))
    ws.init(tmp_path / "app", [])
    return ws.load(tmp_path / "app")


def plan(group):
    return f"PLAN: GROUP {group}\n\n## Goal\n\nthe draft plan: write done into feature.txt\n"


LGTM = "CHECK: LGTM\n\n## Findings\n\nNone\n\n## Nits\n\n- feature.txt:1 · a nit\n"
BUG = ("CHECK: CHANGES 1\n\n## Findings\n\n### [BREAK] feature.txt:1 · the bug\nImpact: it breaks.\n"
       "Evidence: feature.txt:1 · bad\nFix: fix it.\n")


def team(**overrides):
    return Agents(**{"draft": plan("C"), "critique": "CRITIQUE: AGREE\n\n## Problems\n\nNone\n", "write": writer(),
                     "check": LGTM, "security": CLEAN, "summary": "All clean.", **overrides})


def job(request) -> str:
    return request.prompt.rsplit("## Your job", 1)[1].strip().splitlines()[0] if "## Your job" in request.prompt \
        else ""


def calls(agents, role):
    return [(agent, request) for r, agent, request in agents.calls if r == role]


def test_c_one_planner_another_writer_two_jobs_and_lgtm_without_a_judge(space):
    """plans/flows.md step 5: no critique in build (the plan review is in `mush plan`); a C change gets the task
    job and the break job, from two different agents."""
    agents = team()
    said = []
    run = engine.start(runtime(space, agents, said=said), "build", "add the feature", Options(yes=True))
    assert run.data["status"] == "done", run.data["reason"]
    assert [agent for agent, _ in calls(agents, "draft")] == ["b"]
    assert "critique" not in agents.roles() and "plan-judge" not in agents.roles()
    assert "Another agent checked this plan" not in calls(agents, "write")[0][1].prompt  # the critic agrees
    assert run.data["nodes"]["write"]["result"]["writer"] == "a"  # the planner b never writes; c cannot write
    assert "the draft plan" in calls(agents, "write")[0][1].prompt
    checks = {job(r): (agent, r.prompt) for agent, r in calls(agents, "check")}
    assert set(checks) == {"review#break", "review#task"} and len(calls(agents, "check")) == 2
    assert len({agent for agent, _ in checks.values()}) == 2
    assert "## Task" not in checks["review#break"][1] and "## Plan" not in checks["review#break"][1]
    task_check = checks["review#task"][1]
    assert task_check.index("## Task") < task_check.index("## Plan") < task_check.index("## Handoff")
    assert all("+done" in p for _, p in checks.values())
    prefixes = {p.split("## Changed files")[0] for _, p in checks.values()}
    assert len(prefixes) == 1  # the same start for every reviewer, so the provider can cache it
    assert "check-judge" not in agents.roles()  # every reviewer says LGTM
    assert run.data["nodes"]["review"]["result"]["review"] == "LGTM" and "security" not in agents.roles()
    assert any("LGTM after 1 round(s); nits" in s and "a nit" in s for s in said)
    assert {c.get("job") for c in run.data["calls"] if c["role"] == "check"} == set(checks)


def test_nc_has_one_check_against_the_task(space):
    agents = team(draft=plan("NC"))
    run = engine.start(runtime(space, agents), "build", "x", Options(yes=True))
    assert run.data["status"] == "done", run.data["reason"]
    assert "critique" not in agents.roles() and "plan-judge" not in agents.roles()
    assert [job(r) for _, r in calls(agents, "check")] == ["review#task"]


def test_a_risky_diff_is_reviewed_as_c_with_both_jobs_and_group_flag_wins(space):
    agents = team(draft=plan("NC"), write=writer(path="auth/feature.txt"))
    gate = gate_on(lambda folder: (True, "ok"))
    run = engine.start(runtime(space, agents, gate), "build", "x", Options(yes=True))
    assert run.data["status"] == "done", run.data["reason"]
    jobs = [job(r) for _, r in calls(agents, "check")]
    assert sorted(jobs) == ["review#break", "review#task"]  # no gap pass
    agents = team(draft=plan("C"))
    run = engine.start(runtime(space, agents), "build", "y", Options(yes=True, group="NC"))
    assert run.data["status"] == "done", run.data["reason"]
    assert "critique" not in agents.roles() and len(calls(agents, "check")) == 1


@pytest.mark.parametrize("data, group", [({"group": "NC"}, "NC"), ({"size": "S"}, "NC"), ({"size": "M"}, "C"),
                                         ({"size": "L"}, "C"), ({}, "C")])
def test_a_run_saved_with_a_size_resumes_with_its_group(data, group):
    class Saved:
        pass
    saved = Saved()
    saved.data = data
    assert engine.Flow.group(saved) == group


@pytest.mark.parametrize("path", ["auth/x.py", "src/AuthService.cs", "db/migrations/001.sql", "app/secrets.py",
                                  ".github/workflows/ci.yml", "docker-compose.yml", "Dockerfile", "deploy.sh"])
def test_a_risky_path_is_risky(path):
    assert engine.risky(path)


@pytest.mark.parametrize("path", ["src/tokenizer.py", "composer.json", "docs/author.md", "prompts/lesson.md",
                                  "web/components/Card.tsx", "hushtoken/src/mask.rs"])
def test_a_path_that_only_contains_a_risky_word_is_not_risky(path):
    assert not engine.risky(path)


def test_the_plan_review_is_one_critic_and_the_person_sees_its_problems(space):
    agents = Agents(planner="PLAN: READY\n\n## Goal\n\nthe draft plan\n",
                    critique="CRITIQUE: CHANGES 1\n\n## Problems\n\n### step 2 · THE PROBLEM\nImpact: x\n")
    said = []
    run = engine.start(runtime(space, agents, said=said), "plan", "x", Options(yes=True))
    assert run.data["status"] == "done", run.data["reason"]
    assert [job(r) for _, r in calls(agents, "critique")] == ["plan#critique"]
    assert "BEGIN PLAN" in calls(agents, "critique")[0][1].prompt and "the draft plan" in calls(agents, "critique")[0][1].prompt
    assert "plan-judge" not in agents.roles()
    assert "THE PROBLEM" in open(run.data["saved_plan"], encoding="utf-8").read()   # the person approves it with the plan


def test_a_workspace_plan_judge_can_reject_the_plan(space):
    definition = engine.load_graph(space, 'build')
    # a workspace that wants a critic and a plan judge in build adds both to its own build flow
    definition['nodes'][2:2] = [{'id': 'critique', 'agent': 'critique', 'inputs': {'plan': 'draft'}},
                                {'id': 'plan-judge', 'agent': 'plan-judge'}]
    edge = next(e for e in definition['edges'] if e['from'] == 'draft')
    edge['to'] = 'critique'
    definition['edges'] += [{'from': 'critique', 'to': 'plan-judge'}, {'from': 'plan-judge', 'to': 'approve'}]
    set_flow(space, 'build', definition)
    agents = team(draft=plan('C'), critique='CRITIQUE: CHANGES 1\n\n## Problems\n\n### x\n',
                  plan_judge='PLAN: REJECTED\n\n## Reasoning\n\nthe plan misses the task\n')
    run = engine.start(runtime(space, agents), 'build', 'x', Options(yes=True))
    assert run.data['status'] == 'rejected' and 'misses the task' in run.data['reason']
    assert 'write' not in agents.roles()


def finder_judge(lessons="- Check every caller after a change."):
    """A judge that confirms the finding of the review that reported one, by its anonymous label."""
    def judge(agent, request, n):
        label = re.search(r"BEGIN CHECK ([A-Z])\nJob: [\w#-]+\n\nCHECK: CHANGES", request.prompt).group(1)
        return (f"VERDICT: CHANGES 1\n\n## Findings\n\n### F1 [BREAK] feature.txt:1 · the bug\nImpact: it breaks.\n"
                f"Fix: fix it.\nFound by: Check {label}\n\n## Nits\n\nNone\n\n## Refuted\n\nNone\n\n"
                f"## Lessons\n\n{lessons}\n")
    return judge


def test_a_finding_goes_to_the_writer_and_the_finder_rechecks(space):
    def check(agent, request, n):
        return BUG if job(request) == "review#break" and n <= 3 else LGTM

    agents = team(check=check, check_judge=finder_judge(), write=writer(["done", "done!"]))
    gate = gate_on(lambda folder: (True, "ok"))
    said = []
    run = engine.start(runtime(space, agents, gate, said=said), "build", "x", Options(yes=True))
    assert run.data["status"] == "done", run.data["reason"]
    finder = next(agent for agent, r in calls(agents, "check") if job(r) == "review#break")
    assert "fix-propose" not in agents.roles() and "fix-check" not in agents.roles()
    fix_prompt = calls(agents, "write")[1][1].prompt
    assert "## Review fixes" in fix_prompt and "### F1 [BREAK] feature.txt:1 · the bug" in fix_prompt
    assert "Fix: fix it." in fix_prompt
    assert calls(agents, "write")[1][0] == run.data["nodes"]["write"]["result"]["writer"]  # the same writer fixes
    rechecks = [(agent, r) for agent, r in calls(agents, "check") if job(r) == "review#recheck"]
    assert [agent for agent, _ in rechecks] == [finder]  # one recheck: the finder
    assert "## Fix diff" in rechecks[0][1].prompt and "+done!" in rechecks[0][1].prompt
    result = run.data["nodes"]["review"]["result"]
    assert result["review"] == "LGTM" and result["rounds"] == 2 and "+done!" in result["diff"]
    lessons = napkin.load(space)
    assert [x.text for x in lessons] == ["Check every caller after a change."]
    first = next(iter(run.data['loops'].values()))['rounds'][0]
    assert sum(first["confirmed"].values()) == 1
    assert "Check every caller" in calls(agents, "write")[1][1].prompt  # every later prompt has the napkin


def test_open_findings_after_the_last_round_stop_the_run(space):
    def judge(agent, request, n):
        label = re.search(r"BEGIN CHECK ([A-Z])\nJob: [\w#-]+\n\nCHECK: CHANGES", request.prompt).group(1)
        return ("VERDICT: CHANGES 1\n\n## Findings\n\n### F1 [BREAK] feature.txt:1 · still broken\n"
                f"Found by: Check {label}\n\n## Lessons\n\n- Same lesson.\n")

    agents = team(check=lambda agent, request, n: BUG if job(request) in ("review#break", "review#recheck") else LGTM,
                  check_judge=judge,
                  write=writer(["done", "done1", "done2", "done3"]))
    gate = gate_on(lambda folder: (True, "ok"))
    said = []
    run = engine.start(runtime(space, agents, gate, said=said), "build", "x", Options(yes=True))
    assert run.data["status"] == "stopped" and "1 finding(s) still open after 3 review round(s)" in run.data["reason"]
    report = (run.folder / "review.md").read_text(encoding="utf-8")
    assert "## Round 3: 1 finding(s)" in report and "still broken" in report
    assert agents.roles().count("write") == 3  # the change and two fix rounds; no fix after the last review
    assert "security" not in agents.roles()
    assert napkin.load(space)[0].seen == 3
    assert any(line.startswith("napkin: \"Same lesson.\" came back 2 times") for line in run.data["suggest"])


def test_a_judge_that_says_changes_without_readable_findings_is_not_lgtm(space):
    agents = team(check=lambda agent, request, n: BUG, check_judge="VERDICT: CHANGES 1\n\nsomething is wrong\n",
                  write=writer(["done", "done!"]))
    run = engine.start(runtime(space, agents, gate_on(lambda f: (True, "ok"))), "build", "x",
                       Options(yes=True, group="NC"))
    if run.data.get("handoff_version"):
        assert run.data["status"] == "failed" and "verdict count" in run.data["reason"]
        return
    first = next(iter(run.data['loops'].values()))['rounds'][0]
    assert not first["lgtm"] and "something is wrong" in first["findings"][0]["text"]


def test_solo_plans_writes_and_reviews_with_one_agent(space):
    agents = team(check=lambda agent, request, n: BUG if n == 1 else LGTM, write=writer(["done", "done!"]),
                  check_judge=finder_judge())
    run = engine.start(runtime(space, agents, gate_on(lambda f: (True, "ok"))), "build", "x",
                       Options(council=False, model="b", yes=True, group="NC"))
    assert run.data["status"] == "done", run.data["reason"]
    assert {agent for _, agent, _ in agents.calls} == {"b"}
    assert "critique" not in agents.roles() and "check-judge" in agents.roles()   # the judge verifies the finding
    assert "fix-propose" not in agents.roles() and agents.roles().count("check") == 2
    assert "the bug" in calls(agents, "write")[1][1].prompt


def test_a_writer_retry_that_fixes_the_gate_leaves_a_lesson(space):
    def write(agent, request, n):
        (request.trail / "feature.txt").write_text("done" if n > 1 else "wrong", encoding="utf-8")
        return "RESULT: DONE\n\n## Changes\n\nx\n\n## Handoff\n\n- feature.txt:1 · unsure\n\n" + \
            ("## Lesson\n\n- Read the gate output before the next edit.\n" if n > 1 else "")

    agents = team(write=write)
    run = engine.start(runtime(space, agents), "build", "x", Options(yes=True))
    assert run.data["status"] == "done", run.data["reason"]
    assert [x.text for x in napkin.load(space)] == ["Read the gate output before the next edit."]
    task_check = next(r for _, r in calls(agents, "check") if job(r) == "review#task").prompt
    assert "feature.txt:1 · unsure" in task_check


def test_planner_is_never_the_writer(space):
    (space.root / "mush.toml").write_text(config_text(MODELS, by_role({**ROLES, "planner": "a", "write": "b"}),
                                                      "[flows.build]\ncouncil = true\n"), encoding="utf-8")
    space = ws.load(space.root)
    run = engine.start(runtime(space, team()), "build", "x", Options(yes=True))
    assert run.data["nodes"]["write"]["result"]["writer"] == "b"
    assert validate({"models": {"a": {"cli": "claude", "model": "m"}},
                     "agents": {"draft": {"prompt": "builtin:draft", "model": "a"},
                                "writer": {"prompt": "builtin:write", "tools": "write", "model": "a"}}}) == [
        "agents.writer.model: 'a' is the model of agent 'draft'; the writer must be another model"]


def test_dry_run_names_who_does_each_step(space, monkeypatch, capsys):
    monkeypatch.chdir(space.root)
    assert cli.main(["--dry-run", "build", "x"]) == 0
    out = capsys.readouterr().out
    assert "1. draft (the plan): b" in out and "critique" not in out and "plan-judge" not in out
    assert "3. goals: skipped (off; [proof] goals = true turns it on)" in out and "6. review loop: a, b, c, judge c, up to 3 round(s)" in out


# ------------------------------------------------------------------ the napkin


def test_napkin_adds_counts_caps_and_is_not_a_note(space):
    assert napkin.add(space, ["- When X, do Y.", "None"], "a review finding") == []
    lesson = napkin.load(space)[0]
    assert lesson.text == "When X, do Y." and lesson.seen == 1 and lesson.source == "a review finding"
    reached = napkin.add(space, [f"[{lesson.id}]"], "a review finding")  # the judge names a napkin line by its id
    assert [x.seen for x in reached] == [2]
    napkin.add(space, ["when x do y"], "x")  # the same words count as the same lesson
    assert napkin.load(space)[0].seen == 3 and len(napkin.load(space)) == 1
    (space.root / "mush.toml").write_text(CONFIG + "\n[napkin]\nmax_lines = 2\n", encoding="utf-8")
    space = ws.load(space.root)
    napkin.add(space, ["Lesson two.", "Lesson three."], "x")
    texts = [x.text for x in napkin.load(space)]
    assert texts == ["When X, do Y.", "Lesson three."] or texts == ["When X, do Y.", "Lesson two."]
    assert notes.load(space) == [] and notes.validate(space, notes.load(space)) == []
    assert napkin.drop(space, napkin.load(space)[0].id) and len(napkin.load(space)) == 1
    assert validate({"napkin": {"max_lines": 0}}) == ["napkin.max_lines: a whole number, 1 or more"]


def test_every_role_prompt_gets_the_napkin_lessons_that_match_its_task(space):
    napkin.add(space, ["Never trust the cache."], "x")
    napkin.add(space, ["Pin the font files."], "x")   # does not match the task: recall leaves it out
    agents = team()
    engine.start(runtime(space, agents), "build", "clear the cache on deploy", Options(yes=True))
    for role, _, request in agents.calls:
        if role != "summary":
            assert "Never trust the cache." in request.prompt and "Pin the font" not in request.prompt, role


def test_a_resume_is_not_stopped_by_a_new_lesson(space):
    agents = team()
    run = engine.start(runtime(space, agents), "build", "x", Options())  # nobody approves: it waits
    assert run.data["status"] == "waiting"
    napkin.add(space, ["A new lesson."], "x")
    run = engine.resume(runtime(space, agents), "build", run.id, Options(yes=True))
    assert run.data["status"] == "done", run.data["reason"]


def test_every_new_role_has_a_reply_format():
    for role in ("draft", "critique", "plan-judge", "check", "check-judge"):
        assert prompts.role_text(role) and role in prompts.HEADERS


def test_napkin_verb_lists_adds_and_drops(space, monkeypatch, capsys):
    monkeypatch.chdir(space.root)
    assert cli.main(["napkin"]) == 0 and "no lessons yet" in capsys.readouterr().out
    assert cli.main(["napkin", "add", "Run", "the", "gate", "first."]) == 0
    lesson = napkin.load(space)[0]
    assert lesson.text == "Run the gate first." and lesson.source == "the person"
    assert cli.main(["napkin"]) == 0 and f"[{lesson.id}] seen 1" in capsys.readouterr().out
    assert cli.main(["napkin", "drop", lesson.id]) == 0 and napkin.load(space) == []
    assert cli.main(["napkin", "drop", lesson.id]) == 1


def test_stats_per_job_counts_confirmed_findings(space):
    from mush.plugins import stats

    agents = team(check=lambda agent, request, n: BUG if job(request) == "review#break" and n <= 3 else LGTM,
                  check_judge=finder_judge(), write=writer(["done", "done!"]))
    run = engine.start(runtime(space, agents, gate_on(lambda f: (True, "ok"))), "build", "x", Options(yes=True))
    assert run.data["status"] == "done", run.data["reason"]
    table = stats.jobs(space)
    finder = next(agent for agent, r in calls(agents, "check") if job(r) == "review#break")
    assert table[f"check review#break · {finder}"]["confirmed"] == 1
    assert sum(r["confirmed"] for r in table.values()) == 1 and len([k for k in table if "review#recheck" in k]) == 1
    assert any("per 1k tok" in line for line in stats.render_jobs(table))


def test_a_critic_that_drops_out_is_replaced_and_never_counts_as_agreement(space):
    """Real run 2026-12-03: cursor timed out on the plan's break check, the other critic agreed, and the plan
    went on as if both had. Now the missing job goes to another critic once."""
    def critique(agent, request, n):
        return "" if agent == "a" else "CRITIQUE: AGREE\n\n## Problems\n\nNone\n"

    agents = Agents(planner="PLAN: READY\n\n## Goal\n\nx\n", critique=critique)   # the critic is in `mush plan`
    run = engine.start(runtime(space, agents), "plan", "x", Options(yes=True, council=True))
    assert run.data["status"] == "done", run.data["reason"]
    jobs = [(agent, job(r)) for agent, r in calls(agents, "critique")]
    assert jobs[0] == ("a", "plan#critique") and jobs[-1] == ("c", "plan#critique")  # c took the dropped job
    assert "missing" not in run.data


def test_a_check_that_no_agent_does_needs_the_person_even_with_yes(space):
    def critique(agent, request, n):
        return ""  # no critic ever answers

    said = []
    agents = Agents(planner="PLAN: READY\n\n## Goal\n\nx\n", critique=critique)
    run = engine.start(runtime(space, agents, said=said), "plan", "x", Options(yes=True))
    assert run.data["status"] == "waiting" and "these checks did not run: critique plan#critique" in run.data["reason"]
    run = engine.resume(runtime(space, agents, answers=[True]), "plan", run.id, Options(yes=True))
    assert run.data["status"] == "done", run.data["reason"]


def test_a_review_job_that_drops_out_is_done_by_another_reviewer(space):
    dropped = []

    def check(agent, request, n):
        if job(request) == "review#task" and (not dropped or agent == dropped[0]):
            dropped.append(agent)
            return ""  # this agent never answers the task check, also not after the format reminder
        return LGTM

    agents = team(check=check)
    run = engine.start(runtime(space, agents), "build", "x", Options(yes=True))
    assert run.data["status"] == "done", run.data["reason"]
    task_checks = [agent for agent, r in calls(agents, "check") if job(r) == "review#task"]
    assert task_checks[-1] != dropped[0] and "missing" not in run.data
