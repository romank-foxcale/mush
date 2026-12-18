"""Edit a mush.toml as text, one block at a time, and keep what the edit does not touch.

A block is a table header line and the lines up to the next header: `[models.claude]` and its keys. `parse` cuts a
text into blocks, `Parsed.render` joins them again with every byte as it was (comments, blank lines, line endings,
BOM). `mush migrate` replaces and adds blocks with it; `mush ui` will use it for its saves (plan phase 3).

The text is read with a small scanner, not a full TOML parser: it knows strings (also triple-quoted ones), brackets
and `#` comments, so a header-like line inside a multi-line array or string is not a header. The caller checks the new
text with `tomllib` before it writes it.
"""

from __future__ import annotations

from mush import config
from mush.flows import graph, conditions

import json
import re
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from typing import Any

BOM = "﻿"
TRIPLE = ('"' * 3, "'" * 3)
HEADER = re.compile(r"^\s*(\[\[?)\s*([^\[\]#]+?)\s*\]\]?\s*(#.*)?$")
KEY = re.compile(r"""^\s*("(?:[^"\\]|\\.)*"|'[^']*'|[A-Za-z0-9_-]+)\s*=""")
BARE = re.compile(r"[A-Za-z0-9_-]+")


@dataclass
class Line:
    """One logical line: a header, a comment, a blank line or a `key = value` (which may span several text lines)."""

    kind: str  # "header", "comment", "blank", "kv"
    text: str  # the raw text, with its line ending
    key: str | None = None
    comment: str = ""  # the trailing comment of a header or a kv, as written, with its `#`


@dataclass
class Block:
    """A header (path None before the first header) and the lines under it, the header first."""

    path: tuple[str, ...] | None
    lines: list[Line] = field(default_factory=list)

    def keys(self) -> list[str]:
        return [ln.key for ln in self.lines if ln.kind == "kv" and ln.key is not None]

    def get(self, key: str) -> Line | None:
        return next((ln for ln in self.lines if ln.kind == "kv" and ln.key == key), None)


@dataclass
class Parsed:
    blocks: list[Block]
    newline: str = "\n"
    bom: bool = False

    def render(self) -> str:
        return (BOM if self.bom else "") + "".join(ln.text for b in self.blocks for ln in b.lines)

    def index(self, *path: str) -> int | None:
        return next((i for i, b in enumerate(self.blocks) if b.path == path), None)

    def find(self, *path: str) -> Block | None:
        i = self.index(*path)
        return None if i is None else self.blocks[i]


def split_path(text: str) -> tuple[str, ...]:
    """`models."a.b".x` -> ("models", "a.b", "x")."""
    parts, buf, quote = [], "", None
    for c in text.strip():
        if quote:
            if c == quote:
                quote = None
            else:
                buf += c
        elif c in "\"'":
            quote = c
        elif c == ".":
            parts.append(buf.strip())
            buf = ""
        else:
            buf += c
    parts.append(buf.strip())
    return tuple(parts)


def _code(line: str, quote: str | None) -> tuple[str, str | None, int]:
    """The line with strings blanked out and a comment cut to `#` plus spaces, the open multi-line string after it,
    and the change in bracket depth. A code line is as long as its raw line, so positions match."""
    out: list[str] = []
    depth, j = 0, 0
    while j < len(line):
        c = line[j]
        if quote:
            if quote == TRIPLE[0] and c == "\\":
                out.append("  ")
                j += 2
            elif line.startswith(quote, j):
                out.append(" " * 3)
                j += 3
                quote = None
            else:
                out.append(c if c in "\r\n" else " ")
                j += 1
        elif line.startswith(TRIPLE, j):
            quote = line[j:j + 3]
            out.append("   ")
            j += 3
        elif c in "\"'":
            end = j + 1
            while end < len(line) and line[end] not in (c, "\r", "\n"):
                end += 2 if c == '"' and line[end] == "\\" else 1
            end = min(end, len(line))
            out.append(c + " " * (end - j - 1) + (c if line[end:end + 1] == c else ""))
            j = end + 1
        elif c == "#":
            out.append("#" + "".join(x if x in "\r\n" else " " for x in line[j + 1:]))
            break
        else:
            depth += (c in "[{") - (c in "]}")
            out.append(c)
            j += 1
    return "".join(out)[:len(line)], quote, depth


