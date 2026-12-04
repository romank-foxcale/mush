"""The built-in build flow: one planner, critics by size, a final plan, another writer, the review loop with fresh
reviewers (one job each, LGTM without a judge, fixes from the finders checked by the others) and the napkin."""

import re
from pathlib import Path

import pytest

from conftest import make_remote
from mush import cli, napkin, notes
from mush import workspace as ws
from mush.config import validate
from mush.flows import engine, prompts
from mush.flows.engine import Options
from mush.workspace import git
from test_flows import CLEAN, Agents, gate_on, runtime, writer

CONFIG = """
[agents]
a = { cli = "claude", model = "m" }
b = { cli = "codex", model = "m" }
c = { cli = "cursor", model = "m" }

[roles]
planner = "b"
critique = ["a", "c"]
judge = "c"
review = ["a", "b", "c"]
"""


@pytest.fixture
def space(tmp_path: Path) -> ws.Workspace:
    remote = make_remote(tmp_path / "remotes" / "app.git", {"README.md": "hi\n", "mush.toml": CONFIG})
    git(tmp_path, "clone", "--quiet", str(remote), str(tmp_path / "app"))
    ws.init(tmp_path / "app", [])
    return ws.load(tmp_path / "app")


def plan(size):
    return f"PLAN: SIZE {size}\n\n## Goal\n\nthe draft plan: write done into feature.txt\n"


LGTM = "CHECK: LGTM\n\n## Findings\n\nNone\n\n## Nits\n\n- feature.txt:1 · a nit\n"
BUG = ("CHECK: CHANGES 1\n\n## Findings\n\n### [BREAK] feature.txt:1 · the bug\nImpact: it breaks.\n"
       "Evidence: feature.txt:1 · bad\nFix: fix it.\n")


def team(**overrides):
    return Agents(**{"draft": plan("M"), "critique": "CRITIQUE: AGREE\n\n## Problems\n\nNone\n", "write": writer(),
                     "check": LGTM, "security": CLEAN, "summary": "All clean.", **overrides})


def job(request) -> str:
    return request.prompt.rsplit("## Your job", 1)[1].strip().splitlines()[0] if "## Your job" in request.prompt \
        else ""


def calls(agents, role):
    return [(agent, request) for r, agent, request in agents.calls if r == role]


def test_m_one_planner_one_critic_another_writer_three_jobs_and_lgtm_without_a_judge(space):
    agents = team()
    said = []
    run = engine.start(runtime(space, agents, said=said), "build", "add the feature", Options(yes=True))
    assert run.data["status"] == "done", run.data["reason"]
    assert [agent for agent, _ in calls(agents, "draft")] == ["b"]
    critics = calls(agents, "critique")
    assert len(critics) == 1 and critics[0][0] == "a" and job(critics[0][1]) == "TASK CHECK"
    assert "BEGIN PLAN" in critics[0][1].prompt and "the draft plan" in critics[0][1].prompt
    assert "plan-judge" not in agents.roles()  # every critic agrees: no judge call
    assert run.data["results"]["4"]["writer"] == "a"  # the planner b never writes; c cannot write
    assert "the draft plan" in calls(agents, "write")[0][1].prompt
    checks = {job(r): (agent, r.prompt) for agent, r in calls(agents, "check")}
    assert set(checks) == {"BREAK CHECK", "TASK CHECK", "PLAN CHECK"}
    assert {agent for agent, _ in checks.values()} == {"a", "b", "c"}
    assert "## Task" not in checks["BREAK CHECK"][1] and "## Plan" not in checks["BREAK CHECK"][1]
    assert "## Task" in checks["TASK CHECK"][1] and "## Plan" not in checks["TASK CHECK"][1]
    assert "## Plan" in checks["PLAN CHECK"][1] and "## Handoff" in checks["PLAN CHECK"][1]
    assert all("+done" in p for _, p in checks.values())
    prefixes = {p.split("## Changed files")[0] for _, p in checks.values()}
    assert len(prefixes) == 1  # the same start for every reviewer, so the provider can cache it
    assert "check-judge" not in agents.roles()  # every reviewer says LGTM
    assert run.data["results"]["5"]["review"] == "LGTM"
    assert any("LGTM after 1 round(s); nits" in s and "a nit" in s for s in said)
    assert {c.get("job") for c in run.data["calls"] if c["role"] == "check"} == set(checks)


