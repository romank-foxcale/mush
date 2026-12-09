"""Edit a mush.toml as text, one block at a time, and keep what the edit does not touch.

A block is a table header line and the lines up to the next header: `[models.claude]` and its keys. `parse` cuts a
text into blocks, `Parsed.render` joins them again with every byte as it was (comments, blank lines, line endings,
BOM). `mush migrate` replaces and adds blocks with it; `mush ui` will use it for its saves (plan phase 3).

The text is read with a small scanner, not a full TOML parser: it knows strings (also triple-quoted ones), brackets
and `#` comments, so a header-like line inside a multi-line array or string is not a header. The caller checks the new
text with `tomllib` before it writes it.
"""

from __future__ import annotations

import json
import re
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
