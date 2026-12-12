"""Settings editor: prompts."""

from __future__ import annotations

import json
import os
import re
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

def project_roles(base: Path) -> Path | None:
    """The `roles/` folder next to the toml; None when it would be mush/roles (never written)."""
    from mush.tomledit import ROLES_DIR
    roles = (base / "roles").resolve()
    return None if roles == ROLES_DIR or roles.is_relative_to(ROLES_DIR) else roles


def prompt_path(base: Path, name: Any) -> Path | None:
    from mush.tomledit import NAME
    from mush.ui.common import inside
    roles = project_roles(base)
    if roles is None or not isinstance(name, str) or not NAME.fullmatch(name):
        return None
    return inside(base, f"roles/{name}.md")


def history_dir(base: Path, name: str) -> Path | None:
    from mush.tomledit import NAME
    roles = project_roles(base)
    return roles / ".history" / name if roles and NAME.fullmatch(name) else None


def history_ids(base: Path, name: str) -> list[str]:
    """The version ids (UTC timestamps) of a prompt, newest first."""
    from mush.ui.skills import HISTORY_ID
    folder = history_dir(base, name)
    if folder is None or not folder.is_dir():
        return []
    return sorted((p.stem for p in folder.glob("*.md") if p.is_file() and HISTORY_ID.fullmatch(p.stem)), reverse=True)


def snapshot_prompt(base: Path, file_path: Path, new_text: str) -> None:
    """Before a prompt file in roles/ gets other text: copy the old file to roles/.history/<name>/<UTC>.md."""
    from mush.tomledit import atomic_write
    roles = project_roles(base)
    if roles is None or file_path.parent != roles or file_path.suffix != ".md" or not file_path.is_file():
        return
    old = file_path.read_bytes()
    if old == new_text.encode("utf-8"):
        return
    folder = history_dir(base, file_path.stem)
    if folder is None:
        return
    stamp = datetime.now(timezone.utc).replace(microsecond=0)
    while (folder / (stamp.strftime("%Y%m%dT%H%M%SZ") + ".md")).exists():
        stamp += timedelta(seconds=1)
    atomic_write(folder / (stamp.strftime("%Y%m%dT%H%M%SZ") + ".md"), old)


def prompt_users(data: dict[str, Any], ref: str) -> list[str]:
    agents = data.get("agents", {}) if isinstance(data.get("agents"), dict) else {}
    return [a for a, v in agents.items() if isinstance(v, dict) and v.get("prompt") == ref]


def first_line(text: str) -> str:
    if text.startswith("---"):  # front matter: use its `summary:`, else the text after it
        head, _, rest = text[3:].partition("\n---")
        m = re.search(r"^summary:\s*(.+)$", head, re.M)
        text = m[1].strip("\"' ") if m else rest
    line = next((x.strip().lstrip("#").strip() for x in text.splitlines() if x.strip()), "")
    return line[:100]


def prompt_list(data: dict[str, Any], base: Path) -> list[dict[str, Any]]:
    """Built-in prompts and the project prompts (roles/*.md), each with the agents that use it."""
    from mush.tomledit import NAME, ROLES_DIR
    from mush.ui.common import read_small
    items: list[dict[str, Any]] = []
    for p in sorted(ROLES_DIR.glob("*.md")):
        items.append({"name": p.stem, "ref": "builtin:" + p.stem, "kind": "builtin", "summary": first_line(read_small(p) or ""),
                      "users": prompt_users(data, "builtin:" + p.stem)})
    roles = project_roles(base)
    for p in sorted(roles.glob("*.md")) if roles and roles.is_dir() else []:
        if p.is_file() and NAME.fullmatch(p.stem):
            ref = f"roles/{p.stem}.md"
            items.append({"name": p.stem, "ref": ref, "kind": "project", "summary": first_line(read_small(p) or ""),
                          "users": prompt_users(data, ref), "versions": len(history_ids(base, p.stem))})
    return items


def prompt_reply(status: int, message: str, **extra: Any) -> tuple[int, dict[str, Any]]:
    from mush.tomledit import _err
    return status, {"ok": status < 300, "errors": [] if status < 300 else [_err("prompt", message)], **extra}


