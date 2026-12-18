"""The task template (S10): one task in 5 parts, for the run task, the chat brief and a step's task.

How to do it and a guess at the cause stay out: both narrow the agent's search to the place you pointed at."""

from __future__ import annotations

import re

FIELDS = (("Goal", "what is wrong, or what you want"),
          ("Known", "what you already know (a failing job id, a file, a log line)"),
          ("Constraints", "the real limits (reproduce first, do not change the API)"),
          ("Done when", "a check that can pass or fail"),
          ("Proof", "what the reply must show (commands and their output, counts before and after)"))
NAMES = tuple(name for name, _ in FIELDS)
_NAME = "(" + "|".join(NAMES) + ")"
LINE = re.compile(r"^\s*[*_]*" + _NAME + r"[*_]*\s*:[*_]*\s*(.*)$", re.I)   # Goal: ..., **Done when:** ...
HEADING = re.compile(r"^\s*#{1,6}\s+" + _NAME + r"\s*:?\s*$", re.I)        # ## Done when


def parse(text: str) -> dict[str, str]:
    """The 5 fields of a task text. A line `Goal: ...` (or a heading `## Goal`) starts a field; free text before the
    first field is the Goal. A field that is not there is ''."""
    out: dict[str, list[str]] = {name: [] for name in NAMES}
    current = "Goal"
    for line in (text or "").splitlines():
        match = LINE.match(line) or HEADING.match(line)
        if match:
            current = next(n for n in NAMES if n.lower() == match.group(1).lower())
            line = match.group(2) if match.re is LINE else ""
        out[current].append(line)
    return {name: "\n".join(lines).strip() for name, lines in out.items()}


def render(fields: dict[str, str]) -> str:
    """The task text of the fields, in the template's order; an empty field is left out."""
    return "\n".join(f"{name}: {fields[name].strip()}" for name in NAMES if (fields.get(name) or "").strip())


def blank() -> str:
    """The template with its hints, to fill in."""
    return "\n".join(f"{name}: <{hint}>" for name, hint in FIELDS)


def no_done_when(text: str) -> bool:
    """True when the task has no "Done when", or only the template's hint."""
    value = parse(text)["Done when"].strip("-*` \n").lower()
    return value in ("", "none", "none.") or bool(re.fullmatch(r"<[^>]*>", value))


WARNING = ("the task has no \"Done when\": the agents cannot check that the work is done; add a line "
           "\"Done when: <a check that can pass or fail>\" (the run goes on)")
