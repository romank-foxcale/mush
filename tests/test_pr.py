"""`mush pr`: the extra-checks question and the loop (draft → council review → decisions → fixes → ready)."""

import json
from pathlib import Path

import pytest

from mush import config as cfg
from mush import guide, pr, review, trails
from mush import workspace as ws
from mush.flows.engine import Options
from mush.workspace import WorkspaceError, git, git_out
from test_flows import Agents, runtime, space  # noqa: F401 - space is a fixture
from test_review import make_pr

CLEAN = "VERDICT: CLEAN\n\n## Findings\n\nNone\n\n## Refuted\n\nNone\n"
ONE = ("VERDICT: 1 finding(s)\n\n## Findings\n\n[SCOPE] README.md:3 · still names the old versions. Fix: update it.\n"
       "Evidence: README.md:3 · says 1.0\nFound by: A\n\n## Refuted\n\n"
       "Review B · today is 2025-01-01 · the date is wrong, the code is right\n")
TWO = ("VERDICT: 2 finding(s)\n\n## Findings\n\n[BREAK] app.py:1 · crashes on empty input. Fix: guard it.\n"
       "Evidence: app.py:1 · no check\n\n[RULE] app.py:2 · breaks no-attribution (unconfirmed: the hook output)\n"
       "\n## Refuted\n\nNone\n")


class FakeGh:
    """gh for one PR: the head is what the trail has, so the loop never waits."""

    def __init__(self, folder: Path, number: int = 5, existing: list | None = None, body: str = "old body"):
        self.folder, self.number, self.existing, self.body = folder, number, existing or [], body
        self.calls: list[list[str]] = []
        self.bodies: list[str] = []   # the text of each --body-file, read before mush deletes the file

    def __call__(self, args, cwd):
        self.calls.append(args)
        if "--body-file" in args:
            self.bodies.append(Path(args[args.index("--body-file") + 1]).read_text(encoding="utf-8"))
        if args[:2] == ["pr", "view"] and "headRefOid" in args:
            return json.dumps({"headRefOid": git_out(self.folder, "rev-parse", "HEAD")})
        if args[:2] == ["pr", "view"] and "body" in args:
            return json.dumps({"body": self.body})
        if args[:2] == ["pr", "list"]:
            return json.dumps(self.existing)
        if args[:2] == ["pr", "create"]:
            return f"https://github.com/acme/app/pull/{self.number}\n"
        return ""

    def did(self, *verb):
        return [c for c in self.calls if c[:len(verb)] == list(verb)]


class Reviews:
    """Scripted review verdicts, one per round; records the known decisions each round got."""

    def __init__(self, *verdicts):
        self.verdicts, self.known = list(verdicts), []

    def __call__(self, the_pr, known):
        self.known.append(known)
        n = len(self.known)
        return f"run-{n}", git_out(the_pr.folder, "rev-parse", "HEAD"), self.verdicts[min(n, len(self.verdicts)) - 1]


def fixer(the_pr, flow, task):
    """A fix or build run that changes a file in the trail and finishes."""
    path = the_pr.folder / "fixes.txt"
    path.write_text((path.read_text(encoding="utf-8") if path.exists() else "") + flow + "\n", encoding="utf-8")
    return True, f"{flow}-run"


def with_config(space, extra):
    (space.root / "mush.toml").write_text((space.root / "mush.toml").read_text(encoding="utf-8") + extra,
                                          encoding="utf-8")
    return ws.load(space.root)


def trail(space, name="feat"):
    folder = trails.open_trail(space, name)["app"]
    (folder / "feature.txt").write_text("done\n", encoding="utf-8")
    git(folder, "add", "-A")
    git(folder, "commit", "--quiet", "-m", "Add the feature\n\nThe body of the change.")
    return folder


def tools_for(gh, reviews=None, flow=fixer, pushes=None):
    pushes = pushes if pushes is not None else []
    return pr.Tools(gh, reviews or Reviews(CLEAN), flow, lambda the_pr: pushes.append(
        git_out(the_pr.folder, "rev-parse", "HEAD")), sleep=lambda s: None)


def a_pr(space, number=5):
    the_pr = pr.pick(space, "feat", None)
    the_pr.number, the_pr.url = number, f"https://github.com/acme/app/pull/{number}"
    return the_pr


