"""Skills reach a prompt in one of two ways (SPEC: Skills).

A skill is a plain folder with a SKILL.md (the Agent Skills format) in `mush/roles/skills/`. A role names its
skills in its front matter. `role_text` writes one marker line for them. Just before a call, `resolve` replaces
that line, once the access and the agent kind are known:

- an agent that can read files (READ or WRITE through a CLI) gets a list: name, description, path. The folder is
  mounted read-only at `/mush/skills`, and the agent opens a SKILL.md only when the task needs it;
- every other call (TEXT, COLLECT, api agents) gets the full skill bodies inline.

Nothing here depends on a CLI's own skill loader, so it works for any model.
"""

from __future__ import annotations

import re
from pathlib import Path

SKILLS = Path(__file__).resolve().parents[1] / "roles" / "skills"
MOUNT = "/mush/skills"  # where the folder is mounted in a call that lists skills
MARKER = re.compile(r"^\[\[mush-skills: ([\w, -]+)\]\]$", re.MULTILINE)


def split(path: Path) -> tuple[dict[str, str], str]:
    """(front matter, body) of a markdown file. The front matter is `key: value` lines between `---` lines."""
    text = path.read_text(encoding="utf-8").replace("\r\n", "\n")
    if not text.startswith("---\n"):
        return {}, text
    head, _, body = text[4:].partition("\n---\n")
    meta = dict(line.split(": ", 1) for line in head.splitlines() if ": " in line)
    return meta, body.strip()


def marker(names: list[str]) -> str:
    """The one line a prompt holds for its skills until `resolve`; empty when there are none."""
    return f"[[mush-skills: {', '.join(names)}]]" if names else ""


def inline(names: list[str]) -> str:
    return "\n\n".join(f"# Skill: {name}\n\n{split(SKILLS / name / 'SKILL.md')[1]}" for name in names)


def listing(names: list[str]) -> str:
    lines = ["# Skills", "",
             "Read a skill's SKILL.md before you do work it covers. Do not read the ones the task does not need. "
             "Other files next to a SKILL.md may be read when the SKILL.md points to them.", ""]
    for name in names:
        description = split(SKILLS / name / "SKILL.md")[0].get("description", "").strip().strip("\"'")
        lines.append(f"- {name}: {description} File: {MOUNT}/{name}/SKILL.md")
    return "\n".join(lines)


def pending(prompt: str) -> re.Match[str] | None:
    """The skills marker in the role part of a prompt (before the first `---` line), or None. The input comes
    after that line, so text in it is never read as a marker."""
    return MARKER.search(prompt.split("\n---\n", 1)[0])


def resolve(prompt: str, listed: bool) -> tuple[str, bool]:
    """The prompt with its skills marker replaced by the list (`listed`) or the full bodies, and whether the
    skills folder must be mounted."""
    found = pending(prompt)
    if not found:
        return prompt, False
    names = re.findall(r"[\w-]+", found.group(1))
    text = listing(names) if listed else inline(names)
    return prompt[:found.start()] + text + prompt[found.end():], listed
