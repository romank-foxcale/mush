"""The files of one skill folder in the skill dialog: SKILL.md and the reference files next to it.

A reference file is linked from the text of the skill by its relative name (`` see `mocks.md` `` or
`[mocks](mocks.md)`), as in the Agent Skills format; an agent opens it only when the text points to it. A project
skill (`project:<name>`) is always writable here. A built-in skill (mush/roles/skills) is writable only in dev mode.
A global skill is read-only.
"""

from __future__ import annotations

import json
import os
import re
import shutil
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from mush.skillcheck import SOURCES, TEXT_SUFFIXES, files, links  # noqa: F401  (the link rules live in skillcheck)
from mush.skillcheck import link_check as check  # noqa: F401
from mush.tomledit import _err, atomic_write

FILE_MAX = 256 * 1024
NAME = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.-]{0,79}")   # one path part of a reference file
SKIP_DIRS = {".git", "node_modules", ".venv", "venv", "__pycache__", "dist", "build", ".trash", "trails", "runs", "cache"}


def _reply(status: int, message: str) -> tuple[int, dict[str, Any]]:
    return status, {"ok": status < 400, "errors": [] if status < 400 else [_err("file", message)]}


def writable(source: str) -> bool:
    if source == "project":
        return True
    if source == "mush":
        from mush.ui import devmode
        return devmode.MODE["on"] and devmode.available()
    return False


def rel_ok(rel: Any) -> bool:
    """A reference file name: 1 or 2 path parts, a text suffix, no `..`."""
    if not isinstance(rel, str):
        return False
    parts = rel.split("/")
    return 1 <= len(parts) <= 2 and all(NAME.fullmatch(p) and p not in (".", "..") for p in parts) \
        and rel.lower().endswith(TEXT_SUFFIXES)


def read(folder: Path, rel: str) -> tuple[int, dict[str, Any]]:
    if rel != "SKILL.md" and not rel_ok(rel):
        return _reply(422, "not a reference file name")
    path = folder / rel
    if not path.is_file():
        return _reply(404, f"no file '{rel}'")
    try:
        return 200, {"ok": True, "errors": [], "file": rel, "text": path.read_text(encoding="utf-8")}
    except UnicodeDecodeError:
        return _reply(422, f"'{rel}' is not a text file")


def write(folder: Path, rel: str, payload: dict[str, Any]) -> tuple[int, dict[str, Any]]:
    """Save a file of the skill; a new name creates the file. `create`: refuse when the file exists."""
    from mush.ui.skills import skill_text_error
    if rel != "SKILL.md" and not rel_ok(rel):
        return _reply(422, "a file name like mocks.md or ref/mocks.md (letters, digits, . _ -; a text suffix)")
    text = payload.get("text")
    if not isinstance(text, str):
        return _reply(422, "send the text")
    text = text.replace("\r\n", "\n")
    if len(text.encode("utf-8")) > FILE_MAX:
        return _reply(422, f"at most {FILE_MAX // 1024} KB")
    if rel == "SKILL.md":
        problem = skill_text_error(text, check_name=True)
        if problem:
            return _reply(422, problem)
    path = folder / rel
    if payload.get("create") and path.exists():
        return _reply(409, f"'{rel}' exists")
    if isinstance(payload.get("expected_text"), str) and path.is_file() and \
            path.read_text(encoding="utf-8") != payload["expected_text"].replace("\r\n", "\n"):
        return _reply(409, f"'{rel}' changed on disk since you opened it; open the skill again")
    path.parent.mkdir(parents=True, exist_ok=True)
    atomic_write(path, text.encode("utf-8"))
    return 200, {"ok": True, "errors": [], "file": rel, "check": check(folder)}


def delete(folder: Path, rel: str) -> tuple[int, dict[str, Any]]:
    if rel == "SKILL.md" or not rel_ok(rel):
        return _reply(422, "SKILL.md cannot be deleted here; delete the skill instead")
    path = folder / rel
    if not path.is_file():
        return _reply(404, f"no file '{rel}'")
    path.unlink()
    if path.parent != folder and not any(path.parent.iterdir()):
        path.parent.rmdir()
    record = sources(folder)
    if record.pop(rel, None) is not None:
        _save_sources(folder, record)
    return 200, {"ok": True, "errors": [], "check": check(folder)}


