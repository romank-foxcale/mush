"""Flows: plan, build, fix and review on one engine (`mush.flows.engine`), with run state in `mush.flows.runs`."""

from __future__ import annotations

import sys
import threading

from mush.flows.engine import FLOWS, FlowError, GateRun, Options, Runtime, describe, resume, start
from mush.workspace import Workspace

__all__ = ["FLOWS", "FlowError", "GateRun", "Options", "Runtime", "describe", "real_runtime", "resume", "start"]


def real_gate(workspace: Workspace, trail: str) -> GateRun:
    from mush.gates import check

    lines: list[str] = []
    outcomes: list[check.RepoOutcome] = []
    ok = check.check(workspace, workspace.root, trail, say=lines.append, stamp=False, outcomes=outcomes)
    return GateRun(ok, "\n".join(lines), outcomes)


def terminal_confirm(question: str) -> bool | None:
    if not sys.stdin.isatty():
        return None
    return input(f"{question} [y/N] ").strip().lower() in ("y", "yes")


def real_runtime(workspace: Workspace, say=print) -> Runtime:
    """Agent calls in the sandbox image (built once, on the first call), the real gate, questions on the terminal."""
    from mush import agents, sandbox

    state: dict = {}
    lock = threading.Lock()

    def call(agent: str, request: agents.Request) -> agents.Reply:
        with lock:
            if "image" not in state:
                eng = sandbox.find_engine(workspace.config.data.get("sandbox", {}).get("engine", "docker"))
                say("preparing the sandbox image (the first time takes minutes)")
                state["engine"], state["image"] = eng, sandbox.ensure_image(eng)
        return agents.call(workspace.config, state["engine"], state["image"], agent, request)

    return Runtime(workspace, call, real_gate, terminal_confirm, say)
