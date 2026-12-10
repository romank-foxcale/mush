"""Gates: commands that prove the code works, per repo and per target platform (SPEC: Gates; plan D14).

    [gate]                 the default gate of every repo; the table itself is the target `linux` (or `target`)
    [gate.windows]         one more target of the default gate
    [gates.api]            a hub repo's own gate, instead of [gate]; [gates.api.macos] adds a target

A tree is stamped only when every target of its repo passed (M05).
"""

from __future__ import annotations

import sys
from dataclasses import dataclass
from typing import Any

from mush.config import Config

HOST_TARGET = {"win32": "windows", "darwin": "macos"}.get(sys.platform, "linux")
PREFIX = {"none": [], "mise": ["mise", "exec", "--"], "pixi": ["pixi", "run"], "nix": ["nix", "develop", "-c"]}
LOCKFILES = {"mise": "mise.lock", "pixi": "pixi.lock", "nix": "flake.lock"}  # a host gate is cacheable only with one


@dataclass(frozen=True)
class Target:
    repo: str
    name: str  # linux | windows | macos
    env: str
    checks: tuple[str, ...]
    image: str | None = None
    services: str | None = None
    timeout: int = 3600

    def config(self) -> dict[str, Any]:
        return {"env": self.env, "checks": list(self.checks), "image": self.image, "services": self.services, "timeout": self.timeout}

    def can_run_here(self) -> tuple[bool, str]:
        """Docker runs Linux containers on any host; a host gate runs only on its own platform."""
        if self.env == "docker":
            return True, ""
        if self.name != HOST_TARGET:
            return False, f"a {self.name} target with env = \"{self.env}\" cannot run on {HOST_TARGET}: needs CI"
        return True, ""


def _targets(repo: str, gate: dict[str, Any]) -> list[Target]:
    def one(name: str, table: dict[str, Any]) -> Target:
        check = table["check"]
        return Target(repo, name, table.get("env", "none"), tuple([check] if isinstance(check, str) else check),
                      table.get("image"), table.get("services"), table.get("timeout", 3600))

    top = {k: v for k, v in gate.items() if not isinstance(v, dict)}
    found = [one(top.get("target", "linux"), top)] if "check" in top else []
    found += [one(name, table) for name, table in gate.items() if isinstance(table, dict)]
    return sorted(found, key=lambda t: t.name)


def targets(config: Config, repo: str) -> list[Target]:
    """Every target a repo's tree must pass. Empty when no gate is set: such a tree is never stamped."""
    gate = config.data.get("gates", {}).get(repo) or config.data.get("gate")
    return _targets(repo, gate) if gate else []
