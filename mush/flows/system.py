"""The system flows: note, triage, digest, learn, skill-check, memory-lint, calibrate, slack-inbox, trello-inbox and notion-inbox.

Each one is a built-in flow (`mush/flows/builtin/<name>.toml`) that a workspace can customize like build or fix. Its
command (`mush note`, `mush next`, `mush sessions`, `mush learn`, `mush skills check --review`) runs the steps: the fetch node says what is read,
the agent node says how it is processed, and the save node says what is kept. The command fetches the data in code,
then builds the agent's prompt from the node: its type (the contract), its task, its role line, its skills, its model
and its reply style. So "how mush learns" is a flow the person can change.
"""

from __future__ import annotations

import json
import time
import tomllib
from pathlib import Path
from typing import Any

from mush.config import Config

SYSTEM = ("note", "triage", "digest", "learn", "skill-check", "memory-lint", "calibrate", "slack-inbox",
          "trello-inbox", "notion-inbox")


def definition(config: Config, name: str) -> dict[str, Any]:
    """The flow as the workspace has it: `[flows.<name>]` with nodes, else the built-in file."""
    from mush.flows.engine import BUILTIN
    own = config.data.get("flows", {}).get(name) if isinstance(config.data.get("flows"), dict) else None
    if isinstance(own, dict) and isinstance(own.get("nodes"), list):
        return own
    return tomllib.loads((BUILTIN / f"{name}.toml").read_text(encoding="utf-8"))


def agent_node(config: Config, name: str) -> dict[str, Any]:
    """The flow's agent node: the one whose type is the flow's role, else the first agent node."""
    nodes = [n for n in definition(config, name).get("nodes", []) if isinstance(n, dict) and "agent" in n]
    return next((n for n in nodes if n.get("type") == name), nodes[0] if nodes else {})


def steps(config: Config, name: str, kind: str) -> list[str]:
    """What the flow's connect nodes of one service read or write ("memory" write: notes, tasks, memory log)."""
    out: list[str] = []
    for n in definition(config, name).get("nodes", []):
        if isinstance(n, dict) and n.get("connect") == kind:
            out += list(n.get("write", []) or n.get("read", []))
    return out


def prompt(config: Config, name: str, sections: list[tuple[str, str]], **kw) -> str:
    """The agent's prompt: the contract of the node's type, the input sections, then the node's role line and task.
    The node's `jobs` replace the jobs of its role."""
    from mush.flows import prompts
    node = agent_node(config, name)
    role = node.get("type") if node.get("type") in SYSTEM else name
    extra: list[tuple[str, str]] = []
    if node.get("role"):
        extra.append(("Your role", str(node["role"]).strip()))
    if node.get("task"):
        from mush.flows import inputs
        filled = inputs.PLACEHOLDER.sub(lambda m: f"`{inputs.label(m.group(1))}` (above)", node["task"])
        extra.append(("Your task", filled.strip()))
    skills = tuple(node.get("skills") or ())
    jobs = tuple(j for j in node.get("jobs") or () if j) or None
    return prompts.build(role, [*sections, *extra], config=config, skills_extra=skills, jobs=jobs, **kw)


def model(config: Config, name: str, *fallback: str) -> str | None:
    """The node's model, else the agent default of the role (the earlier shape), else the workspace default."""
    value = agent_node(config, name).get("model")
    if value == "auto":
        from mush import pick
        return pick.best(config, pick.class_of(name))
    if isinstance(value, str) and value and value != "winner":
        return value
    if isinstance(value, list) and value:
        return value[0]
    return config.default_model(name, *fallback)


def style(config: Config, name: str) -> str:
    node = agent_node(config, name)
    if node.get("style") in ("agents", "user"):
        return "to_user" if node["style"] == "user" else "to_agents"
    return config.style_slot(name)


def remember(root, kind: str, summary: str, details: dict[str, Any] | None = None) -> None:
    """One line in the memory log (`.mush/memory/<kind>.jsonl`): what a system flow kept, so agents can find it."""
    folder = root / ".mush" / "memory"
    folder.mkdir(parents=True, exist_ok=True)
    line = {"when": time.strftime("%Y-%m-%dT%H:%M:%S"), "kind": kind, "summary": summary[:600], **(details or {})}
    with (folder / f"{kind}.jsonl").open("a", encoding="utf-8", newline="\n") as out:
        out.write(json.dumps(line, ensure_ascii=False) + "\n")
    written = (details or {}).get("notes")
    if isinstance(written, list) and written:   # facts were written: one entry in memory/log.md (paths only)
        from mush import memory_files
        memory_files.log(Path(root), kind, [str(p) for p in written])
