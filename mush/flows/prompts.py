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
from mush.config import Config, agent_defaults, role_agent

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


TYPED = '_typed'  # set by the engine on an agent whose node type gave it its contract (never saved)
# node type -> the role whose contract it uses (reply format, handler). `judge` and `review` depend on the node.
TYPES = {'plan': 'planner', 'draft': 'draft', 'propose': 'propose', 'diagnose': 'investigate', 'assess': 'assess',
         'critique': 'critique', 'judge': None, 'write': 'write', 'write-test': 'test-first', 'review': None,
         'security': 'security', 'free': 'free', 'goals': 'goals'}
# what a judge node judges -> its role; findings: of a change in the trail, or of a pull request
JUDGES = {'proposals': 'judge', 'diagnoses': 'judge', 'critiques': 'plan-judge', 'risks': 'assess-judge',
          'findings': ('check-judge', 'review-judge'), 'security': 'judge'}


# the role of a council's judge, when the judge agent is a container: it judges what the members wrote
JUDGE_OF = {'propose': 'judge', 'investigate': 'judge', 'critique': 'plan-judge', 'assess': 'assess-judge',
            'check': 'check-judge', 'review': 'review-judge', 'security': 'judge'}


# the job a call of a role does when its caller gives none: its method, inline under `## Your job` (the role file
# has the contract). The engine gives the critic and the reviewers their jobs itself.
ROLE_JOB = {'planner': ('plan#interview', 'plan#steps'), 'draft': ('plan#steps',), 'assess': ('plan#risks',),
            'investigate': ('debug#diagnose',), 'review': ('review#pr',), 'security': ('review#security',),
            'judge': ('judge#proposals',), 'plan-judge': ('judge#critiques',), 'assess-judge': ('judge#risks',),
            'check-judge': ('judge#findings',), 'review-judge': ('judge#findings',), 'skill-check': ('skill#check',),
            'skill-compare': ('judge#compare',), 'skill-flow': ('skill#flow',),
            'learn': ('learn#rules',)}   # digest and note: no job fits, their role files name the skill learn
# what a judge of the `judge` role judges -> its job; the engine sets it on the agent (JOB) for the call
JUDGE_JOB = {'proposals': 'judge#proposals', 'diagnoses': 'judge#diagnoses', 'security': 'judge#security'}
JOB = '_job'  # set by the engine on the agent of a `judge` call: the JUDGE_JOB of what it judges (never saved)
# a council's members -> what their judge judges
JUDGES_OF = {'propose': 'proposals', 'investigate': 'diagnoses', 'security': 'security'}


def types() -> list[str]:
    """The node types a flow can use."""
    return list(TYPES)


def type_skills(kind: str, judges: str | None = None, pr: bool = False) -> list[str]:
    """The skills a node type brings: its role file's front matter."""
    path = ROLES / f'{type_role(kind, judges, pr)}.md'
    return re.findall(r"[\w:./-]+", skills.split(path)[0].get("skills", "")) if path.is_file() else []


def step_skills(node: dict, agents: dict, root: Path | None = None) -> list[str]:
    """The skills a step has: those of its type (or of its agent's prompt, for a node with no type), of its agent
    and its own. The jobs of the step are the jobs of these skills. `agents` has the built-in defaults."""
    spec = agents.get(node.get('agent')) if isinstance(node.get('agent'), str) else None
    spec = spec if isinstance(spec, dict) else {}
    prompt = spec.get('prompt')
    if node.get('type') in TYPES:
        names = type_skills(node['type'], node.get('judges'))
    elif isinstance(prompt, str) and (prompt.startswith('builtin:') or root is not None):
        path = ROLES / f'{prompt[8:]}.md' if prompt.startswith('builtin:') else root / prompt
        names = re.findall(r"[\w:./-]+", skills.split(path)[0].get("skills", "")) if path.is_file() else []
    else:
        names = []
    own = [s for src in (spec, node) if isinstance(src.get('skills'), list) for s in src['skills'] if isinstance(s, str)]
    return list(dict.fromkeys([*names, *own]))


def type_role(kind: str, judges: str | None = None, pr: bool = False) -> str:
    """The role of a node type. A `review` reviews the change in the trail (check) or a pull request (review)."""
    if kind == 'review':
        return 'review' if pr else 'check'
    if kind == 'judge':
        role = JUDGES.get(judges or 'proposals', 'judge')
        return role[1 if pr else 0] if isinstance(role, tuple) else role
    return TYPES.get(kind) or kind

