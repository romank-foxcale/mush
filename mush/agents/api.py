"""API agents: one request to an OpenAI-compatible or Anthropic endpoint, sent from the sandbox with curl.

An api agent has no tools and no files (plan D6): it gets the prompt and returns text. The key is passed into
the container by its variable name (`key_env`), so its value is never on a command line.
"""

from __future__ import annotations

import json
import tempfile
from pathlib import Path
from typing import TYPE_CHECKING, Any

from mush import sandbox
from mush.agents.events import Usage
from mush.config import Config

if TYPE_CHECKING:
    from mush.agents import Reply, Request

MAX_TOKENS = 8192


def endpoint(kind: str, base_url: str) -> str:
    """OpenAI style: base_url ends in /v1 (as OPENAI_BASE_URL). Anthropic style: the host root (as
    ANTHROPIC_BASE_URL)."""
    base = base_url.rstrip("/")
    return f"{base}/chat/completions" if kind == "openai" else f"{base}/v1/messages"


def body(kind: str, model: str, prompt: str) -> str:
    messages = [{"role": "user", "content": prompt}]
    data: dict[str, Any] = {"model": model, "messages": messages}
    if kind == "anthropic":
        data["max_tokens"] = MAX_TOKENS
    return json.dumps(data, ensure_ascii=False)


def script(kind: str, url: str, key_env: str | None) -> str:
    """The shell command in the container: the body comes on stdin, the reply goes to stdout."""
    headers = ["-H 'content-type: application/json'"]
    if kind == "anthropic":
        headers.append("-H 'anthropic-version: 2023-06-01'")
        if key_env:
            headers.append(f'-H "x-api-key: ${{{key_env}}}"')
    elif key_env:
        headers.append(f'-H "authorization: Bearer ${{{key_env}}}"')
    return (f"curl -sS --fail-with-body -X POST {' '.join(headers)} --data-binary @- '{url}'")


def parse(kind: str, text: str, observation=None) -> tuple[str, Usage | None, str]:
    """(reply, tokens, error) from the response body."""
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        return "", None, f"not JSON: {text.strip()[:300]}"
    if not isinstance(data, dict):
        return "", None, f"unexpected reply: {text.strip()[:300]}"
    if "error" in data:
        error = data["error"]
        return "", None, str(error.get("message", error) if isinstance(error, dict) else error)[:500]
    used = data.get("usage") or {}
    if kind == "openai":
        choices = data.get("choices") or [{}]
        reply = str((choices[0].get("message") or {}).get("content") or "")
        cached = (used.get("prompt_tokens_details") or {}).get("cached_tokens", 0)
        tokens = Usage(used.get("prompt_tokens", 0) - cached, cached, used.get("completion_tokens", 0)) if used else None
    else:
        reply = "".join(b.get("text", "") for b in data.get("content", []) if isinstance(b, dict) and b.get("type") == "text")
        tokens = Usage(used.get("input_tokens", 0) + used.get("cache_creation_input_tokens", 0),
                       used.get("cache_read_input_tokens", 0), used.get("output_tokens", 0)) if used else None
    if observation:
        observation.measured(kind, data, tokens)
    return reply.strip(), tokens, ""


def call(config: Config, eng: sandbox.Engine, image: str, agent: str, request: "Request") -> "Reply":
    from mush.agents import Reply  # the contract lives in the package

    spec = config.models[agent]
    kind, key_env = spec["api"], spec.get("key_env")
    # one request shows no steps, so the "no progress" limit is its whole time, unless the model has a timeout of its own
    seconds = min(request.timeout, request.idle) if request.idle and "timeout" not in spec else request.timeout
    net = sandbox.network_for(config, eng, sandbox.Kind.READER, agent)
    url = endpoint(kind, net.base_url or "")
    with tempfile.TemporaryDirectory(prefix="mush-text-") as empty:
        payload = body(kind, spec["model"], request.prompt)
        if request.observation:
            request.observation.api_payload(payload)
        result = sandbox.run(sandbox.Call(
            sandbox.Kind.READER, ["sh", "-c", script(kind, url, key_env)], image, trail=Path(empty), hosts=net.hosts,
            ports=net.ports, env={**({key_env: None} if key_env else {}), **request.env}, timeout=seconds,
            stdin=payload), eng)
    reply, tokens, error = parse(kind, result.stdout, request.observation)
    if result.killed:
        error = f"timed out after {seconds:.0f} s"
    elif result.returncode != 0 and not error:
        error = f"exit code {result.returncode}: {result.stderr.strip()[-300:]}"
    return Reply(agent, reply, "", tokens, 0, result.seconds, [], error, "", result.proxy_log)