def _scan(text: str) -> list[tuple[list[str], list[str]]]:
    """Cut the text into logical lines. Each is (raw lines, code lines). A logical line stays open while a
    multi-line string or a bracket is open."""
    physical = text.splitlines(keepends=True)
    out: list[tuple[list[str], list[str]]] = []
    i, quote = 0, None
    while i < len(physical):
        raws: list[str] = []
        codes: list[str] = []
        depth = 0
        while i < len(physical):
            code, quote, delta = _code(physical[i], quote)
            raws.append(physical[i])
            codes.append(code)
            depth += delta
            i += 1
            if quote is None and depth <= 0:
                break
        out.append((raws, codes))
    return out


def _unquote(key: str) -> str:
    return key[1:-1] if key[:1] in "\"'" else key


def parse(text: str) -> Parsed:
    bom = text.startswith(BOM)
    body = text[1:] if bom else text
    newline = "\r\n" if "\r\n" in body else "\n"
    blocks: list[Block] = [Block(None)]
    for raws, codes in _scan(body):
        raw = "".join(raws)
        stripped = "".join(codes).strip()
        tail = re.search(r"#.*$", codes[-1].rstrip("\r\n"))
        comment = raws[-1].rstrip("\r\n")[tail.start():] if tail else ""
        if not stripped:
            line = Line("blank", raw)
        elif stripped.startswith("#"):
            line = Line("comment", raw)
        else:
            header = HEADER.match(codes[0].rstrip("\r\n")) if len(raws) == 1 else None
            if header:
                start, end = header.span(2)
                path = split_path(raws[0][start:end])
                blocks.append(Block(path if header[1] == "[" else ("[[]]", *path)))
                line = Line("header", raw, comment=comment)
            else:
                key = KEY.match(raw)
                line = Line("kv", raw, key=_unquote(key[1]) if key else None, comment=comment)
        blocks[-1].lines.append(line)
    if not blocks[0].lines:
        blocks.pop(0)
    return Parsed(blocks, newline, bom)


# --- writing values ----------------------------------------------------------------------------------------
def key_text(key: str) -> str:
    return key if BARE.fullmatch(key) else json.dumps(key, ensure_ascii=False)


def value_text(value: Any) -> str:
    """A TOML value on one line: text, number, true or false, a list, an inline table."""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float)):
        return repr(value)
    if isinstance(value, str):
        return json.dumps(value, ensure_ascii=False)
    if isinstance(value, list):
        return "[" + ", ".join(value_text(v) for v in value) + "]"
    if isinstance(value, dict):
        return "{ " + ", ".join(f"{key_text(k)} = {value_text(v)}" for k, v in value.items()) + " }" if value else "{}"
    raise TypeError(f"cannot write {type(value).__name__} as TOML")


def kv_lines(items: list[tuple[str, Any]], newline: str = "\n", comments: dict[str, str] | None = None) -> list[Line]:
    """`key = value` lines with the `=` aligned. A list of inline tables, and the list `use`, go one entry per line.
    `comments` puts a trailing comment on a key."""
    comments = comments or {}
    width = max((len(key_text(k)) for k, _ in items), default=0)
    out: list[Line] = []
    for key, value in items:
        head = f"{key_text(key):<{width}} = "
        if isinstance(value, list) and value and (all(isinstance(v, dict) for v in value) or (
                key == "use" and len(value) > 1)):
            body = "[" + newline + "".join(f"  {value_text(v)},{newline}" for v in value) + "]"
        else:
            body = value_text(value)
        tail = f"   {comments[key]}" if comments.get(key) else ""
        out.append(Line("kv", head + body + tail + newline, key=key, comment=comments.get(key, "")))
    return out


def new_block(path: tuple[str, ...], items: list[tuple[str, Any]], newline: str = "\n", comment: str = "",
              above: list[str] | None = None, key_comments: dict[str, str] | None = None) -> Block:
    """A new block: comment lines, the header (with its trailing comment) and the keys."""
    header = "[" + ".".join(key_text(p) for p in path) + "]"
    lines = [Line("comment", c.rstrip("\r\n") + newline) for c in above or []]
    lines.append(Line("header", header + (f"   {comment}" if comment else "") + newline, comment=comment))
    lines += kv_lines(items, newline, key_comments)
    return Block(path, lines)


def spaced(blocks: list[Block], newline: str = "\n") -> list[Block]:
    """Every block but the last ends with one blank line, as the files of mush are written."""
    for b in blocks[:-1]:
        if b.lines and not b.lines[-1].text.endswith(newline[-1]):
            b.lines[-1].text += newline
        if b.lines and b.lines[-1].kind != "blank":
            b.lines.append(Line("blank", newline))
    return blocks


# --- block editing for the local settings editor ---
import difflib
import hashlib
import json
import os
import re
import shutil
import tempfile
import threading
import tomllib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

