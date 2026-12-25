"""`mush pr [trail]`: push a trail's branch and open its pull request, after optional extra checks (SPEC: Pull requests).

Extra checks find problems before human reviewers see the PR. The PR opens as a draft: a draft notifies no reviewer
and cannot be merged. `mush review --council` reviews the real PR. The person decides each finding: fix it (the fix
or build flow on the same trail, with the gates, pushed as a new commit), change the PR text, refute it, or accept it
as a known limit. The review runs again, up to `max_rounds`. Refuted and accepted findings go to the next round as
known decisions. Only a yes sets the PR ready and requests reviewers: both notify other people.

Each round is recorded in `.mush/prs/<repo>-<number>.json`, and the report of all rounds in the `.md` next to it.
"""

from __future__ import annotations

import difflib
import json
import re
import time
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from pathlib import Path

from mush import githooks, review, trails
from mush.flows import engine, prompts, runs
from mush.team import Team
from mush.workspace import Workspace, WorkspaceError, git, git_out

QUESTION = "Run extra checks before the PR opens? (draft → council review → fix → repeat until no findings → ready)"
MODES = ("ask", "always", "never")
ROUNDS = 3
TAGS = ("[BREAK]", "[SCOPE]", "[RULE]")
CHOICES = {"f": "fix", "b": "build", "t": "text", "r": "refute", "a": "accept"}
MENU = ("fix with `mush fix` (f), change with `mush build` (b), change the PR text (t), refute (r), "
        "accept as a known limit (a)?")

Gh = Callable[[list[str], Path], str]


class Stop(Exception):
    """The loop ends before the PR is ready; the PR stays a draft."""


@dataclass
class Settings:
    mode: str | None  # None: nothing set; "ask" is then the default
    rounds: int
    reviewers: list[str]


def settings(workspace: Workspace, repo: str) -> Settings:
    """`[repos.<repo>] extra_checks` wins over `[flows.pr] extra_checks`."""
    data = workspace.config.data
    pr = data.get("flows", {}).get("pr", {})
    mode = data.get("repos", {}).get(repo, {}).get("extra_checks") or pr.get("extra_checks")
    return Settings(mode, int(pr.get("max_rounds", ROUNDS)), list(pr.get("reviewers", [])))


def wants_checks(mode: str | None, yes: bool, confirm: Callable[[str], bool | None]) -> bool:
    """always and never decide without a question. ask (the default) asks the person; --yes or no person present
    means no question, and the answer is no."""
    if mode == "always":
        return True
    if mode == "never" or yes:
        return False
    return bool(confirm(QUESTION))


# ------------------------------------------------------------ findings


@dataclass
class Finding:
    text: str
    check: str  # mush's own check (the judge's): confirmed | not checked
    decision: str = ""  # fix | build | text | refute | accept; "" is open
    reason: str = ""

    @property
    def key(self) -> str:
        """The first line without spaces that change between runs: a finding raised again matches its decision."""
        return re.sub(r"\s+", " ", self.text.splitlines()[0]).strip().lower()

    @property
    def title(self) -> str:
        return self.text.splitlines()[0].strip()


def parse(verdict: str, council: bool = True) -> tuple[list[Finding], list[str]]:
    """(findings, the judge's refuted lines) of a review verdict. A finding the judge could not settle is
    `not checked`; a solo review has no judge, so nothing in it is checked."""
    body = prompts.section(verdict, "Findings")
    blocks: list[list[str]] = []
    for line in body.splitlines():
        if line.strip().startswith(TAGS) or not blocks:
            blocks.append([])
        blocks[-1].append(line)
    texts = ["\n".join(b).strip() for b in blocks]
    texts = [t for t in texts if t and t.lower() not in ("none", "none.")]
    findings = [Finding(t, "not checked" if not council or "(unconfirmed" in t else "confirmed") for t in texts]
    refuted = [line.strip() for line in prompts.section(verdict, "Refuted").splitlines()
               if line.strip() and line.strip().lower() not in ("none", "none.")]
    return findings, refuted


