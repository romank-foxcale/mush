"""What a flow graph may name: the tests of an If node, the services of a Connect node and the triggers of a Start
node (plan U13). The engine and `mush ui` read the same tables, so a test never shows in a page that no code can run."""

from __future__ import annotations

import re
from collections.abc import Callable
from fnmatch import fnmatchcase
from typing import Any

# test -> {label, values} for a word test, or {label, number: True} for a number test
CONDITIONS: dict[str, dict[str, Any]] = {
    "group": {"label": "Plan group", "values": ["NC", "C"]},
    "gate": {"label": "Gate result", "values": ["passed", "failed"]},
    "review": {"label": "Review result", "values": ["LGTM", "findings"]},
    "risky": {"label": "Diff touches risky path", "values": ["yes", "no"]},
    "diff_lines": {"label": "Changed lines", "number": True},
    "diff_files": {"label": "Changed files", "number": True},
}

# The tests of a Route node that ask what changed: `<test> <value>`. A path can also use every test of an If node.
# `of`: the value is a name of that table; else it is one or more file patterns, with a comma between them.
ROUTE_TESTS: dict[str, dict[str, Any]] = {
    "repo": {"label": "A repo changed", "of": "repos"},
    "area": {"label": "An area changed", "of": "areas"},
    "file": {"label": "A changed file matches"},
    "only": {"label": "Every changed file matches"},
}
ELSE = "else"  # the path of a Route node when no condition is true
PICKS = ("all", "first")

# service -> {label, target, read, write}: the items a Connect node can tick
CONNECTIONS: dict[str, dict[str, Any]] = {
    "trello": {"label": "Trello", "target": "board", "read": ["board", "list", "card", "comments"],
               "write": ["card", "comment", "move card"]},
    "slack": {"label": "Slack", "target": "channel", "read": ["channel", "thread"], "write": ["message", "reply"]},
    "notion": {"label": "Notion", "target": "page", "read": ["page", "database"], "write": ["page", "comment"]},
    "github": {"label": "GitHub", "target": "repo", "read": ["PR", "PR comments", "merged PR comments", "issues", "CI status"],
               "write": ["open PR", "comment", "review"]},
    "docker": {"label": "Docker", "target": "gate", "read": [], "write": ["run gate", "run sandbox"]},
    # what the system flows (note, triage, digest, learn, skill-check) read and write; their commands run these steps
    "sources": {"label": "Task sources", "target": "source", "read": ["Trello", "Slack", "Notion meetings", "Notion pages", "pasted text"],
                "write": []},
    "sessions": {"label": "Agent sessions", "target": "folder", "read": ["session logs"], "write": []},
    "skills": {"label": "Skill files", "target": "skill", "read": ["skill files", "script check"], "write": []},
    "memory": {"label": "Mush memory", "target": "workspace", "read": ["notes", "memory log", "facts", "lint check", "task logs", "detectors"],
               "write": ["notes", "tasks", "inbox", "memory log"]},
}

LABEL_ADDED = "label added"
TRIGGERS: dict[str, dict[str, Any]] = {
    "manual": {"label": "Manual", "keys": [], "events": [],
               "hint": "You run `mush <flow> \"<task>\"`; the task text is the input."},
    "trello": {"label": "Trello", "keys": ["board", "list"], "events": [],
               "hint": "A card moved to this list starts a run; the card is the input."},
    "github": {"label": "GitHub", "keys": ["repo", "event", "label"], "events": ["PR opened", "PR comment", LABEL_ADDED],
               "hint": "The PR or the comment is the input."},
}
TRIGGER_KEYS = ("board", "list", "repo", "event", "label")

WORD_OPS, NUMBER_OPS = ("==", "!="), (">", "<", "==")
WHOLE = re.compile(r"-?\d+")


def condition_problem(text: str) -> str | None:
    """None when `text` is `<test> <op> <value>` with a known test, a right op and a right value."""
    parts = text.split(None, 2)
    if len(parts) != 3:
        return "the condition is '<test> <op> <value>', for example group == C"
    test, op, value = parts
    cond = CONDITIONS.get(test)
    if cond is None:
        return f"'{test}' is not a known test: {sorted(CONDITIONS)}"
    if cond.get("number"):
        if op not in NUMBER_OPS:
            return f"for '{test}' the op is one of {list(NUMBER_OPS)}"
        return None if WHOLE.fullmatch(value) else f"for '{test}' the value is a whole number"
    if op not in WORD_OPS:
        return f"for '{test}' the op is one of {list(WORD_OPS)}"
    return None if value in cond["values"] else f"for '{test}' the value is one of {cond['values']}"


def evaluate(text: str, values: dict[str, Any]) -> bool:
    test, op, value = text.split(None, 2)
    expected = int(value) if CONDITIONS[test].get('number') else value
    actual = values[test]
    return {'==': lambda: actual == expected, '!=': lambda: actual != expected,
            '>': lambda: actual > expected, '<': lambda: actual < expected}[op]()


def _patterns(text: str) -> list[str]:
    return [p.strip() for p in text.split(",") if p.strip()]


def route_problem(text: str) -> str | None:
    """None when `text` is a condition of a Route path: `repo <name>`, `area <name>`, `file <patterns>`,
    `only <patterns>`, or a condition of an If node."""
    test, _, value = text.strip().partition(" ")
    if test not in ROUTE_TESTS:
        if test in CONDITIONS:
            return condition_problem(text)
        return f"'{test}' is not a known test: {[*ROUTE_TESTS, *sorted(CONDITIONS)]}"
    if "of" in ROUTE_TESTS[test]:
        return None if value.strip() else f"for '{test}' the value is a name in [{ROUTE_TESTS[test]['of']}]"
    return None if _patterns(value) else f"for '{test}' the value is a file pattern, for example docs/*"


def route_facts(files: list[str], repos: dict[str, str], team: Any) -> dict[str, Any]:
    """What a Route node asks about a change. `repos` is repo -> its folder in the trail ("" for the trail itself).
    A pattern can match the path in the trail or the path in the repo, so `docs/*` works in a hub too."""
    facts: dict[str, Any] = {"repos": set(), "areas": set(), "files": []}
    for file in files:
        path = file.replace("\\", "/")
        repo, inner = next(((r, path[len(p) + 1:] if p else path) for r, p in repos.items()
                            if not p or path.startswith(p + "/")), (None, path))
        facts["files"].append((path, inner))
        if repo:
            facts["repos"].add(repo)
        facts["areas"] |= {a for a in team.chain(team.owner(repo, inner)) if a}
    return facts


def route_takes(text: str, facts: dict[str, Any], values: Callable[[], dict[str, Any]]) -> bool:
    """`values` gives the values of the If tests; it runs only for a path that uses one."""
    test, _, value = text.strip().partition(" ")
    if test not in ROUTE_TESTS:
        return evaluate(text, values())
    if "of" in ROUTE_TESTS[test]:
        return value.strip() in facts[ROUTE_TESTS[test]["of"]]
    hits = [any(fnmatchcase(name, p) for name in pair for p in _patterns(value)) for pair in facts["files"]]
    return any(hits) if test == "file" else bool(hits) and all(hits)


def route_paths(node: dict[str, Any], facts: dict[str, Any], values: Callable[[], dict[str, Any]]) -> list[str]:
    """The names of the paths that run: each path whose condition is true (`pick = "first"`: only the first), or else."""
    out = []
    for path in node["route"]:
        if route_takes(path["if"], facts, values):
            out.append(path["name"])
            if node.get("pick") == "first":
                break
    return out or [ELSE]