def retarget_prompt(text: str, old: str, new: str) -> tuple[str | None, list[str]]:
    """Change `prompt = "<old>"` to `"<new>"` on the key lines of the agents that use it (those lines only).
    Returns (new text, agents); the text is None when the result does not read back as expected."""
    from mush.tomledit import eol_of, parse_text, split_comment
    parsed = parse_text(text)
    if parsed.problem:
        return None, []
    users = prompt_users(parsed.data, old)
    lines = list(parsed.lines)
    pattern = re.compile(r"(^\s*prompt\s*=\s*)([\"'])" + re.escape(old) + r"\2")
    for agent in users:
        block = parsed.blocks["agents"][agent]
        for i in range(block.start + 1, block.keys_end):
            code, comment = split_comment(lines[i].rstrip("\r\n"))
            lines[i] = pattern.sub(lambda m: m[1] + json.dumps(new), code) + comment + eol_of(lines[i])
    out = "".join(lines)
    again = parse_text(out)
    if again.problem or prompt_users(again.data, new) != users or prompt_users(again.data, old):
        return None, users
    return out, users


def move_prompt(path: Path, old: str, new: str) -> tuple[int, dict[str, Any]]:
    from mush.tomledit import NAME, read_file, save, verify_write
    base = path.parent
    src, dest = prompt_path(base, old), prompt_path(base, new)
    if not isinstance(new, str) or not NAME.fullmatch(new) or dest is None:
        return prompt_reply(422, "new_name: letters, digits, '-' and '_'")
    if src is None or not src.is_file():
        return prompt_reply(404, f"no project prompt '{old}'")
    if dest.exists():
        return prompt_reply(409, f"roles/{new}.md exists already")
    h_old, h_new = history_dir(base, old), history_dir(base, new)
    if h_new and h_new.exists() and history_ids(base, new):
        return prompt_reply(409, f"roles/.history/{new} has versions already; choose another name")
    raw, bom, text = read_file(path)
    new_text, users = retarget_prompt(text, f"roles/{old}.md", f"roles/{new}.md")
    if new_text is None:
        return prompt_reply(422, "the toml file cannot be changed safely; the prompt was not renamed")
    verify_write()
    os.replace(src, dest)
    moved = False
    try:
        if h_old and h_new and h_old.is_dir():
            h_new.parent.mkdir(parents=True, exist_ok=True)
            if h_new.exists():
                h_new.rmdir()  # an empty folder
            verify_write()
            os.replace(h_old, h_new)
            moved = True
        if users:
            save(path, raw, bom, new_text)
    except BaseException:
        os.replace(dest, src)
        if moved and h_old and h_new:
            os.replace(h_new, h_old)
        raise
    return prompt_reply(200, "", ref=f"roles/{new}.md", users=users)


