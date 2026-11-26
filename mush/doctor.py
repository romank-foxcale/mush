"""`mush doctor`: check the setup without any model call."""

from __future__ import annotations

import os
import shutil
import subprocess
from dataclasses import dataclass

from mush.config import Config
from mush.sandbox.engine import find_binary

BINARIES = {"claude": "claude", "codex": "codex", "cursor": "cursor-agent"}


@dataclass
class Check:
    name: str
    ok: bool
    detail: str


def run(command: list[str], timeout: float = 20) -> subprocess.CompletedProcess[str] | None:
    try:
        return subprocess.run(command, capture_output=True, text=True, encoding="utf-8", errors="replace",
                              timeout=timeout, check=False)
    except (OSError, subprocess.TimeoutExpired):
        return None


def checks(config: Config) -> list[Check]:
    found: list[Check] = [Check("git", shutil.which("git") is not None, "on PATH" if shutil.which("git") else "not found")]

    for name, agent in sorted(config.agents.items()):
        if agent.get("cli") == "cursor":  # plan D11
            found.append(Check(f"route {name}", True, "direct to the Cursor hosts, not through Headroom"))
        if "cli" in agent:
            binary = BINARIES[agent["cli"]]
            path = shutil.which(binary)
            found.append(Check(f"agent {name}", path is not None, f"{binary} at {path}" if path else f"{binary} not found"))
        else:
            variable = agent.get("key_env")
            ok = variable is None or bool(os.environ.get(variable))
            found.append(Check(f"agent {name}", ok, f"{variable} is set" if variable and ok else
                               f"{variable} is not set" if variable else "no key_env"))

    engine = config.data.get("sandbox", {}).get("engine", "docker")
    binary = find_binary(engine)
    if binary is None:
        found.append(Check(f"engine {engine}", False, "not found"))
    else:
        result = run([binary, "version", "--format", "{{.Server.Version}}"])
        ok = result is not None and result.returncode == 0 and bool(result.stdout.strip())
        found.append(Check(f"engine {engine}", ok, f"server {result.stdout.strip()}" if ok else "installed, but the engine is not running"))
    return found
