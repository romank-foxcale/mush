"""`mush review <pr>`: the team reviews a pull request at its head; the judge verifies each finding.

The PR head is checked out through `gh` and git as the trail `review-<n>` (detached, read-only for the agents).
The review flow runs on it; the verdict goes to `.mush/runs/<id>/review.md` with the judge's Refuted list, the
lead who must approve and, last, the judge's comment drafts (also alone in `comments.md`), in the language of
`[flows] review.comments`. Nothing is posted to GitHub.
"""

from __future__ import annotations

import json
import re
import subprocess
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from mush import names, trails
from mush.flows import engine, prompts, runs, scan
from mush.team import Team
from mush.workspace import Workspace, WorkspaceError, git, git_out

FIELDS = "number,title,body,url,headRefOid,baseRefName,author,comments"
TOO_LARGE = re.compile(r"HTTP 406|diff exceeded the maximum|too_large", re.I)
URL = re.compile(r"github\.com[/:]([^/]+)/([^/#?]+?)(?:\.git)?/pull/(\d+)")


def gh(args: list[str], cwd: Path) -> str:
    try:
        result = subprocess.run(["gh", *args], cwd=cwd, capture_output=True, text=True, encoding="utf-8",
                                errors="replace")
    except OSError:
        raise WorkspaceError("gh not found: install the GitHub CLI and run `gh auth login`") from None
    if result.returncode != 0:
        raise WorkspaceError(f"gh {' '.join(args[:3])} failed: {result.stderr.strip()[-500:]}")
    return result.stdout


@dataclass
class PullRequest:
    number: int
    repo: str
    title: str
    url: str
    head: str
    text: str  # what the agents read: title, description, comments and review comments on lines
    diff: str


def _slug(url: str) -> str:
    """'owner/name' of a GitHub URL, lower case; '' for another host."""
    match = re.search(r"github\.com[/:]([^/]+)/([^/]+?)(?:\.git)?/?$", url.strip())
    return f"{match.group(1)}/{match.group(2)}".lower() if match else ""


def pick_repo(workspace: Workspace, pr: str, repo: str | None) -> tuple[str, int]:
    """(repo name, PR number) from `<n>`, `#<n>` or a PR URL."""
    repos = workspace.repos()
    match = URL.search(pr)
    if match:
        number = int(match.group(3))
        wanted = f"{match.group(1)}/{match.group(2)}".lower()
        if repo is None:
            for name, base in repos.items():
                remote = git(base, "remote", "get-url", "origin", check=False).stdout
                if _slug(remote) == wanted:
                    repo = name
            if repo is None:
                raise WorkspaceError(f"no repo in this workspace has origin {wanted}")
    elif re.fullmatch(r"#?\d+", pr):
        number = int(pr.lstrip("#"))
    else:
        raise WorkspaceError(f"'{pr}' is not a PR number or URL")
    if repo is None:
        if len(repos) != 1:
            raise WorkspaceError(f"name the repo: --repo one of {', '.join(sorted(repos))}, or give the PR URL")
        repo = next(iter(repos))
    if repo not in repos:
        raise WorkspaceError(f"unknown repo '{repo}'; repos: {', '.join(sorted(repos))}")
    return repo, number


def inline_comments(url: str, number: int, base: Path, run_gh: Callable[[list[str], Path], str]) -> list[str]:
    """The PR's review comments on lines of the diff, every page; `gh pr view` does not return them."""
    match = URL.search(url)
    if not match:
        return []
    out = run_gh(["api", f"repos/{match.group(1)}/{match.group(2)}/pulls/{number}/comments", "--paginate",
                  "--jq", ".[] | {login: .user.login, path, line, original_line, body}"], base)
    found = []
    for raw in out.splitlines():
        if raw.strip():
            c = json.loads(raw)
            line = c.get("line") or c.get("original_line")
            where = f"{c.get('path', '?')}:{line}" if line else c.get("path", "?")
            found.append(f"Review comment by {c.get('login') or '?'} on {where}:\n{c.get('body') or ''}")
    return found


