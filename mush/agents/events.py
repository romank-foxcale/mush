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
        self.observation = None
        self.used: Usage | None = None
        self.result = ""  # claude and cursor: the result event; codex: the last agent message
        self.closing: list[str] = []  # cursor: what it said after its last tool call
        self.error = ""
        self.limits: dict[str, Any] | None = None  # the subscription's windows, when the CLI reported them (mush.usage)
        self.session: str | None = None  # the session id the CLI reports (claude: init; codex: thread.started)

    def feed(self, line: str) -> None:
        event, activity = self.parse(line)
        from mush import usage as subscription_usage
        if (limits := subscription_usage.windows(self.cli, event)) is not None:
            self.limits = limits
        if (reported := usage(self.cli, event)) is not None:
            if self.observation:
                self.observation.measured(self.cli, event, reported)
            self.used = reported if self.used is None else self.used.add(reported)
        kind = event.get("type")
        if kind == "thread.started" and event.get("thread_id"):
            self.session = str(event["thread_id"])
        elif kind == "system" and event.get("subtype") == "init" and event.get("session_id"):
            self.session = str(event["session_id"])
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


# --- Steps for the Activity feed ---------------------------------------------------------------------------------
# A step is one thing an agent did: {"kind": "tool" | "say" | "result" | "error", "tool": name, "title": short text,
# "input": dict, "output": text, "id": the CLI's call id}. A tool's output often arrives later than its call; it
# comes as {"kind": "output", "id": ..., "output": ...} and the reader joins it to the call.

TEXT_MAX = 1_000_000  # a hard limit per value; the run moves anything over 4,000 characters to a compressed file


def _cut(value: Any) -> Any:
    if isinstance(value, str):
        return value if len(value) <= TEXT_MAX else value[:TEXT_MAX] + f"\n… ({len(value) - TEXT_MAX} more characters)"
    if isinstance(value, dict):
        return {k: _cut(v) for k, v in list(value.items())[:20]}
    if isinstance(value, list):
        return [_cut(v) for v in value[:50]]
    return value


def _text(content: Any) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "\n".join(_text(c.get("text", c.get("content", ""))) if isinstance(c, dict) else str(c) for c in content)
    return "" if content is None else str(content)


def title_of(tool: str, arguments: dict[str, Any]) -> str:
    target = next((str(arguments[k]) for k in ("file_path", "path", "pattern", "command", "query", "url", "globPattern")
                   if k in arguments), "")
    return f"{tool} {' '.join(target.split())}".strip()[:200]


OUTSIDE_WORDS = ("create", "update", "move", "delete", "remove", "send", "post", "add", "comment", "archive", "merge",
                 "close", "edit", "write", "publish", "upload", "assign", "label", "react")
OUTSIDE_COMMANDS = re.compile(r"\b(git\s+push|gh\s+(pr|issue|release)\s+(create|edit|merge|close|comment)|gh\s+api\b.*-X\s*(POST|PATCH|PUT|DELETE)|curl\b.*-X\s*(POST|PATCH|PUT|DELETE))", re.I)


def outside(tool: str, arguments: dict[str, Any]) -> bool:
    """A step that changes something outside the trail: a connector (MCP) write, or a push or post by command."""
    name = tool.lower()
    if name.startswith("mcp__") or name.startswith("mcp_"):
        action = name.rsplit("__", 1)[-1]
        return any(word in action for word in OUTSIDE_WORDS)
    command = str(arguments.get("command", ""))
    return bool(command and OUTSIDE_COMMANDS.search(command))


def tool_step(tool: str, arguments: dict[str, Any], call_id: str = "") -> dict[str, Any]:
    step = {"kind": "tool", "tool": tool, "title": title_of(tool, arguments), "input": _cut(arguments), "id": call_id}
    if outside(tool, arguments):
        step["outside"] = True
    return step