def known_text(rounds: list[dict]) -> str:
    """The decisions of earlier rounds that the council must not raise again."""
    lines = []
    for r in rounds:
        for f in r["findings"]:
            if f["decision"] in ("refute", "accept"):
                word = "Refuted by the person" if f["decision"] == "refute" else "Accepted as a known limit"
                lines.append(f"- {word}: {f['text'].splitlines()[0].strip()} Reason: {f['reason'] or 'none given'}")
    return "\n".join(dict.fromkeys(lines))


def earlier(rounds: list[dict]) -> dict[str, dict]:
    """key -> the latest refute or accept decision."""
    found = {}
    for r in rounds:
        for f in r["findings"]:
            if f["decision"] in ("refute", "accept"):
                found[Finding(f["text"], f["check"]).key] = f
    return found


# ------------------------------------------------------------ the pull request


@dataclass
class Pr:
    workspace: Workspace
    repo: str
    trail: str
    folder: Path  # the trail's worktree of the repo
    branch: str
    base: str
    number: int = 0
    url: str = ""
    rounds: list[dict] = field(default_factory=list)
    status: str = "open"

    @property
    def record(self) -> Path:
        return self.workspace.state / "prs" / f"{self.repo}-{self.number}.json"

    def save(self) -> None:
        self.record.parent.mkdir(parents=True, exist_ok=True)
        data = {"repo": self.repo, "trail": self.trail, "branch": self.branch, "base": self.base,
                "number": self.number, "url": self.url, "status": self.status, "rounds": self.rounds}
        self.record.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n", encoding="utf-8", newline="\n")
        self.record.with_suffix(".md").write_text(report(self), encoding="utf-8", newline="\n")

    def load(self) -> None:
        if self.record.is_file():
            self.rounds = json.loads(self.record.read_text(encoding="utf-8")).get("rounds", [])


def report(pr: Pr) -> str:
    lines = [f"# Extra checks of PR #{pr.number}", "", f"{pr.url} ({pr.repo}, branch {pr.branch}): {pr.status}", ""]
    for r in pr.rounds:
        lines += [f"## Round {r['n']}", "", f"Review run {r['run']} at commit {r['commit'][:12]}: "
                  f"{len(r['findings'])} finding(s)", ""]
        for f in r["findings"]:
            decision = f["decision"] or "open"
            lines.append(f"- {f['text'].splitlines()[0].strip()} (check: {f['check']}; decision: {decision}"
                         + (f"; {f['reason']}" if f["reason"] else "") + ")")
        for line in r.get("refuted", []):
            lines.append(f"- Refuted by the judge: {line}")
        lines.append("")
    return "\n".join(lines)


def trail_of(workspace: Workspace, cwd: Path) -> str | None:
    """The trail whose folder holds cwd."""
    folder = workspace.state / "trails"
    try:
        return cwd.resolve().relative_to(folder.resolve()).parts[0]
    except (ValueError, IndexError):
        return None


def base_branch(workspace: Workspace, repo: str) -> str:
    configured = workspace.config.data.get("repos", {}).get(repo, {}).get("branch")
    return configured or trails.default_branch(workspace.repos()[repo]).removeprefix("origin/")


