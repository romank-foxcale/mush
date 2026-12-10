"""WP12: the plugin interface, `mush stats`, `mush learn` and thread judging, with fake agents and a fake gh."""

import json
import re
from pathlib import Path

import pytest

from mush import cli, notes, plugins
from mush import config as cfg
from mush import workspace as ws
from mush.agents import Reply, Usage
from mush.flows import engine
from mush.flows.engine import Options
from mush.plugins import github, learn, stats, threads
from test_flows import CONFIG, build_agents, runtime
from test_review import make_pr

PLUGINS = '\n[plugins]\nuse = ["stats", "learn", "threads"]\n'


def node(number, threads_=(), reviews=(), comments=(), author="pat"):
    return {"number": number, "title": f"PR {number}", "url": f"https://github.com/acme/app/pull/{number}",
            "author": {"login": author},
            "reviewThreads": {"nodes": [
                {"isResolved": t.get("resolved", False), "isOutdated": t.get("outdated", False), "path": t["path"],
                 "line": t.get("line", 1), "comments": {"nodes": [
                     {"databaseId": 100 * number + n, "author": {"login": who}, "body": body,
                      "diffHunk": "@@ -1 +1 @@\n+x"} for n, (who, body) in enumerate(t["comments"])]}}
                for t in threads_]},
            "reviews": {"nodes": [{"databaseId": 9, "author": {"login": w}, "body": b} for w, b in reviews]},
            "comments": {"nodes": [{"databaseId": 8, "author": {"login": w}, "body": b} for w, b in comments]}}


THREADS = node(7, [
    {"path": "db/m.sql", "comments": [("dana", "This drops the table without a backup. @pat")]},
    {"path": "db/m.sql", "comments": [("eli", "No down step."), ("pat", "Added one in m.sql:2.")]},
], comments=[("eli", "Please rename the file."), ("pat", "an author comment is no claim")])


def with_gh(fake_gh, graphql, posts):
    def run_gh(args, cwd):
        if args[:2] == ["api", "graphql"]:
            return json.dumps({"data": graphql(args)})
        if args[:1] == ["api"] or args[:2] == ["pr", "comment"]:
            posts.append(args)
            return "{}"
        return fake_gh(args, cwd)
    return run_gh


class Team:
    """Fake agents by role; each script gets (agent, prompt, n) and returns the reply text."""

    def __init__(self, **scripts):
        self.scripts = scripts
        self.calls = []

    def __call__(self, agent, request):
        first = request.prompt.splitlines()[0]
        role = {"# Thread sceptic": "sceptic", "# Thread judge": "judge", "# Review learner": "learn"}[first]
        self.calls.append((role, agent, request))
        n = sum(1 for r, _, _ in self.calls if r == role)
        return Reply(agent, self.scripts[role](agent, request.prompt, n), "", Usage(4, 0, 2), 1, 0.1, [])

    def roles(self):
        return [r for r, _, _ in self.calls]


def verdict(tag, reply="Thanks; see db/m.sql:1.", evidence="- db/m.sql:1 · the drop has no backup"):
    return f"VERDICT: {tag}\n\nEVIDENCE:\n{evidence}\nREPLY:\n{reply}\n"


def sceptic(agent, prompt, n):
    if "drops the table" in prompt:
        return verdict("VALID")
    if "No down step" in prompt:
        return verdict("ADDRESSED" if agent == "a" else "NOT-ADDRESSED")
    return "I think it is a preference." if agent == "a" else verdict("PREFERENCE", evidence="- naming only")


def judge(agent, prompt, n):
    if "No down step" in prompt:
        return verdict("ADDRESSED", "The down step is at db/m.sql:2.")
    return verdict("PREFERENCE", "Your call. Generated with a tool.", "- Review B · naming only")


@pytest.fixture
def pr_space(tmp_path, monkeypatch):
    space, fake_gh, head = make_pr(tmp_path)
    (space.root / "mush.toml").write_text(CONFIG + PLUGINS, encoding="utf-8")
    monkeypatch.setattr(github, "slug", lambda base: "acme/app")
    return ws.load(space.root), fake_gh


def ctx_for(space, team, answers=None, said=None):
    return plugins.Context(space, lambda: runtime(space, team, answers=answers, said=said))


