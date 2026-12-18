"""`mush learn`: accepted review comments of merged PRs become rule notes, each only after the person's yes.

Accepted: an inline thread whose line changed before the merge (GitHub marks it outdated), or a conversation
whose latest `mush threads` verdict is VALID. The `learn` role gets them as text with people as labels, matches
them to existing rules, and proposes new rules backed by at least two comments. mush checks every candidate,
shows it, and writes `notes/<name>.md` only after a yes. The other comments that teach something general become
napkin lessons (`mush.napkin`), added on their own.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from mush import napkin, notes, review
from mush.agents import Access, Request
from mush.flows import prompts, runs
from mush.plugins import Context, Plugin, Recorder, github
from mush.plugins.threads import valid_keys
from mush.team import Team
from mush.workspace import WorkspaceError

NAME = re.compile(r"[a-z0-9]+(-[a-z0-9]+)*")


@dataclass
class Candidate:
    name: str
    summary: str
    why: str
    area: str | None
    route: str
    check_idea: str
    comments: list[str]
    links: list[str] = field(default_factory=list)

    folder: str = "notes"   # the workspace's memory folder (notes.folder_name)

    @property
    def path(self) -> str:
        return f"{self.folder}/{self.name}.md"

    def text(self) -> str:
        head = ["---", "kind: rule", *( [f"area: {self.area}"] if self.area else []), "status: active",
                f"summary: {self.summary}", f"evidence: [{', '.join(self.links)}]", "---", ""]
        body = [self.why.strip(), "", f"Learned from review comments: {', '.join(self.comments)}."]
        if self.route == "check":
            body += ["", f"A check can enforce it: {self.check_idea.strip()}"]
        return "\n".join(head + body) + "\n"


def accepted(workspace, prs: list[github.PullRequest]) -> list[tuple[github.PullRequest, github.Conversation]]:
    valid = valid_keys(workspace)
    return [(pr, c) for pr in prs for c in pr.conversations if (c.kind == "inline" and c.outdated) or c.key in valid]


def prompt(workspace, chosen: list[tuple[github.PullRequest, github.Conversation]], all_notes) -> str:
    areas = workspace.config.data.get("areas", {})
    area_lines = [f"- {n}: repo {a.get('repo') or a.get('in') or '-'}, paths {a.get('paths', [])}" for n, a in areas.items()]
    rule_lines = [f"- {n.path}: {n.get('summary')}" for n in all_notes if n.active_rule]
    blocks = []
    names_by_pr = {pr.url: github.labels(pr, "Reviewer") for pr, _ in chosen}
    for pr, conversation in chosen:
        names = names_by_pr[pr.url]
        talk = "\n\n".join(f"{names[login]}:\n{github.mention_free(body, names)}" for login, body in conversation.comments)
        hunk = f"\nDiff hunk:\n```diff\n{conversation.hunk}\n```" if conversation.hunk else ""
        blocks.append(f"key: {conversation.key}\nlocation: {github.location(conversation)}{hunk}\n"
                      + prompts.block("COMMENT", "", talk))
    from mush.flows import system   # the learn flow's agent node: its task, role, skills
    return system.prompt(workspace.config, "learn", [("Areas", "\n".join(area_lines) or "- (the whole workspace only)"),
                                                     ("Rules", "\n".join(rule_lines) or "- (none)"),
                                                     ("Comments", "\n\n".join(blocks))])


def check(data: dict, keys: dict[str, str], workspace, all_notes) -> tuple[list[Candidate], list[str], int]:
    """(valid candidates, problems, number of matches)."""
    problems: list[str] = []
    paths = {n.path for n in all_notes}
    folder = notes.folder_name(workspace.root)
    matches = [{**m, "note": notes.note_path(workspace.root, str(m.get("note", "")))}
               for m in data.get("matches") or [] if isinstance(m, dict)]
    good_matches = [m for m in matches if m.get("comment") in keys and m.get("note") in paths]
    if len(good_matches) != len(matches):
        problems.append(f"{len(matches) - len(good_matches)} match(es) name an unknown comment or note; ignored")
    team = Team(workspace.config.data)
    out, seen = [], set()
    for n, raw in enumerate(data.get("candidates") or [], 1):
        if not isinstance(raw, dict):
            problems.append(f"candidate {n} is not an object")
            continue
        name = str(raw.get("name", ""))
        comments = [c for c in raw.get("comments") or [] if c in keys]
        why = []
        if not NAME.fullmatch(name):
            why.append("its name is not kebab case")
        elif name in seen or f"{folder}/{name}.md" in paths or (workspace.root / folder / f"{name}.md").exists():
            why.append(f"the name {name} is taken")
        if not isinstance(raw.get("summary"), str) or not raw["summary"].strip() or "\n" in raw["summary"]:
            why.append("no one-line summary")
        if raw.get("area") is not None and raw.get("area") not in team.areas:
            why.append(f"unknown area {str(raw.get('area'))[:30]!r}")
        if raw.get("route") not in ("note", "check"):
            why.append("route is not note or check")
        if len(set(comments)) < 2:
            why.append("fewer than two known comments back it")
        if why:
            problems.append(f"candidate {n} ({name[:40] or 'no name'}) dropped: {'; '.join(why)}")
            continue
        seen.add(name)
        links = sorted({keys[c] for c in comments})
        out.append(Candidate(name, raw["summary"].strip(), str(raw.get("why") or ""), raw.get("area"), raw["route"],
                             str(raw.get("check_idea") or ""), sorted(set(comments)), links, folder))
    return out, problems, len(good_matches)


def learn(ctx: Context, last: int = 20, repos: list[str] | None = None, run_gh: github.Gh = review.gh,
          confirm: Callable[[str], bool | None] | None = None) -> list[Path]:
    workspace = ctx.workspace
    rt = ctx.runtime()
    known = workspace.repos()
    chosen_repos = repos or list(known)
    unknown = sorted(set(chosen_repos) - set(known))
    if unknown:
        raise WorkspaceError(f"unknown repo(s): {', '.join(unknown)}")
    prs = []
    for repo in chosen_repos:
        prs += github.merged(known[repo], repo, last, run_gh)
    chosen = accepted(workspace, prs)
    warnings = [w for pr in prs for w in pr.truncated]
    for warning in warnings:
        rt.say(f"warning: {warning}")
    rt.say(f"{len(prs)} merged PR(s), {len(chosen)} accepted review comment(s)")
    if not chosen:
        rt.say("no accepted comments; nothing to learn")
        return []
    all_notes = notes.load(workspace)
    from mush.flows import system
    agent = system.model(workspace.config, "learn", "judge")
    if agent is None:
        raise WorkspaceError("no model: set agents.learn.model")
    run = runs.new(workspace, "learn", f"learn from {len(prs)} merged PR(s)", None, {})
    for warning in warnings:  # kept in the run, as `mush threads` does (found by mush review of PR #4)
        run.event("warning", warning)
    reply = rt.call(agent, Request(prompt(workspace, chosen, all_notes), None, Access.TEXT, timeout=900,
                                   style=workspace.config.style_slot("learn")))
    Recorder(run)("learn", reply)
    if not reply.ok:
        run.finish("failed", reply.error[:300])
        raise WorkspaceError(f"the learn call failed: {reply.error[:300]}")
    try:
        data = json.loads(prompts.clean(reply.text))
    except json.JSONDecodeError:
        run.finish("failed", "the reply is not JSON")
        raise WorkspaceError("the learn reply is not JSON") from None
    keys = {c.key: pr.url for pr, c in chosen}
    candidates, problems, matched = check(data if isinstance(data, dict) else {}, keys, workspace, all_notes)
    for problem in problems:
        rt.say(f"warning: {problem}")
    rt.say(f"{matched} comment(s) match an existing rule; {len(candidates)} new rule(s) proposed")
    raw = (data.get("lessons") if isinstance(data, dict) else None) or []
    lessons = [str(x.get("lesson", "")) for x in raw if isinstance(raw, list) and isinstance(x, dict)
               and any(c in keys for c in x.get("comments") or [])]
    if lessons:
        for lesson in napkin.add(workspace, lessons, "a human review comment"):
            rt.say(napkin.suggestion(lesson))
        rt.say(f"{len(lessons)} lesson(s) added to {napkin.location(workspace).relative_to(workspace.root).as_posix()}; commit it")
    ask = confirm or rt.confirm
    written: list[Path] = []
    for candidate in candidates:
        new = notes.parse(candidate.path, candidate.text())
        errors = [e for e in notes.validate(workspace, [*all_notes, new]) if e.startswith(candidate.path)]
        if errors:
            rt.say(f"warning: {candidate.path} is not a valid note: {'; '.join(errors)}")
            continue
        rt.say(f"\n{candidate.path}\n\n{candidate.text()}")
        answer = ask(f"write {candidate.path}?")
        if answer is None:
            rt.say("not written: nobody to confirm (not a terminal)")
            break
        if not answer:
            rt.say("not written")
            continue
        target = workspace.root / candidate.path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(candidate.text(), encoding="utf-8", newline="\n")
        written.append(target)
        rt.say(f"wrote {target}; run `mush sync` to spread it")
    run.data["written"] = [str(p) for p in written]
    from mush.flows import system
    if written and "memory log" in system.steps(workspace.config, "learn", "memory"):
        system.remember(workspace.root, "learn", f"{len(written)} rule note(s) from merged PR comments",
                        {"notes": [str(p) for p in written]})
    run.finish("done")
    return written


def arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--prs", type=int, default=20, help="how many recent merged PRs per repo (default 20)")
    parser.add_argument("--repo", action="append", help="only this repo (repeat)")


def run(ctx: Context, args: argparse.Namespace) -> int:
    try:
        learn(ctx, args.prs, args.repo)
    except WorkspaceError as error:
        print(error, file=sys.stderr)
        return 1
    return 0


PLUGIN = Plugin("learn", "turn accepted review comments into rule notes, each after your yes", arguments, run)
