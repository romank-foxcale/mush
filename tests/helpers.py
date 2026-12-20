"""Shared helpers for tests that need a mush.toml in the new shape (plan: ui-integration, phase 1)."""

from __future__ import annotations

import tomllib
from pathlib import Path
from typing import Any

from mush import config as cfg
from mush import migrate
from mush import tomledit as te
from mush.agents import skills
from mush.flows import prompts

MODELS = {"a": {"cli": "claude", "model": "m"}, "b": {"cli": "codex", "model": "m"},
          "c": {"cli": "cursor", "model": "m"}}


def by_role(roles: dict[str, Any]) -> dict[str, Any]:
    """The agents of the old `[roles]` table: one old role gives its model to each agent that the migration names
    (`mush.migrate.AGENTS_OF`), so a test says "propose = [a, b]" and the investigators get the same models."""
    return {agent: model for role, model in roles.items() for agent in migrate.AGENTS_OF[role]}


def config_text(models: dict[str, dict[str, Any]], agents: dict[str, Any] | None = None, extra: str = "") -> str:
    """`[models.*]` from dicts, `[agents.*]` from `{ agent name: model }` (a name, a list or "winner"), then `extra`.
    An agent gets its built-in prompt and its access from the role file; it gets no `skills`, so the role file's own
    skills apply."""
    blocks: list[te.Block] = []
    for name, spec in models.items():
        blocks.append(te.new_block(("models", name), list(spec.items())))
    for agent, model in (agents or {}).items():
        role = migrate.PROMPT_OF.get(agent, agent)
        meta, _ = skills.split(prompts.ROLES / f"{role}.md")
        items = [("prompt", f"builtin:{role}"), ("tools", "write" if meta.get("access") == "write" else "read"),
                 ("model", model)]
        blocks.append(te.new_block(("agents", agent), items))
    # the goals step (plans/proof.md) is off in these configs: the scripted agents of most tests have no goals agent;
    # tests/test_proof.py turns it on
    text = "".join(ln.text for b in te.spaced(blocks) for ln in b.lines) + ("\n" + extra if extra else "")
    return text if "[proof]" in text else text + "\n[proof]\ngoals = false\n"


def write_config(folder: Path, models: dict[str, dict[str, Any]] | None = None, agents: dict[str, Any] | None = None,
                 extra: str = "") -> Path:
    """Write `folder/mush.toml` and check that it is a valid new-shape file."""
    path = folder / cfg.FILE
    text = config_text(MODELS if models is None else models, agents, extra)
    problems = cfg.validate(tomllib.loads(text))
    assert not problems, problems
    path.write_text(text, encoding="utf-8", newline="\n")
    return path


def legacy_agent(name: str) -> dict[str, Any]:
    """An agent of the earlier shape, named by its role (`security`, `check`): its built-in prompt and its access."""
    role = migrate.PROMPT_OF.get(name, name)
    meta, _ = skills.split(prompts.ROLES / f"{role}.md")
    return {"prompt": f"builtin:{role}", "tools": "write" if meta.get("access") == "write" else "read"}


def set_flow(space, name: str, definition: dict):
    """Put a test graph into the only runtime override location: mush.toml."""
    parsed = te.parse(space.config.path.read_text(encoding='utf-8'))
    blocks = [b for b in parsed.blocks if b.path != ('flows', name)]
    settings = space.config.data.get('flows', {}).get(name, {}) | definition
    defaults = prompts.defaults(space.config)
    added = set()
    for node in definition['nodes']:
        agent = node.get('agent')
        if agent and agent not in space.config.agents and agent not in added:
            added.add(agent)
            spec = legacy_agent(agent) if (prompts.ROLES / f"{migrate.PROMPT_OF.get(agent, agent)}.md").is_file() else defaults[agent]
            blocks.append(te.new_block(('agents', agent), list(spec.items())))
    blocks.append(te.new_block(('flows', name), list(settings.items())))
    parsed.blocks = te.spaced(blocks)
    space.config.path.write_text(parsed.render(), encoding='utf-8', newline='\n')
    space.config = cfg.load(space.config.path)
    return space