MAX_TEXT = 200_000


CLIS = config.CLIS


WRITING_CLIS = config.WRITING_CLIS


APIS = config.APIS


PROVIDERS = {"cli": CLIS, "api": APIS}


ENTRY_KEYS = config.ENTRY_KEYS


MODEL_KEYS = config.MODEL_KEYS


KEY_ORDER = ("cli", "api", "model", "base_url", "key_env", "login", "effort", "timeout", "escalate", "fallback")


AGENT_ORDER = ("model", "prompt", "skills", "output", "tools", "style", "timeout", "tool_cap")


AGENT_KEYS = config.AGENT_KEYS


NODE_ORDER = graph.NODE_ORDER


NODE_KINDS = graph.NODE_KINDS


ASK_ANSWERS = graph.ASK_ANSWERS


ASK_MIN = graph.ASK_MIN


OPTION_MAX = graph.OPTION_MAX


COUNCIL_KEYS = graph.COUNCIL_KEYS


MERGES = graph.MERGES


MEMBERS = graph.MEMBERS


LABEL_ADDED = "label added"


TRIGGERS = conditions.TRIGGERS


TRIGGER_KEYS = conditions.TRIGGER_KEYS


OUTCOMES = graph.OUTCOMES


ACCESS = graph.ACCESS


WORD_OPS, NUMBER_OPS = ("==", "!="), (">", "<", "==")


WHOLE = re.compile(r"-?\d+")


EDGE_ORDER = ("from", "to", "when")


STYLE_ORDER = ("to_agents", "to_user")


SKILLS_ORDER = ("use",)


ONE = ("style", "skills")  # sections that are one `[name]` table, not `[name.<item>]` blocks


LISTED = ("use",)  # a list of text values that is written one value per line


FLOW_KEYS = graph.FLOW_KEYS


ON_WAIT_ORDER = ("hook", "remind_every")


HOOK_ORDER = ("run", "repo", "timeout")


HOOK_KEYS = config.HOOK_KEYS


HOOK_TIMEOUT = config.HOOK_TIMEOUT


REMIND_RANGE = (1, 1440)  # minutes


PROTECT_MAX = 50


ORDER = {"models": KEY_ORDER, "agents": AGENT_ORDER, "flows": FLOW_KEYS, "style": STYLE_ORDER,
         "skills": SKILLS_ORDER, "hooks": HOOK_ORDER}


INLINE_ORDER = {"fallback": KEY_ORDER, "escalate": KEY_ORDER, "nodes": NODE_ORDER, "edges": EDGE_ORDER, "on_wait": ON_WAIT_ORDER}


SECTIONS = ("models", "agents", "flows", "hooks")


SINGLE = {"models": "model", "agents": "agent", "flows": "flow", "hooks": "hook", "style": "style", "skills": "skills"}


EFFORTS = config.EFFORTS


TOOLS = config.TOOLS


NAME = re.compile(r"[A-Za-z0-9_-]+")


SKILL_NAME = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")  # the Agent Skills spec: lowercase, digits, single hyphens


SKILL_NAME_HINT = "name: 1 to 64 lowercase letters, digits and single '-' (no '_', no '-' at the start or end), without 'anthropic' or 'claude'"


ENV_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")


KEY_HINT = config.KEY_HINT


def _names(value: Any) -> list[Any]:
    return [value] if isinstance(value, str) else list(value) if isinstance(value, list) else []


def _err(where: str, message: str, item: str | None = None, field_: str | None = None,
         fb: int | None = None) -> dict[str, Any]:
    """One problem. `item` is the model, agent or flow it belongs to; `fb` the index of a fallback entry."""
    return {"where": where, "item": item, "field": field_, "fb": fb, "message": message}


BLOCK_HEADER = re.compile(r"^\[(?P<sec>models|agents|flows|hooks)\.(?P<name>[A-Za-z0-9_-]+)\](?P<tail>[ \t]*(?:#.*)?)$")


JOBS_HEADER = re.compile(r"^\[agents\.(?P<name>[A-Za-z0-9_-]+)\.jobs\](?P<tail>[ \t]*(?:#.*)?)$")


STYLE_HEADER = re.compile(r"^\[style\](?P<tail>[ \t]*(?:#.*)?)$")


SKILLS_HEADER = re.compile(r"^\[skills\](?P<tail>[ \t]*(?:#.*)?)$")


def split_lines(text: str) -> list[str]:
    """Lines with their line endings (a line ending is `\\n` or `\\r\\n`)."""
    return re.findall(r"[^\n]*\n|[^\n]+", text)


