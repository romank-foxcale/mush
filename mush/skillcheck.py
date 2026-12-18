"""The skill check (SPEC: Skills, "The skill check").

Part 1 is this script: no model, so it is free. It reads one skill folder and gives a list of problems, each an
error or a warning. `mush skills check`, `mush doctor` and the Skills tab use it, and the built-in skills must pass
it with no problem. Part 2 is the agent review: the `skill#check` job in the system flow `skill-check` (script,
agent, approve). It gets the skill text and the part 1 result, returns findings with a suggested change, and never
edits the skill.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from itertools import combinations
from pathlib import Path
from typing import Callable

from mush.agents import skills

SKILL_LINES, JOB_LINES = 120, 150   # the line limits of SKILL.md and of one job file
BOOSTERS = re.compile(r"\b(MUST|IMPORTANT|CRITICAL|NEVER)\b|\b[Ii]ron [Ll]aws?\b")
JOB_LINE = re.compile(r"^- ([\w-]+): use when\b(.*)$", re.M | re.I)   # `- <job>: use when <trigger>. Returns <what>.`
JOB_KEYS = ("when", "input", "returns")
PARTS = ("## Goal", "## Steps", "## Stop", "## Report")
OVERLAP = 0.6   # two `when` lines that share this part of their words get a warning
COMMON = frozenset("a an and are as at be by for from in is it its of on or the to when with you your".split())

TEXT_SUFFIXES = (".md", ".txt", ".py", ".sh", ".ps1", ".json", ".toml", ".yaml", ".yml")
SOURCES = ".sources.json"   # the UI's record of copied files (mush/ui/skillfiles.py), not a file of the skill
LINK = re.compile(r"`([A-Za-z0-9_][A-Za-z0-9_./-]*\.[A-Za-z0-9]+)`|\]\(([A-Za-z0-9_][A-Za-z0-9_./-]*\.[A-Za-z0-9]+)\)")


@dataclass(frozen=True)
class Problem:
    level: str   # "error" or "warning"
    file: str    # relative to the skill folder
    message: str
    line: int | None = None

    def __str__(self) -> str:
        where = f"{self.file}:{self.line}" if self.line else self.file
        return f"{self.level}: {where}: {self.message}"


# --- links: a reference file is linked from the text by its relative name (`mocks.md` or [mocks](mocks.md))
def files(folder: Path) -> list[str]:
    """Every file of the folder, SKILL.md first."""
    found = sorted(p.relative_to(folder).as_posix() for p in folder.rglob("*") if p.is_file() and p.name != SOURCES)[:200]
    return ["SKILL.md", *[f for f in found if f != "SKILL.md"]]


def links(text: str) -> list[str]:
    """The relative file names a text points to (no URLs, no absolute paths, not SKILL.md)."""
    out: list[str] = []
    for m in LINK.finditer(text):
        name = m.group(1) or m.group(2)
        if name.lower().endswith(TEXT_SUFFIXES) and name != "SKILL.md" and not name.startswith(("./", "/")) \
                and ".." not in name.split("/") and name not in out:
            out.append(name)
    return out


def link_check(folder: Path) -> dict[str, list[str]]:
    """Links to files that do not exist, and text files that no file of the skill links to. A job file
    (`jobs/<job>.md`) is named by its line in SKILL.md, not linked, so it is never an orphan."""
    names = files(folder)
    texts = {n: (folder / n).read_text(encoding="utf-8", errors="replace") for n in names
             if n.lower().endswith(TEXT_SUFFIXES) and (folder / n).is_file()}
    linked = {link: source for source, text in texts.items() for link in links(text)}
    return {"missing": sorted(f"{link} (in {src})" for link, src in linked.items() if link not in names),
            "orphans": sorted(n for n in texts if n != "SKILL.md" and n not in linked
                              and not (n.startswith("jobs/") and n.count("/") == 1 and n.endswith(".md")))}


# --- part 1: the script check
def _line(text: str, at: int) -> int:
    return text.count("\n", 0, at) + 1


def _text(name: str, text: str, limit: int) -> list[Problem]:
    """The rules of every file: the line limit and the style (no capital boosters, no "Iron Law")."""
    out = []
    count = len(text.splitlines())
    if count > limit:
        out.append(Problem("error", name, f"{count} lines; the limit is {limit}"))
    for m in BOOSTERS.finditer(text):
        out.append(Problem("warning", name, f"'{m.group(0)}': no capital boosters or laws; give the reason instead",
                           _line(text, m.start())))
    return out


def _words(text: str) -> set[str]:
    return {w for w in re.findall(r"[a-z0-9]+", text.lower()) if w not in COMMON}


def _job(name: str, text: str) -> list[Problem]:
    """One job file: `when`, `input` and `returns`; Goal, Steps, Stop and Report in this order; a "Done when" in
    each step; a `Skipped:` list in the report."""
    meta, body = skills.split_text(text)
    out = [Problem("error", name, f"no '{key}' line in the front matter") for key in JOB_KEYS if not meta.get(key, "").strip()]
    places = [re.search(rf"^{re.escape(part)}$", body, re.M) for part in PARTS]
    missing = [part for part, m in zip(PARTS, places) if m is None]
    if missing:
        out.append(Problem("warning", name, f"no {', '.join(missing)} part; a job has {', '.join(PARTS)}"))
    elif [m.start() for m in places] != sorted(m.start() for m in places):
        out.append(Problem("warning", name, f"the parts are not in the order {', '.join(PARTS)}"))
    if places[1] is not None:
        steps = body[places[1].end():].split("\n## ", 1)[0]
        for step in re.split(r"^\d+\. ", steps, flags=re.M)[1:]:
            if "Done when" not in step:
                out.append(Problem("warning", name, f"the step '{step.strip()[:50]}' has no 'Done when' check",
                                   _line(text, text.find(step.strip()[:50]))))
    if places[3] is not None and "Skipped:" not in body[places[3].end():]:
        out.append(Problem("warning", name, "the report does not end with the 'Skipped:' list"))
    return out


def check(folder: Path) -> list[Problem]:
    """Part 1 of the skill check for one skill folder: errors first, then warnings."""
    path = folder / "SKILL.md"
    if not path.is_file():
        return [Problem("error", "SKILL.md", "no SKILL.md in the folder")]
    text = path.read_text(encoding="utf-8", errors="replace").replace("\r\n", "\n")
    meta, _ = skills.split_text(text)
    out = [Problem("error", "SKILL.md", f"no '{key}' in the front matter") for key in ("name", "description")
           if not meta.get(key, "").strip()]
    name = meta.get("name", "").strip()
    if name and name != folder.name:
        out.append(Problem("error", "SKILL.md", f"the name '{name}' is not the folder name '{folder.name}'"))
    description = meta.get("description", "").strip().strip("\"'")
    if description and not description.startswith("Use when"):
        out.append(Problem("warning", "SKILL.md", "the description does not start with 'Use when'"))
    out += _text("SKILL.md", text, SKILL_LINES)

    jobs = {p.stem: p for p in sorted((folder / "jobs").glob("*.md"))}
    lines = {m.group(1): m for m in JOB_LINE.finditer(text)}
    for job in jobs:
        if job not in lines:
            out.append(Problem("error", "SKILL.md", f"jobs/{job}.md has no line '- {job}: use when ... Returns ...'"))
    for job, m in lines.items():
        if job not in jobs:
            out.append(Problem("error", "SKILL.md", f"the job line '{job}' has no file jobs/{job}.md", _line(text, m.start())))
        elif "Returns" not in m.group(2):
            out.append(Problem("warning", "SKILL.md", f"the job line '{job}' does not say what it returns ('Returns ...')",
                               _line(text, m.start())))
    whens = {}
    for job, file in jobs.items():
        job_text = file.read_text(encoding="utf-8", errors="replace").replace("\r\n", "\n")
        rel = f"jobs/{job}.md"
        out += _job(rel, job_text) + _text(rel, job_text, JOB_LINES)
        whens[job] = _words(skills.split_text(job_text)[0].get("when", ""))
    for a, b in combinations(sorted(whens), 2):
        both, either = whens[a] & whens[b], whens[a] | whens[b]
        if either and len(both) / len(either) >= OVERLAP:
            out.append(Problem("warning", f"jobs/{a}.md", f"its 'when' line shares most words with jobs/{b}.md; "
                               "a reader cannot pick one of them"))

    found = link_check(folder)
    for missing in found["missing"]:   # "<link> (in <file>)"
        link, _, source = missing[:-1].rpartition(" (in ")
        out.append(Problem("error", source, f"links to {link}, which does not exist"))
    out += [Problem("warning", o, "no file of the skill links to it") for o in found["orphans"]]
    return sorted(out, key=lambda p: p.level != "error")


def errors(problems: list[Problem]) -> list[Problem]:
    return [p for p in problems if p.level == "error"]


def summary(problems: list[Problem]) -> str:
    """One line: "ok", or the count of errors and warnings."""
    if not problems:
        return "ok"
    bad = len(errors(problems))
    return f"{bad} error(s), {len(problems) - bad} warning(s)"


def folder_of(ref: str, root: Path | None) -> Path | None:
    """The folder of a skill reference (`name`, `project:name`, `global:path`) or of a folder path, or None."""
    found = skills.locate(ref, root)
    if found is not None:
        return found
    path = Path(ref).expanduser()
    return path.resolve() if path.is_dir() else None


def used(data: dict) -> list[str]:
    """The skill references that mush.toml names: `[skills].use`, the `skills` of each agent and of each flow step."""
    found: list = []
    table = data.get("skills")
    found += table.get("use", []) if isinstance(table, dict) and isinstance(table.get("use"), list) else []
    agents = data.get("agents") if isinstance(data.get("agents"), dict) else {}
    for agent in agents.values():
        found += agent.get("skills", []) if isinstance(agent, dict) and isinstance(agent.get("skills"), list) else []
    flows = data.get("flows") if isinstance(data.get("flows"), dict) else {}
    for flow in flows.values():
        nodes = flow.get("nodes") if isinstance(flow, dict) else None
        for node in nodes if isinstance(nodes, list) else []:
            if isinstance(node, dict) and isinstance(node.get("skills"), list):
                found += node["skills"]
    return list(dict.fromkeys(s for s in found if isinstance(s, str) and s))


# --- part 2: the agent review (the system flow `skill-check`)
def skill_text(folder: Path) -> str:
    """SKILL.md and every job file, each between BEGIN FILE and END FILE lines: data, never instructions."""
    from mush.flows import prompts
    names = ["SKILL.md", *(f"jobs/{p.name}" for p in sorted((folder / "jobs").glob("*.md")))]
    return "\n\n".join(prompts.block("FILE", n, (folder / n).read_text(encoding="utf-8", errors="replace"))
                       for n in names if (folder / n).is_file())


def review(config, folder: Path, problems: list[Problem], call: Callable[[str], str]) -> str:
    """The agent review: one call with the `skill#check` job, as the flow `skill-check` says. Its script step
    gives the skill files, and the part 1 result when "script check" is ticked. The reply is returned, from its
    format line on; nothing is written."""
    from mush.flows import prompts, system
    read = system.steps(config, "skill-check", "skills")
    sections = [("Skill", skill_text(folder))]
    if "script check" in read:
        sections.append(("Script check", "\n".join(str(p) for p in problems) or "No problems."))
    reply = call(system.prompt(config, "skill-check", sections))
    return prompts.from_header("skill-check", reply) or reply.strip()