# role -> the pattern its reply's first line must match
HEADERS = {
    "propose": r"PROPOSAL: RUNG [1-7]",
    "investigate": r"DIAGNOSIS: (HIGH|MEDIUM|LOW|NONE)",
    "judge": r"VERDICT: (PICK [A-Z]|HYBRID|REJECT)",
    "write": r"RESULT: (DONE|PARTIAL|STOPPED)",
    "free": r"(DONE|PUSH|GOAL|GOALS: NONE|GOALS|ASK:.*|STUCK:.*)",
    "test-first": r"RESULT: (DONE|STOPPED)",
    "goals": r"RESULT: (DONE|NONE|STOPPED)",
    "goal-judge": r"GOALS: CHECKED",
    "security": r"SEVERITY: (none|low|medium|high)",
    "review": r"FINDINGS: \d+",
    "review-judge": r"VERDICT: (CLEAN|\d+ finding\(s\))",
    "assess": r"RISKS: \d+",
    "assess-judge": r"VERDICT: (GO|GO-WITH-CONDITIONS|NO-GO)",
    "planner": r"QUESTIONS: [1-9]\d*|PLAN: READY",
    "digest": r"DIGEST: \d+",
    "skill-check": r"FINDINGS: \d+",
    "memory-lint": r"FINDINGS: \d+",
    "calibrate": r"PROPOSALS: \d+",
    "skill-compare": r"WINNER: (A|B|TIE)",
    "draft": r"PLAN: GROUP (NC|C)",
    "critique": r"CRITIQUE: (AGREE|CHANGES [1-9]\d*)",
    "plan-judge": r"PLAN: (KEPT|MERGED|REJECTED)",
    "check": r"CHECK: (LGTM|CHANGES [1-9]\d*)",
    "check-judge": r"VERDICT: (LGTM|CHANGES [1-9]\d*)",
}


def role_text(role: str, config: Config | None = None, extra: tuple[str, ...] = ()) -> str:
    """The role's instructions, then one marker line for the skills it names (`agents.skills` fills it in just
    before the call). The skills are the `skills` of the role's agent in mush.toml, else those in the front matter
    of the role file. A container agent (no prompt of its own, or a node type gave it one) adds its skills to the
    type's skills instead. The style comes last, from agents.call."""
    agent = config.agents.get(role_agent(config.agents, role)) if config is not None else None
    path = agent_prompt(config, role_agent(config.agents, role)) if agent else None
    own = ROLES / f'{role}.md'
    # an agent that holds a role's settings may carry the built-in prompt of another role (an old `[agents.judge]`
    # with prompt = "builtin:judge" holds the goal judge's model): a role with a contract of its own keeps it then
    borrowed = path is not None and path.parent == ROLES and path != own and own.is_file()
    if (path is None or borrowed) and own.is_file():  # a container agent: the role's own contract
        path = own
    meta, body = skills.split(path) if path else ({}, '')
    names = re.findall(r"[\w:./-]+", meta.get("skills", ""))
    if agent is not None and "skills" in agent:
        container = 'prompt' not in agent or agent.get(TYPED) or borrowed
        names = list(dict.fromkeys([*names, *agent["skills"]])) if container else list(agent["skills"])
    names = list(dict.fromkeys([*names, *extra]))
    return "\n\n".join(part for part in (body, skills.marker(names)) if part)


def role_jobs(role: str, config: Config | None = None) -> tuple[str, ...]:
    """The jobs of a call of this role when its caller gives none (ROLE_JOB); a judge's agent may name its own."""
    agent = config.agents.get(role_agent(config.agents, role)) if config is not None else None
    if role == 'judge' and isinstance(agent, dict) and agent.get(JOB):
        return (agent[JOB],)
    return ROLE_JOB.get(role, ())