# ------------------------------------------------------------ the question


@pytest.mark.parametrize("mode, yes, answer, asked, checks", [
    (None, False, True, True, True),       # no setting: ask
    ("ask", False, True, True, True),
    ("ask", False, False, True, False),
    ("ask", False, None, True, False),     # nobody to answer: no checks
    ("ask", True, True, False, False),     # --yes: no question, the setting or never
    (None, True, True, False, False),
    ("always", False, False, False, True),
    ("always", True, False, False, True),
    ("never", False, True, False, False),
    ("never", True, True, False, False),
])
def test_the_question_is_shown_only_for_ask_with_a_person(mode, yes, answer, asked, checks):
    questions = []

    def confirm(question):
        questions.append(question)
        return answer

    assert pr.wants_checks(mode, yes, confirm) is checks
    assert questions == ([pr.QUESTION] if asked else [])


def test_the_setting_per_repo_wins_and_bad_values_are_errors(space):
    assert pr.settings(space, "app") == pr.Settings(None, 3, [])
    space = with_config(space, '\n[flows.pr]\nextra_checks = "never"\nmax_rounds = 2\nreviewers = ["dana"]\n')
    assert pr.settings(space, "app") == pr.Settings("never", 2, ["dana"])
    data = {"flows": {"pr": {"extra_checks": "sometimes", "max_rounds": 0, "reviewers": "dana", "x": 1}},
            "repos": {"api": {"url": "u", "extra_checks": "maybe"}}}
    errors = cfg.validate(data)
    assert "flows.pr.x: unknown key 'x'" in errors
    assert "flows.pr.extra_checks: one of ask, always, never" in errors
    assert "flows.pr.max_rounds: a whole number, 1 or more" in errors
    assert "flows.pr.reviewers: a list of musher ids or GitHub logins" in errors
    assert "repos.api.extra_checks: one of ask, always, never" in errors
    assert cfg.validate({"flows": {"pr": {"extra_checks": "always"}},
                         "repos": {"api": {"url": "u", "extra_checks": "ask"}}}) == []


def test_without_extra_checks_the_pr_opens_ready_and_nothing_else_runs(space):
    trail(space)
    gh = FakeGh(trails.path(space, "feat", "app"))
    reviews, pushes, said = Reviews(ONE), [], []
    status = pr.open_pr(runtime(space, Agents(), answers=[False, True], said=said), pr.Options("feat"),
                        tools_for(gh, reviews, pushes=pushes))
    assert status == "open" and len(pushes) == 1 and reviews.known == []
    create = gh.did("pr", "create")[0]
    assert "--draft" not in create and create[create.index("--title") + 1] == "Add the feature"
    assert not gh.did("pr", "ready") and not gh.did("pr", "edit")


def test_with_yes_and_no_setting_there_is_no_question_and_no_draft(space):
    trail(space)
    gh = FakeGh(trails.path(space, "feat", "app"))
    rt = runtime(space, Agents())  # no answers: any question would get None
    asked = []
    rt.confirm = lambda q: asked.append(q)
    assert pr.open_pr(rt, pr.Options("feat", yes=True), tools_for(gh)) == "open"
    assert asked == [] and "--draft" not in gh.did("pr", "create")[0]


def test_no_push_without_a_yes(space):
    trail(space)
    gh, pushes = FakeGh(trails.path(space, "feat", "app")), []
    status = pr.open_pr(runtime(space, Agents(), answers=[True, False]), pr.Options("feat"),
                        tools_for(gh, pushes=pushes))
    assert status == "not pushed" and pushes == [] and gh.calls == []


def test_a_title_with_attribution_is_refused_before_any_push(space):
    trail(space)
    gh = FakeGh(trails.path(space, "feat", "app"))
    with pytest.raises(ws.WorkspaceError, match="credits someone"):
        pr.open_pr(runtime(space, Agents(), answers=[True, True]),
                   pr.Options("feat", body="Co-authored-by: Bot <b@x>"), tools_for(gh))
    assert gh.calls == []


# ------------------------------------------------------------ the loop


