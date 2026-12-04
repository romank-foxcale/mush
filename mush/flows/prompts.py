"""Role prompts and reply formats.

A prompt is the role file (`mush/roles/<role>.md`) with its skills, then the input: rules, task and data. Every
call starts with an empty context (D1), so the prompt carries everything. Each role's reply starts with a fixed
first line. Text before that line is cut; a reply with no such line is asked once more with a format reminder, then
dropped and kept in the run folder, never guessed at.
"""

from __future__ import annotations

import re
from pathlib import Path

from mush.agents import strip_fence

ROLES = Path(__file__).resolve().parents[1] / "roles"
ALWAYS_SKILLS = ["plain-reply"]  # every role reply is read once, in a fresh context, by an agent or a person

# role -> the pattern its reply's first line must match
HEADERS = {
    "propose": r"PROPOSAL: RUNG [1-7]",
    "investigate": r"DIAGNOSIS: (HIGH|MEDIUM|LOW|NONE)",
    "judge": r"VERDICT: (PICK [A-Z]|HYBRID|REJECT)",
    "write": r"RESULT: (DONE|PARTIAL|STOPPED)",
    "test-first": r"RESULT: (DONE|STOPPED)",
    "security": r"SEVERITY: (none|low|medium|high)",
    "review": r"FINDINGS: \d+",
    "review-judge": r"VERDICT: (CLEAN|\d+ finding\(s\))",
    "assess": r"RISKS: \d+",
    "assess-judge": r"VERDICT: (GO|GO-WITH-CONDITIONS|NO-GO)",
    "planner": r"QUESTIONS: [1-5]|PLAN: READY",
    "digest": r"DIGEST: \d+",
    "draft": r"PLAN: SIZE [SML]",
    "critique": r"CRITIQUE: (AGREE|CHANGES [1-9]\d*)",
    "plan-judge": r"PLAN: (KEPT|MERGED|REJECTED)",
    "check": r"CHECK: (LGTM|CHANGES [1-9]\d*)",
    "check-judge": r"VERDICT: (LGTM|CHANGES [1-9]\d*)",
    "fix-propose": r"FIXES: \d+",
    "fix-check": r"FIX-CHECK: (AGREE|OBJECTIONS [1-9]\d*)",
}


def _body(path: Path) -> tuple[dict[str, str], str]:
    text = path.read_text(encoding="utf-8").replace("\r\n", "\n")
    if not text.startswith("---\n"):
        return {}, text
    head, _, body = text[4:].partition("\n---\n")
    meta = dict(line.split(": ", 1) for line in head.splitlines() if ": " in line)
    return meta, body.strip()


def role_text(role: str) -> str:
    """The role's instructions followed by the skills it names, then the skills every role gets."""
    meta, body = _body(ROLES / f"{role}.md")
    parts = [body]
    named = re.findall(r"[\w-]+", meta.get("skills", ""))
    for skill in named + [s for s in ALWAYS_SKILLS if s not in named]:
        _, skill_body = _body(ROLES / "skills" / skill / "SKILL.md")
        parts.append(f"# Skill: {skill}\n\n{skill_body}")
    return "\n\n".join(parts)


def build(role: str, sections: list[tuple[str, str]], first: str = "# Input", heading: str = "##") -> str:
    """Role text, then the input under `first`, one `<heading> <title>` per section. Roles that name their
    inputs `# Source`, `# Items` and so on take heading="#" and get no `first` line."""
    lines = [role_text(role), "", "---"] + ([] if heading == "#" else ["", first])
    for title, body in sections:
        lines += ["", f"{heading} {title}", "", body.rstrip()]
    return "\n".join(lines) + "\n"


def block(kind: str, label: str, text: str) -> str:
    """Data between BEGIN and END lines: the roles treat it as data, never as instructions."""
    name = f"{kind} {label}".strip()
    return f"BEGIN {name}\n{text.rstrip()}\nEND {name}"


def clean(text: str) -> str:
    return strip_fence(text).strip()


def header(role: str, text: str) -> str | None:
    """The reply's first line when it has the role's format, else None."""
    lines = clean(text).splitlines()
    first = lines[0].strip() if lines else ""
    return first if re.fullmatch(HEADERS[role], first) else None


def from_header(role: str, text: str) -> str | None:
    """The reply from its format line on, or None when no line has the role's format.

    An agent sometimes writes a sentence before the format line ("I have read the diff. FINDINGS: 3 ..."): the
    format line is exact, so the text before it is cut, not the reply dropped (real council review, 2026-12-02)."""
    lines = clean(text).splitlines()
    for n, line in enumerate(lines):
        if re.fullmatch(HEADERS[role], line.strip()):
            return "\n".join([line.strip(), *lines[n + 1:]]).strip()
    return None


def format_reminder(role: str) -> str:
    """Added to the prompt when a reply is asked again because it had no format line."""
    return (f"\n\n# Format\n\nYour first reply had no line in the format of this role, so it could not be used. "
            f"Reply again. The first line of your reply must match the pattern `{HEADERS[role]}`, with nothing "
            f"before it: no sentence, no heading, no code fence.\n")


def section(text: str, title: str) -> str:
    """The body of `## <title>` (up to the next `## ` heading), or ''."""
    match = re.search(rf"^## {re.escape(title)}[ \t]*\n(.*?)(?=^## |\Z)", clean(text), re.M | re.S)
    return match.group(1).strip() if match else ""


def lines_with(text: str, prefix: str) -> list[str]:
    return [line[len(prefix):].strip() for line in clean(text).splitlines() if line.startswith(prefix)]
