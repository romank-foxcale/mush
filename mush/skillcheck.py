"""The skill check (SPEC: Skills, "The skill check").

Part 1 is this script: no model, so it is free. It reads one skill folder and gives a list of problems, each an
error or a warning. `mush skills check`, `mush doctor` and the Skills tab use it, and the built-in skills must pass
it with no problem. Part 2 is the agent review: the `skill#check` job in the system flow `skill-check` (script,
agent, approve). It gets the skill text and the part 1 result, returns findings with a suggested change, and never
edits the skill.
"""

from __future__ import annotations

import json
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
FLOW_KINDS = ("input", "step", "decision", "end", "fail")   # the node kinds of a flow file
LABEL_MAX = 32   # a node label longer than this gets a warning: the graph shows short labels
NUMBERED = re.compile(r"^\d+\.\s+(.*?)(?=^\d+\.\s|^\S|\Z)", re.M | re.S)   # one item of a numbered list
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


SKILL_DIRS = ("jobs", "references", "scripts", "assets")   # folders a skill keeps its own files in


def skill_relative(link: str, folder: Path) -> bool:
    """A link that must be a file of the skill: a path under one of its folders, or a bare lower-case `.md` name.
    A repo file a skill only names (`pyproject.toml`, `src/app.py`, `README.md`) is not one, so it is never missing."""
    head, sep, _ = link.partition("/")
    if sep:
        return head in SKILL_DIRS or (folder / head).is_dir()
    return link.lower().endswith(".md") and not link[:-3].isupper()


def link_check(folder: Path) -> dict[str, list[str]]:
    """Links to files that do not exist, and text files that no file of the skill links to. A job file
    (`jobs/<job>.md`) is named by its line in SKILL.md, not linked, so it is never an orphan."""
    names = files(folder)
    texts = {n: (folder / n).read_text(encoding="utf-8", errors="replace") for n in names
             if n.lower().endswith(TEXT_SUFFIXES) and (folder / n).is_file()}
    linked = {link: source for source, text in texts.items() for link in links(text)}
    return {"missing": sorted(f"{link} (in {src})" for link, src in linked.items()
                              if link not in names and skill_relative(link, folder)),
            "orphans": sorted(n for n in texts if n != "SKILL.md" and n not in linked
                              and not (n.startswith("jobs/") and n.count("/") == 1 and n.endswith(".md"))
                              and not flow_owner(n))}


# --- flows: `jobs/<job>.flow.json` (or `SKILL.flow.json`) draws the logic of a job as a graph in the Skills tab
def flow_owner(rel: str) -> str | None:
    """The file whose flow `rel` is (`jobs/x.flow.json` -> `jobs/x.md`, `SKILL.flow.json` -> `SKILL.md`), or None."""
    if rel == "SKILL.flow.json":
        return "SKILL.md"
    m = re.fullmatch(r"jobs/([^/]+)\.flow\.json", rel)
    return f"jobs/{m.group(1)}.md" if m else None


def steps(text: str) -> list[str]:
    """The steps of a job or skill file: the items of the numbered list under `## Steps`, else of the first section
    with a numbered list (for example the ladder of lean-code). Step n of a flow is item n."""
    body = skills.split_text(text)[1]
    sections = re.findall(r"^## +(.+?)[ \t]*$(.*?)(?=^## |\Z)", body, re.M | re.S)
    chosen = next((c for t, c in sections if t.strip().lower() == "steps"), None)
    if chosen is None:
        chosen = next((c for _, c in sections if NUMBERED.search(c)), "")
    return [item.strip() for item in NUMBERED.findall(chosen)]