def test_a_clean_first_review_asks_once_then_sets_ready_and_requests_the_lead(space):
    trail(space)
    gh, reviews = FakeGh(trails.path(space, "feat", "app")), Reviews(CLEAN)
    said = []
    # extra checks? yes; push? yes; ready? yes
    status = pr.open_pr(runtime(space, Agents(), answers=[True, True, True], said=said), pr.Options("feat"),
                        tools_for(gh, reviews))
    assert status == "ready" and len(reviews.known) == 1
    assert "--draft" in gh.did("pr", "create")[0]
    assert gh.did("pr", "ready") == [["pr", "ready", "5"]]
    assert gh.did("pr", "edit") == [["pr", "edit", "5", "--add-reviewer", "r"]]  # the workspace lead's login
    record = json.loads((space.state / "prs" / "app-5.json").read_text(encoding="utf-8"))
    assert record["status"] == "ready" and record["rounds"][0]["run"] == "run-1"


@pytest.mark.parametrize("answer", [False, None])
def test_no_ready_and_no_reviewer_request_without_a_yes(space, answer):
    trail(space)
    gh = FakeGh(trails.path(space, "feat", "app"))
    rt = runtime(space, Agents())
    rt.confirm = lambda q: answer
    status = pr.loop(rt, a_pr(space), tools_for(gh), 3, ["d"])
    assert status == "draft"
    assert not gh.did("pr", "ready") and not gh.did("pr", "edit")


def test_findings_are_shown_with_mush_s_check_and_fixes_are_pushed_then_reviewed_again(space):
    trail(space)
    folder = trails.path(space, "feat", "app")
    gh, reviews, pushes, said = FakeGh(folder), Reviews(TWO, CLEAN), [], []
    rt = runtime(space, Agents(), answers=[True], replies=["f", "b"], said=said)
    status = pr.loop(rt, a_pr(space), tools_for(gh, reviews, pushes=pushes), 3, ["d"])
    assert status == "ready" and len(reviews.known) == 2
    text = "\n".join(said)
    assert "Finding 1 (mush's check: confirmed)" in text and "Finding 2 (mush's check: not checked)" in text
    log = git_out(folder, "log", "--format=%s", "-3").splitlines()
    assert log[:2] == ["Fix review finding: [RULE] app.py:2 · breaks no-attribution (unconfirmed: the hook output)",
                       "Fix review finding: [BREAK] app.py:1 · crashes on empty input. Fix: guard it."]
    assert pushes == [git_out(folder, "rev-parse", "HEAD")]  # one push for the round's two fix commits
    record = json.loads((space.state / "prs" / "app-5.json").read_text(encoding="utf-8"))
    assert [f["decision"] for f in record["rounds"][0]["findings"]] == ["fix", "build"]
    assert "Round 2" in (space.state / "prs" / "app-5.md").read_text(encoding="utf-8")


def test_refuted_and_accepted_findings_go_to_the_next_round_and_are_not_asked_again(space):
    trail(space)
    gh = FakeGh(trails.path(space, "feat", "app"))
    reviews = Reviews(TWO, TWO)  # the council raises the same two again
    # round 1: refute the first, fix the second; round 2: both match known decisions or the fix
    rt = runtime(space, Agents(), answers=[True], replies=["r", "the guard is in the caller", "f", "a", "a limit"])
    status = pr.loop(rt, a_pr(space), tools_for(gh, reviews), 3, ["d"])
    assert status == "ready"
    assert reviews.known[0] == ""
    assert reviews.known[1] == ("- Refuted by the person: [BREAK] app.py:1 · crashes on empty input. Fix: guard it. "
                                "Reason: the guard is in the caller")
    record = json.loads((space.state / "prs" / "app-5.json").read_text(encoding="utf-8"))
    second = record["rounds"][1]["findings"]
    assert second[0]["decision"] == "refute" and second[0]["reason"] == "the guard is in the caller"  # not asked
    assert second[1]["decision"] == "accept"


def test_the_loop_stops_at_the_round_limit_and_the_pr_stays_a_draft(space):
    trail(space)
    gh, reviews, said = FakeGh(trails.path(space, "feat", "app")), Reviews(ONE), []
    rt = runtime(space, Agents(), answers=[True], replies=["b", "b"], said=said)
    status = pr.loop(rt, a_pr(space), tools_for(gh, reviews), 2, ["d"])
    assert status == "stopped" and len(reviews.known) == 2  # two reviews, never a third
    assert not gh.did("pr", "ready") and not gh.did("pr", "edit")
    assert "the round limit (2) is reached" in "\n".join(said)
    assert "build, not reviewed again: [SCOPE] README.md:3" in "\n".join(said)
    assert json.loads((space.state / "prs" / "app-5.json").read_text(encoding="utf-8"))["status"] == "stopped"


