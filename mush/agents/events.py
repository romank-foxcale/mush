"""The output of each agent CLI: one parser per CLI turns a stream line into an event and a short activity line.

Ported from the CC (command_center_template/scripts/council/providers.py) with its tests. Activity lines start
with `tool: ` for a tool call (counted against the cap) and `say: ` for what the agent says.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from typing import Any


@dataclass
class Usage:
    input: int = 0  # new input, including cache writes
    cached: int = 0
    output: int = 0

    def add(self, other: "Usage") -> "Usage":
        return Usage(self.input + other.input, self.cached + other.cached, self.output + other.output)

    @property
    def total(self) -> int:
        return self.input + self.cached + self.output


def usage(cli: str, event: dict[str, Any]) -> Usage | None:
    """The tokens a CLI reports. Claude and Cursor report a call's total in its result; Codex reports each turn,
    and its input includes the cached part."""
    used = event.get("usage") or {}
    if cli == "claude" and event.get("type") == "result":
        return Usage(used.get("input_tokens", 0) + used.get("cache_creation_input_tokens", 0),
                     used.get("cache_read_input_tokens", 0), used.get("output_tokens", 0))
    if cli == "codex" and event.get("type") == "turn.completed":
        cached = used.get("cached_input_tokens", 0)
        return Usage(used.get("input_tokens", 0) - cached, cached, used.get("output_tokens", 0))
    if cli == "cursor" and event.get("type") == "result":
        return Usage(used.get("inputTokens", 0) + used.get("cacheWriteTokens", 0), used.get("cacheReadTokens", 0),
                     used.get("outputTokens", 0))
    return None


def message_text(event: dict[str, Any]) -> str:
    message = event.get("message")
    content = message.get("content", []) if isinstance(message, dict) else []
    return "".join(item.get("text", "") for item in content if isinstance(item, dict) and item.get("type") == "text")


def _load(line: str) -> dict[str, Any] | None:
    try:
        event = json.loads(line)
    except json.JSONDecodeError:
        return None
    return event if isinstance(event, dict) else None


def parse_claude(line: str) -> tuple[dict[str, Any], str]:
    event = _load(line)
    if event is None:
        return {}, line.strip()
    if event.get("type") == "result":
        return event, f"result: {event.get('subtype', 'done')}"
    if event.get("type") != "assistant":
        return event, ""
    activity = []
    message = event.get("message")
    for item in message.get("content", []) if isinstance(message, dict) else []:
        if item.get("type") == "tool_use":
            arguments = item.get("input", {})
            target = next((str(arguments[k]) for k in ("file_path", "pattern", "path", "command") if k in arguments), "")
            activity.append(f"tool: {item.get('name')} {target}".strip()[:200])
        elif item.get("type") == "text" and item.get("text", "").strip():
            activity.append("say: " + " ".join(item["text"].split())[:160])
    return event, "\n".join(activity)


def parse_codex(line: str) -> tuple[dict[str, Any], str]:
    event = _load(line)
    if event is None:
        return {}, line.strip()
    item = event.get("item") if isinstance(event.get("item"), dict) else {}
    kind = event.get("type")
    if kind == "item.started" and item.get("type") == "command_execution":
        return event, f"tool: {item.get('command', '')}"[:200]
    if kind == "item.completed" and item.get("type") == "file_change":
        return event, f"tool: edit {', '.join(c.get('path', '?') for c in item.get('changes', []))}"[:200]
    if kind == "item.completed" and item.get("type") == "web_search":
        return event, f"tool: web search {item.get('query', '')}"[:200]
    if kind == "item.completed" and item.get("type") == "agent_message" and item.get("text", "").strip():
        return event, "say: " + " ".join(item["text"].split())[:160]
    if kind in {"turn.failed", "error"}:
        return event, f"error: {event.get('error') or event.get('message', '')}"[:200]
    if kind == "turn.completed":
        return event, "result: success"
    return event, ""


def parse_cursor(line: str) -> tuple[dict[str, Any], str]:
    event = _load(line)
    if event is None:
        return {}, line.strip()
    kind = event.get("type")
    if kind == "result":
        return event, f"result: {event.get('subtype', 'done')}"
    if kind == "tool_call" and event.get("subtype") == "started":
        call = event.get("tool_call", {})
        name = next((key for key in call if key.endswith("ToolCall")), "tool")
        arguments = call.get(name, {}).get("args", {})
        target = next((str(arguments[k]) for k in ("path", "command", "pattern", "globPattern") if k in arguments), "")
        return event, f"tool: {name.removesuffix('ToolCall')} {target}".strip()[:200]
    if kind == "assistant" and message_text(event).strip():
        return event, "say: " + " ".join(message_text(event).split())[:160]
    return event, ""


PARSERS = {"claude": parse_claude, "codex": parse_codex, "cursor": parse_cursor}


class Transcript:
    """Follows one call's stream: activity, tool calls, tokens and the final reply."""

    def __init__(self, cli: str):
        self.cli = cli
        self.parse = PARSERS[cli]
        self.activity: list[str] = []
        self.tool_calls = 0
        self.used: Usage | None = None
        self.result = ""  # claude and cursor: the result event; codex: the last agent message
        self.closing: list[str] = []  # cursor: what it said after its last tool call
        self.error = ""

    def feed(self, line: str) -> None:
        event, activity = self.parse(line)
        if (reported := usage(self.cli, event)) is not None:
            self.used = reported if self.used is None else self.used.add(reported)
        kind = event.get("type")
        if kind == "result":
            self.result = str(event.get("result", ""))
            if event.get("is_error"):
                self.error = self.result or str(event.get("subtype", "error"))
        elif self.cli == "codex" and kind == "item.completed" and (event.get("item") or {}).get("type") == "agent_message":
            self.result = str(event["item"].get("text", ""))
        elif self.cli == "codex" and kind in {"turn.failed", "error"}:
            self.error = str(event.get("error") or event.get("message", ""))
        elif self.cli == "cursor" and kind == "tool_call":
            self.closing = []
        elif self.cli == "cursor" and kind == "assistant":
            self.closing.append(message_text(event))
        for said in activity.splitlines():
            self.activity.append(said)
            self.tool_calls += said.startswith("tool: ")

    def reply(self) -> str:
        if self.cli == "cursor":
            return "\n\n".join(t for t in self.closing if t.strip()).strip() or self.result.strip()
        return self.result.strip()


FENCE = re.compile(r"```[A-Za-z0-9_+-]*[ \t]*\n(.*?)\n[ \t]*```", re.S)


def strip_fence(text: str) -> str:
    """A reply that is one fenced block, as models often send JSON or a note, without the fence."""
    stripped = text.strip()
    match = FENCE.fullmatch(stripped)
    return match.group(1).strip() if match else stripped
