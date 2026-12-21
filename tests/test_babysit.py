"""`mush babysit` (plans/flows.md step 6): conflicts are reported, never resolved; a red check in code the PR does
not touch earns one rerun after a yes; threads and red checks go to a fix run; the fix goes out through ship-check
and a yes; it never merges."""

from __future__ import annotations

import json

import pytest

from mush import babysit, pr
from mush.plugins import github
from mush.workspace import git, git_out
from test_flows import Agents, runtime, space  # noqa: F401 - space is a fixture
from test_pr import tools_for, trail

THREAD = github.Conversation("app#5/T1", "inline", [("erin", "This divides by zero when the list is empty.")],
                             "feature.txt", 1)


class Gh:
    def __init__(self, folder, mergeable="MERGEABLE", checks=(), log=""):
        self.folder, self.mergeable, self.checks, self.log = folder, mergeable, list(checks), log
        self.calls = []

    def __call__(self, args, cwd):
        self.calls.append(args)
        if args[:2] == ["pr", "list"]:
            return json.dumps([{"number": 5, "url": "https://github.com/acme/app/pull/5", "isDraft": False}])
        if args[:2] == ["pr", "view"]:
            return json.dumps({"headRefOid": git_out(self.folder, "rev-parse", "HEAD"), "baseRefName": "main",
                               "mergeable": self.mergeable, "statusCheckRollup": self.checks})
        if args[:2] == ["run", "view"]:
            return self.log
        return ""


@pytest.fixture
def threads(monkeypatch):
    found = []
    monkeypatch.setattr(github, "one", lambda base, repo, number, run_gh: github.PullRequest(
        repo, number, "t", "u", "me", list(found)))
    return found


RED = {"name": "test", "conclusion": "FAILURE", "detailsUrl": "https://github.com/acme/app/actions/runs/42/job/7"}


def test_a_conflict_is_reported_never_resolved(space, threads):
    folder = trail(space)
    report = babysit.babysit(runtime(space, Agents()), "feat", tools_for(Gh(folder)), Gh(folder, "CONFLICTING"))
    assert report.status == "waiting" and any("conflict with main" in line for line in report.lines)


def test_green_and_no_threads_is_merge_ready_and_nothing_is_merged(space, threads):
    folder = trail(space)
    gh = Gh(folder, checks=[{"name": "test", "conclusion": "SUCCESS"}])
    report = babysit.babysit(runtime(space, Agents()), "feat", tools_for(gh), gh)
    assert report.status == "merge-ready"
    assert not any(c[:2] == ["pr", "merge"] for c in gh.calls)


def test_a_red_check_in_untouched_code_earns_one_rerun_after_a_yes(space, threads):
    folder = trail(space)
    gh = Gh(folder, checks=[RED], log="FAILED tests/test_other.py::test_network - timeout")
    reruns = []
    report = babysit.babysit(runtime(space, Agents(), answers=[True]), "feat", tools_for(gh), gh,
                             rerun=lambda the_pr, check: reruns.append(check.run_id))
    assert reruns == ["42"] and report.status == "pending"


def test_threads_and_a_red_check_go_to_the_fix_run_then_out_through_ship_check(space, threads):
    folder = trail(space)
    threads.append(THREAD)
    gh, pushes = Gh(folder, checks=[RED], log="FAILED feature.txt check"), []
    tools = tools_for(gh, pushes=pushes)
    from mush.gates import stamps

    def gate(the_pr):   # the gate passes and stamps the tree that goes out
        stamps.record(space, git_out(the_pr.folder, "rev-parse", "HEAD^{tree}"), "app", {"linux": "passed"})
        return True
    tools.check = gate
    briefs = []

    def work(the_pr, text):
        briefs.append(text)
        (the_pr.folder / "feature.txt").write_text("fixed\n", encoding="utf-8")
        git(the_pr.folder, "commit", "--quiet", "-am", "fix")
        return True, "run"
    git(folder, "update-ref", "refs/remotes/origin/feat", "HEAD")   # the PR branch as it is on GitHub
    report = babysit.babysit(runtime(space, Agents(), answers=[True, True]), "feat", tools, gh, work=work, passes=1)
    assert "Thread T1 at feature.txt:1" in briefs[0] and "Red check: test" in briefs[0]
    assert "do not merge" in briefs[0] and "## Thread answers" in briefs[0]
    assert len(pushes) == 1 and any("pushed the fixes" in line for line in report.lines), report.lines
    assert report.status == "waiting"   # one pass only: the next pass reads the state again