def rename(folder: Path, rel: str, to: Any) -> tuple[int, dict[str, Any]]:
    """Rename a reference file, and rewrite the links to it in every text file of the skill."""
    if rel == "SKILL.md" or not rel_ok(rel) or not rel_ok(to):
        return _reply(422, "a reference file name like mocks.md (SKILL.md keeps its name)")
    old, new = folder / rel, folder / to
    if not old.is_file():
        return _reply(404, f"no file '{rel}'")
    if new.exists():
        return _reply(409, f"'{to}' exists")
    new.parent.mkdir(parents=True, exist_ok=True)
    shutil.move(old, new)
    if old.parent != folder and not any(old.parent.iterdir()):
        old.parent.rmdir()
    pattern = re.compile(r"(?<=[`(])" + re.escape(rel) + r"(?=[`)])")
    for name in files(folder):
        path = folder / name
        if not name.lower().endswith(TEXT_SUFFIXES):
            continue
        text = path.read_text(encoding="utf-8", errors="replace")
        changed = pattern.sub(to, text)
        if changed != text:
            atomic_write(path, changed.encode("utf-8"))
    record = sources(folder)
    if rel in record:
        record[to] = record.pop(rel)
        _save_sources(folder, record)
    return 200, {"ok": True, "errors": [], "file": to, "check": check(folder)}


JOB_NAME = re.compile(r"[a-z0-9][a-z0-9-]{0,39}")
JOB_TEMPLATE = """---
when: {when}
input: Say what the step gets, for example the task and the code.
returns: {returns}
---

## Goal

Say what this job achieves, and why.

## Steps

1. Say the first thing to do. Done when: say the check that shows it is done.
2. Say the next thing to do. Done when: say the check that shows it is done.

## Stop

Stop when the goal is met, or when you cannot go on. Say why you stopped.

## Report

Give the result first, then the evidence for it.

Skipped: each step you did not do, with the reason, or "none".
"""


def new_job(folder: Path, name: Any, payload: dict[str, Any]) -> tuple[int, dict[str, Any]]:
    """A new job: `jobs/<name>.md` from the job template (when, input, returns; Goal, Steps with "Done when", Stop,
    Report with `Skipped:`), and its line `- <name>: use when <when>. Returns <returns>.` in SKILL.md, after the last
    job line (else in a new `## Jobs` part at the end)."""
    from mush.skillcheck import JOB_LINE
    if not isinstance(name, str) or not JOB_NAME.fullmatch(name):
        return _reply(422, "a job name like break or find-cause (lowercase letters, digits and -)")
    rel = f"jobs/{name}.md"
    if (folder / rel).exists():
        return _reply(409, f"'{rel}' exists")
    one = lambda key, default: " ".join(str(payload.get(key) or "").split()).rstrip(".") or default  # noqa: E731
    when, returns = one("when", f"a step needs the {name} job"), one("returns", "the result of the job")
    md = folder / "SKILL.md"
    text = md.read_text(encoding="utf-8").replace("\r\n", "\n")
    line = f"- {name}: use when {when}. Returns {returns}."
    found = list(JOB_LINE.finditer(text))
    if found:
        at = found[-1].end()
        text = text[:at] + "\n" + line + text[at:]
    else:
        text = text.rstrip("\n") + "\n\n## Jobs\n\n" + line + "\n"
    (folder / "jobs").mkdir(exist_ok=True)
    atomic_write(folder / rel, JOB_TEMPLATE.format(when=when, returns=returns).encode("utf-8"))
    atomic_write(md, text.encode("utf-8"))
    return 200, {"ok": True, "errors": [], "file": rel, "check": check(folder)}