def flow_check(rel: str, text: str, count: int) -> list[Problem]:
    """One flow file: JSON with `nodes` (id, kind, label; `step` n of the file's steps; `side`; `detail`) and
    `edges` ([from, to] or [from, to, label]). `count` is the number of steps of the file it draws."""
    try:
        data = json.loads(text)
    except ValueError as error:
        return [Problem("error", rel, f"not valid JSON: {error}")]
    nodes, edges = (data.get("nodes"), data.get("edges")) if isinstance(data, dict) else (None, None)
    if not isinstance(nodes, list) or not isinstance(edges, list):
        return [Problem("error", rel, "a flow is {\"nodes\": [...], \"edges\": [...]}")]
    out, ids, drawn = [], set(), set()
    for i, node in enumerate(nodes, 1):
        if not isinstance(node, dict) or not isinstance(node.get("id"), str) or not node["id"]:
            out.append(Problem("error", rel, f"node {i} has no id"))
            continue
        nid = node["id"]
        if nid in ids:
            out.append(Problem("error", rel, f"the node id '{nid}' is used twice"))
        ids.add(nid)
        if node.get("kind") not in FLOW_KINDS:
            out.append(Problem("error", rel, f"node '{nid}': the kind '{node.get('kind')}' is not one of {', '.join(FLOW_KINDS)}"))
        label = node.get("label")
        if not isinstance(label, str) or not label.strip():
            out.append(Problem("error", rel, f"node '{nid}' has no label"))
        elif len(label) > LABEL_MAX:
            out.append(Problem("warning", rel, f"node '{nid}': the label has {len(label)} characters; keep it at most {LABEL_MAX}"))
        if "step" in node:
            step = node["step"]
            if node.get("kind") not in ("step", "decision") or not isinstance(step, int) or isinstance(step, bool) \
                    or not 1 <= step <= count:
                out.append(Problem("error", rel, f"node '{nid}': step {step!r} is not a step of the file (it has {count})"))
            else:
                drawn.add(step)
    for edge in edges:
        ok = isinstance(edge, list) and len(edge) in (2, 3) and all(isinstance(x, str) for x in edge)
        if not ok:
            out.append(Problem("error", rel, f"the edge {edge!r} is not [from, to] or [from, to, label]"))
        elif edge[0] not in ids or edge[1] not in ids:
            out.append(Problem("error", rel, f"the edge {edge[0]} -> {edge[1]} names a node that does not exist"))
    missing = [str(n) for n in range(1, count + 1) if n not in drawn]
    if missing:
        out.append(Problem("warning", rel, f"no node draws step {', '.join(missing)}"))
    kinds = [n.get("kind") for n in nodes if isinstance(n, dict)]
    if kinds.count("input") != 1:
        out.append(Problem("warning", rel, f"a flow has exactly one input node; this one has {kinds.count('input')}"))
    if "end" not in kinds:
        out.append(Problem("warning", rel, "a flow has at least one end node"))
    return out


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
        flow = folder / "jobs" / f"{job}.flow.json"
        if flow.is_file():
            out += flow_check(f"jobs/{job}.flow.json", flow.read_text(encoding="utf-8", errors="replace"), len(steps(job_text)))
        else:
            out.append(Problem("warning", rel, f"no flow file jobs/{job}.flow.json: the Skills tab cannot draw its logic; "
                               "make one with the skill#flow job (Draw flow on the Skills tab)"))
    if (folder / "SKILL.flow.json").is_file():
        out += flow_check("SKILL.flow.json", (folder / "SKILL.flow.json").read_text(encoding="utf-8", errors="replace"),
                          len(steps(text)))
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


# --- the flow drawer: the job `skill#flow` (role `skill-flow`) writes a flow file for a job that has none
def flow_prompt(config, folder: Path, rel: str) -> str:
    """The prompt of one `skill#flow` call: the job file `rel` (or `SKILL.md`) and its numbered steps."""
    from mush.flows import prompts
    text = (folder / rel).read_text(encoding="utf-8", errors="replace")
    numbered = "\n".join(f"{n}. {s.splitlines()[0][:200]}" for n, s in enumerate(steps(text), 1)) or "No numbered steps."
    return prompts.build("skill-flow", [("Job", prompts.block("FILE", rel, text)), ("Steps", numbered)], config=config)


def flow_reply(reply: str) -> str | None:
    """The flow JSON of a `skill#flow` reply (a code fence or a sentence around it is cut), formatted for the file,
    or None when the reply has no JSON object."""
    start, end = reply.find("{"), reply.rfind("}")
    if start < 0 or end < start:
        return None
    try:
        data = json.loads(reply[start:end + 1])
    except ValueError:
        return None
    if not isinstance(data, dict):
        return None
    nodes = ",\n".join("    " + json.dumps(n, ensure_ascii=False) for n in data.get("nodes") or [])
    edges = ", ".join(json.dumps(e, ensure_ascii=False) for e in data.get("edges") or [])
    return '{\n  "nodes": [\n' + nodes + '\n  ],\n  "edges": [\n    ' + edges + '\n  ]\n}\n'