def eol_of(line: str) -> str:
    return "\r\n" if line.endswith("\r\n") else "\n" if line.endswith("\n") else ""


def split_comment(line: str) -> tuple[str, str]:
    """(code, comment): the comment starts at the first `#` that is outside a string."""
    quote, i = None, 0
    while i < len(line):
        c = line[i]
        if quote:
            if quote == '"' and c == "\\":
                i += 2
                continue
            if c == quote:
                quote = None
        elif c in "\"'":
            quote = c
        elif c == "#":
            return line[:i], line[i:]
        i += 1
    return line, ""


@dataclass
class EditBlock:
    name: str
    start: int  # the header line
    end: int  # the line after the block (the blank lines before the next table are not in it)
    tail: str  # what follows `]` on the header line: the spaces and the comment
    comment: str  # the comment without its `#`
    eol: str
    keys_end: int = 0  # the end of the block's own key lines (before its jobs table, when it has one)
    jobs_start: int | None = None  # the `[agents.<name>.jobs]` line of an agent; the block then ends after the jobs
    jobs_tail: str = ""


@dataclass
class EditParsed:
    lines: list[str]
    data: dict[str, Any] = field(default_factory=dict)
    blocks: dict[str, dict[str, EditBlock]] = field(default_factory=lambda: {s: {} for s in (*SECTIONS, *ONE)})
    problem: str | None = None


def headers(lines: list[str]) -> list[tuple[str, int]]:
    """Find table headers with the shared TOML scanner, including multiline strings and arrays."""
    found, offset = [], 0
    for block in parse(''.join(lines)).blocks:
        for line in block.lines:
            if line.kind == 'header':
                path = block.path
                if path and path[0] == '[[]]':
                    path = path[1:]
                found.append(('.'.join(path), offset))
            offset += len(line.text.splitlines())
    return found


def section(lines: list[str], name: str) -> tuple[int, int] | None:
    """(header line, line after the section) of `[name]`."""
    found = headers(lines)
    for n, (title, i) in enumerate(found):
        if title == name:
            return i, found[n + 1][1] if n + 1 < len(found) else len(lines)
    return None


def comment_text(raw: Any) -> str:
    return re.sub(r"\s+", " ", raw).strip() if isinstance(raw, str) else ""


def parse_text(text: str) -> EditParsed:
    lines = split_lines(text)
    parsed = EditParsed(lines)
    try:
        parsed.data = tomllib.loads(text)
    except tomllib.TOMLDecodeError as error:
        parsed.problem = f"not valid TOML: {error}"
        return parsed
    from mush import config
    old = config.old_format(parsed.data)
    if old:
        parsed.problem = '; '.join(str(p) for p in old)
        return parsed
    found = headers(lines)
    for n, (title, i) in enumerate(found):
        sec = title.split(".")[0]
        if title in ("models", "agents", "roles") and any(ln.kind == "kv" for b in parse(text).blocks if b.path == (title,) for ln in b.lines):
            parsed.problem = f"old [{title}] shape; run `mush migrate`"
            return parsed
        if sec == "agents" and title.count(".") == 2 and title.endswith(".jobs"):
            jm = JOBS_HEADER.match(lines[i].rstrip("\r\n"))
            owner = parsed.blocks["agents"].get(jm["name"]) if jm else None
            if owner is None or n == 0 or found[n - 1][0] != "agents." + jm["name"]:
                parsed.problem = f"line {i + 1}: `[agents.<name>.jobs]` must come right after `[agents.<name>]`"
                return parsed
            end = found[n + 1][1] if n + 1 < len(found) else len(lines)
            while end - 1 > i and (not lines[end - 1].strip() or lines[end - 1].lstrip().startswith("#")):
                end -= 1
            owner.jobs_start, owner.jobs_tail, owner.end = i, jm["tail"], end
            continue
        if title in ONE:
            m, name = (STYLE_HEADER if title == "style" else SKILLS_HEADER).match(lines[i].rstrip("\r\n")), ""
        elif sec in SECTIONS and "." in title:
            m = BLOCK_HEADER.match(lines[i].rstrip("\r\n"))
            name = m["name"] if m else ""
        else:
            continue
        if not m:
            parsed.problem = f"line {i + 1}: the header must be `[{sec}.<name>]`; this editor supports only that layout"
            return parsed
        sec = title if title in ONE else m["sec"]
        end = found[n + 1][1] if n + 1 < len(found) else len(lines)
        while end - 1 > i and (not lines[end - 1].strip() or lines[end - 1].lstrip().startswith("#")):
            end -= 1  # blank lines and comments before the next table do not belong to this block
        parsed.blocks[sec][name] = EditBlock(name, i, end, m["tail"], comment_text(m["tail"].strip().lstrip("#")),
                                         eol_of(lines[i]), end)
    data = parsed.data
    for sec in ("models", "agents", "hooks"):
        got = data.get(sec)
        if got is not None and not isinstance(got, dict) or set(got or {}) != set(parsed.blocks[sec]):
            parsed.problem = f"the {sec} are not all `[{sec}.<name>]` tables; this editor supports only that layout"
            return parsed
    for name, block in parsed.blocks["agents"].items():
        agent = data['agents'][name]
        if isinstance(agent, dict) and isinstance(agent.get("jobs"), dict) and block.jobs_start is None:
            parsed.problem = (f"the jobs of agent '{name}' are not an `[agents.{name}.jobs]` table; "
                              "this editor supports only that layout")
            return parsed
    flows = data.get("flows")
    for name, value in (flows.items() if isinstance(flows, dict) else []):
        if isinstance(value, dict) and "nodes" in value and name not in parsed.blocks["flows"]:
            parsed.problem = f"flow '{name}' is not a `[flows.{name}]` table; this editor supports only that layout"
            return parsed
    if "style" in data and "" not in parsed.blocks["style"]:
        parsed.problem = "[style] must be a `[style]` table; this editor supports only that layout"
    if "skills" in data and "" not in parsed.blocks["skills"]:
        parsed.problem = "[skills] must be a `[skills]` table; this editor supports only that layout"
    return parsed