def pick(workspace: Workspace, trail: str, repo: str | None) -> Pr:
    """The repo of the trail whose branch has commits that its base does not have."""
    have = trails.list_trails(workspace).get(trail)
    if not have:
        raise WorkspaceError(f"no trail '{trail}'")
    if repo is not None and repo not in have:
        raise WorkspaceError(f"trail '{trail}' has no repo '{repo}'; it has {', '.join(have)}")
    ahead = {}
    for name in [repo] if repo else have:
        folder = trails.path(workspace, trail, name)
        base = base_branch(workspace, name)
        git(folder, "fetch", "--quiet", "origin", base, check=False)
        count = int(git_out(folder, "rev-list", "--count", f"origin/{base}..HEAD") or 0)
        if count:
            ahead[name] = (folder, base)
    if not ahead:
        raise WorkspaceError(f"trail '{trail}' has no commit to push: commit the work first")
    if len(ahead) > 1:
        raise WorkspaceError(f"trail '{trail}' has commits in {', '.join(sorted(ahead))}: name one with --repo")
    name, (folder, base) = next(iter(ahead.items()))
    if git_out(folder, "status", "--porcelain"):
        raise WorkspaceError(f"{folder} has changes that are not committed: commit them or remove them first")
    return Pr(workspace, name, trail, folder, git_out(folder, "rev-parse", "--abbrev-ref", "HEAD"), base)


def default_text(pr: Pr) -> tuple[str, str]:
    """Title and body from the commits: one commit gives its subject and body; more give the last subject and a
    list of all subjects."""
    log = git_out(pr.folder, "log", "--reverse", "--format=%s%x00%b%x01", f"origin/{pr.base}..HEAD")
    commits = [c.strip("\n").split("\x00", 1) for c in log.split("\x01") if c.strip()]
    if len(commits) == 1:
        return commits[0][0].strip(), commits[0][1].strip()
    return commits[-1][0].strip(), "\n".join(f"- {subject.strip()}" for subject, _ in commits)


def known_for(pr: Pr, title: str, body: str) -> str:
    """The decisions, problems and earlier work about the changed files (mush.know), for the person; '' without them."""
    from contextlib import closing

    from mush import graph, know
    config = know.settings(pr.workspace.config.data)
    if not config["on"]:
        return ""
    try:
        name = pr.repo if pr.workspace.hub else pr.workspace.root.name
        files = [f"{name}/{f}" for f in git_out(pr.folder, "diff", "--name-only", f"origin/{pr.base}...HEAD").splitlines()][:100]
        with closing(graph.refresh(pr.workspace)) as db:
            return know.pack(db, f"{title}\n{body}", job="pr", budget=config["budgets"]["pr"], files=files,
                             skip={f"code:{f}" for f in files})[0]
    except Exception:  # noqa: BLE001 - never stops a PR
        return ""


def reviewers(pr: Pr, configured: list[str], me: str | None) -> list[str]:
    """GitHub logins: `[flows.pr] reviewers` (musher ids or logins), else the lead who must approve the diff.
    Never the person who opens the PR: GitHub refuses that request."""
    data = pr.workspace.config.data
    mushers = data.get("mushers", {})
    if configured:
        names = configured
    else:
        team = Team(data)
        files = [(pr.repo if pr.workspace.hub else None, f)
                 for f in git_out(pr.folder, "diff", "--name-only", f"origin/{pr.base}...HEAD").splitlines() if f]
        _, lead = team.approver(files) if files else (None, team.workspace_lead())
        names = [lead] if lead else []
    mine = str(mushers.get(me, {}).get("github", "")).lower() if me else ""
    logins = [str(mushers.get(n, {}).get("github") or n) for n in names if n != me]
    return [login for login in dict.fromkeys(logins) if login.lower() != mine]


# ------------------------------------------------------------ the loop


@dataclass
class Tools:
    """What the loop does to the outside; the tests replace each one."""
    gh: Gh
    review: Callable[[Pr, str], tuple[str, str, str]]  # (pr, known decisions) -> (run id, reviewed commit, verdict)
    flow: Callable[[Pr, str, str], tuple[bool, str]]  # (pr, "fix" or "build", task) -> (done, run id or reason)
    push: Callable[[Pr], None]
    sleep: Callable[[float], None] = time.sleep
    check: Callable[[Pr], bool] | None = None  # ship-check: run the gate on the trail and stamp it (`mush check`)


