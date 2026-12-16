"""Skills reach a prompt in one of two ways (SPEC: Skills).

A skill is a plain folder with a SKILL.md (the Agent Skills format). A reference names it: `name` (built in, in
`mush/roles/skills/`), `project:name` (`skills/<name>/` next to mush.toml) or `global:path` (under `~/.agents/skills`,
then `~/.claude/skills`; `MUSH_GLOBAL_SKILLS` holds other folders). An agent lists its references in mush.toml; a role
prompt lists its own in its front matter. `role_text` writes one marker line for them. Just before a call, `resolve`
replaces that line, once the access and the agent kind are known:

- an agent that can read files (READ or WRITE through a CLI) gets a list: name, description, path. `stage` copies the
  chosen folders into one temporary folder, which is mounted read-only at `/mush/skills`, and the agent opens a
  SKILL.md only when the task needs it;
- every other call (TEXT, COLLECT, api agents) gets the full skill bodies inline.

Nothing here depends on a CLI's own skill loader, so it works for any model.
"""

from __future__ import annotations

import os
import re
import shutil
from pathlib import Path

SKILLS = Path(__file__).resolve().parents[1] / "roles" / "skills"
MOUNT = "/mush/skills"  # where the folder is mounted in a call that lists skills
MARKER = re.compile(r"^\[\[mush-skills: ([\w:./, -]+)\]\]$", re.MULTILINE)
REF = re.compile(r"[\w:./-]+")


def split(path: Path) -> tuple[dict[str, str], str]:
    """(front matter, body) of a markdown file. The front matter is `key: value` lines between `---` lines."""
    return split_text(path.read_text(encoding="utf-8"))


def split_text(text: str) -> tuple[dict[str, str], str]:
    """(front matter, body) of Markdown text, using the same small front-matter format as skill and role files."""
    text = text.replace("\r\n", "\n")
    if not text.startswith("---\n"):
        return {}, text
    head, _, body = text[4:].partition("\n---\n")
    meta = dict(line.split(": ", 1) for line in head.splitlines() if ": " in line)
    return meta, body.strip()


def marker(names: list[str]) -> str:
    """The one line a prompt holds for its skills until `resolve`; empty when there are none."""
    return f"[[mush-skills: {', '.join(names)}]]" if names else ""


def global_roots() -> list[Path]:
    """The global skills folders that exist, in search order. `MUSH_GLOBAL_SKILLS` (folders split by os.pathsep)
    replaces the two default ones."""
    env = os.environ.get("MUSH_GLOBAL_SKILLS")
    folders = [Path(x) for x in env.split(os.pathsep) if x.strip()] if env else [
        Path.home() / ".agents" / "skills", Path.home() / ".claude" / "skills"]
    return [p for p in folders if p.is_dir()]


def locate(ref: str, root: Path | None) -> Path | None:
    """The folder of a skill reference (it has a SKILL.md), or None. `root` is the folder of mush.toml."""
    kind, _, rest = ref.partition(":") if ":" in ref else ("", "", ref)
    if kind == "project":
        found = [root / "skills" / rest] if root else []
    elif kind == "global":
        found = [base / rest for base in global_roots()]
    elif kind:
        found = []
    else:
        found = [SKILLS / rest]
    return next((p for p in found if (p / "SKILL.md").is_file()), None)


def slug(ref: str) -> str:
    """The folder name of a reference inside the mounted folder: `project:x` is `project-x`."""
    return re.sub(r"[^\w.-]+", "-", ref)


def refs(prompt: str) -> list[str]:
    """The skill references in the marker of a prompt, in order."""
    found = pending(prompt)
    return REF.findall(found.group(1)) if found else []


def folder_of(ref: str, root: Path | None) -> Path:
    folder = locate(ref, root)
    if folder is None:
        raise FileNotFoundError(f"unknown skill '{ref}'")
    return folder


def stage(names: list[str], root: Path | None, into: Path) -> None:
    """Copy each chosen skill folder (and nothing else) into `into`: the one folder a call mounts."""
    for ref in names:
        shutil.copytree(folder_of(ref, root), into / slug(ref), dirs_exist_ok=True)


def inline(names: list[str], root: Path | None = None) -> str:
    """The SKILL.md bodies only. A call with no file access cannot open the reference files, so it is told."""
    parts = []
    for name in names:
        folder = folder_of(name, root)
        refs = sorted(p.relative_to(folder).as_posix() for p in folder.rglob("*.md") if p.name != "SKILL.md")
        note = (f"\n\n(This call has no file access: the reference files of this skill ({', '.join(refs)}) are not "
                "available. Use the rules above.)") if refs else ""
        parts.append(f"# Skill: {name}\n\n{split(folder / 'SKILL.md')[1]}{note}")
    return "\n\n".join(parts)


def listing(names: list[str], root: Path | None = None) -> str:
    lines = ["# Skills", "",
             "Read a skill's SKILL.md before you do work it covers. Do not read the ones the task does not need. "
             "Other files next to a SKILL.md may be read when the SKILL.md points to them.", ""]
    for name in names:
        description = split(folder_of(name, root) / "SKILL.md")[0].get("description", "").strip().strip("\"'")
        lines.append(f"- {name}: {description} File: {MOUNT}/{slug(name)}/SKILL.md")
    return "\n".join(lines)


def pending(prompt: str) -> re.Match[str] | None:
    """The skills marker in the role part of a prompt (before the first `---` line), or None. The input comes
    after that line, so text in it is never read as a marker."""
    return MARKER.search(prompt.split("\n---\n", 1)[0])


def resolve(prompt: str, listed: bool, root: Path | None = None) -> tuple[str, bool]:
    """The prompt with its skills marker replaced by the list (`listed`) or the full bodies, and whether the
    skills folder must be mounted (`stage` it first)."""
    found = pending(prompt)
    if not found:
        return prompt, False
    names = REF.findall(found.group(1))
    text = listing(names, root) if listed else inline(names, root)
    return prompt[:found.start()] + text + prompt[found.end():], listed
