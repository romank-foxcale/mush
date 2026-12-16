"""Discover model IDs without running a provider CLI on the host."""

from __future__ import annotations

import re
import json
import os
from pathlib import Path


def login_status() -> dict[str, bool | None]:
    """Report credential presence, not whether a provider accepts the credentials."""
    from mush.sandbox.logins import FILES, TOKENS
    result: dict[str, bool | None] = {}
    for cli, location in FILES.items():
        try:
            result[cli] = bool(os.environ.get(TOKENS.get(cli, ""))) or (Path.home() / location).is_file()
        except OSError:
            result[cli] = None
    return result


def cached_cursor_models(path: Path) -> list[str]:
    try:
        data = json.loads((path.parent / ".mush" / "ui-cursor-models.json").read_text(encoding="utf-8"))
        if isinstance(data, list) and all(isinstance(x, str) and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*", x) for x in data):
            return data
    except (OSError, ValueError):
        pass
    return []


def cached_codex_models(path: Path) -> list[str]:
    try:
        data = json.loads((path.parent / ".mush" / "ui-codex-models.json").read_text(encoding="utf-8"))
        if isinstance(data, list) and all(isinstance(x, str) and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*", x) for x in data):
            return data
    except (OSError, ValueError):
        pass
    return []


def cached_claude_models(path: Path) -> list[str]:
    try:
        data = json.loads((path.parent / ".mush" / "ui-claude-models.json").read_text(encoding="utf-8"))
        if isinstance(data, list) and all(isinstance(x, str) and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*", x) for x in data):
            return data
    except (OSError, ValueError):
        pass
    return []


def parse_cursor_models(output: str) -> list[str]:
    lines = output.splitlines()
    if not any(line.strip() == "Available models" for line in lines):
        raise ValueError("Cursor returned an unrecognized model list")
    names = [m.group(1) for line in lines if (m := re.match(r"^([A-Za-z0-9][A-Za-z0-9._-]*)\s+-\s+\S", line))]
    if not names:
        raise ValueError("Cursor returned no model IDs")
    return list(dict.fromkeys(names))
