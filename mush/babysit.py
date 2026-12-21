"""`mush babysit [trail]` (plans/flows.md step 6, the `ship#babysit` job): bring an open PR to merge-ready.

mush reads the state on the host (the agent's sandbox reaches only the model): the merge state, the checks and the
unresolved review threads, for one head. Then, in this order:

1. A conflict is reported, never resolved: a resolution changes the code that was reviewed.
2. A red check that the diff does not touch may be a flake: it earns one rerun, after the person's yes.
3. The open threads and the red checks go to a `mush do` run in the PR's trail: the agent fixes a real defect,
   disproves a wrong claim with `path:line`, and leaves billing, data, auth, security and design to the person.
4. The fix goes out through ship-check and the person's yes; then the state is read again (at most `passes`).

It never merges and never posts: the merge and every answer on GitHub are the person's.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from mush.workspace import WorkspaceError, git

RED = {"FAILURE", "TIMED_OUT", "CANCELLED", "ACTION_REQUIRED", "STARTUP_FAILURE", "ERROR"}
PENDING = {"PENDING", "QUEUED", "IN_PROGRESS", "EXPECTED", "WAITING", "REQUESTED"}
ASK_WORDS = re.compile(r"\b(billing|payment|price|data|migration|auth|login|permission|security|secret|design)\b", re.I)


@dataclass
class Check:
    name: str
    state: str   # SUCCESS, FAILURE, PENDING, ...
    url: str = ""

    @property
    def red(self) -> bool:
        return self.state in RED

    @property
    def run_id(self) -> str | None:
        match = re.search(r"/actions/runs/(\d+)", self.url)
        return match.group(1) if match else None


@dataclass
class State:
    head: str
    base: str
    mergeable: str
    checks: list[Check] = field(default_factory=list)
    threads: list = field(default_factory=list)   # mush.plugins.github.Conversation, unresolved and current

    @property
    def conflict(self) -> bool:
        return self.mergeable == "CONFLICTING"

    @property
    def red(self) -> list[Check]:
        return [c for c in self.checks if c.red]

    @property
    def pending(self) -> list[Check]:
        return [c for c in self.checks if c.state in PENDING]

    @property
    def ready(self) -> bool:
        return not self.conflict and not self.red and not self.pending and not self.threads


def checks_of(rollup: list[dict]) -> list[Check]:
    out = []
    for item in rollup or []:
        state = item.get("conclusion") or item.get("state") or item.get("status") or "PENDING"
        out.append(Check(item.get("name") or item.get("context") or "?", str(state).upper(),
                         item.get("detailsUrl") or item.get("targetUrl") or ""))
    return out


def read_state(pr, run_gh: Callable[[list[str], Path], str]) -> State:
    from mush.plugins import github
    data = json.loads(run_gh(["pr", "view", str(pr.number), "--json",
                              "headRefOid,baseRefName,mergeable,statusCheckRollup"], pr.folder))
    conversations = github.one(pr.folder, pr.repo, pr.number, run_gh).conversations
    threads = [c for c in conversations if c.kind == "inline" and not c.resolved and not c.outdated]
    return State(data.get("headRefOid", ""), data.get("baseRefName", pr.base), str(data.get("mergeable") or ""),
                 checks_of(data.get("statusCheckRollup") or []), threads)


def failed_log(check: Check, pr, run_gh) -> str:
    """The end of the failed job's log, to its first error; empty when it cannot be read."""
    if not check.run_id:
        return ""
    try:
        return run_gh(["run", "view", check.run_id, "--log-failed"], pr.folder)[-3000:]
    except WorkspaceError:
        return ""


def touches(log: str, files: list[str]) -> bool:
    return any(Path(f).name in log for f in files)


def brief(pr, state: State, logs: dict[str, str]) -> str:
    """The task of the `mush do` run that answers the threads and fixes the red checks."""
    parts = [f"Bring PR #{pr.number} of {pr.repo} ({pr.branch} into {state.base}) to merge-ready. Follow the "
             "`ship#babysit` job: for each review thread, fix it when it is a real defect of this diff, disprove it "
             "with the `path:line` that shows the claim is false, or leave it to the person when it is about "
             "billing, data, auth, security or a design choice. Fix a red check at its cause. Do not post anything "
             "and do not merge: write each answer under `## Thread answers` (the thread id and fix, disproof or "
             "ask) so the person can post it.\n\nDone when: each thread below has a fix, a disproof or an ask, and "
             "each red check below has a fix or its cause."]
    for thread in state.threads:
        where = f"{thread.path}:{thread.line}" if thread.path else "the PR"
        text = "\n".join(f"> {body}" for _, body in thread.comments)
        flag = " (ask the person: it names billing, data, auth, security or design)" if ASK_WORDS.search(text) else ""
        parts.append(f"## Thread {thread.key.rsplit('/', 1)[-1]} at {where}{flag}\n\n{text}")
    for check in state.red:
        parts.append(f"## Red check: {check.name}\n\n```\n{logs.get(check.name) or '(no log could be read)'}\n```")
    return "\n\n".join(parts)


