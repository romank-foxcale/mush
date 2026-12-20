"""What a flow graph may name: the tests of an If node, the services of a Connect node and the triggers of a Start
node (plan U13). The engine and `mush ui` read the same tables, so a test never shows in a page that no code can run."""

from __future__ import annotations

import re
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
    "sources": {"label": "Task sources", "target": "source", "read": ["Trello", "Slack", "Notion meetings", "pasted text"],
                "write": []},
    "sessions": {"label": "Agent sessions", "target": "folder", "read": ["session logs"], "write": []},
    "skills": {"label": "Skill files", "target": "skill", "read": ["skill files", "script check"], "write": []},
    "memory": {"label": "Mush memory", "target": "workspace", "read": ["notes", "memory log", "facts", "lint check", "task logs", "detectors"],
               "write": ["notes", "tasks", "memory log"]},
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