def test_two_sceptics_agree_or_the_judge_settles_a_split(pr_space):
    space, fake_gh = pr_space
    posts = []
    team = Team(sceptic=sceptic, judge=judge)
    run = threads.threads(ctx_for(space, team), "7", None, with_gh(fake_gh, lambda a: {"repository": {
        "pullRequest": THREADS}}, posts), confirm=lambda q: None)
    verdicts = run.data["verdicts"]
    assert {k: (v["verdict"], v["how"]) for k, v in verdicts.items()} == {
        "app#7/T1": ("VALID", "agreed"), "app#7/T2": ("ADDRESSED", "judge"), "app#7/C1": ("PREFERENCE", "judge")}
    assert verdicts["app#7/C1"]["tags"] == [None, "PREFERENCE"]  # one sceptic gave no usable verdict
    assert team.roles() == ["sceptic"] * 2 + ["sceptic"] * 2 + ["judge"] + ["sceptic"] * 2 + ["judge"]
    cases = [c[2].prompt.split("## Case\n\n", 1)[1].split("\n")[0] for c in team.calls if c[0] == "sceptic"]
    assert cases == ["Case: comment"] * 2 + ["Case: reply"] * 2 + ["Case: comment"] * 2
    text = (run.folder / "threads.md").read_text(encoding="utf-8")
    assert "## app#7/T2 · ADDRESSED (judge)" in text and "> The down step is at db/m.sql:2." in text
    assert posts == []  # nobody confirmed


def test_people_are_labels_and_comment_bodies_are_not_stored(pr_space):
    space, fake_gh = pr_space
    team = Team(sceptic=sceptic, judge=judge)
    run = threads.threads(ctx_for(space, team), "7", None, with_gh(fake_gh, lambda a: {"repository": {
        "pullRequest": THREADS}}, []), confirm=lambda q: None)
    for _, _, request in team.calls:
        assert not re.search(r"\b(dana|eli|pat)\b", request.prompt), request.prompt[-600:]
    first = team.calls[0][2].prompt
    assert "BEGIN COMMENT\nCommenter A:\nThis drops the table without a backup. PR author\nEND COMMENT" in first
    stored = (run.folder / "state.json").read_text(encoding="utf-8")
    assert "drops the table" not in stored and "No down step" not in stored


def test_a_reply_is_posted_only_after_a_yes_and_never_with_a_credit(pr_space):
    space, fake_gh = pr_space
    posts = []
    answers = iter([True, False])
    team = Team(sceptic=sceptic, judge=judge)
    run = threads.threads(ctx_for(space, team), "7", None, with_gh(fake_gh, lambda a: {"repository": {
        "pullRequest": THREADS}}, posts), confirm=lambda q: next(answers))
    assert posts == [["api", "-X", "POST", "repos/acme/app/pulls/7/comments/700/replies", "-f",
                      "body=Thanks; see db/m.sql:1."]]  # T1 yes, T2 no, C1 has "Generated with"
    assert run.data["verdicts"]["app#7/T1"]["posted"] is True
    assert any("not posted: the reply has" in e["text"] for e in run.events())


def test_only_and_the_review_flag(pr_space, monkeypatch, capsys):
    space, fake_gh = pr_space
    team = Team(sceptic=sceptic, judge=judge)
    gh = with_gh(fake_gh, lambda a: {"repository": {"pullRequest": THREADS}}, [])
    run = threads.threads(ctx_for(space, team), "7", None, gh, confirm=lambda q: None, only=["T1"])
    assert list(run.data["verdicts"]) == ["app#7/T1"] and team.roles() == ["sceptic", "sceptic"]

    seen = []
    monkeypatch.chdir(space.root)
    monkeypatch.setattr(threads, "threads", lambda ctx, pr, repo, **k: seen.append((pr, repo)) or run)
    assert cli.main(["review", "7", "--threads"]) == 0
    assert cli.main(["threads", "7", "--only", "T1"]) == 0
    assert seen == [("7", None), ("7", None)]


@pytest.mark.parametrize("case, text, tag, problem", [
    ("comment", verdict("VALID"), "VALID", ""),
    ("comment", verdict("ADDRESSED"), None, "is no comment verdict"),
    ("comment", verdict("REFUTED", evidence="- I believe so"), None, "without a path:line"),
    ("comment", verdict("NEEDS-INFO", evidence="- the production value of X"), "NEEDS-INFO", ""),
    ("reply", "VERDICT: PUSHBACK-FAILS\n\nEVIDENCE:\n- a.py:3 · x\n", None, "no REPLY"),
    ("reply", "```\n" + verdict("PUSHBACK-HOLDS") + "```", "PUSHBACK-HOLDS", ""),
])
def test_judged(case, text, tag, problem):
    found = threads.judged(case, text)
    assert found.tag == tag and problem in found.problem


# ------------------------------------------------------------------ learn

MERGED = [node(11, [{"path": "api/a.py", "outdated": True, "comments": [("dana", "Close the handle on early return.")]},
                    {"path": "api/b.py", "comments": [("dana", "Not outdated, not judged.")]}]),
          node(12, [{"path": "api/c.py", "outdated": True, "comments": [("eli", "Handle leaks on return @pat.")]},
                    {"path": "api/d.py", "comments": [("eli", "Judged VALID by threads.")]}])]


