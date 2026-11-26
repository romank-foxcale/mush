"""The sandbox: every agent call, install and gate runs in a container (SPEC: Sandbox)."""

from __future__ import annotations

from dataclasses import dataclass

from mush.config import Config
from mush.sandbox.call import (CLAUDE_CONNECTOR_HOSTS, CURSOR_HOSTS, INSTALL_HOSTS, Call, Kind, Limits, Result,
                               container_url, host_and_port, run)
from mush.sandbox.engine import Engine, SandboxError, cleanup, ensure_image, find_engine, image_tag

__all__ = ["Call", "Engine", "Kind", "Limits", "Network", "Result", "SandboxError", "cleanup", "find_engine",
           "ensure_image", "image_tag", "network_for", "run"]


@dataclass
class Network:
    hosts: list[str]
    ports: list[int]
    base_url: str | None  # the agent's Headroom URL as the container sees it; None for Cursor and install
    env: dict[str, str]


def network_for(config: Config, eng: Engine, kind: Kind, agent: str | None = None) -> Network:
    """What a call may reach: Headroom for agents (D2), the Cursor hosts for Cursor (D11), the connector hosts
    for collect (S3), package registries for install."""
    if kind is Kind.GATE:
        return Network([], [], None, {})
    if kind is Kind.INSTALL:
        hosts = config.data.get("sandbox", {}).get("install_hosts", INSTALL_HOSTS)
        return Network(list(hosts), [443], None, {})
    if agent is None:
        raise SandboxError(f"a {kind.value} call needs an agent")
    spec = config.agents[agent]
    if spec.get("cli") == "cursor":
        if kind is Kind.COLLECT:
            raise SandboxError("collect through cursor is not proved; use a claude agent as `via`")
        return Network(list(CURSOR_HOSTS), [443], None, {})
    base = config.base_url(agent)
    if not base:
        raise SandboxError(f"agent '{agent}' has no base_url: agents reach models only through Headroom; "
                           "set [defaults] base_url")
    url = container_url(base, eng)
    host, port = host_and_port(url)
    hosts, env = [host], {}
    if spec.get("cli") == "claude":
        env["ANTHROPIC_BASE_URL"] = url
        if kind is Kind.COLLECT:
            hosts += CLAUDE_CONNECTOR_HOSTS
    elif kind is Kind.COLLECT:
        raise SandboxError(f"collect through {spec.get('cli') or 'an api agent'} is not proved; use a claude agent")
    return Network(hosts, sorted({443, port}), url, env)