def build(role: str, sections: list[tuple[str, str]], first: str = "# Input", heading: str = "##",
          config: Config | None = None, skills_extra: tuple[str, ...] = (), jobs: tuple[str, ...] | None = None,
          observer=None) -> str:
    """Role text, then the input under `first`, one `<heading> <title>` per section. Roles that name their
    inputs `# Source`, `# Items` and so on take heading="#" and get no `first` line. The jobs (default: those of the
    role) come last under `## Your job`, unless a section has that title; their skills join the skills marker."""
    from mush.config import IDLE, LIMITS
    jobs = role_jobs(role, config) if jobs is None else jobs
    if jobs and not any(title == "Your job" for title, _ in sections):
        root = config.root if config is not None else None
        sections = [*sections, ("Your job", "\n\n".join(skills.job_text(j, root) for j in jobs))]
        skills_extra = (*skills_extra, *(j.rpartition("#")[0] for j in jobs))
    seconds, cap = config.limits(role) if config is not None else LIMITS["read"]
    limits = (f"{'#' if heading == '#' else '##'} Limits\n\nThis call has at most {cap} tool calls and "
              f"{seconds} seconds, and it stops after {min(IDLE, seconds)} seconds with no step. Plan your work to finish inside them; "
              "when you cannot, stop and say what is left.")   # C19: the agent knows its limits before it starts
    lines = [role_text(role, config, skills_extra), "", limits, "", "---"] + ([] if heading == "#" else ["", first])
    for title, body in sections:
        lines += ["", f"{heading} {title}", "", body.rstrip()]
    prompt = "\n".join(lines) + "\n"
    if observer:
        observer.plan(prompt, sections, role, config)
    return prompt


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


REVIEWS_NAMED = re.compile(r"\bReviews?\s+([A-Z]\b(?:(?:\s*(?:,|/|&|\band\b))+\s*(?:Review\s+)?[A-Z]\b)*)")


def undecided_reviews(verdict: str, reviews: dict[str, str]) -> list[str]:
    """The labels of the reviews that report findings and that the review judge's verdict never names in a decision:
    a `Found by:` line, `## Refuted` or `## Nits`. Any other place (`## Not checked`) is no decision.
    reviews: label -> the text of the review."""
    named: set[str] = set()
    for title in ("Findings", "Refuted", "Nits"):
        for line in re.sub(r"[*`]", "", section(verdict, title)).splitlines():
            found_by = re.match(r"[\s-]*Found by:(.*)", line)
            first = re.match(r"[\s-]*([A-Z])\s*·", line) if title == "Refuted" else None
            for part in ([found_by.group(1)] if found_by else []) + ([first.group(1)] if first else []) + \
                    REVIEWS_NAMED.findall(line):
                named.update(re.findall(r"\b[A-Z]\b", part))
    return [letter for letter, text in reviews.items()
            if letter not in named and not re.fullmatch(r"FINDINGS: 0+", header("review", text) or "FINDINGS: 0")]


def coverage_reminder(missed: list[str]) -> str:
    """Added to the review judge's prompt when its verdict decided nothing about some reviews."""
    names = ", ".join(f"Review {letter}" for letter in missed)
    return (f"\n\n# Missing decisions\n\nYour first verdict has no decision on the findings of {names}. Judge every "
            "finding of every review under `## Reviews`, and write the complete verdict again. Each finding is kept "
            "under `## Findings` with its reviews on the `Found by:` line, or listed under `## Refuted` or `## Nits` "
            "with its review label.\n")


SKIPPED = re.compile(r"^[*_`]*Skipped(?::[*_`]*|[*_`]+:)\s*(.*)$")
ITEM = re.compile(r"^\s*(?:[-*+]|\d+[.)])\s+(.*)$")


def skipped_list(text: str) -> list[str] | None:
    """The `Skipped:` list at the end of a job report (S9): the steps the agent did not do, with the reason.
    `Skipped: none` is []; a reply with no `Skipped:` line is None. The last `Skipped:` line counts."""
    lines = clean(text or "").splitlines()
    start = next((n for n in range(len(lines) - 1, -1, -1) if SKIPPED.match(lines[n].strip())), None)
    if start is None:
        return None
    rest = SKIPPED.match(lines[start].strip()).group(1).strip().rstrip("`").strip()
    found = [] if not rest or rest.lower().rstrip(".") == "none" else [rest]
    for line in lines[start + 1:]:
        item = ITEM.match(line)
        if not item:
            if line.strip():
                break
            continue
        if item.group(1).strip().lower().rstrip(".") != "none":
            found.append(item.group(1).strip())
    return found


