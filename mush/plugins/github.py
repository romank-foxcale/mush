"""Read pull request conversations through `gh api graphql`, with people replaced by labels.

A conversation is an inline review thread (`T<n>`), a review summary with text (`R<n>`) or a top-level comment by
someone other than the PR author (`C<n>`). Its key is `<repo>#<pr>/<id>`, stable between runs because GitHub
returns each list in creation order. Labels: the PR author is `PR author`; every other person is `<word> A`,
`<word> B` and so on, in the order they first appear in the PR. Logins never reach a prompt or a file.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from mush.review import _slug, gh
from mush.workspace import WorkspaceError, git

Gh = Callable[[list[str], Path], str]

NODES = """
  number title url author { login }
  reviewThreads(first: 100) { pageInfo { hasNextPage } nodes { isResolved isOutdated path line
    comments(first: 50) { pageInfo { hasNextPage } nodes { databaseId author { login } body diffHunk } } } }
  reviews(first: 100) { pageInfo { hasNextPage } nodes { databaseId author { login } body } }
  comments(first: 100) { pageInfo { hasNextPage } nodes { databaseId author { login } body } }
"""
ONE = "query($owner: String!, $name: String!, $number: Int!) { repository(owner: $owner, name: $name) " \
      "{ pullRequest(number: $number) {" + NODES + "} } }"
MERGED = "query($owner: String!, $name: String!, $last: Int!) { repository(owner: $owner, name: $name) " \
         "{ pullRequests(states: MERGED, last: $last) { nodes {" + NODES + "} } } }"


@dataclass
class Conversation:
    key: str
    kind: str  # inline | review | comment
    comments: list[tuple[str, str]]  # (login, body), in order
    path: str | None = None
    line: int | None = None
    hunk: str = ""
    outdated: bool = False
    resolved: bool = False
    reply_to: int | None = None  # the first comment's id: replies to an inline thread go there

    @property
    def case(self) -> str:
        """`reply` when someone answered the first comment, else `comment` (sceptic role)."""
        return "reply" if len(self.comments) > 1 else "comment"


@dataclass
class PullRequest:
    repo: str
    number: int
    title: str
    url: str
    author: str
    conversations: list[Conversation] = field(default_factory=list)
    truncated: list[str] = field(default_factory=list)  # lists longer than one page: read in part only


def slug(base: Path) -> str:
    found = _slug(git(base, "remote", "get-url", "origin", check=False).stdout)
    if not found:
        raise WorkspaceError(f"{base}: origin is not a GitHub repo")
    return found


def query(text: str, variables: dict[str, object], cwd: Path, run_gh: Gh = gh) -> dict:
    args = ["api", "graphql", "-f", f"query={text}"]
    for key, value in variables.items():
        args += ["-F", f"{key}={value}"]
    data = json.loads(run_gh(args, cwd))
    if data.get("errors"):
        raise WorkspaceError("GitHub: " + "; ".join(str(e.get("message", e)) for e in data["errors"])[:500])
    return data["data"]


def _login(node: dict | None) -> str:
    return ((node or {}).get("author") or {}).get("login") or "ghost"


def parse(repo: str, node: dict) -> PullRequest:
    author = _login(node)
    pr = PullRequest(repo, node["number"], node["title"], node["url"], author)
    for key, limit in (("reviewThreads", 100), ("reviews", 100), ("comments", 100)):
        if (node[key].get("pageInfo") or {}).get("hasNextPage"):
            pr.truncated.append(f"PR #{pr.number}: only the first {limit} {key} were read")
    long = [n for n, t in enumerate(node["reviewThreads"]["nodes"], 1)
            if (t["comments"].get("pageInfo") or {}).get("hasNextPage")]
    if long:
        pr.truncated.append(f"PR #{pr.number}: thread(s) {', '.join(f'T{n}' for n in long)} have more than 50 "
                            "comments; only the first 50 were read")
    prefix = f"{repo}#{node['number']}/"
    for n, thread in enumerate(node["reviewThreads"]["nodes"], 1):
        comments = thread["comments"]["nodes"]
        if not comments:
            continue
        pr.conversations.append(Conversation(
            f"{prefix}T{n}", "inline", [(_login(c), c["body"]) for c in comments], thread.get("path"),
            thread.get("line"), comments[0].get("diffHunk") or "", bool(thread.get("isOutdated")),
            bool(thread.get("isResolved")), comments[0]["databaseId"]))
    reviews = [r for r in node["reviews"]["nodes"] if (r.get("body") or "").strip() and _login(r) != author]
    for n, review in enumerate(reviews, 1):
        pr.conversations.append(Conversation(f"{prefix}R{n}", "review", [(_login(review), review["body"])]))
    comments = [c for c in node["comments"]["nodes"] if (c.get("body") or "").strip() and _login(c) != author]
    for n, comment in enumerate(comments, 1):
        pr.conversations.append(Conversation(f"{prefix}C{n}", "comment", [(_login(comment), comment["body"])]))
    return pr


def one(base: Path, repo: str, number: int, run_gh: Gh = gh) -> PullRequest:
    owner, name = slug(base).split("/")
    data = query(ONE, {"owner": owner, "name": name, "number": number}, base, run_gh)
    node = (data.get("repository") or {}).get("pullRequest")
    if node is None:
        raise WorkspaceError(f"no PR #{number} in {owner}/{name}")
    return parse(repo, node)


def merged(base: Path, repo: str, last: int, run_gh: Gh = gh) -> list[PullRequest]:
    owner, name = slug(base).split("/")
    data = query(MERGED, {"owner": owner, "name": name, "last": last}, base, run_gh)
    return [parse(repo, node) for node in data["repository"]["pullRequests"]["nodes"]]


def labels(pr: PullRequest, word: str) -> dict[str, str]:
    """login -> label for one PR."""
    names = {pr.author: "PR author"}
    for conversation in pr.conversations:
        for login, _ in conversation.comments:
            if login not in names:
                names[login] = f"{word} {chr(ord('A') + len(names) - 1)}"
    return names


def mention_free(text: str, names: dict[str, str]) -> str:
    """The text with @mentions of the PR's people replaced by their labels."""
    for login, label in names.items():
        text = re.sub(rf"@{re.escape(login)}\b", label, text, flags=re.I)
    return text


def location(conversation: Conversation) -> str:
    if conversation.kind != "inline":
        return f"{conversation.kind} on the whole PR"
    where = f"{conversation.path}:{conversation.line}" if conversation.line else f"{conversation.path} (line gone)"
    return where + (" (outdated: the line changed after the comment)" if conversation.outdated else "")
