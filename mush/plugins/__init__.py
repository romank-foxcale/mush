"""Plugins: verbs outside the core (SPEC: Plugins). A workspace turns one on with `[plugins] use = ["<name>"]`.

A plugin is a `Plugin` object: a verb name, a help line, a function that adds its arguments, and a function that
runs it. The built-in plugins live in this package (`stats`, `learn`, `threads`, `data`, `sessions`). Another package adds one through
the entry point group `mush.plugins`, whose value is a `Plugin` object:

    [project.entry-points."mush.plugins"]
    maps = "mush_maps:PLUGIN"

A plugin may not take the name of a core verb. It gets a `Context` and works through the same parts as the core:
the agent contract, the run state and the notes.
"""

from __future__ import annotations

import argparse
import importlib
import threading
from collections.abc import Callable
from dataclasses import asdict, dataclass
from importlib import metadata

from mush.agents import Reply
from mush.config import Config
from mush.flows import Runtime, runs
from mush.workspace import Workspace

BUILTIN = ("stats", "learn", "threads", "data", "sessions")
GROUP = "mush.plugins"


@dataclass
class Context:
    workspace: Workspace
    runtime: Callable[[], Runtime]  # built on first use: it may start the sandbox engine

    @property
    def config(self) -> Config:
        return self.workspace.config


@dataclass
class Plugin:
    name: str
    help: str
    arguments: Callable[[argparse.ArgumentParser], None]
    run: Callable[[Context, argparse.Namespace], int]


def available(core: set[str]) -> tuple[dict[str, Plugin], list[str]]:
    """name -> plugin, and the problems found (a broken or clashing external plugin is skipped, not fatal)."""
    found: dict[str, Plugin] = {}
    problems: list[str] = []
    for name in BUILTIN:
        found[name] = importlib.import_module(f"mush.plugins.{name}").PLUGIN
    for entry in metadata.entry_points(group=GROUP):
        try:
            plugin = entry.load()
        except Exception as error:  # a third-party package must not break the CLI
            problems.append(f"plugin '{entry.name}' does not load: {error}")
            continue
        if not isinstance(plugin, Plugin):
            problems.append(f"plugin '{entry.name}' is not a mush.plugins.Plugin")
        elif plugin.name in core or plugin.name in found:
            problems.append(f"plugin '{entry.name}' takes the verb '{plugin.name}', which exists; skipped")
        else:
            found[plugin.name] = plugin
    return found, problems


def enabled(config: Config) -> list[str]:
    return list(config.data.get("plugins", {}).get("use", []))


class Recorder:
    """Keeps a plugin's agent calls in a run, so `mush status` and `mush stats` see them."""

    def __init__(self, run: runs.Run):
        self.run = run
        self.lock = threading.Lock()

    def __call__(self, role: str, reply: Reply) -> None:
        with self.lock:
            self.run.data["calls"].append({"id": f"{role}-{reply.agent}-{len(self.run.data['calls'])}", "role": role,
                                           "agent": reply.agent, "ok": reply.ok, "error": reply.error[:500],
                                           "seconds": reply.seconds, "tool_calls": reply.tool_calls,
                                           "tokens": asdict(reply.tokens) if reply.tokens else None})
            self.run.save()