def real_review(rt: engine.Runtime, gh: Gh) -> Callable[[Pr, str], tuple[str, str, str]]:
    def run(pr: Pr, known: str) -> tuple[str, str, str]:
        result = review.review(rt, str(pr.number), engine.Options(council=True), pr.repo if pr.workspace.hub else None,
                               gh, known=known)
        if result.data["status"] != "done":
            raise Stop(f"review run {result.id} {result.data['status']}: {result.data.get('reason', '')}")
        verdict = result.latest('verdict')
        return result.id, result.data["pr_head"], verdict
    return run


def real_flow(rt: engine.Runtime, yes: bool) -> Callable[[Pr, str, str], tuple[bool, str]]:
    def run(pr: Pr, flow: str, task: str) -> tuple[bool, str]:
        result = engine.start(rt, flow, task, engine.Options(yes=yes, trail=pr.trail))
        return result.data["status"] == "done", result.id + (f" ({result.data['reason']})"
                                                             if result.data.get("reason") else "")
    return run


def guarded_push(rt: engine.Runtime, pr: Pr, tools: "Tools", yes: bool = False) -> None:
    """Push after the before.push triggers of the trail's run pass (mush.triggers); a failed one stops the push."""
    from mush import triggers
    failed = triggers.before_push(rt, pr.trail, {"text": f"push {pr.branch} into {pr.base} of {pr.repo}",
                                                 "files": [], "model": None}, yes)
    if failed:
        raise WorkspaceError(f"not pushed: the {failed['flow']} trigger failed on before.push: "
                             f"{str(failed.get('output', ''))[:800]}")
    tools.push(pr)


def real_check(pr: Pr) -> bool:
    """`mush check` on the trail: the gate on the committed tree, with a stamp when it passes."""
    from mush.gates import check
    return check.check(pr.workspace, pr.folder, pr.trail)


def real_push(pr: Pr) -> None:
    """A normal push: the pre-push hook checks the stamp of the tip."""
    result = git(pr.folder, "push", "--quiet", "-u", "origin", f"HEAD:refs/heads/{pr.branch}", check=False)
    if result.returncode != 0:
        raise WorkspaceError(f"git push failed: {(result.stderr or result.stdout).strip()[-800:]}")


def wait_for_head(pr: Pr, tools: Tools, tries: int = 20) -> None:
    """GitHub updates the PR head a moment after a push; the review must see the pushed commit."""
    head = git_out(pr.folder, "rev-parse", "HEAD")
    for n in range(tries):
        data = json.loads(tools.gh(["pr", "view", str(pr.number), "--json", "headRefOid"], pr.folder))
        if data.get("headRefOid") == head:
            return
        if n < tries - 1:
            tools.sleep(3)
    raise Stop(f"GitHub does not show commit {head[:12]} on PR #{pr.number} yet; run `mush pr {pr.trail}` again")


def decide(rt: engine.Runtime, pr: Pr, tools: Tools, finding: Finding, n: int) -> bool:
    """The person's decision on one finding. False: nobody can answer."""
    while True:
        answer = rt.ask(f"Finding {n}: {MENU}") if rt.ask else None
        if answer is None:
            return False
        choice = CHOICES.get(answer.strip().lower()[:1])
        if choice is None:
            rt.say("answer f, b, t, r or a")
            continue
        if choice in ("refute", "accept"):
            reason = rt.ask("Why? (one line; the next review gets it)")
            if reason is None:
                return False
            finding.decision, finding.reason = choice, reason.strip()
            return True
        if choice == "text":
            if edit_text(rt, pr, tools):
                finding.decision = "text"
                return True
            continue
        finding.decision = choice
        return True