def sources(folder: Path) -> dict[str, Any]:
    try:
        data = json.loads((folder / SOURCES).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _save_sources(folder: Path, record: dict[str, Any]) -> None:
    if record:
        atomic_write(folder / SOURCES, json.dumps(record, indent=1, sort_keys=True).encode("utf-8"))
    else:
        (folder / SOURCES).unlink(missing_ok=True)


def workspace_files(base: Path, query: str, limit: int = 50) -> list[str]:
    """Text files of the workspace whose path contains `query` (case ignored): the hub, and in a hub each clone
    under .mush/repos/. Paths are relative to the folder of mush.toml."""
    q = query.strip().lower().replace("\\", "/")
    roots = [base] + sorted(p for p in (base / ".mush" / "repos").glob("*") if p.is_dir())
    out: list[str] = []
    seen = 0
    for root in roots:
        for here, dirs, names in os.walk(root):
            dirs[:] = sorted(d for d in dirs if d not in SKIP_DIRS and not d.startswith("."))  # clones are roots of their own
            for name in sorted(names):
                seen += 1
                if seen > 50_000 or len(out) >= limit:
                    return out
                rel = (Path(here) / name).relative_to(base).as_posix()
                if name.lower().endswith(TEXT_SUFFIXES) and q in rel.lower():
                    out.append(rel)
    return out


def _workspace_file(base: Path, rel: Any) -> Path | None:
    from mush.ui.common import inside
    path = inside(base, rel)
    return path if path is not None and path.is_file() and path.name.lower().endswith(TEXT_SUFFIXES) else None


def import_file(folder: Path, base: Path, rel: str, payload: dict[str, Any]) -> tuple[int, dict[str, Any]]:
    """Copy a workspace file into the skill as `rel`, and record where it came from (for Refresh)."""
    if not rel_ok(rel):
        return _reply(422, "a file name like api.md or ref/api.md (letters, digits, . _ -; a text suffix)")
    source = _workspace_file(base, payload.get("path"))
    if source is None:
        return _reply(404, "no such text file in the workspace")
    if (folder / rel).exists():
        return _reply(409, f"'{rel}' exists in the skill")
    text = source.read_text(encoding="utf-8", errors="replace")
    if len(text.encode("utf-8")) > FILE_MAX:
        return _reply(422, f"the file is larger than {FILE_MAX // 1024} KB")
    (folder / rel).parent.mkdir(parents=True, exist_ok=True)
    atomic_write(folder / rel, text.encode("utf-8"))
    record = sources(folder)
    record[rel] = {"path": source.relative_to(base.resolve()).as_posix(), "copied": datetime.now(timezone.utc).isoformat(timespec="seconds")}
    _save_sources(folder, record)
    return 200, {"ok": True, "errors": [], "file": rel, "check": check(folder)}


def refresh(folder: Path, base: Path, rel: str) -> tuple[int, dict[str, Any]]:
    """Copy a recorded source file again; `changed` says whether the text differs."""
    entry = sources(folder).get(rel)
    if not isinstance(entry, dict):
        return _reply(404, f"'{rel}' was not copied from the workspace")
    source = _workspace_file(base, entry.get("path"))
    if source is None:
        return _reply(404, f"the source {entry.get('path')} is gone")
    text = source.read_text(encoding="utf-8", errors="replace")
    old = (folder / rel).read_text(encoding="utf-8") if (folder / rel).is_file() else None
    if text != old:
        atomic_write(folder / rel, text.encode("utf-8"))
    record = sources(folder)
    record[rel] = {**entry, "copied": datetime.now(timezone.utc).isoformat(timespec="seconds")}
    _save_sources(folder, record)
    return 200, {"ok": True, "errors": [], "file": rel, "changed": text != old, "text": text}


def route(method: str, action: str, ref: Any, rel: str, payload: dict[str, Any], base: Path) -> tuple[int, dict[str, Any]]:
    """/api/skill/file (GET read, PUT write, DELETE) and /api/skill/file/rename (POST)."""
    from mush.ui.skills import skill_dir
    folder, source = skill_dir(ref, base)
    if folder is None:
        return _reply(404, f"no skill '{ref}'")
    if method == "GET":
        return read(folder, rel)
    if not writable(source):
        return _reply(403, "a built-in skill changes only in dev mode; a global skill is read-only here"
                      if source == "mush" else "a global skill is read-only here")
    if method == "PUT" and not action:
        return write(folder, rel, payload)
    if method == "DELETE" and not action:
        return delete(folder, rel)
    if method == "POST" and action == "rename":
        return rename(folder, rel, payload.get("to"))
    if method == "POST" and action == "import":
        return import_file(folder, base, rel, payload)
    if method == "POST" and action == "job":
        return new_job(folder, payload.get("name"), payload)
    if method == "POST" and action == "refresh":
        return refresh(folder, base, rel)
    return _reply(405, "method not allowed")