def learner(agent, prompt, n):
    keys = re.findall(r"^key: (\S+)$", prompt, re.M)
    return json.dumps({"matches": [{"comment": keys[0], "note": "notes/r.md"}], "candidates": [
        {"name": "close-handles", "summary": "Every early return in api/ closes the handle it opened.",
         "why": "Leaks.", "area": None, "route": "check", "check_idea": "a lint for open() without with",
         "comments": keys[:2]},
        {"name": "small-prs", "summary": "Keep PRs small.", "why": "", "area": None, "route": "note",
         "check_idea": "", "comments": keys[1:3]},
        {"name": "one-comment", "summary": "Only one.", "why": "", "area": None, "route": "note", "check_idea": "",
         "comments": keys[:1]},
        {"name": "Bad Name", "summary": "x", "area": "nope", "route": "x", "comments": keys}],
        "lessons": [{"lesson": "Close what you open on every path.", "comments": keys[2:3]},
                    {"lesson": "Backed by no known comment.", "comments": ["nope#1/T1"]}]})


@pytest.fixture
def learn_space(tmp_path, monkeypatch):
    space, fake_gh, _ = make_pr(tmp_path)
    (space.root / "mush.toml").write_text(CONFIG + PLUGINS, encoding="utf-8")
    (space.root / "notes").mkdir()
    (space.root / "notes" / "r.md").write_text("---\nkind: rule\nstatus: active\nsummary: Old rule.\n---\n",
                                               encoding="utf-8")
    monkeypatch.setattr(github, "slug", lambda base: "acme/app")
    space = ws.load(space.root)
    from mush.flows import runs
    old = runs.new(space, "threads", "t", None, {"verdicts": {"app#12/T2": {"verdict": "VALID"}}})
    old.finish("done")
    gh = with_gh(fake_gh, lambda a: {"repository": {"pullRequests": {"nodes": MERGED}}}, [])
    return space, gh


def test_learn_writes_only_confirmed_valid_rules(learn_space):
    space, gh = learn_space
    team = Team(learn=learner)
    said = []
    answers = iter([True, False])
    written = learn.learn(plugins.Context(space, lambda: runtime(space, team, said=said)), 20, None, gh,
                          confirm=lambda q: next(answers))
    prompt = team.calls[0][2].prompt
    assert re.findall(r"^key: (\S+)$", prompt, re.M) == ["app#11/T1", "app#12/T1", "app#12/T2"]  # accepted only
    assert "Not outdated" not in prompt and not re.search(r"\b(dana|eli|pat)\b", prompt)
    assert "Reviewer A:\nHandle leaks on return PR author." in prompt
    assert "- notes/r.md: Old rule." in prompt
    assert written == [space.root / "notes" / "close-handles.md"]
    assert not (space.root / "notes" / "small-prs.md").exists()  # answered no
    assert not notes.validate(space, notes.load(space))
    text = written[0].read_text(encoding="utf-8")
    assert "evidence: [https://github.com/acme/app/pull/11, https://github.com/acme/app/pull/12]" in text
    assert "A check can enforce it: a lint for open() without with" in text
    assert any("candidate 3 (one-comment) dropped: fewer than two known comments" in s for s in said)
    assert any("candidate 4 (Bad Name) dropped: its name is not kebab case; unknown area 'nope'" in s for s in said)
    assert any("1 comment(s) match an existing rule; 2 new rule(s) proposed" in s for s in said)
    from mush import napkin
    assert [x.text for x in napkin.load(space)] == ["Close what you open on every path."]  # no question asked
    assert any("1 lesson(s) added to notes/napkin.md" in s for s in said)


def test_learn_without_a_terminal_writes_nothing(learn_space):
    space, gh = learn_space
    before = sorted(p.name for p in (space.root / "notes").iterdir())
    learn.learn(plugins.Context(space, lambda: runtime(space, Team(learn=learner))), 20, None, gh,
                confirm=lambda q: None)
    after = sorted(p.name for p in (space.root / "notes").iterdir())
    assert after == sorted([*before, "napkin.md"])  # no rule note; the napkin needs no yes (it is not a rule)


# ------------------------------------------------------------------ stats and the interface