def test_with_nobody_to_decide_the_loop_stops_and_reports(space):
    trail(space)
    gh, said = FakeGh(trails.path(space, "feat", "app")), []
    status = pr.loop(runtime(space, Agents(), said=said), a_pr(space), tools_for(gh, Reviews(ONE)), 3, ["d"])
    assert status == "stopped" and "open: [SCOPE] README.md:3" in "\n".join(said)
    assert not gh.did("pr", "ready")


def test_a_fix_run_that_does_not_finish_stops_the_loop(space):
    trail(space)
    gh, pushes = FakeGh(trails.path(space, "feat", "app")), []
    rt = runtime(space, Agents(), answers=[True], replies=["f"])
    status = pr.loop(rt, a_pr(space), tools_for(gh, Reviews(ONE), lambda p, f, t: (False, "r1 (gate failed)"),
                                                 pushes), 3, ["d"])
    assert status == "stopped" and pushes == [] and not gh.did("pr", "ready")


def test_a_pr_text_change_is_shown_and_made_only_after_a_yes(space):
    trail(space)
    gh = FakeGh(trails.path(space, "feat", "app"), body="Criterion: every input.\n")
    the_pr = a_pr(space)
    body = space.state / "prs" / "app-5-body.md"

    def edit(question):
        if "Edit the PR text" in question:
            body.write_text("Criterion: every non-empty input.\n", encoding="utf-8")
            return ""
        return {"Finding 1": "t"}.get(question.split(":")[0], "a")

    said = []
    rt = runtime(space, Agents(), said=said)
    rt.ask, answers = edit, [False]  # the first yes/no: edit the PR? no
    rt.confirm = lambda q: answers.pop(0) if answers else True
    # round 1: t, no -> menu again: t, yes -> edited; round 2 clean -> ready? yes
    status = pr.loop(rt, the_pr, tools_for(gh, Reviews(ONE, CLEAN)), 3, ["d"])
    assert status == "ready"
    assert "-Criterion: every input.\n+Criterion: every non-empty input." in "\n".join(said)
    assert len(gh.did("pr", "edit", "5", "--body-file")) == 1


def test_reviewers_come_from_the_setting_or_the_lead_and_never_the_opener(space):
    trail(space)
    the_pr = a_pr(space)
    assert pr.reviewers(the_pr, [], None) == ["r"]
    assert pr.reviewers(the_pr, [], "roman") == []  # roman leads the workspace and opens the PR
    assert pr.reviewers(the_pr, ["dana", "someone", "roman"], "roman") == ["d", "someone"]


def test_parse_maps_the_judge_output_to_mush_s_check():
    findings, refuted = pr.parse(TWO)
    assert [f.check for f in findings] == ["confirmed", "not checked"]
    assert findings[0].text.splitlines()[1] == "Evidence: app.py:1 · no check"
    assert pr.parse(CLEAN) == ([], [])
    _, refuted = pr.parse(ONE)
    assert refuted == ["Review B · today is 2025-01-01 · the date is wrong, the code is right"]
    assert [f.check for f in pr.parse(ONE, council=False)[0]] == ["not checked"]


def test_pick_needs_a_commit_and_a_clean_trail(space):
    trails.open_trail(space, "feat")
    with pytest.raises(ws.WorkspaceError, match="no commit to push"):
        pr.pick(space, "feat", None)
    folder = trail(space)
    (folder / "loose.txt").write_text("x", encoding="utf-8")
    with pytest.raises(ws.WorkspaceError, match="not committed"):
        pr.pick(space, "feat", None)


# ------------------------------------------------------------ the review gets the known decisions