@dataclass
class Report:
    status: str   # merge-ready, waiting (a blocker for the person), pending, stopped
    lines: list[str] = field(default_factory=list)


def babysit(rt, trail: str, tools, run_gh, rerun: Callable[[object, Check], None] | None = None,
            work: Callable[[object, str], tuple[bool, str]] | None = None, passes: int = 2, yes: bool = False) -> Report:
    """One to `passes` passes over the PR of the trail. `work(pr, brief)` runs the agent in the trail; `rerun(pr,
    check)` reruns a failed CI job. Neither merges; a push goes through ship-check and the person's yes."""
    from mush import pr as prs
    workspace = rt.workspace
    pr = prs.pick(workspace, trail, None)
    found = prs.existing(pr, run_gh)
    if not found:
        raise WorkspaceError(f"no open PR for the trail {trail}; open it with `mush pr {trail}`")
    pr.number, pr.url = found["number"], found["url"]
    report, reran = Report("stopped"), set()
    for n in range(1, passes + 1):
        state = read_state(pr, run_gh)
        report.lines.append(f"pass {n}: head {state.head[:12]}, {len(state.red)} red check(s), "
                            f"{len(state.pending)} pending, {len(state.threads)} open thread(s)"
                            + (", a conflict" if state.conflict else ""))
        if state.conflict:
            report.status = "waiting"
            report.lines.append(f"conflict with {state.base}: the person rebases (a resolution changes reviewed code)")
            return report
        if state.ready:
            report.status = "merge-ready"
            report.lines.append(f"PR #{pr.number} is merge-ready; the merge is yours: {pr.url}")
            return report
        changed = git(pr.folder, "diff", "--name-only", f"origin/{state.base}...HEAD", check=False).stdout.split()
        logs = {c.name: failed_log(c, pr, run_gh) for c in state.red}
        flaky = [c for c in state.red if c.name not in reran and logs[c.name] and not touches(logs[c.name], changed)]
        if flaky and rerun is not None:
            names = ", ".join(c.name for c in flaky)
            if yes or rt.confirm(f"{names} failed in code this PR does not touch: rerun once?"):
                for check in flaky:
                    rerun(pr, check)
                    reran.add(check.name)
                report.lines.append(f"reran once (a possible flake): {names}")
                report.status = "pending"
                return report
        if not state.threads and not [c for c in state.red if c.name not in {f.name for f in flaky}] and state.pending:
            report.status = "pending"
            report.lines.append("checks are still running; run `mush babysit` again later")
            return report
        if work is None:
            report.status = "waiting"
            return report
        done, why = work(pr, brief(pr, state, logs))
        if not done:
            report.status = "waiting"
            report.lines.append(f"the fix run did not finish: {why}")
            return report
        if git(pr.folder, "rev-list", "--count", f"origin/{pr.branch}..HEAD", check=False).stdout.strip() in ("", "0"):
            report.status = "waiting"
            report.lines.append("the fix run changed no commit; the threads and checks wait on the person")
            return report
        ship = prs.ship_check(rt, pr, tools.check)
        if ship.blockers:
            report.status = "waiting"
            report.lines.append("not pushed (ship-check): " + "; ".join(ship.blockers))
            return report
        if not yes and not rt.confirm(f"Push the fixes to PR #{pr.number}?"):
            report.status = "waiting"
            report.lines.append("not pushed: the person said no, or nobody could answer")
            return report
        prs.guarded_push(rt, pr, tools, yes)
        report.lines.append(f"pushed the fixes to PR #{pr.number}")
    report.status = "waiting"
    report.lines.append(f"still not merge-ready after {passes} pass(es): the same blockers wait on the person")
    return report


def real_rerun(run_gh):
    def rerun(pr, check: Check) -> None:
        if check.run_id:
            run_gh(["run", "rerun", check.run_id, "--failed"], pr.folder)
    return rerun


def real_work(rt):
    def work(pr, text: str) -> tuple[bool, str]:
        from mush.flows import engine
        run = engine.start(rt, "do", text, engine.Options(trail=pr.trail, yes=False, new=True))
        if run.data["status"] != "done":
            return False, f"run {run.id} {run.data['status']}: {run.data.get('reason', '')}"
        folder = Path(run.data["repos"].get(pr.repo) or pr.folder)
        if git(folder, "status", "--porcelain").stdout.strip():
            git(folder, "add", "-A")
            git(folder, "commit", "--quiet", "-m", f"Answer the review threads and fix the checks of PR #{pr.number}")
        return True, run.id
    return work