def header_column(parsed: EditParsed, sec: str) -> int:
    """The column of the comment on the last header of this section that has one; 0 when none has one."""
    for block in sorted(parsed.blocks[sec].values(), key=lambda b: b.start, reverse=True):
        if block.comment:
            return len(head_of(sec, block.name)) + len(block.tail) - len(block.tail.lstrip())
    return 0


def head_of(sec: str, name: str) -> str:
    return f"[{sec}]" if sec in ONE else f"[{sec}.{name}]"


def render_inline(spec: dict[str, Any], order: tuple[str, ...]) -> str:
    parts = [f"{k} = {value_text(spec[k])}" for k in (*order, *[k for k in spec if k not in order]) if k in spec]
    return "{ " + ", ".join(parts) + " }" if parts else "{}"


def with_comment(code: str, comment: tuple[int, str] | None) -> str:
    """Put a kept comment back at its old column, or 3 spaces after the code when the code is longer now."""
    if not comment:
        return code
    column, text = comment
    return code + (" " * (column - len(code)) if len(code) < column else "   ") + text


def entry_key(code: str) -> str | None:
    """A list entry line (`  { ... },`) as a stable key, so its comment follows the entry."""
    try:
        return json.dumps(tomllib.loads("x = " + code.strip().rstrip(","))["x"], sort_keys=True)
    except (tomllib.TOMLDecodeError, KeyError):
        return None


def old_comments(body: list[str]) -> dict[str, tuple[list[str], tuple[int, str] | None]]:
    """The comments of a block's old key lines: per key (and per list entry), the full-line comments above it
    and the trailing comment with its column. An edit puts them back."""
    found: dict[str, tuple[list[str], tuple[int, str] | None]] = {}
    above: list[str] = []
    in_list: str | None = None
    for line in body:
        code, comment = split_comment(line.rstrip("\r\n"))
        trailing = (len(code), comment) if comment and code.strip() else None
        if not code.strip():
            if comment:
                above.append(line.rstrip("\r\n"))
            continue
        if in_list and code.strip().startswith("]"):
            key, in_list = in_list + "]", None
        elif in_list:
            key = "entry:" + (entry_key(code) or code.strip())
        else:
            m = re.match(r"\s*([A-Za-z0-9_-]+)\s*=", code)
            if not m:
                continue
            key = m[1]
            in_list = key if code.rstrip().endswith("[") else None
        found[key] = (above, trailing)
        above = []
    return found