def edit_text(rt: engine.Runtime, pr: Pr, tools: Tools) -> bool:
    """The person edits the PR text in a file; mush shows the change and edits the PR only after a yes."""
    old = json.loads(tools.gh(["pr", "view", str(pr.number), "--json", "body"], pr.folder)).get("body") or ""
    path = pr.record.with_name(f"{pr.repo}-{pr.number}-body.md")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(old, encoding="utf-8", newline="\n")
    if rt.ask(f"Edit the PR text in {path}, save it, then press Enter") is None:
        return False
    new = path.read_text(encoding="utf-8-sig")
    if new.strip() == old.strip():
        rt.say("the PR text did not change")
        return False
    rt.say("".join(difflib.unified_diff(old.splitlines(True), new.splitlines(True), "PR text", "new PR text")))
    credit = githooks.attribution(new)
    if credit:
        rt.say("the new PR text credits someone; remove it: " + "; ".join(credit))
        return False
    if not rt.confirm(f"Edit the text of PR #{pr.number}?"):
        return False
    tools.gh(["pr", "edit", str(pr.number), "--body-file", str(path)], pr.folder)
    return True


def commit(pr: Pr, finding: Finding) -> bool:
    """One commit for one fixed finding. False: the flow left nothing to commit."""
    if not git_out(pr.folder, "status", "--porcelain"):
        return False
    git(pr.folder, "add", "-A")
    git(pr.folder, "commit", "--quiet", "-m", f"Fix review finding: {finding.title[:120]}")
    return True


def show(rt: engine.Runtime, n: int, findings: list[Finding], refuted: list[str]) -> None:
    rt.say(f"\nRound {n}: {len(findings)} finding(s)")
    for i, f in enumerate(findings, 1):
        decided = f" (earlier decision: {f.decision}, {f.reason})" if f.decision else ""
        rt.say(f"\nFinding {i} (mush's check: {f.check}){decided}\n{f.text}")
    for line in refuted:
        rt.say(f"\nRefuted by the judge: {line}")


def accepted_debts(rt: engine.Runtime, pr: Pr, accepted: list[Finding]) -> None:
    """A finding the person accepted as a known limit is a debt of the trail's task (plans/core.md, B): the person
    decided it already, so no second question."""
    from mush import debts, tasks
    if not accepted:
        return
    owner = next((r for r in runs.all_runs(pr.workspace) if r.data.get("trail") == pr.trail and tasks.is_work(r.data)), None)
    task = tasks.task_of_run(pr.workspace, owner.id) if owner else None
    if task is None:
        rt.say("the accepted findings are not saved as debts: no task made this trail")
        return
    for f in accepted:
        try:
            item_id = debts.add(pr.workspace, "debt", debts.Item(f.title[:300], [], ""), task.id, "review", "",
                                f"Accepted as a known limit in the review of {pr.repo}#{pr.number}: {f.reason}\n\n{f.text}",
                                [pr.url] if pr.url else [])
            rt.say(f"debt {item_id}: {f.title[:100]}")
        except (debts.DebtError, ValueError, OSError) as error:
            rt.say(f"the accepted finding is not saved as a debt: {error}")