def prompt_api(method: str, parts: list[str], payload: dict[str, Any], path: Path) -> tuple[int, dict[str, Any]]:
    """/api/prompts[/<name>[/history[/<id>]]] and /api/prompts/customize."""
    from mush.tomledit import LOCK, MAX_TEXT, NAME, ROLES_DIR, atomic_write, parse_text, read_file, verify_write
    from mush.ui.common import read_small
    from mush.ui.skills import HISTORY_ID
    base = path.parent
    if project_roles(base) is None:
        return prompt_reply(403, "this folder is mush/roles; it is never written")
    with LOCK:
        data = parse_text(read_file(path)[2]).data
        if parts == [] and method == "GET":
            return 200, {"ok": True, "errors": [], "prompts": prompt_list(data, base)}
        if parts == [] and method == "POST":
            name, file = payload.get("name"), prompt_path(base, payload.get("name"))
            if file is None:
                return prompt_reply(422, "name: letters, digits, '-' and '_'")
            if file.exists():
                return prompt_reply(409, f"roles/{name}.md exists already", exists=True, ref=f"roles/{name}.md")
            text = payload.get("text")
            text = f"# {name}\n\n" if text is None else text
            if not isinstance(text, str) or len(text) > MAX_TEXT:
                return prompt_reply(422, "text: the prompt text")
            atomic_write(file, text.replace("\r\n", "\n").encode("utf-8"))
            return prompt_reply(200, "", ref=f"roles/{name}.md")
        if parts == ["customize"] and method == "POST":
            built, name = payload.get("builtin"), payload.get("name") or payload.get("builtin")
            src = ROLES_DIR / f"{built}.md" if isinstance(built, str) and NAME.fullmatch(built) else None
            if src is None or not src.is_file():
                return prompt_reply(404, f"no built-in prompt '{built}'")
            file = prompt_path(base, name)
            if file is None:
                return prompt_reply(422, "name: letters, digits, '-' and '_'")
            if file.exists():
                return prompt_reply(409, f"roles/{name}.md exists already", exists=True, ref=f"roles/{name}.md")
            atomic_write(file, src.read_bytes())
            return prompt_reply(200, "", ref=f"roles/{name}.md")
        if not parts or not NAME.fullmatch(parts[0]):
            return prompt_reply(404, "not found")
        name, file = parts[0], prompt_path(base, parts[0])
        if file is None or not file.is_file():
            return prompt_reply(404, f"no project prompt '{name}'")
        ref = f"roles/{name}.md"
        if len(parts) == 1 and method == "GET":
            return 200, {"ok": True, "errors": [], "name": name, "ref": ref, "text": read_small(file) or "",
                         "users": prompt_users(data, ref), "versions": history_ids(base, name)}
        if len(parts) == 1 and method == "PUT":
            new_name, text = payload.get("new_name"), payload.get("text")
            if "expected_text" in payload and file.read_text(encoding="utf-8") != payload["expected_text"]:
                return prompt_reply(409, "The prompt changed since the proposal was prepared; review it again.")
            if text is not None:
                if not isinstance(text, str) or len(text) > MAX_TEXT:
                    return prompt_reply(422, "text: the prompt text")
                text = text.replace("\r\n", "\n")
                changed = file.read_bytes() != text.encode("utf-8")
                snapshot_prompt(base, file, text)
                if changed:
                    atomic_write(file, text.encode("utf-8"))
            if new_name is not None and new_name != name:
                return move_prompt(path, name, new_name)
            return prompt_reply(200, "", ref=ref, changed=text is not None and changed)
        if len(parts) == 1 and method == "DELETE":
            users = prompt_users(data, ref)
            if users:
                return prompt_reply(409, "cannot delete: used by agents: " + ", ".join(users), used_by=users)
            verify_write()
            file.unlink()  # roles/.history/<name> stays
            return prompt_reply(200, "")
        if parts[1:2] == ["history"] and method == "GET":
            folder = history_dir(base, name)
            ids = history_ids(base, name)
            if len(parts) == 2:
                return 200, {"ok": True, "errors": [], "versions": [{"id": i, "size": (folder / f"{i}.md").stat().st_size} for i in ids]}
            if len(parts) == 3 and HISTORY_ID.fullmatch(parts[2]) and parts[2] in ids:
                return 200, {"ok": True, "errors": [], "id": parts[2], "text": read_small(folder / f"{parts[2]}.md") or ""}
            return prompt_reply(404, "no such version")
    return prompt_reply(405, "method not allowed")


def prompt_info(value: str, base: Path) -> dict[str, Any]:
    """The text behind an agent's `prompt`: built-in (read-only) or a file inside the toml folder (editable)."""
    from mush.tomledit import NAME, ROLES_DIR
    from mush.ui.common import inside, read_small
    if value.startswith("builtin:"):
        name = value[len("builtin:"):]
        path = ROLES_DIR / f"{name}.md"
        text = read_small(path) if NAME.fullmatch(name) else None
        return {"kind": "builtin", "text": text or "", "editable": False, "exists": text is not None}
    path = inside(base, value)
    if path is None:
        return {"kind": "file", "text": "", "editable": False, "exists": False,
                "error": "a path inside the folder of the toml file"}
    text = read_small(path)
    return {"kind": "file", "text": text or "", "editable": True, "exists": text is not None}


def style_info(value: Any, base: Path) -> dict[str, Any]:
    """What a style slot points to: plain, none, a file (editable only inside the toml folder) or a URL."""
    from mush.tomledit import PLAIN_STYLE
    from mush.ui.common import inside, read_small
    if not isinstance(value, str) or value in ("", "none"):
        return {"kind": "none", "text": None, "editable": False}
    if value == "plain":
        return {"kind": "plain", "text": read_small(PLAIN_STYLE) or "", "editable": False}
    if value.startswith(("https://", "http://")):
        return {"kind": "url", "text": None, "editable": False}
    if value.startswith("~"):
        text = read_small(Path(value).expanduser())
        return {"kind": "file", "text": text or "", "editable": False, "exists": text is not None}
    path = inside(base, value)
    if path is None:
        text = read_small(Path(value)) if Path(value).is_absolute() else None
        return {"kind": "file", "text": text or "", "editable": False, "exists": text is not None}
    text = read_small(path)
    return {"kind": "file", "text": text or "", "editable": True, "exists": text is not None}

