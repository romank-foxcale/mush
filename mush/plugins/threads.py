"""Thread judging: `mush threads <pr>` (also `mush review <pr> --threads`).

For each conversation of the PR, two sceptics judge it alone, on the PR head, read-only. When both give the same
usable verdict, it stands; on a split (or an unusable reply) the judge settles it under anonymous labels. Every
verdict comes with evidence and a drafted reply. People are labels (`PR author`, `Commenter A`). A reply is posted
only after a yes on a terminal, and never when it credits an agent. Comment bodies are not stored: the run keeps
keys, verdicts, evidence and the drafted replies.
"""

from __future__ import annotations

import argparse
import random
import re
import sys
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass, field

from mush import githooks, notes, review
from mush.agents import Access, Reply, Request
from mush.flows import prompts, runs, scan
from mush.plugins import Context, Plugin, Recorder, github
from mush.team import Team
from mush.workspace import WorkspaceError

VERDICTS = {
    "comment": ("VALID", "OUT-OF-SCOPE", "REFUTED", "NEEDS-INFO", "PREFERENCE"),
    "reply": ("ADDRESSED", "NOT-ADDRESSED", "PUSHBACK-HOLDS", "PUSHBACK-FAILS"),
}
NO_CODE_NEEDED = {"PREFERENCE", "NEEDS-INFO"}
CITE = re.compile(r"\S+:\d+")


@dataclass
class Judged:
    tag: str | None  # None: not usable
    evidence: list[str] = field(default_factory=list)
    reply: str = ""
    problem: str = ""


@dataclass
class Outcome:
    key: str
    case: str
    location: str
    verdict: str  # a tag, or UNSETTLED
    how: str  # agreed | judge | unsettled
    evidence: list[str]
    reply: str
    tags: list[str | None]  # what each sceptic said


def judged(case: str, text: str) -> Judged:
    """Parse a sceptic or judge reply: `VERDICT: <tag>`, `EVIDENCE:` lines, then `REPLY:` and the reply."""
    cleaned = prompts.clean(text)
    first = cleaned.splitlines()[0].strip() if cleaned else ""
    match = re.fullmatch(r"VERDICT: (\S+)", first)
    if not match or match.group(1) not in VERDICTS[case]:
        return Judged(None, problem=f"first line {first[:40]!r} is no {case} verdict")
    tag = match.group(1)
    before, _, reply = cleaned.partition("\nREPLY:")
    evidence = [line.strip()[2:].strip() for line in before.split("\nEVIDENCE:", 1)[-1].splitlines()
                if line.strip().startswith("- ")] if "\nEVIDENCE:" in before else []
    if not reply.strip():
        return Judged(None, evidence, problem="no REPLY")
    if tag not in NO_CODE_NEEDED and not any(CITE.search(e) for e in evidence):
        return Judged(None, evidence, reply.strip(), problem=f"{tag} without a path:line in EVIDENCE")
    return Judged(tag, evidence, reply.strip())


def conversation_text(conversation: github.Conversation, names: dict[str, str]) -> str:
    return "\n\n".join(prompts.block("COMMENT", "", f"{names[login]}:\n{github.mention_free(body, names)}")
                       for login, body in conversation.comments)


def prompt(role: str, pr: github.PullRequest, conversation: github.Conversation, names: dict[str, str], rules: str,
           reviews: list[tuple[str, str]] | None = None) -> str:
    sections = [("Case", f"Case: {conversation.case}"), ("Rules", rules),
                ("Pull request", f"PR #{pr.number}: {pr.title}"), ("Location", github.location(conversation))]
    if conversation.hunk:
        sections.append(("Diff hunk", f"```diff\n{conversation.hunk}\n```"))
    sections.append(("Conversation", conversation_text(conversation, names)))
    if reviews:
        sections.append(("Reviews", "\n\n".join(prompts.block("REVIEW", label, text) for label, text in reviews)))
    return prompts.build(role, sections)