def test_s_skips_the_critique_and_has_one_break_check(space):
    agents = team(draft=plan("S"))
    run = engine.start(runtime(space, agents), "build", "x", Options(yes=True))
    assert run.data["status"] == "done", run.data["reason"]
    assert "critique" not in agents.roles() and "plan-judge" not in agents.roles()
    assert [job(r) for _, r in calls(agents, "check")] == ["BREAK CHECK"]


def test_a_risky_diff_is_reviewed_as_l_with_a_gap_pass_and_size_flag_wins(space):
    agents = team(draft=plan("S"), write=writer(path="auth/feature.txt"))
    gate = gate_on(lambda folder: (True, "ok"))
    run = engine.start(runtime(space, agents, gate), "build", "x", Options(yes=True))
    assert run.data["status"] == "done", run.data["reason"]
    jobs = [job(r) for _, r in calls(agents, "check")]
    assert sorted(jobs) == ["BREAK CHECK", "GAP PASS", "PLAN CHECK", "TASK CHECK"]
    gap = next(r for _, r in calls(agents, "check") if job(r) == "GAP PASS").prompt
    assert "BEGIN CHECK A" in gap and "BEGIN CHECK C" in gap
    agents = team(draft=plan("L"))
    run = engine.start(runtime(space, agents), "build", "y", Options(yes=True, size="S"))
    assert run.data["status"] == "done", run.data["reason"]
    assert "critique" not in agents.roles() and len(calls(agents, "check")) == 1


def test_l_critics_disagree_and_the_judge_merges_the_plan(space):
    merged = "PLAN: MERGED\n\n## Reasoning\n\nok\n\n## Instructions for the writer\n\nTHE MERGED PLAN\n"
    agents = team(draft=plan("L"), plan_judge=merged,
                  critique=lambda agent, request, n: "CRITIQUE: CHANGES 1\n\n## Problems\n\n### missing\nImpact: x\n"
                  if agent == "c" else "CRITIQUE: AGREE\n")
    run = engine.start(runtime(space, agents), "build", "x", Options(yes=True))
    assert run.data["status"] == "done", run.data["reason"]
    assert sorted(job(r) for _, r in calls(agents, "critique")) == ["BREAK CHECK", "TASK CHECK"]
    judge_prompt = calls(agents, "plan-judge")[0][1].prompt
    assert "BEGIN CRITIQUE A" in judge_prompt and "BEGIN CRITIQUE B" in judge_prompt
    assert not re.search(r"\b(claude|codex|cursor)\b", judge_prompt.split("## Critiques", 1)[1])
    assert "THE MERGED PLAN" in calls(agents, "write")[0][1].prompt


def test_a_rejected_plan_stops_the_run(space):
    agents = team(draft=plan("M"), critique="CRITIQUE: CHANGES 1\n\n## Problems\n\n### x\n",
                  plan_judge="PLAN: REJECTED\n\n## Reasoning\n\nthe plan misses the task\n")
    run = engine.start(runtime(space, agents), "build", "x", Options(yes=True))
    assert run.data["status"] == "rejected" and "misses the task" in run.data["reason"]
    assert "write" not in agents.roles()


def finder_judge(lessons="- Check every caller after a change."):
    """A judge that confirms the finding of the review that reported one, by its anonymous label."""
    def judge(agent, request, n):
        label = re.search(r"BEGIN CHECK ([A-Z])\nJob: [A-Z ]+\n\nCHECK: CHANGES", request.prompt).group(1)
        return (f"VERDICT: CHANGES 1\n\n## Findings\n\n### F1 [BREAK] feature.txt:1 · the bug\nImpact: it breaks.\n"
                f"Fix: fix it.\nFound by: Check {label}\n\n## Nits\n\nNone\n\n## Refuted\n\nNone\n\n"
                f"## Lessons\n\n{lessons}\n")
    return judge