def render_body(order: tuple[str, ...], spec: dict[str, Any], eol: str, old: list[str] | None = None) -> list[str]:
    """The key lines of a block: the `=` aligned, a list of tables one entry per line.
    With `old` (the block's old key lines), each comment stays with its key or list entry."""
    kept = old_comments(old or [])
    out: list[str] = []

    def emit(key: str, code: str) -> None:
        above, trailing = kept.get(key, ([], None))
        out.extend(c + eol for c in above)
        out.append(with_comment(code, trailing) + eol)

    keys = [k for k in order if k in spec]
    width = max((len(k) for k in keys), default=0)
    if order == FLOW_KEYS:  # `on_wait` and `on_end` line up with each other; `nodes` and `edges` keep `key = [`
        graph = max((len(k) for k in keys if k in ("nodes", "edges")), default=0)
        hooks = max((len(k) for k in keys if k not in ("nodes", "edges")), default=0)
    for key in keys:
        if order == FLOW_KEYS:
            width = graph if key in ("nodes", "edges") else hooks
        head, value = key + " " * (width - len(key)) + " = ", spec[key]
        if isinstance(value, list) and value and all(isinstance(e, dict) for e in value):
            emit(key, f"{head}[")
            for entry in value:
                emit("entry:" + json.dumps(entry, sort_keys=True), f"  {render_inline(entry, INLINE_ORDER[key])},")
            emit(key + "]", "]")
        elif key in LISTED and isinstance(value, list) and value and all(isinstance(e, str) for e in value):
            emit(key, f"{head}[")
            for entry in value:
                emit("entry:" + json.dumps(entry, sort_keys=True), f"  {value_text(entry)},")
            emit(key + "]", "]")
        elif isinstance(value, dict):
            emit(key, f"{head}{render_inline(value, INLINE_ORDER.get(key, KEY_ORDER))}")
        else:
            emit(key, f"{head}{value_text(value)}")
    return out


def rename_ref(value: Any, old: str, new: str) -> Any:
    if value == old:
        return new
    return [new if v == old else v for v in value] if isinstance(value, list) else value


def retarget(lines: list[str], block: EditBlock, fix: Any) -> None:
    """Change the code part of the lines of a block with `fix`; comments and line endings stay."""
    for i in range(block.start + 1, block.end):
        code, comment = split_comment(lines[i].rstrip("\r\n"))
        lines[i] = fix(code) + comment + eol_of(lines[i])


@dataclass
class Result:
    ok: bool
    status: int = 200
    errors: list[dict[str, Any]] = field(default_factory=list)
    text: str | None = None
    used_by: dict[str, list[str]] | None = None
    target: str | None = None  # the name that was added or edited ("" for style)
    writes: list[tuple[Path, str]] = field(default_factory=list)  # prompt and style files to write


def refuse(status: int, *errors: dict[str, Any], text: str | None = None, users: dict | None = None,
           target: str | None = None) -> Result:
    return Result(False, status, list(errors), text, users, target)


def get_items(data: dict[str, Any], sec: str) -> dict[str, Any]:
    if sec in ONE:
        return {"": data[sec]} if isinstance(data.get(sec), dict) else {}
    return data[sec] if isinstance(data.get(sec), dict) else {}


def split_jobs(spec: dict[str, Any]) -> tuple[dict[str, Any], dict[str, str]]:
    """An agent's own keys and its jobs table."""
    jobs = spec.get("jobs") if isinstance(spec.get("jobs"), dict) else {}
    return {k: v for k, v in spec.items() if k != "jobs"}, jobs


def job_changes(old: Any, new: Any, raw: Any) -> tuple[dict[str, str], list[str]]:
    """(renames {old id: new id}, removed ids) of an agent edit. A row says which id it had (`was`); a row
    without it that uses an old id keeps that job."""
    old, new = old if isinstance(old, dict) else {}, new if isinstance(new, dict) else {}
    rows = raw.get("jobs") if isinstance(raw, dict) else None
    was = {row['was']: row['id'] for row in rows if isinstance(row, dict) and row.get('was') and row.get('id')} \
        if isinstance(rows, list) else {}
    mapping = {o: n for o, n in was.items() if o in old}
    for o in old:
        if o not in mapping and o in new and o not in mapping.values():
            mapping[o] = o
    return {o: n for o, n in mapping.items() if o != n}, [o for o in old if o not in mapping]


def with_eol(lines: list[str], eol: str) -> list[str]:
    return [line if line.endswith("\n") else line + eol for line in lines]


def rename_keys(body: list[str], renames: dict[str, str]) -> list[str]:
    """The old job lines with the renamed keys, only so that each comment follows its job."""
    return [re.sub(r"^(\s*)([A-Za-z0-9_-]+)(?=\s*=)", lambda m: m[1] + renames.get(m[2], m[2]), line) for line in body]