def steps_claude(event: dict[str, Any]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    message = event.get("message") if isinstance(event.get("message"), dict) else {}
    if event.get("type") == "assistant":
        for item in message.get("content", []):
            if item.get("type") == "tool_use":
                out.append(tool_step(str(item.get("name")), item.get("input") or {}, str(item.get("id", ""))))
            elif item.get("type") == "text" and item.get("text", "").strip():
                out.append({"kind": "say", "title": " ".join(item["text"].split())[:200], "output": _cut(item["text"])})
    elif event.get("type") == "user":
        for item in message.get("content", []) if isinstance(message.get("content"), list) else []:
            if isinstance(item, dict) and item.get("type") == "tool_result":
                out.append({"kind": "output", "id": str(item.get("tool_use_id", "")), "output": _cut(_text(item.get("content"))),
                            **({"failed": True} if item.get("is_error") else {})})
    elif event.get("type") == "result":
        out.append({"kind": "error" if event.get("is_error") else "result", "title": "finished" if not event.get("is_error") else "failed",
                    "output": _cut(str(event.get("result", "")))})
    return out


def steps_codex(event: dict[str, Any]) -> list[dict[str, Any]]:
    item = event.get("item") if isinstance(event.get("item"), dict) else {}
    kind, what = event.get("type"), item.get("type")
    call_id = str(item.get("id", ""))
    if kind == "item.started" and what == "command_execution":
        return [tool_step("shell", {"command": item.get("command", "")}, call_id)]
    if kind == "item.completed" and what == "command_execution":
        return [{"kind": "output", "id": call_id, "output": _cut(str(item.get("aggregated_output", ""))),
                 **({"failed": True} if item.get("exit_code") not in (0, None) else {})}]
    if kind == "item.completed" and what == "file_change":
        paths = [c.get("path", "?") for c in item.get("changes", [])]
        return [{**tool_step("edit", {"path": ", ".join(paths)}, call_id), "output": "\n".join(f"{c.get('kind', 'change')}: {c.get('path', '?')}" for c in item.get("changes", []))}]
    if kind == "item.completed" and what == "mcp_tool_call":
        step = tool_step(f"mcp__{item.get('server', '')}__{item.get('tool', '')}", item.get("arguments") or {}, call_id)
        return [{**step, "output": _cut(_text((item.get("result") or {}).get("content")))}]
    if kind == "item.completed" and what == "web_search":
        return [tool_step("web search", {"query": item.get("query", "")}, call_id)]
    if kind == "item.completed" and what == "agent_message" and item.get("text", "").strip():
        return [{"kind": "say", "title": " ".join(item["text"].split())[:200], "output": _cut(item["text"])}]
    if kind in {"turn.failed", "error"}:
        return [{"kind": "error", "title": "failed", "output": _cut(str(event.get("error") or event.get("message", "")))}]
    if kind == "turn.completed":
        return [{"kind": "result", "title": "finished"}]
    return []


def steps_cursor(event: dict[str, Any]) -> list[dict[str, Any]]:
    kind = event.get("type")
    if kind == "tool_call":
        call = event.get("tool_call", {})
        name = next((key for key in call if key.endswith("ToolCall")), "tool")
        body = call.get(name, {}) if isinstance(call.get(name), dict) else {}
        call_id = str(event.get("call_id", ""))
        if event.get("subtype") == "started":
            return [tool_step(name.removesuffix("ToolCall"), body.get("args", {}) or {}, call_id)]
        if event.get("subtype") == "completed":
            result = body.get("result", {})
            return [{"kind": "output", "id": call_id, "output": _cut(json.dumps(result, ensure_ascii=False)[:TEXT_MAX] if not isinstance(result, str) else result)}]
    if kind == "assistant" and message_text(event).strip():
        return [{"kind": "say", "title": " ".join(message_text(event).split())[:200], "output": _cut(message_text(event))}]
    if kind == "result":
        return [{"kind": "error" if event.get("is_error") else "result", "title": "finished" if not event.get("is_error") else "failed"}]
    return []


STEPS = {"claude": steps_claude, "codex": steps_codex, "cursor": steps_cursor}


def steps(cli: str, line: str) -> list[dict[str, Any]]:
    event = _load(line)
    return STEPS[cli](event) if event is not None else []