def test_a_finding_goes_round_the_team_and_the_recheck_says_lgtm(space):
    def check(agent, request, n):
        return BUG if job(request) == "BREAK CHECK" and n <= 3 else LGTM

    agents = team(check=check, check_judge=finder_judge(),
                  fix_propose="FIXES: 1\n\n### F1\nFix: PROPOSED FIX\nTest: none: text\n",
                  fix_check="FIX-CHECK: OBJECTIONS 1\n\n### F1\nObjection: it misses a case\nBetter fix: BETTER FIX\n",
                  write=writer(["done", "done!"]))
    gate = gate_on(lambda folder: (True, "ok"))
    said = []
    run = engine.start(runtime(space, agents, gate, said=said), "build", "x", Options(yes=True))
    assert run.data["status"] == "done", run.data["reason"]
    finder = next(agent for agent, r in calls(agents, "check") if job(r) == "BREAK CHECK")
    assert [agent for agent, _ in calls(agents, "fix-propose")] == [finder]
    assert sorted(agent for agent, _ in calls(agents, "fix-check")) == sorted({"a", "b", "c"} - {finder})
    fix_prompt = calls(agents, "write")[1][1].prompt
    assert "## Review fixes" in fix_prompt and "PROPOSED FIX" in fix_prompt and "BETTER FIX" in fix_prompt
    assert calls(agents, "write")[1][0] == run.data["results"]["4"]["writer"]  # the same writer fixes
    rechecks = [(agent, r) for agent, r in calls(agents, "check") if job(r) == "RECHECK"]
    assert len(rechecks) == 2 and rechecks[0][0] == finder and rechecks[1][0] != finder
    assert "## Fix diff" in rechecks[0][1].prompt and "+done!" in rechecks[0][1].prompt
    result = run.data["results"]["5"]
    assert result["review"] == "LGTM" and result["rounds"] == 2 and "+done!" in result["diff"]
    assert "+done!" in calls(agents, "security")[0][1].prompt  # security reviews the fixed diff
    lessons = napkin.load(space)
    assert [x.text for x in lessons] == ["Check every caller after a change."]
    first = run.data["loops"]["5"]["rounds"][0]
    assert sum(first["confirmed"].values()) == 1
    assert "Check every caller" in calls(agents, "write")[1][1].prompt  # every later prompt has the napkin


def test_open_findings_after_the_last_round_stop_the_run(space):
    agents = team(check=lambda agent, request, n: BUG if job(request) in ("BREAK CHECK", "RECHECK") else LGTM,
                  check_judge=lambda agent, request, n: (
                      "VERDICT: CHANGES 1\n\n## Findings\n\n### F1 [BREAK] feature.txt:1 · still broken\n"
                      "Found by: Check A\n\n## Lessons\n\n- Same lesson.\n"),
                  fix_propose="FIXES: 1\n\n### F1\nFix: x\n", fix_check="FIX-CHECK: AGREE\n",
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
                  fix_propose="FIXES: 0\n", fix_check="FIX-CHECK: AGREE\n", write=writer(["done", "done!"]))
    run = engine.start(runtime(space, agents, gate_on(lambda f: (True, "ok"))), "build", "x",
                       Options(yes=True, size="S"))
    first = run.data["loops"]["5"]["rounds"][0]
    assert not first["lgtm"] and "something is wrong" in first["findings"][0]["text"]


def test_solo_plans_writes_and_reviews_with_one_agent(space):
    agents = team(check=lambda agent, request, n: BUG if n == 1 else LGTM, write=writer(["done", "done!"]))
    run = engine.start(runtime(space, agents, gate_on(lambda f: (True, "ok"))), "build", "x",
                       Options(council=False, agent="b", yes=True))
    assert run.data["status"] == "done", run.data["reason"]
    assert {agent for _, agent, _ in agents.calls} == {"b"}
    assert "critique" not in agents.roles() and "check-judge" not in agents.roles()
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
    plan_check = next(r for _, r in calls(agents, "check") if job(r) == "PLAN CHECK").prompt
    assert "feature.txt:1 · unsure" in plan_check


def test_planner_is_never_the_writer(space):
    (space.root / "mush.toml").write_text(CONFIG.replace('planner = "b"', 'planner = "a"\nwrite = "b"'),
                                          encoding="utf-8")
    space = ws.load(space.root)
    run = engine.start(runtime(space, team()), "build", "x", Options(yes=True))
    assert run.data["results"]["4"]["writer"] == "b"
    assert validate({"agents": {"a": {"cli": "claude", "model": "m"}},
                     "roles": {"planner": "a", "write": "a"}}) == [
        "roles.write: 'a' is the planner; the writer must be another agent"]


def test_dry_run_names_who_does_each_step(space, monkeypatch, capsys):
    monkeypatch.chdir(space.root)
    assert cli.main(["--dry-run", "build", "x"]) == 0
    out = capsys.readouterr().out
    assert "1. draft (the plan): b" in out and "2. critique: a, c" in out and "3. plan-judge: c" in out
    assert "6. review loop: a, b, c, judge c, up to 3 round(s)" in out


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