def judge_one(call: Callable[[str, Request], Reply], record: Callable[[str, Reply], None], agents: list[str],
              judge: str, access: Callable[[str], Access], folder, pr, conversation, names, rules) -> Outcome:
    case = conversation.case
    text = prompt("sceptic", pr, conversation, names, rules)

    def ask(agent: str) -> Reply:
        try:
            reply = call(agent, Request(text, folder, access(agent)))
        except Exception as error:
            reply = Reply(agent, "", "", None, 0, 0.0, [], f"{type(error).__name__}: {error}")
        record("sceptic", reply)
        return reply

    with ThreadPoolExecutor(max_workers=2) as pool:
        replies = list(pool.map(ask, agents))
    found = [judged(case, r.text) if r.ok else Judged(None, problem=r.error[:200]) for r in replies]
    tags = [j.tag for j in found]
    where = github.location(conversation)
    if tags[0] is not None and tags[0] == tags[1]:
        best = found[0]
        return Outcome(conversation.key, case, where, best.tag, "agreed", best.evidence, best.reply, tags)
    order = list(zip(replies, found))
    random.SystemRandom().shuffle(order)
    labelled = [(chr(ord("A") + n), r.text if r.ok else f"(no reply: {j.problem})") for n, (r, j) in enumerate(order)]
    try:
        reply = call(judge, Request(prompt("sceptic-judge", pr, conversation, names, rules, labelled), folder,
                                    access(judge)))
    except Exception as error:
        reply = Reply(judge, "", "", None, 0, 0.0, [], f"{type(error).__name__}: {error}")
    record("sceptic-judge", reply)
    final = judged(case, reply.text) if reply.ok else Judged(None, problem=reply.error[:200])
    if final.tag is None:
        return Outcome(conversation.key, case, where, "UNSETTLED", "unsettled",
                       [f"the judge gave no usable verdict: {final.problem}"], "", tags)
    return Outcome(conversation.key, case, where, final.tag, "judge", final.evidence, final.reply, tags)


def report(pr: github.PullRequest, head: str, outcomes: list[Outcome]) -> str:
    counts: dict[str, int] = {}
    for outcome in outcomes:
        counts[outcome.verdict] = counts.get(outcome.verdict, 0) + 1
    lines = [f"# Threads of PR #{pr.number}: {pr.title}", "", f"{pr.url} at {head[:12]}", "",
             "Verdicts: " + (", ".join(f"{v} {n}" for v, n in sorted(counts.items())) or "no conversations"), ""]
    for o in outcomes:
        lines += [f"## {o.key} · {o.verdict} ({o.how})", "", f"Case: {o.case}. Location: {o.location}.", "",
                  "Evidence:", *[f"- {e}" for e in o.evidence or ["(none)"]], ""]
        if o.reply:
            lines += ["Drafted reply:", "", *[f"> {line}" if line else ">" for line in o.reply.splitlines()], ""]
    return "\n".join(lines)


def post(run_gh: github.Gh, base, pr: github.PullRequest, conversation: github.Conversation, text: str) -> None:
    if conversation.kind == "inline" and conversation.reply_to:
        run_gh(["api", "-X", "POST", f"repos/{github.slug(base)}/pulls/{pr.number}/comments/"
                f"{conversation.reply_to}/replies", "-f", f"body={text}"], base)
    else:
        run_gh(["pr", "comment", str(pr.number), "--body", text], base)


