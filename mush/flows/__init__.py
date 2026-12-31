"""Flows: plan, build, fix and review on one engine (`mush.flows.engine`), with run state in `mush.flows.runs`."""

from __future__ import annotations

import sys
import threading
from pathlib import Path

from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from mush.flows.engine import FLOWS, FlowError, GateRun, Options, Runtime, describe, resume, start
    from mush.workspace import Workspace

__all__ = ["FLOWS", "FlowError", "GateRun", "Options", "Runtime", "describe", "real_runtime", "resume", "start"]
ENGINE = {"FLOWS", "FlowError", "GateRun", "Options", "Runtime", "describe", "resume", "start"}


def __getattr__(name: str) -> Any:
    """The engine loads on first use: `mush.config` imports `mush.flows.graph`, and the engine imports `mush.config`."""
    if name in ENGINE:
        from mush.flows import engine

        return getattr(engine, name)
    raise AttributeError(f"module 'mush.flows' has no attribute {name!r}")


def real_gate(workspace: Workspace, trail: str, only: set[str] | None = None) -> GateRun:
    from mush.flows.engine import GateRun
    from mush.gates import check

    lines: list[str] = []
    outcomes: list[check.RepoOutcome] = []
    ok = check.check(workspace, workspace.root, trail, say=lines.append, stamp=False, outcomes=outcomes, only=only)
    return GateRun(ok, "\n".join(lines), outcomes)


def real_prove(workspace: Workspace, trail: str, repo: str, command: str) -> tuple[int | None, str]:
    """One goal check (plans/proof.md) where the repo's gate runs: its first target that can run here, with the goal
    command as its only check, on a fresh copy of the trail. Never cached."""
    from dataclasses import replace
    from mush import gates
    from mush.gates import check, lock, runner
    from mush.sandbox.engine import find_engine
    folders = check.folders(workspace, workspace.root, trail) if trail else {r: p for r, p in workspace.repos().items() if p.is_dir()}
    if repo not in folders:
        if len(folders) == 1 and repo == "workspace":
            repo = next(iter(folders))
        else:
            return None, f"no repo '{repo}' in the trail"
    targets = [t for t in gates.targets(workspace.config, repo) if t.can_run_here()[0]]
    if not targets:
        return None, f"{repo} has no gate target that can run here: a goal check runs where the gate runs"
    target = replace(targets[0], checks=(command,))
    eng = find_engine(workspace.config.data.get("sandbox", {}).get("engine", "docker")) if target.env == "docker" else None
    result = runner.run(workspace, target, folders[repo], check.dependencies(workspace, repo, folders), lock.text(workspace),
                        eng, timeout=target.timeout, use_cache=False)
    if not result.checks:
        return None, result.detail or f"the check did not run ({result.status})"
    item = result.checks[0]
    return item.returncode, item.output


def read_line(prompt: str) -> str | None:
    """One line typed by the person, or None when nobody can answer. On Windows the null device (`< NUL`,
    `< /dev/null` in Git Bash) counts as a terminal, so the end of input also means nobody is there."""
    if not sys.stdin.isatty():
        return None
    try:
        return input(prompt)
    except EOFError:
        return None


def terminal_confirm(question: str) -> bool | None:
    answer = read_line(f"{question} [y/N] ")
    return None if answer is None else answer.strip().lower() in ("y", "yes")


def terminal_ask(question: str) -> str | None:
    answer = read_line(f"{question}\n> ")
    return None if answer is None else answer.strip()


def real_runtime(workspace: Workspace, say=print) -> Runtime:
    """Agent calls in the sandbox image (built once, on the first call), the real gate, questions on the terminal."""
    from mush import agents, sandbox
    from mush.flows.engine import Runtime

    state: dict = {}
    lock = threading.Lock()

    def image() -> tuple:
        with lock:
            if "image" not in state:
                eng = sandbox.find_engine(workspace.config.data.get("sandbox", {}).get("engine", "docker"))
                say("preparing the sandbox image (the first time takes minutes)")
                state["engine"], state["image"] = eng, sandbox.ensure_image(eng)
        return state["engine"], state["image"]

    def call(agent: str, request: agents.Request) -> agents.Reply:
        eng, tag = image()
        return agents.call(workspace.config, eng, tag, agent, request)

    writers: dict[str, str | None] = {}   # one image per repo and process: the agent's own edits must not rebuild it
    building = threading.Lock()

    def tools(folder: Path, repos: list[str]) -> tuple[str, str] | None:
        """The writer image of the first repo whose docker gate can carry the agent CLIs (sandbox.writer)."""
        from mush import gates
        from mush.gates import runner
        from mush.sandbox import writer
        with building:
            for repo in repos:
                target = next((t for t in gates.targets(workspace.config, repo) if t.env == "docker" and t.image), None)
                if target is None:
                    continue
                if repo not in writers:
                    eng, agent = image()
                    say(f"preparing the writer's container with the tools of the gate of {repo}")
                    try:
                        source = folder / repo if (folder / repo).is_dir() else folder
                        writers[repo] = writer.ensure(eng, agent, runner.build_image(workspace, eng, target, source))
                    except (runner.GateError, runner.source.SourceError, sandbox.SandboxError, OSError) as error:
                        writers[repo] = None
                        say(f"warning: the writer works without the tools of the gate of {repo}: {str(error)[:300]}")
                if writers[repo]:
                    return repo, writers[repo]
        return None

    def install(folder: Path, where: str, command: str) -> tuple[bool, str]:
        """The install phase (SPEC Sandbox): the trail read-write, only the package registries reachable."""
        eng, tag = image()
        net = sandbox.network_for(workspace.config, eng, sandbox.Kind.INSTALL)
        result = sandbox.run(sandbox.Call(sandbox.Kind.INSTALL, ["sh", "-c", f'cd "$1" && {command}', "sh", where],
                                          tag, trail=folder, hosts=net.hosts, ports=net.ports, timeout=900), eng)
        return result.returncode == 0, (result.stdout + result.stderr)[-6000:]

    return Runtime(workspace, call, real_gate, terminal_confirm, say, install, terminal_ask,
                   terminal=sys.stdin is not None and sys.stdin.isatty(), lint=True,
                   rebind=lambda frozen: real_runtime(frozen, say), prove=real_prove, tools=tools)