def test_every_role_prompt_gets_the_napkin(space):
    napkin.add(space, ["Never trust the cache."], "x")
    agents = team()
    engine.start(runtime(space, agents), "build", "x", Options(yes=True))
    for role, _, request in agents.calls:
        if role != "summary":
            assert "Never trust the cache." in request.prompt, role


def test_a_resume_is_not_stopped_by_a_new_lesson(space):
    agents = team()
    run = engine.start(runtime(space, agents), "build", "x", Options())  # nobody approves: it waits
    assert run.data["status"] == "waiting"
    napkin.add(space, ["A new lesson."], "x")
    run = engine.resume(runtime(space, agents), "build", run.id, Options(yes=True))
    assert run.data["status"] == "done", run.data["reason"]


def test_every_new_role_has_a_reply_format():
    for role in ("draft", "critique", "plan-judge", "check", "check-judge", "fix-propose", "fix-check"):
        assert prompts.role_text(role) and role in prompts.HEADERS


def test_every_role_ends_with_the_plain_reply_skill_once():
    for role in prompts.HEADERS:
        text = prompts.role_text(role)
        assert text.count("# Skill: plain-reply") == 1, role
        assert "Keep every \"not\", \"never\", \"no\" and \"only\"" in text, role
    write = prompts.role_text("write")  # named skills keep their place before it
    assert write.index("# Skill: lean-code") < write.index("# Skill: tdd") < write.index("# Skill: plain-reply")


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

    agents = team(check=lambda agent, request, n: BUG if job(request) == "BREAK CHECK" and n <= 3 else LGTM,
                  check_judge=finder_judge(), fix_propose="FIXES: 1\n\n### F1\nFix: x\n",
                  fix_check="FIX-CHECK: AGREE\n", write=writer(["done", "done!"]))
    run = engine.start(runtime(space, agents, gate_on(lambda f: (True, "ok"))), "build", "x", Options(yes=True))
    assert run.data["status"] == "done", run.data["reason"]
    table = stats.jobs(space)
    finder = next(agent for agent, r in calls(agents, "check") if job(r) == "BREAK CHECK")
    assert table[f"check BREAK CHECK · {finder}"]["confirmed"] == 1
    assert sum(r["confirmed"] for r in table.values()) == 1 and len([k for k in table if "RECHECK" in k]) == 2
    assert any("per 1k tok" in line for line in stats.render_jobs(table))


def test_a_critic_that_drops_out_is_replaced_and_never_counts_as_agreement(space):
    """Real run 2026-12-03: cursor timed out on the plan's break check, the other critic agreed, and the plan
    went on as if both had. Now the missing job goes to another critic once."""
    def critique(agent, request, n):
        return "" if agent == "c" else "CRITIQUE: AGREE\n\n## Problems\n\nNone\n"

    agents = team(draft=plan("L"), critique=critique)
    run = engine.start(runtime(space, agents), "build", "x", Options(yes=True))
    assert run.data["status"] == "done", run.data["reason"]
    jobs = [(agent, job(r)) for agent, r in calls(agents, "critique")]
    assert ("a", "BREAK CHECK") in jobs and ("a", "TASK CHECK") in jobs  # a did the dropped break check too
    assert "missing" not in run.data


def test_a_check_that_no_agent_does_needs_the_person_even_with_yes(space):
    def critique(agent, request, n):
        return "" if job(request) == "BREAK CHECK" else "CRITIQUE: AGREE\n"

    said = []
    agents = team(draft=plan("L"), critique=critique)
    run = engine.start(runtime(space, agents, said=said), "build", "x", Options(yes=True))
    assert run.data["status"] == "waiting" and "these checks did not run: critique BREAK CHECK" in run.data["reason"]
    assert any("not checked: critique BREAK CHECK" in s for s in said)
    assert any("every critic that replied agrees" in e["text"] for e in run.events())
    run = engine.resume(runtime(space, agents, answers=[True]), "build", run.id, Options(yes=True))
    assert run.data["status"] == "done", run.data["reason"]


def test_a_review_job_that_drops_out_is_done_by_another_reviewer(space):
    def check(agent, request, n):
        return "" if agent == "c" and job(request) != "" else LGTM

    agents = team(check=check)
    run = engine.start(runtime(space, agents), "build", "x", Options(yes=True))
    assert run.data["status"] == "done", run.data["reason"]
    done = {job(r) for agent, r in calls(agents, "check") if agent != "c"}
    assert done == {"BREAK CHECK", "TASK CHECK", "PLAN CHECK"} and "missing" not in run.data
