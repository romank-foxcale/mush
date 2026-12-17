"""Role prompts and reply formats.

A prompt is the role file (`mush/roles/<role>.md`) with a marker line for its skills (`agents.skills` fills it
in before the call), then the input: rules, task and data. Every call starts with an empty context (D1), so the prompt
carries everything. Each role's reply starts with a fixed first line. Text before that line is cut; a reply with no
such line is asked once more with a format reminder, then dropped and kept in the run folder, never guessed at.
"""

from __future__ import annotations

import re
from pathlib import Path
from copy import deepcopy

from mush.agents import skills, strip_fence
from mush.config import ROLE_AGENT, Config, agent_defaults
from mush.flows.graph import BUILTIN_JOBS

ROLES = Path(__file__).resolve().parents[1] / "roles"


def defaults(config: Config) -> dict:
    """Built-in jobs remain available when the file only specifies models."""
    return agent_defaults(config.agents)


def agent_prompt(config: Config, name: str) -> Path | None:
    """The prompt file of an agent, or None for a container agent: its nodes set their `type`."""
    ref = config.agents[name].get('prompt')
    if not ref:
        return None
    return ROLES / f'{ref[8:]}.md' if ref.startswith('builtin:') else config.root / ref


def agent_role(config: Config, name: str) -> str | None:
    path = agent_prompt(config, name)
    return skills.split(path)[0].get('role') if path else None


def front_skills(config: Config, name: str) -> list[str]:
    """The skills the agent's prompt names in its front matter (used when the agent sets no `skills`)."""
    path = agent_prompt(config, name)
    return re.findall(r"[\w:./-]+", skills.split(path)[0].get("skills", "")) if path else []


def types() -> list[str]:
    """The node types: the contracts mush can parse, one per built-in role file."""
    return sorted(p.stem for p in ROLES.glob('*.md'))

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
    "planner": r"QUESTIONS: [1-9]\d*|PLAN: READY",
    "digest": r"DIGEST: \d+",
    "draft": r"PLAN: GROUP (NC|C)",
    "critique": r"CRITIQUE: (AGREE|CHANGES [1-9]\d*)",
    "plan-judge": r"PLAN: (KEPT|MERGED|REJECTED)",
    "check": r"CHECK: (LGTM|CHANGES [1-9]\d*)",
    "check-judge": r"VERDICT: (LGTM|CHANGES [1-9]\d*)",
}


def role_text(role: str, config: Config | None = None) -> str:
    """The role's instructions, then one marker line for the skills it names (`agents.skills` fills it in just
    before the call). The skills are the `skills` of the role's agent in mush.toml, else those in the front matter
    of the role file. The style comes last, from agents.call."""
    agent = config.agents.get(ROLE_AGENT.get(role, role)) if config is not None else None
    path = agent_prompt(config, ROLE_AGENT.get(role, role)) if agent else ROLES / f'{role}.md'
    meta, body = skills.split(path) if path else ({}, '')
    names = re.findall(r"[\w:./-]+", meta.get("skills", ""))
    if agent is not None and "skills" in agent:
        names = list(agent["skills"])
    return "\n\n".join(part for part in (body, skills.marker(names)) if part)


def build(role: str, sections: list[tuple[str, str]], first: str = "# Input", heading: str = "##",
          config: Config | None = None) -> str:
    """Role text, then the input under `first`, one `<heading> <title>` per section. Roles that name their
    inputs `# Source`, `# Items` and so on take heading="#" and get no `first` line."""
    lines = [role_text(role, config), "", "---"] + ([] if heading == "#" else ["", first])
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
