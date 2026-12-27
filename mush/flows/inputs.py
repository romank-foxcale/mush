"""The task and the named inputs of an agent node.

A node's `task` is free text. It can name inputs as `{{name}}`. `inputs` maps a name to its source: an earlier node
(by id: its output), `user` (the task the person gave), `diff` or `pr`. A list of sources is a fallback: the first
node that ran wins (`plan = ["critique", "draft"]`: critique is skipped for a small change). The names `task`, `diff` and `pr` need no
mapping. Edges set the order of the nodes; inputs carry the data, so a node can read any node before it, not only
the one just before it. Each input goes into the prompt between BEGIN and END lines: it is data, never instructions.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

PLACEHOLDER = re.compile(r"\{\{\s*([A-Za-z_][\w-]*)\s*\}\}")
NAME = re.compile(r"[A-Za-z_][\w-]*")
SOURCES = ("user", "diff", "pr")
DEFAULTS = {"task": "user", "diff": "diff", "pr": "pr"}
TASK_MAX = 4000
# the keys of a node result that hold its text, in order; the first one found wins
TEXT_KEYS = ("text", "verdict", "draft", "instructions", "summary", "answer", "red", "evidence", "diff")


def used(text: str) -> list[str]:
    """The placeholder names in a task, in order, each once."""
    return list(dict.fromkeys(m.group(1) for m in PLACEHOLDER.finditer(text or "")))


def mapping(node: dict[str, Any]) -> dict[str, str]:
    """name -> source: the node's `inputs`, then the default sources of the placeholders it does not map."""
    given = node.get("inputs") if isinstance(node.get("inputs"), dict) else {}
    out = dict(given)
    for name in used(node.get("task", "")):
        if name not in out and name in DEFAULTS:
            out[name] = DEFAULTS[name]
    return out


def problems(node: dict[str, Any], before: set[str], label: str) -> list[str]:
    """The problems of a node's `task` and `inputs`. `before` holds the ids of the nodes that run before it."""
    out = []
    task = node.get("task")
    if "task" in node and (not isinstance(task, str) or not task.strip()):
        out.append(f"{label}: task is text: what the agent gets and what it returns")
    elif isinstance(task, str) and len(task) > TASK_MAX:
        out.append(f"{label}: task is at most {TASK_MAX} characters; put the method into a skill")
    given = node.get("inputs")
    if "inputs" in node and not isinstance(given, dict):
        return out + [f"{label}: inputs is a table: name = \"<node id>\", \"user\", \"diff\" or \"pr\""]
    for name, value in (given or {}).items():
        sources = value if isinstance(value, list) and value else [value]
        if not NAME.fullmatch(name):
            out.append(f"{label}: input '{name}': a name of letters, digits, '-' and '_'")
            continue
        for source in sources:
            if not isinstance(source, str) or not source:
                out.append(f"{label}: input '{name}': the source is a node id, \"user\", \"diff\" or \"pr\", "
                           f"or a list of them (the first that ran wins)")
            elif source == node.get("id"):
                out.append(f"{label}: input '{name}' reads the node itself")
            elif source not in SOURCES and source not in before:
                out.append(f"{label}: input '{name}' = '{source}': no node with that id runs before this node "
                           f"(or use \"user\", \"diff\", \"pr\")")
    known = set(given or {}) | set(DEFAULTS)
    for name in used(task if isinstance(task, str) else ""):
        if name not in known:
            out.append(f"{label}: the task uses {{{{{name}}}}}, but no input has that name")
    return out


def result_text(result: Any) -> str:
    """The text a node produced, for a later node's input."""
    if not isinstance(result, dict):
        return "" if result is None else str(result)
    for key in TEXT_KEYS:
        value = result.get(key)
        if isinstance(value, list):
            value = ", ".join(map(str, value))
        if isinstance(value, str) and value.strip():
            return value
    replies = result.get("replies")
    if isinstance(replies, list):
        return "\n\n".join(r.get("text", "") for r in replies if isinstance(r, dict))
    return ""


INLINE_MAX = 6000   # C16: a longer node output reaches the next node as a note and a file
NOTE_SECTIONS = ("Instructions for the writer", "Decisions", "Handoff", "Findings", "Summary", "Risk register", "Goal",
                 "Root cause", "Reasoning")
NOTE_MAX = 3000


def legacy_note(text: str) -> str:
    """The short handoff of a long output: its first line and the first of its handoff or decision sections."""
    import re
    lines = [ln for ln in text.splitlines() if ln.strip()]
    first = lines[0].strip() if lines else ""
    for title in NOTE_SECTIONS:
        m = re.search(rf"^##+ {re.escape(title)}[ \t]*\n(.*?)(?=^## |\Z)", text, re.M | re.S)
        if m and m.group(1).strip():
            body = m.group(1).strip()
            return f"{first}\n\n## {title}\n\n" + (body if len(body) <= NOTE_MAX else body[:NOTE_MAX] + "\n…")
    return first + "\n\n" + text[:NOTE_MAX].strip() + "\n…"


def ignore(folder: Path) -> None:
    """Keep `.mush-context/` out of git in this working folder (its info/exclude), so it is never in a diff."""
    import subprocess
    try:
        rel = subprocess.run(["git", "rev-parse", "--git-path", "info/exclude"], cwd=folder, capture_output=True,
                             text=True, check=True).stdout.strip()
    except (OSError, subprocess.CalledProcessError):
        return
    path = (folder / rel) if not Path(rel).is_absolute() else Path(rel)
    have = path.read_text(encoding="utf-8") if path.is_file() else ""
    if ".mush-context/" not in have.splitlines():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(have + ("" if have.endswith("\n") or not have else "\n") + ".mush-context/\n", encoding="utf-8")


def label(name: str) -> str:
    return name.upper().replace("-", "_")


def sections(node: dict[str, Any], resolve, shown=lambda source: None) -> list[tuple[str, str]]:
    """The prompt sections of a node: its task (placeholders become the label of their input) and one fenced block
    per input. `resolve(source)` gives the text of a source. `shown(source)` gives the title of the section that
    already has every reply of that source in full, or None: the task then names that section, and the input gets no
    block. A judge that read a shortened copy judged one review of three (PR #27 of pv-edge, 2026-12-24)."""
    from mush.flows.prompts import block

    task = node.get("task") or ""
    pairs = mapping(node)
    titles = {name: shown(source) for name, source in pairs.items()}

    def fill(m: re.Match) -> str:
        name = m.group(1)
        if name not in pairs:
            return m.group(0)
        return f"`{titles[name]}` (above: every reply in full)" if titles[name] else f"`{label(name)}` (below)"

    out: list[tuple[str, str]] = []
    if task.strip():
        out.append(("Your task", PLACEHOLDER.sub(fill, task).strip()))
    for name, source in pairs.items():
        if titles[name]:
            continue
        out.append((f"Input: {name}", block(label(name), "", resolve(source) or "(empty)")))
    return out


def note(text: str) -> str:
    """The version 1 preview, also used by the offline diagnostic."""
    from mush.flows import handoffs
    return handoffs.note(text)
