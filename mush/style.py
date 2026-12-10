"""The writing style: how every agent writes, for the person and for other agents.

`[style]` in mush.toml has two slots, `to_agents` (what other agents read) and `to_user` (what the person reads). An
agent's `style` key picks the slot of its replies: `agents` (default) or `user`. Each slot is:
- "plain" (the default): the built-in style, mush/styles/plain.md (ASD-STE100 and an answer-first shape)
- "none": no style
- a path: a Markdown file the team writes (`~` and paths from the workspace root work)
- an https URL: a shared style file; `mush sync` fetches it into .mush/style.md (`.mush/style-to_user.md` for
  `to_user`), runs read that copy

The `to_agents` style goes into the generated block of AGENTS.md (Claude Code, Codex and Cursor read it). The slot of
the call goes at the end of every agent prompt that mush sends.
"""

from __future__ import annotations

import re
import urllib.request
from pathlib import Path

from mush.config import Config

BUILTIN = Path(__file__).resolve().parent / "styles"
DEFAULT = "plain"
CACHE = ".mush/style.md"
SLOTS = ("to_agents", "to_user")
MAX_BYTES = 8 * 1024  # it goes into every prompt and into AGENTS.md
BLOB = re.compile(r"^https://github\.com/([^/]+)/([^/]+)/blob/(.+)$")


class StyleError(Exception):
    pass


def cache_path(slot: str = "to_agents") -> str:
    return CACHE if slot == "to_agents" else f".mush/style-{slot}.md"


def choice(config: Config, slot: str = "to_agents") -> str:
    table = config.data.get("style", {})
    value = table.get(slot, DEFAULT) if isinstance(table, dict) else DEFAULT
    return value.strip() if isinstance(value, str) else DEFAULT


def raw_url(url: str) -> str:
    """A GitHub page link to a file becomes its raw link, so people can paste the link they see."""
    match = BLOB.match(url)
    return f"https://raw.githubusercontent.com/{match[1]}/{match[2]}/{match[3]}" if match else url


def fetch(url: str) -> str:
    with urllib.request.urlopen(raw_url(url), timeout=15) as response:  # noqa: S310 (https only, checked)
        data = response.read(MAX_BYTES + 1)
    return data.decode("utf-8-sig")


def _checked(text: str, where: str) -> str:
    text = text.replace("\r\n", "\n").strip()
    if not text:
        raise StyleError(f"style {where} is empty")
    if len(text.encode()) > MAX_BYTES:
        raise StyleError(f"style {where} has more than {MAX_BYTES} bytes; it goes into every prompt, so shorten it")
    return text


def load(config: Config, refresh: bool = False, fetcher=fetch, slot: str = "to_agents") -> str:
    """The style text of a slot, or "" for none. A URL is read from the cached copy; refresh (mush sync) fetches it
    again."""
    value = choice(config, slot)
    if value == "none":
        return ""
    if value.startswith("https://"):
        where = cache_path(slot)
        cache = (config.root or Path.cwd()) / where
        if refresh or not cache.is_file():
            try:
                text = _checked(fetcher(value), value)
            except StyleError:
                raise
            except Exception as error:  # network errors: say which URL failed
                raise StyleError(f"style {value}: cannot fetch it: {type(error).__name__}: {error}") from error
            cache.parent.mkdir(parents=True, exist_ok=True)
            cache.write_text(text + "\n", encoding="utf-8", newline="\n")
            return text
        return _checked(cache.read_text(encoding="utf-8"), where)
    if "://" in value:
        raise StyleError(f"style {value}: only https URLs")
    if re.fullmatch(r"[a-z][a-z0-9-]*", value):
        path = BUILTIN / f"{value}.md"
        if not path.is_file():
            names = sorted(p.stem for p in BUILTIN.glob("*.md"))
            raise StyleError(f"style '{value}' is not built in; built-in styles: {', '.join(names)}, or none")
        return _checked(path.read_text(encoding="utf-8"), value)
    path = Path(value).expanduser()
    if not path.is_absolute():
        path = (config.root or Path.cwd()) / path
    if not path.is_file():
        raise StyleError(f"style file {value} does not exist")
    return _checked(path.read_text(encoding="utf-8-sig"), value)


def safe(config: Config, slot: str = "to_agents") -> str:
    """The style for an agent call. A broken style never stops a run: the built-in default is used instead, and
    `mush sync` and `mush doctor` report the error."""
    try:
        return load(config, slot=slot)
    except StyleError:
        return _checked((BUILTIN / f"{DEFAULT}.md").read_text(encoding="utf-8"), DEFAULT)


def section(text: str) -> str:
    """The style at the end of an agent prompt, after the input."""
    return f"\n\n---\n\n{text}\n" if text else ""