def rename_jobs(lines: list[str], parsed: EditParsed, expected: dict[str, Any], agent: str, renames: dict[str, str]) -> None:
    """A job rename changes the id in the `jobs` list of the flow nodes of this agent (those lines only)."""
    who = re.compile(r"\bagent\s*=\s*" + re.escape(json.dumps(agent)))
    lst = re.compile(r"(\bjobs\s*=\s*\[)([^\]]*)(\])")
    word = re.compile(r'"([^"\\]*)"')

    def fix(code: str) -> str:
        if not who.search(code):
            return code
        return lst.sub(lambda m: m[1] + word.sub(lambda w: json.dumps(renames.get(w[1], w[1])), m[2]) + m[3], code)

    for block in parsed.blocks["flows"].values():
        retarget(lines, block, fix)
    for flow in expected.get("flows", {}).values():
        for node in (flow.get("nodes", []) if isinstance(flow, dict) else []):
            if node.get("agent") == agent and isinstance(node.get("jobs"), list):
                node["jobs"] = [renames.get(j, j) for j in node["jobs"]]


def rename_everywhere(lines: list[str], parsed: EditParsed, expected: dict[str, Any], sec: str, old: str, new: str) -> None:
    """A model rename changes `model = "<old>"` of the flow nodes; an agent rename changes `agent = "<old>"`.
    Only those lines change (the line count stays the same)."""
    keys = {"models": ("model", "judge_model"), "agents": ("agent", "judge")}.get(sec)
    if keys is None:
        return
    quoted = re.escape(json.dumps(old))
    one = json.dumps(new)
    single = re.compile(r"(\b(?:" + "|".join(keys) + r")\s*=\s*)" + quoted)
    members = re.compile(r"(\bmodel\s*=\s*\[)([^\]]*)(\])")  # the members of a council

    def fix(code: str) -> str:
        code = single.sub(lambda m: m[1] + one, code)
        if sec == "models":
            code = members.sub(lambda m: m[1] + re.sub(quoted, lambda _: one, m[2]) + m[3], code)
        return code

    if sec == "models":
        for name, spec in expected.get("agents", {}).items():
            if old in _names(spec.get("model")):
                retarget(lines, parsed.blocks["agents"][name], fix)
                spec["model"] = rename_ref(spec["model"], old, new)
        for name, flow in expected.get("flows", {}).items():
            if flow.get("solo_model") == old:
                retarget(lines, parsed.blocks["flows"][name], lambda code: re.sub(
                    r'(\bsolo_model\s*=\s*)' + quoted, lambda m: m[1] + one, code))
                flow["solo_model"] = new
        for name, source in expected.get("sources", {}).items():
            if source.get('via') == old:
                source['via'] = new
            if "allow_agents" in source:
                source["allow_agents"] = rename_ref(source["allow_agents"], old, new)
            block = next((b for b in parse(''.join(lines)).blocks if b.path == ('sources', name)), None)
            if block:
                # Sources are edited through the shared logical-line view.
                for ln in block.lines:
                    if ln.key in ('via', 'allow_agents'):
                        old_line = ln.text
                        new_line = re.sub(quoted, lambda _: one, old_line)
                        for i, raw_line in enumerate(lines):
                            if raw_line == old_line:
                                lines[i] = new_line
    for flow, spec in expected.get("flows", {}).items():
        if "nodes" not in spec:
            continue
        retarget(lines, parsed.blocks["flows"][flow], fix)
        for node in spec["nodes"]:
            for key in keys:
                if node.get(key) == old:
                    node[key] = new
                elif isinstance(node.get(key), list):
                    node[key] = [new if v == old else v for v in node[key]]


def put_new(lines: list[str], parsed: EditParsed, sec: str, name: str, spec: dict[str, Any], comment: str) -> None:
    """Insert a new block after the last block of the section, or before [repos] when there is none."""
    blocks = parsed.blocks[sec]
    last = max(blocks.values(), key=lambda b: b.start) if blocks else None
    eol = last.eol if last else eol_of(lines[0]) if lines else ""
    eol = eol or "\n"
    header = head_of(sec, name)
    pad = max(header_column(parsed, sec) - len(header), 1) if comment else 1
    block_lines = [header + (" " * pad + f"# {comment}" if comment else "") + eol, *render_body(ORDER[sec], spec, eol)]
    if sec == "agents" and spec.get("jobs"):
        block_lines += [eol, f"[agents.{name}.jobs]" + eol, *render_body(tuple(spec["jobs"]), spec["jobs"], eol)]
    if last:
        if not lines[last.end - 1].endswith("\n"):  # the file ends here without a line ending
            lines[last.end - 1] += eol
            block_lines[-1] = block_lines[-1].removesuffix(eol)
        lines[last.end:last.end] = [eol, *block_lines]
        return
    if sec == "hooks" and parsed.blocks["flows"]:  # the first hook goes before the first flow
        at = min(b.start for b in parsed.blocks["flows"].values())
        while at > 0 and lines[at - 1].lstrip().startswith("#"):
            at -= 1  # a comment right above the header belongs to it
        lead = [eol] if at > 0 and lines[at - 1].strip() else []
        lines[at:at] = [*lead, *block_lines, eol]
        return
    repos = section(lines, "repos")
    if repos:
        at = repos[0]
        lead = [eol] if at > 0 and lines[at - 1].strip() else []
        lines[at:at] = [*lead, *block_lines, eol]
        return
    if lines and not lines[-1].endswith("\n"):
        lines[-1] += eol
    lines += ([eol] if lines else []) + block_lines