def loop(rt: engine.Runtime, pr: Pr, tools: Tools, rounds: int, who: list[str]) -> str:
    """Review → decisions → fixes → push, until a review has no open finding or the round limit. Returns the
    status: ready, draft (the person said no or nobody could answer), or stopped."""
    pr.load()
    try:
        while True:
            n = len(pr.rounds) + 1
            if n > rounds:
                raise Stop(f"the round limit ({rounds}) is reached; the last fixes have no review")
            wait_for_head(pr, tools)
            run_id, head, verdict = tools.review(pr, known_text(pr.rounds))
            findings, refuted = parse(verdict)
            known = earlier(pr.rounds)
            for f in findings:
                if f.key in known:
                    f.decision, f.reason = known[f.key]["decision"], known[f.key]["reason"]
            record = {"n": n, "run": run_id, "commit": head, "findings": [], "refuted": refuted}
            pr.rounds.append(record)
            show(rt, n, findings, refuted)
            open_ = [f for f in findings if not f.decision]
            for i, f in enumerate(findings, 1):
                if f in open_ and not decide(rt, pr, tools, f, i):
                    record["findings"] = [asdict(x) for x in findings]
                    raise Stop("nobody can decide the findings here; run `mush pr` again in a terminal")
            record["findings"] = [asdict(x) for x in findings]
            pr.save()
            accepted_debts(rt, pr, [f for f in open_ if f.decision == "accept"])
            fixes = [f for f in open_ if f.decision in ("fix", "build")]
            changed = any(f.decision == "text" for f in open_)
            for f in fixes:
                task = f"Fix this review finding of PR #{pr.number} ({pr.url}):\n\n{f.text}"
                done, what = tools.flow(pr, f.decision, task)
                f.reason = f"run {what}"
                record["findings"] = [asdict(x) for x in findings]
                pr.save()
                if not done:
                    raise Stop(f"the {f.decision} run {what} did not finish")
                if not commit(pr, f):
                    raise Stop(f"the {f.decision} run {what} changed nothing")
                changed = True
            if fixes:
                guarded_push(rt, pr, tools)
            if not changed:
                break  # every finding is refuted or accepted, or there were none
        return ready(rt, pr, tools, who)
    except Stop as stop:
        pr.status = "stopped"
        pr.save()
        rt.say(f"\nstopped: {stop}")
        for f in (f for r in pr.rounds[-1:] for f in r["findings"] if f["decision"] not in ("refute", "accept")):
            state = "open" if not f["decision"] else f"{f['decision']}, not reviewed again"
            rt.say(f"{state}: {f['text'].splitlines()[0]}")
        rt.say(f"PR #{pr.number} stays a draft; the report is {pr.record.with_suffix('.md')}")
        return "stopped"


def ready(rt: engine.Runtime, pr: Pr, tools: Tools, who: list[str]) -> str:
    names = ", ".join(who) if who else "nobody (no reviewer is known)"
    answer = rt.confirm(f"The council found no open issues. Set PR #{pr.number} ready for review and request "
                        f"{names}?")
    if not answer:
        pr.status = "draft"
        pr.save()
        rt.say(f"PR #{pr.number} stays a draft: `gh pr ready {pr.number}` sets it ready. "
               f"Report: {pr.record.with_suffix('.md')}")
        return "draft"
    tools.gh(["pr", "ready", str(pr.number)], pr.folder)
    if who:
        tools.gh(["pr", "edit", str(pr.number), "--add-reviewer", ",".join(who)], pr.folder)
    pr.status = "ready"
    pr.save()
    rt.say(f"PR #{pr.number} is ready for review: {pr.url}")
    return "ready"


# ------------------------------------------------------------ mush pr


@dataclass
class Options:
    trail: str
    repo: str | None = None
    title: str | None = None
    body: str | None = None
    yes: bool = False
    me: str | None = None


def existing(pr: Pr, gh: Gh) -> dict | None:
    out = gh(["pr", "list", "--head", pr.branch, "--state", "open", "--json", "number,url,isDraft"], pr.folder)
    found = json.loads(out or "[]")
    return found[0] if found else None


@dataclass
class Ship:
    """The result of ship-check (plans/flows.md step 6): what stops the push, what the person should see, and the
    evidence part of the PR body."""
    blockers: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    evidence: str = ""


def run_of_trail(workspace: Workspace, trail: str):
    from mush.flows import runs
    return next((r for r in runs.all_runs(workspace) if r.data.get("trail") == trail and not r.data.get("trigger_of")),
                None)