def test_the_review_council_and_its_judge_get_the_known_decisions(tmp_path):
    space, fake_gh, _ = make_pr(tmp_path)
    team = Agents(review="FINDINGS: 0\n\n## Findings\n\nNone\n", review_judge=CLEAN)
    known = "- Refuted by the person: [BREAK] db/m.sql:1 · drops the table. Reason: the table is empty"
    run = review.review(runtime(space, team), "7", Options(council=True), run_gh=fake_gh, known=known)
    assert run.data["status"] == "done"
    for role in ("review", "review-judge"):
        prompt = next(r.prompt for name, _, r in team.calls if name == role)
        assert f"## Known decisions\n\nBEGIN DECISIONS\n{known}\nEND DECISIONS" in prompt
    plain = Agents(review="FINDINGS: 0\n\n## Findings\n\nNone\n", review_judge=CLEAN)
    review.review(runtime(space, plain), "7", Options(council=True), run_gh=fake_gh)
    assert "## Known decisions" not in plain.calls[0][2].prompt


def test_the_guide_describes_the_question(space):
    text = guide.section(space.config)
    assert "`mush pr [trail]`" in text and pr.QUESTION in text
    assert "Never set a PR ready for review and never request reviewers without the person's yes" in text
    assert pr.QUESTION in guide.skill(space.config)


def test_a_pr_closes_the_task_and_the_parts_left_become_debts_with_their_reason(space):
    """plans/core.md, B: a PR means the task is done; a part left with no reason stops the push."""
    from mush import debts, tasks
    from mush.flows import runs
    trail(space)
    folder = space.state / "runs" / "r1"
    folder.mkdir(parents=True)
    data = {"id": "r1", "flow": "do", "task": "Add the feature", "trail": "feat", "status": "done", "nodes": {}, "calls": [],
            "left": [{"summary": "Excel export", "why": "", "fix_when": "", "files": []}]}
    runs.Run(folder, data).save()
    task, _ = tasks.link_run(space, data)
    run = runs.load(space, "r1")
    run.data["task_id"] = task.id
    run.save()
    gh = FakeGh(trails.path(space, "feat", "app"))
    with pytest.raises(ws.WorkspaceError, match="left with no reason"):
        pr.open_pr(runtime(space, Agents()), pr.Options("feat", yes=True), tools_for(gh))
    run.data["left"][0]["why"] = "the customer has not chosen the Excel format yet"
    run.data["left"][0]["fix_when"] = "the customer chooses the format"
    run.save()
    said = []
    assert pr.open_pr(runtime(space, Agents(), said=said), pr.Options("feat", yes=True), tools_for(gh)) == "open"
    task = tasks.get(space, task.id)
    assert task.status == "done" and task.get("debts") == [f"{task.id}-D1"] and task.get("prs")
    debt = debts.load(space, f"{task.id}-D1")
    assert debt.get("summary") == "Excel export" and "has not chosen" in debt.body
    assert debt.get("fix_when") == "the customer chooses the format"
    assert any("is done with PR" in line for line in said)


# ------------------------------------------------------------ ship-check (plans/flows.md step 6)


def test_ship_check_runs_the_gate_when_the_tree_has_no_stamp_and_stops_on_a_fail(space):
    trail(space)
    gh, pushes = FakeGh(trails.path(space, "feat", "app")), []
    gates = []
    tools = tools_for(gh, pushes=pushes)
    tools.check = lambda the_pr: gates.append(the_pr.trail) or False
    with pytest.raises(WorkspaceError, match="not pushed \\(ship-check\\): the gate does not pass"):
        pr.open_pr(runtime(space, Agents()), pr.Options("feat", yes=True), tools)
    assert gates == ["feat"] and pushes == []


def test_ship_check_stops_a_secret_and_writes_the_evidence_into_the_body(space):
    from mush.gates import stamps
    folder = trail(space)
    tree = git_out(folder, "rev-parse", "HEAD^{tree}")
    stamps.record(space, tree, "app", {"linux": "passed"})
    gh = FakeGh(trails.path(space, "feat", "app"))
    tools = tools_for(gh)
    tools.check = lambda the_pr: True
    assert pr.open_pr(runtime(space, Agents()), pr.Options("feat", yes=True), tools) == "open"
    assert gh.bodies and "## How it was checked\n\n- Gate: passed on" in gh.bodies[-1]

    (folder / "config.py").write_text('token = "ghp_' + "a" * 36 + '"\n', encoding="utf-8")
    git(folder, "add", "-A")
    git(folder, "commit", "--quiet", "-m", "config")
    with pytest.raises(WorkspaceError, match="a secret in the branch"):
        pr.open_pr(runtime(space, Agents()), pr.Options("feat", yes=True), tools)