def local_diff(base: Path, number: int, target: str, head: str) -> str:
    """The diff of a PR that is too large for GitHub (more than 300 files or 20,000 lines), made by git in the local clone:
    like GitHub, from the point where the PR left its target branch."""
    into, pr = f"refs/mush/base/{number}", f"refs/mush/pr/{number}"
    git(base, "fetch", "--quiet", "origin", f"+refs/heads/{target}:{into}", f"+refs/pull/{number}/head:{pr}")
    result = subprocess.run(["git", "-c", "core.quotePath=false", "diff", "--no-color", "--no-ext-diff", "--no-textconv", "--src-prefix=a/", "--dst-prefix=b/",
                             "-M", f"{into}...{head}"], cwd=base, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if result.returncode != 0:
        raise WorkspaceError(f"PR #{number} is too large for GitHub's diff, and git could not make it: {result.stderr.strip()[-500:]}")
    return result.stdout


def fetch(workspace: Workspace, repo: str, number: int, run_gh: Callable[[list[str], Path], str] = gh,
          inline: bool = True) -> PullRequest:
    """inline=False: leave out the review comments on lines (`mush threads` reads them as threads itself)."""
    base = workspace.repos()[repo]
    data = json.loads(run_gh(["pr", "view", str(number), "--json", FIELDS], base))
    try:
        diff = run_gh(["pr", "diff", str(number)], base)
    except WorkspaceError as error:
        if not TOO_LARGE.search(str(error)):
            raise
        diff = local_diff(base, number, data["baseRefName"], data["headRefOid"])
    comments = "\n\n".join([*(f"Comment by {c.get('author', {}).get('login', '?')}:\n{c.get('body', '')}"
                              for c in data.get("comments") or []),
                            *(inline_comments(data["url"], number, base, run_gh) if inline else [])])
    text = f"Title: {data['title']}\nURL: {data['url']}\nBase: {data.get('baseRefName', '?')}\n\n" \
           f"{data.get('body') or '(no description)'}" + (f"\n\n{comments}" if comments else "")
    return PullRequest(number, repo, data["title"], data["url"], data["headRefOid"], text, diff)


def checkout(workspace: Workspace, pr: PullRequest) -> Path:
    """The trail `review-<n>`: the PR head, detached. A later review of the same PR moves it to the new head."""
    base = workspace.repos()[pr.repo]
    git(base, "fetch", "--quiet", "origin", f"+refs/pull/{pr.number}/head:refs/mush/pr/{pr.number}")
    fetched = git_out(base, "rev-parse", f"refs/mush/pr/{pr.number}")
    if fetched != pr.head:
        raise WorkspaceError(f"PR #{pr.number}: GitHub says the head is {pr.head[:12]}, origin gave {fetched[:12]}; "
                             "try again")
    name = f"review-{pr.number}"
    target = trails.path(workspace, name, pr.repo)
    if (target / ".git").exists():
        if git_out(target, "status", "--porcelain"):
            raise WorkspaceError(f"{target} has local changes; a review trail must stay clean")
        git(target, "checkout", "--quiet", "--detach", pr.head)
    else:
        target.parent.mkdir(parents=True, exist_ok=True)
        git(base, "worktree", "add", "--quiet", "--detach", str(target), pr.head)
    return target


def comments_language(workspace: Workspace) -> str:
    """`[flows] review.comments`: the language of the drafted review comments; English by default."""
    return str(workspace.config.data.get("flows", {}).get("review", {}).get("comments") or "English")


def split_comments(verdict: str) -> tuple[str, str]:
    """(the verdict without its `## Comments` section, the drafts in it, or '' when there are none)."""
    match = re.search(r"^## Comments[ \t]*\n(.*?)(?=^## |\Z)", verdict, re.M | re.S)
    if not match:
        return verdict, ""
    drafts = match.group(1).strip()
    rest = (verdict[:match.start()] + verdict[match.end():]).rstrip() + "\n"
    return rest, "" if drafts.lower() in ("", "none") else drafts


def report(workspace: Workspace, pr: PullRequest, verdict: str, warnings: str = "") -> str:
    """The review: the run's warnings (a degraded council), the judge's verdict, a Refuted list in every case, the
    approver from the diff's areas, and last the comment drafts to copy into GitHub."""
    verdict, drafts = split_comments(verdict)
    text = verdict.rstrip() + "\n"
    if not prompts.section(verdict, "Refuted"):
        text += "\n## Refuted\n\nNone listed by the judge.\n"
    team = Team(workspace.config.data)
    files = [(pr.repo if workspace.hub else None, f) for f in scan.files(pr.diff)]
    area, lead = team.approver(files) if files else (None, team.workspace_lead())
    text += f"\n## Approver\n\n{area or 'Whole workspace'}: {lead or 'unknown lead'}\n"
    text += f"\n## Comments\n\n{drafts or 'None drafted.'}\n"
    return f"# Review of PR #{pr.number}: {pr.title}\n\n{pr.url} at {pr.head[:12]}\n\n{warnings}{text}"


def not_started(rt: engine.Runtime, opts: engine.Options, repo: str, number: int, title: str, why: str) -> None:
    """A review that could not read its PR is a failed run of a task: the person sees it on the pages, not only in the
    terminal. The next review of the same PR gets the same task."""
    about = f"Review PR #{number} of {repo}" + (f": {title}" if title else "")
    run = runs.new(rt.workspace, "review", about, None, {
        "pr_ref": f"{repo}#{number}", "repo": repo if rt.workspace.hub else None, "repos": {repo: str(rt.workspace.repos()[repo])},
        **({"name": names.clean(opts.name)} if names.clean(opts.name or "") else {})})
    try:
        engine.link_task(rt, rt.workspace, run, opts.task)
    except engine.FlowError as error:   # a wrong --task: the reason of the failed review is what counts
        rt.say(f"warning: no task for this run: {error}")
    run.event("start", f"The review did not start: {why}")
    run.finish("failed", f"the review did not start: {why}")


def review(rt: engine.Runtime, pr_arg: str, opts: engine.Options, repo: str | None = None,
           run_gh: Callable[[list[str], Path], str] = gh, known: str = ""):
    """known: findings the person refuted or accepted in earlier rounds (`mush pr` extra checks)."""
    workspace = rt.workspace
    name, number = pick_repo(workspace, pr_arg, repo)
    pr = None
    try:
        pr = fetch(workspace, name, number, run_gh)
        folder = checkout(workspace, pr)
    except WorkspaceError as error:
        not_started(rt, opts, name, number, pr.title if pr else "", str(error))
        raise
    rt.say(f"PR #{pr.number} {pr.title!r}: {len(scan.files(pr.diff))} file(s), head {pr.head[:12]}, trail {folder}")
    run = engine.start(rt, "review", f"Review PR #{pr.number} of {name}: {pr.title}", opts,
                       {"folder": str(folder), "repos": {name: str(folder)}, "pr": pr.text, "diff": pr.diff,
                        "pr_head": pr.head, "repo": name if workspace.hub else None, "pr_ref": f"{name}#{pr.number}",
                        "comments": comments_language(workspace),
                        **({"known": known} if known else {})})
    if run.data["status"] == "done":
        verdict = run.latest('verdict')
        path = run.folder / "review.md"
        path.write_text(report(workspace, pr, verdict, engine.warning_lines(run.data)), encoding="utf-8", newline="\n")
        _, drafts = split_comments(verdict)
        if drafts:
            (run.folder / "comments.md").write_text(drafts + "\n", encoding="utf-8", newline="\n")
        rt.say(path.read_text(encoding="utf-8"))
        rt.say(f"wrote {path}")
    return run