def ship_check(rt: engine.Runtime, pr: Pr, check: Callable[[Pr], bool] | None = None) -> Ship:
    """Before a push, in code: the gate result is for the commit that goes out (else the gate runs again), no secret
    in the branch diff, the files outside the task's areas, and the evidence for the PR body."""
    from mush.flows import scan
    from mush.gates import stamps
    from mush.team import Team
    workspace, ship = rt.workspace, Ship()
    if git_out(pr.folder, "status", "--porcelain"):
        ship.notes.append("the trail has uncommitted changes: they are not pushed")
    tree = git_out(pr.folder, "rev-parse", "HEAD^{tree}")
    stamp = stamps.lookup(workspace, tree)
    if (stamp is None or stamp.get("repo") != pr.repo) and check is None:
        ship.notes.append("the gate is not checked here (no gate runner); the pre-push hook checks the stamp")
    elif stamp is None or stamp.get("repo") != pr.repo:
        rt.say(f"ship-check: the gate result is not for {tree[:12]}, the tree that goes out; running the gate")
        ok = check(pr) if check else False
        stamp = stamps.lookup(workspace, tree)
        if not ok or stamp is None:
            ship.blockers.append("the gate does not pass on the commit that goes out (`mush check` in the trail)")
    diff = git(pr.folder, "diff", f"origin/{pr.base}...HEAD", check=False).stdout
    if hits := scan.secrets(diff):
        ship.blockers.append("a secret in the branch: " + "; ".join(hits))
    run = run_of_trail(workspace, pr.trail)
    data = run.data if run else {}
    named = set(data.get("areas") or [])
    if named:
        team = Team(workspace.config.data)
        owners = {f: team.owner(pr.repo if workspace.hub else None, f) for f in scan.files(diff)}
        outside = sorted(f for f, a in owners.items() if not named & set(team.chain(a)))
        if outside:
            ship.notes.append(f"{len(outside)} file(s) outside the task's areas: " + ", ".join(outside[:10]))
    lines = []
    if stamp:
        targets = stamp.get("targets", {})
        passed = [t for t, r in targets.items() if not str(r).startswith("skipped")]
        skipped = [f"{t} ({r})" for t, r in targets.items() if str(r).startswith("skipped")]
        lines.append(f"- Gate: passed on `{tree[:12]}`" + (f" ({', '.join(passed)})" if passed else ""))
        if skipped:
            lines.append(f"- Not run: {', '.join(skipped)}")
    risk = data.get("risk") or {}
    if risk:
        lines.append(f"- Review group: {risk.get('group')}" + (f" ({'; '.join(risk.get('why') or [])})"
                                                            if risk.get("why") else ""))
    for node in (data.get("nodes") or {}).values():
        result = node.get("result") if isinstance(node, dict) else None
        if isinstance(result, dict) and result.get("review") == "LGTM":
            lines.append(f"- Review: LGTM after {result.get('rounds', 1)} round(s)")
            break
    if data.get("done_when"):
        lines.append(f"- Done when: {data['done_when']}")
    if lines:
        ship.evidence = "## How it was checked\n\n" + "\n".join(lines)
    return ship