def with_skipped(result: dict) -> dict:
    """The step output keeps the `Skipped:` lists of its replies as `skipped_steps` (a council reply: "<agent>: ...")."""
    found: list[str] = []
    seen = False
    texts = [("", v) for v in result.values() if isinstance(v, str)]
    texts += [(f"{r.get('agent')}: ", r.get("text")) for r in result.get("replies") or []   # a solo reply is the text
              if isinstance(r, dict) and r.get("text") not in result.values()]
    for prefix, text in texts:
        items = skipped_list(text) if isinstance(text, str) else None
        if items is not None:
            seen = True
            found += [prefix + i for i in items if prefix + i not in found]
    return {**result, "skipped_steps": found} if seen else result


def lines_with(text: str, prefix: str) -> list[str]:
    return [line[len(prefix):].strip() for line in clean(text).splitlines() if line.startswith(prefix)]


def finding_index(labelled):
    """Assign an ID to each original finding, keeping the original reviews intact and anonymous."""
    from mush.flows.handoffs import Invalid

    index = {}
    for letter, reply in labelled:
        text = reply["text"]
        head = header("review", text) or header("check", text)
        if not head:
            raise Invalid(f"review {letter} has no valid status")
        count = 0 if head.endswith("LGTM") else int(head.split()[-1])
        body = section(text, "Findings")
        entries = [s.strip() for s in body.splitlines() if s.startswith("### ")]
        if not entries:
            entries = [s.strip() for s in body.splitlines() if re.match(r"^\s*(?:[-*] )?\[[A-Z-]+\]", s)]
        if not entries and body.strip(" .\n").casefold() not in ("", "none"):
            entries = [body.splitlines()[0]]
        if count != len(entries) or len(re.findall(r"^## Findings[ \t]*$", text, re.M)) > 1:
            raise Invalid(f"review {letter} declares {count} findings but its blocks are inconsistent")
        for number, title in enumerate(entries, 1):
            index[f"{letter}.{number}"] = title
    return index


def finding_contract(index, kind):
    if not index:
        return []
    ids = ", ".join(index)
    return [("Finding IDs", f"Match IDs by position within each {kind}, in order: {ids}. "
             f"Give every ID one disposition. For kept findings list the IDs on Found by: {kind} A.1, "
             f"{kind} B.2. Start each dropped or downgraded line in Refuted or Nits with its ID, "
             f"for example {kind} A.2 · reason and evidence. Never count one decision for a whole review.")]


def dispositions(text, index, kind):
    """Return per-source dispositions and any unmet obligations. Mentions elsewhere never count."""
    counts = {}
    for key in index:
        counts[key[0]] = counts.get(key[0], 0) + 1
    decisions, errors = {}, []
    head = header("check-judge" if kind == "Check" else "review-judge", text) or ""
    number = re.search(r"\d+", head)
    expected = int(number[0]) if number else 0
    body = section(text, "Findings")
    blocks = re.findall(r"^### .+", body, re.M) or re.findall(r"^(?:[-*] )?\[[A-Z-]+\].*", body, re.M)
    if (not head or len(blocks) != expected
            or (not expected and body.strip(" .\n").casefold() not in ("", "none"))
            or (expected and kind == "Check" and not body.startswith("### "))):
        errors.append("verdict count")
    for title, disposition in (("Findings", "kept"), ("Refuted", "refuted"), ("Nits", "nit")):
        if len(re.findall(rf"^## {title}[ \t]*$", text, re.M)) > 1:
            errors.append("duplicate " + title)
        for line in section(text, title).splitlines():
            line = line.strip(" -*\t")
            if title == "Findings":
                if not line.startswith("Found by:"):
                    continue
                line = line.removeprefix("Found by:").strip()
            else:
                line = line.partition("·")[0]
            for letter, num in re.findall(rf"\b{kind} ([A-Z])(?:\.(\d+))?(?![\w.])", line):
                if not num and counts.get(letter) == 1:
                    num = "1"  # unambiguous legacy output
                key = f"{letter}.{num}"
                if key not in index or key in decisions or (disposition == "kept" and not expected):
                    errors.append(key)
                else:
                    decisions[key] = disposition
    errors.extend(key for key in index if key not in decisions)
    return decisions, errors