def threads(ctx: Context, pr_arg: str, repo_arg: str | None, run_gh: github.Gh = review.gh,
            confirm: Callable[[str], bool | None] | None = None, only: list[str] | None = None) -> runs.Run:
    workspace = ctx.workspace
    rt = ctx.runtime()
    config = workspace.config.data
    repo, number = review.pick_repo(workspace, pr_arg, repo_arg)
    base = workspace.repos()[repo]
    pr = github.one(base, repo, number, run_gh)
    head = review.fetch(workspace, repo, number, run_gh, inline=False)
    folder = review.checkout(workspace, head)
    conversations = [c for c in pr.conversations if not only or c.key.rsplit("/", 1)[1] in only]
    names = github.labels(pr, "Commenter")
    team = Team(config)
    files = [(repo if workspace.hub else None, f) for f in scan.files(head.diff)]
    rules = notes.render(notes.rules_for_files(team, notes.load(workspace), files, notes.PROMPT_KINDS), team)
    listed = workspace.config.model_of("review") or [n for n, a in config.get("models", {}).items() if "cli" in a]
    listed = [listed] if isinstance(listed, str) else list(listed)
    if not listed:
        raise WorkspaceError("no model for the sceptics: set agents.review.model")
    sceptics = (listed * 2)[:2]  # two sceptics; one agent gives two independent calls
    judge = workspace.config.model_of("judge") or sceptics[0]

    def access(agent: str) -> Access:
        return Access.TEXT if "api" in workspace.config.models[agent] else Access.READ

    run = runs.new(workspace, "threads", f"Threads of PR #{number} of {repo}: {pr.title}", None,
                   {"pr_head": head.head, "verdicts": {}})
    record = Recorder(run)
    for warning in pr.truncated:  # a part of the PR is not judged; say so, never drop it silently
        run.event("warning", warning, rt.say)
    rt.say(f"PR #{number}: {len(conversations)} conversation(s), sceptics {', '.join(sceptics)}, judge {judge}")
    outcomes = []
    for conversation in conversations:
        outcome = judge_one(rt.call, record, sceptics, judge, access, folder, pr, conversation, names, rules)
        outcomes.append(outcome)
        run.data["verdicts"][outcome.key] = {k: v for k, v in asdict(outcome).items() if k != "reply"}
        run.event(outcome.key, f"{outcome.verdict} ({outcome.how})", rt.say)
    path = run.folder / "threads.md"
    path.write_text(report(pr, head.head, outcomes), encoding="utf-8", newline="\n")
    rt.say(path.read_text(encoding="utf-8"))
    ask = confirm or rt.confirm
    for conversation, outcome in zip(conversations, outcomes):
        if not outcome.reply:
            continue
        credit = githooks.attribution(outcome.reply)
        if credit:
            run.event(outcome.key, f"not posted: the reply has {', '.join(credit)}", rt.say)
            continue
        answer = ask(f"post the drafted reply to {outcome.key} ({outcome.verdict})?")
        if answer is None:
            run.event(outcome.key, "not posted: nobody to confirm (not a terminal)", rt.say)
            break
        if answer:
            post(run_gh, base, pr, conversation, outcome.reply)
            run.data["verdicts"][outcome.key]["posted"] = True
            run.event(outcome.key, "posted", rt.say)
    run.finish("done")
    rt.say(f"wrote {path}")
    return run


def arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("pr", help="the PR number or URL")
    parser.add_argument("--repo", help="in a hub: the repo of a PR given by number")
    parser.add_argument("--only", nargs="+", metavar="ID", help="only these conversations, e.g. T1 C2")


def run(ctx: Context, args: argparse.Namespace) -> int:
    pr = getattr(args, "pr", None) or (args.args[0] if getattr(args, "args", None) else None)
    if pr is None:
        print("usage: mush threads <pr number or URL>", file=sys.stderr)
        return 1
    try:
        result = threads(ctx, pr, getattr(args, "repo", None), only=getattr(args, "only", None))
    except WorkspaceError as error:
        print(error, file=sys.stderr)
        return 1
    print(f"run {result.id}: {result.data['status']}")
    return 0


def valid_keys(workspace) -> set[str]:
    """Conversation keys whose latest thread verdict is VALID: `mush learn` counts them as accepted."""
    latest: dict[str, str] = {}
    for run_ in reversed(runs.all_runs(workspace)):  # oldest first, so the newest verdict wins
        for key, verdict in run_.data.get("verdicts", {}).items():
            latest[key] = verdict.get("verdict", "")
    return {key for key, verdict in latest.items() if verdict == "VALID"}


PLUGIN = Plugin("threads", "judge each conversation of a PR: two sceptics, a judge on a split, a drafted reply",
                arguments, run)