def open_pr(rt: engine.Runtime, opts: Options, tools: Tools) -> str:
    """Push the trail's branch and open its PR; with extra checks, as a draft and then the loop. Returns the status:
    open, ready, draft, stopped, or not pushed."""
    workspace = rt.workspace
    pr = pick(workspace, opts.trail, opts.repo)
    config = settings(workspace, pr.repo)
    title, body = default_text(pr)
    title, body = opts.title or title, body if opts.body is None else opts.body
    credit = githooks.attribution(f"{title}\n\n{body}")
    if credit:
        raise WorkspaceError("the PR title or body credits someone; remove it: " + "; ".join(credit))
    from mush import tasks
    task, left = tasks.left_for_later(workspace, opts.trail)   # a PR means the task is done (plans/core.md, B)
    no_reason = [x["summary"] for x in left if not str(x.get("why") or "").strip()]
    if no_reason:
        raise WorkspaceError("a pull request means the task is done; these parts are left with no reason, so they "
                             "cannot become debts: " + "; ".join(no_reason) + ". Do them, or give each a reason "
                             "(`-- why: ...`) in `## Left for later`")
    ship = ship_check(rt, pr, tools.check)   # the built-in ship-check on before.push; it cannot be turned off
    if ship.blockers:
        raise WorkspaceError("not pushed (ship-check): " + "; ".join(ship.blockers))
    if ship.evidence and opts.body is None and "## How it was checked" not in body:
        body = (body.rstrip() + "\n\n" if body.strip() else "") + ship.evidence
    for note in ship.notes:
        rt.say(f"ship-check: {note}")
    checks = wants_checks(config.mode, opts.yes, rt.confirm)
    rt.say(f"\nPR from {pr.branch} into {pr.base} of {pr.repo}" + (", as a draft for extra checks" if checks else "")
           + f"\n\nTitle: {title}\n\n{body or '(no description)'}\n"
           + (f"\nTask {task.id} is done with this PR." if task else "")
           + ("\nThese parts are left; each becomes a debt of the task:\n" + "\n".join(
               f"- {x['summary']} (why: {x['why']}" + (f"; fix when: {x['fix_when']}" if x.get("fix_when") else "") + ")"
               for x in left) + "\n" if left else ""))
    known = known_for(pr, title, body)
    if known:
        rt.say("What mush knows about this change (not in the PR text; check that the text and the code agree with it):\n" + known)
    if not opts.yes:
        answer = rt.confirm(f"Push {pr.branch} and open the PR?")
        if not answer:
            rt.say("not pushed" + ("; run again in a terminal, or with --yes" if answer is None else ""))
            return "not pushed"
    guarded_push(rt, pr, tools, opts.yes)
    found = existing(pr, tools.gh)
    if found:
        pr.number, pr.url = found["number"], found["url"]
        rt.say(f"PR #{pr.number} is already open: {pr.url}")
        if checks and not found.get("isDraft"):
            rt.say("it is not a draft: its reviewers already see it")
    else:
        body_file = workspace.state / "prs" / f"{pr.repo}-{pr.branch.replace('/', '-')}-new-body.md"
        body_file.parent.mkdir(parents=True, exist_ok=True)
        body_file.write_text(body, encoding="utf-8", newline="\n")
        out = tools.gh(["pr", "create", "--base", pr.base, "--head", pr.branch, "--title", title,
                        "--body-file", str(body_file), *(["--draft"] if checks else [])], pr.folder)
        body_file.unlink()
        pr.url = out.strip().splitlines()[-1].strip() if out.strip() else ""
        match = re.search(r"/pull/(\d+)", pr.url)
        if not match:
            raise WorkspaceError(f"gh pr create gave no PR URL: {out.strip()[-300:]}")
        pr.number = int(match.group(1))
        rt.say(f"opened PR #{pr.number}" + (" as a draft" if checks else "") + f": {pr.url}")
    try:   # the PR closes the task of the run that made the trail; the parts left become debts (plans/core.md, B)
        if task:
            made = tasks.done_by_pr(workspace, task, left, f"{pr.repo}#{pr.number}")
            rt.say(f"task {task.id} is done with PR {pr.repo}#{pr.number}" + (f"; debts {', '.join(made)}" if made else ""))
    except (OSError, ValueError) as error:
        rt.say(f"the task is not updated: {error}")
    from mush import cards
    cards.nudge(workspace, rt.say, wait=True)   # a PR that is ready moves its Trello card to In review
    if not checks:
        return "open"
    who = reviewers(pr, config.reviewers, opts.me)
    return loop(rt, pr, tools, config.rounds, who)


def describe(workspace: Workspace, opts: Options) -> list[str]:
    """--dry-run: what `mush pr` would do, without a push, a gh call or a model call."""
    pr = pick(workspace, opts.trail, opts.repo)
    config = settings(workspace, pr.repo)
    mode = config.mode or "ask"
    return [f"would push {pr.branch} of {pr.repo} and open a PR into {pr.base}",
            f"extra checks: {mode}" + (" (with --yes or no terminal: no)" if mode == "ask" else "")
            + f"; at most {config.rounds} review round(s)"]

