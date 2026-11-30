"""Role prompts and reply formats.

A prompt is the role file (`mush/roles/<role>.md`) with its skills, then the input: rules, task and data. Every
call starts with an empty context (D1), so the prompt carries everything. Each role's reply starts with a fixed
first line; a reply without it is dropped, not guessed at.
"""

from __future__ import annotations

import re
from pathlib import Path

from mush.agents import strip_fence

ROLES = Path(__file__).resolve().parents[1] / "roles"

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
}


def _body(path: Path) -> tuple[dict[str, str], str]:
    text = path.read_text(encoding="utf-8").replace("\r\n", "\n")
    if not text.startswith("---\n"):
        return {}, text
    head, _, body = text[4:].partition("\n---\n")
    meta = dict(line.split(": ", 1) for line in head.splitlines() if ": " in line)
    return meta, body.strip()


def role_text(role: str) -> str:
    """The role's instructions followed by the skills it names."""
    meta, body = _body(ROLES / f"{role}.md")
    parts = [body]
    for skill in re.findall(r"[\w-]+", meta.get("skills", "")):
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


def section(text: str, title: str) -> str:
    """The body of `## <title>` (up to the next `## ` heading), or ''."""
    match = re.search(rf"^## {re.escape(title)}[ \t]*\n(.*?)(?=^## |\Z)", clean(text), re.M | re.S)
    return match.group(1).strip() if match else ""


def lines_with(text: str, prefix: str) -> list[str]:
    return [line[len(prefix):].strip() for line in clean(text).splitlines() if line.startswith(prefix)]