def test_stats_counts_wins_gate_passes_and_tokens(tmp_path):
    from test_flows import make_remote as _  # noqa: F401 - the flow fixtures need conftest
    space, _, _ = make_pr(tmp_path)
    from test_flows import classic
    space = classic(ws.load(space.root))
    first = engine.start(runtime(space, build_agents()), "build", "one", Options(yes=True))
    second = engine.start(runtime(space, build_agents()), "build", "two", Options(council=False, model="b", yes=True))
    table = stats.collect(space)
    pick = first.data["nodes"]["judge"]["result"]["pick"]
    assert table[pick]["wins"] == 1 and sum(r["wins"] for r in table.values()) == 1
    assert table["a"]["judged"] == 1 and table["b"]["judged"] == 1  # the solo run had no judge
    writer = first.data["nodes"]["write"]["result"]["writer"]
    assert table["b"]["green"] == 1 + (writer == "b") and table["b"]["writes"] == 1 + (writer == "b")
    assert table["c"]["calls"] == 3  # the judge, one security review and the security summary
    assert sum(r["calls"] for r in table.values()) == 7 + 3
    assert table["a"]["input"] == 10 * table["a"]["calls"]
    assert stats.collect(space, "fix") == {}
    from test_flows import Agents
    engine.start(runtime(space, Agents(review="FINDINGS: 0\n", review_judge="VERDICT: CLEAN\n")), "review", "PR",
                 Options(), {"folder": str(space.root), "pr": "x", "diff": ""})
    assert stats.collect(space, "review")["a"]["judged"] == 0  # a review judge picks no winner
    lines = stats.render(table)
    assert lines[0].split()[:5] == ["agent", "calls", "failed", "wins", "green"]
    assert second.data["status"] == "done"


def test_a_plugin_that_is_off_says_how_to_turn_it_on(tmp_path, monkeypatch, capsys):
    ws.init(tmp_path, [])
    monkeypatch.chdir(tmp_path)
    assert cli.main(["stats"]) == 2
    assert '[plugins] use = ["stats"]' in capsys.readouterr().err
    (tmp_path / "mush.toml").write_text('[plugins]\nuse = ["stats"]\n', encoding="utf-8")
    assert cli.main(["stats", "--json"]) == 0
    assert capsys.readouterr().out.strip() == "{}"


def test_external_plugins_load_and_bad_ones_are_skipped(monkeypatch):
    class Entry:
        def __init__(self, name, value):
            self.name, self.value = name, value

        def load(self):
            if isinstance(self.value, Exception):
                raise self.value
            return self.value

    good = plugins.Plugin("maps", "change maps", lambda p: None, lambda c, a: 0)
    clash = plugins.Plugin("check", "x", lambda p: None, lambda c, a: 0)
    monkeypatch.setattr(plugins.metadata, "entry_points", lambda group: [
        Entry("maps", good), Entry("broken", ImportError("no module")), Entry("clash", clash), Entry("odd", 42)])
    found, problems = plugins.available({"check"})
    assert set(found) == {"stats", "learn", "threads", "data", "sessions", "maps"}
    assert problems == ["plugin 'broken' does not load: no module",
                        "plugin 'clash' takes the verb 'check', which exists; skipped",
                        "plugin 'odd' is not a mush.plugins.Plugin"]


def test_config_checks_plugins_use():
    assert cfg.validate({"plugins": {"use": "stats"}}) == [
        'plugins.use: a list of plugin names, e.g. ["stats", "learn", "threads"]']
    assert cfg.validate({"plugins": {"use": ["stats"]}, "models": {"g": {"api": "openai", "model": "m"}},
                         "agents": {"learn": {"prompt": "builtin:learn", "model": "g"}}}) == []


def test_a_pr_longer_than_one_page_is_reported_not_dropped_silently(pr_space):
    space, fake_gh = pr_space
    long = json.loads(json.dumps(THREADS))
    long["reviewThreads"]["pageInfo"] = {"hasNextPage": True}
    long["reviewThreads"]["nodes"][1]["comments"]["pageInfo"] = {"hasNextPage": True}
    said = []
    run = threads.threads(ctx_for(space, Team(sceptic=sceptic, judge=judge), said=said), "7", None,
                          with_gh(fake_gh, lambda a: {"repository": {"pullRequest": long}}, []), confirm=lambda q: None)
    assert "[warning] PR #7: only the first 100 reviewThreads were read" in said
    assert "[warning] PR #7: thread(s) T2 have more than 50 comments; only the first 50 were read" in said
    assert sum(e["step"] == "warning" for e in run.events()) == 2


def test_learn_keeps_page_warnings_in_its_run(learn_space):
    """Found by `mush review` of PR #4: learn printed the warnings but did not record them."""
    space, gh = learn_space
    long = json.loads(json.dumps(MERGED))
    long[0]["comments"]["pageInfo"] = {"hasNextPage": True}

    def run_gh(args, cwd):
        if args[:2] == ["api", "graphql"]:
            return json.dumps({"data": {"repository": {"pullRequests": {"nodes": long}}}})
        return gh(args, cwd)
    learn.learn(plugins.Context(space, lambda: runtime(space, Team(learn=learner))), 20, None, run_gh,
                confirm=lambda q: None)
    from mush.flows import runs
    run = next(r for r in runs.all_runs(space) if r.data["flow"] == "learn")
    assert [e["text"] for e in run.events() if e["step"] == "warning"] == [
        "PR #11: only the first 100 comments were read"]