def read_file(path: Path) -> tuple[bytes, bool, str]:
    raw = path.read_bytes()
    bom = raw.startswith(BOM.encode("utf-8"))
    return raw, bom, (raw[len(BOM.encode("utf-8")):] if bom else raw).decode("utf-8")


def atomic_write(path: Path, content: bytes, *, base: str | None = None) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=path.name + ".", suffix=".tmp")
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(content)
            handle.flush()
            os.fsync(handle.fileno())
        if path.exists():
            shutil.copymode(path, tmp)
        if base is not None:
            require_base(path, {'base': base})
        verify_write()
        os.replace(tmp, path)
        guard = WRITE_GUARD.get()
        if guard and path.resolve() == guard[0].resolve():
            guard[1] = digest(content)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def save(path: Path, old_raw: bytes, bom: bool, text: str) -> None:
    """Replace the config only while its base still matches; keep one previous version."""
    new = (BOM.encode('utf-8') if bom else b'') + text.encode('utf-8')
    base = digest(old_raw)
    require_base(path, {'base': base})
    if new == old_raw:
        return
    atomic_write(path.with_name(path.name + '.bak'), old_raw)
    atomic_write(path, new, base=base)


def unix(text: str) -> str:
    return text.replace("\r\n", "\n")


def sec_text(text: str, sec: str) -> str:
    """All the blocks of a section as saved, from the first header to the end of the last block."""
    parsed = parse_text(text)
    blocks = parsed.blocks[sec]
    if parsed.problem or not blocks:
        return ""
    first, last = min(b.start for b in blocks.values()), max(b.end for b in blocks.values())
    return unix("".join(parsed.lines[first:last])).rstrip("\n") + "\n"


def block_text(text: str, sec: str, name: str | None) -> str:
    parsed = parse_text(text)
    block = parsed.blocks[sec].get(name if name is not None else "")
    if parsed.problem or block is None:
        return ""
    return unix("".join(parsed.lines[block.start:block.end])).rstrip("\n") + "\n"


def changed_lines(old: str, new: str) -> list[int]:
    """The indexes of the lines of `new` that are not in `old` (new or changed)."""
    a, b = old.split("\n"), new.split("\n")
    out: list[int] = []
    for tag, _, _, j1, j2 in difflib.SequenceMatcher(None, a, b, autojunk=False).get_opcodes():
        if tag in ("replace", "insert"):
            out.extend(range(j1, j2))
    return out


def file_diff(old: str, new: str) -> str:
    return "".join(difflib.unified_diff(unix(old).splitlines(True), unix(new).splitlines(True), "current", "new", n=0))


def digest(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()[:16]


# Package paths are shared by the form and file helpers.
HERE = Path(__file__).parent / "ui" / "static"
MUSH = Path(__file__).parent
ROLES_DIR = MUSH / "roles"
SKILLS_DIR = ROLES_DIR / "skills"
PLAIN_STYLE = MUSH / "styles" / "plain.md"
CATALOG = HERE.parent / "models.toml"
LOCK = threading.RLock()
WRITE_GUARD = ContextVar('mush_ui_write_guard', default=None)


@contextmanager
def write_guard(path: Path, payload: dict):
    """Keep the request's config digest on every related file replacement."""
    require_base(path, payload)
    token = WRITE_GUARD.set([path, payload['base']])
    try:
        yield
    finally:
        WRITE_GUARD.reset(token)


def verify_write() -> None:
    guard = WRITE_GUARD.get()
    if guard:
        require_base(guard[0], {'base': guard[1]})

class WriteConflict(Exception):
    def __init__(self, status: int, message: str):
        self.status, self.message = status, message
        super().__init__(message)


def require_base(path: Path, payload: dict) -> None:
    base = payload.get('base')
    if not isinstance(base, str) or not base:
        raise WriteConflict(400, 'base is required; reload the page')
    if digest(path.read_bytes()) != base:
        raise WriteConflict(409, 'the file changed on disk; reload the page')
