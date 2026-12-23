"""`mush migrate`: rewrite a mush.toml from the old shape to the new one (plan: ui-integration, U1 and U12).

The old shape: `[agents]` held the models, `[roles]` named the agents of each role, `[flows] build = { ... }` held the
flow settings and `[style] file` held one style. The new shape: `[models.<name>]` (a fallback chain and an escalate
written inline), `[agents.<name>]` (a job: prompt, skills, output, tools, style, model), `[flows.<name>]` and
`[style] to_agents, to_user` (SPEC: Config).

The text is edited block by block with `mush.tomledit`: comments, blank lines and every block that does not change stay
as they are. The old file is kept as `mush.toml.pre-migrate.bak`, and the result is checked with `config.problems`
before anything is written.
"""

from __future__ import annotations

import copy
import difflib
import json
import os
import re
import tomllib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

from mush import config as cfg
from mush import tomledit as te
from mush.agents import skills as skill_files
from mush.flows import prompts, runs

BACKUP = "mush.toml.pre-migrate.bak"
HOOKS_BACKUP = "mush.toml.pre-hooks.bak"  # the move to [hooks] alone (plans/hooks-ui.md)
AGENTS_BACKUP = "mush.toml.pre-agents.bak"  # the old [agents.*] blocks removed alone
MODELS_BACKUP = "mush.toml.pre-models.bak"  # hand-written fallbacks, escalations and effort copies removed alone
OLD_AGENT_KEYS = {"prompt", "skills", "output", "tools", "model", "style"}
AUTO = cfg.AUTO
ACTIVE = ("waiting", "running", "blocked")  # runs that cannot resume after the switch (plan U12)
# the old [roles] key -> the agents that now hold its model (plan: Format map)
AGENTS_OF = {
    "propose": ["propose", "investigate"], "review": ["review", "check"], "write": ["writer", "test-first"],
    "judge": ["judge", "assess-judge", "plan-judge", "review-judge", "check-judge"],
    "planner": ["draft", "planner"], "assess": ["assess"], "critique": ["critique"], "triage": ["triage"],
    "learn": ["learn"], "note": ["note"], "digest": ["digest"]}
PROMPT_OF = {"writer": "write"}  # the agent -> its `mush/roles/<file>.md`; the other agents have the same name
USER_STYLE = {"note", "digest"}  # the replies the person reads
MODEL_ORDER = ("cli", "api", "model", "base_url", "key_env", "login", "effort", "escalate", "fallback")
ENTRY_ORDER = MODEL_ORDER[:7]
FLOW_ORDER = ("council", "solo_model", "comments")


class MigrateError(Exception):
    pass


@dataclass
class Result:
    text: str
    notes: list[str] = field(default_factory=list)  # for the person: what mush could not do alone
    changed: bool = False
    backup: str = BACKUP


def _entry(spec: dict[str, Any]) -> dict[str, Any]:
    return {k: spec[k] for k in ENTRY_ORDER if k in spec}


def fallback_chain(agents: dict[str, Any], name: str) -> list[str]:
    """The old order of `Flow.fallbacks`: the agent's list, then the lists of those, each name once."""
    order: list[str] = []
    queue = list(agents[name].get("fallback", []))
    while queue:
        other = queue.pop(0)
        if other != name and other not in order and other in agents:
            order.append(other)
            queue += agents[other].get("fallback", [])
    return order


def escalate_entry(agents: dict[str, Any], name: str) -> dict[str, Any] | None:
    """`{ effort = ".." }` when the stronger agent is the same model with more effort, else the agent's own entry."""
    target = agents.get(agents[name].get("escalate"))
    if target is None:
        return None
    own, other = _entry(agents[name]), _entry(target)
    if {k: v for k, v in other.items() if k != "effort"} == {k: v for k, v in own.items() if k != "effort"} \
            and "effort" in other:
        return {"effort": other["effort"]}
    return other


def model_items(agents: dict[str, Any], name: str) -> list[tuple[str, Any]]:
    spec = agents[name]
    items: dict[str, Any] = _entry(spec)
    escalate = escalate_entry(agents, name) if "escalate" in spec else None
    if escalate is not None:
        items["escalate"] = escalate
    chain = [_entry(agents[other]) for other in fallback_chain(agents, name)]
    if chain:
        items["fallback"] = chain
    extra = {k: v for k, v in spec.items() if k not in MODEL_ORDER}
    return [*[(k, items[k]) for k in MODEL_ORDER if k in items], *extra.items()]


def agent_items(agent: str, model: Any) -> tuple[list[tuple[str, Any]], list[str]]:
    """The block of a built-in agent: its prompt, skills, output, tools and style from the role file, and the model."""
    role = PROMPT_OF.get(agent, agent)
    meta, _ = skill_files.split(prompts.ROLES / f"{role}.md")
    names = re.findall(r"[\w-]+", meta.get("skills", ""))
    items: list[tuple[str, Any]] = [("prompt", f"builtin:{role}")]
    if names:
        items.append(("skills", names))
    pattern = prompts.HEADERS.get(role, "")
    found = re.match(r"[A-Z]+:", pattern)
    if found:  # the first word of the reply format; a built-in prompt keeps its exact pattern
        items.append(("output", found.group(0)))
    items.append(("tools", "write" if meta.get("access") == "write" else "read"))
    if agent in USER_STYLE:
        items.append(("style", "user"))
    items.append(("model", model))
    return items, names


def _parts(line: te.Line) -> tuple[str, str, str, str]:
    """(indent, `=` with its spaces, value text, comment with the spaces before it) of a `key = value` line. The
    comment is the one `tomledit` found, so a `#` inside a string is not cut."""
    text = line.text.rstrip("\r\n")
    body = text[:len(text) - len(line.comment)] if line.comment else text
    spaces = body[len(body.rstrip()):]
    body = body.rstrip()
    match = re.match(r"^(\s*)[^=]+?(\s*=\s*)(.*)$", body, re.S)
    if match is None:
        return "", " = ", body, ""
    return match.group(1), match.group(2), match.group(3), (spaces + line.comment) if line.comment else ""


def _rewrite(line: te.Line, key: str, newline: str) -> te.Line:
    """The same line under another key; the spacing, the value and the comment stay."""
    indent, eq, value, tail = _parts(line)
    return te.Line("kv", f"{indent}{key}{eq}{value}{tail}{newline}", key=key, comment=line.comment)


def migrate_text(text: str, root: Path | None = None) -> Result:
    """The old text in the new shape. A file that is already new comes back as it is, with `changed` False."""
    try:
        data = tomllib.loads(text.removeprefix(te.BOM))
    except tomllib.TOMLDecodeError as error:
        raise MigrateError(f"not valid TOML: {error}") from None
    parsed = te.parse(text)
    nl = parsed.newline
    flat_flows = any(b.path == ("flows",) and any(ln.kind == "kv" for ln in b.lines) for b in parsed.blocks)
    if not cfg.old_format(data) and not flat_flows:
        moved, notes = hooks_text(text)
        cleaned, more = agents_text(moved)
        slim, last = models_text(cleaned)
        backup = HOOKS_BACKUP if moved != text else AGENTS_BACKUP if cleaned != moved else MODELS_BACKUP
        return Result(slim, notes + more + last, slim != text, backup)  # nothing to move: not one byte changes
    notes: list[str] = []
    old_agents = data.get("agents", {}) if isinstance(data.get("agents"), dict) else {}
    models = {n: s for n, s in old_agents.items() if isinstance(s, dict) and ({"cli", "api"} & set(s))}
    roles = data.get("roles", {}) if isinstance(data.get("roles"), dict) else {}
    out: list[te.Block] = []
    used_skills: list[str] = []
    agent_blocks: list[te.Block] = []
    for role, value in roles.items():
        if role not in AGENTS_OF:
            notes.append(f"[roles] {role}: not a known role; it is dropped")
            continue
        for n, agent in enumerate(AGENTS_OF[role]):
            items, names = agent_items(agent, value)
            used_skills += [s for s in names if s not in used_skills]
            comment = ""
            if n == 0:
                line = next((b.get(role) for b in parsed.blocks if b.path == ("roles",) and b.get(role)), None)
                comment = line.comment if line else ""
            agent_blocks.append(te.new_block(("agents", agent), items, nl, comment))
    placed_agents = False
    placed_models = False

    for block in parsed.blocks:
        path = block.path
        if path == ("agents",) and models:
            if placed_models:
                continue
            placed_models = True
            out += _models_from_flat(block, models, nl)
        elif path is not None and len(path) == 2 and path[0] == "agents" and path[1] in models:
            placed_models = True
            out.append(_model_from_table(block, models, nl))
        elif path == ("roles",):
            if not placed_agents:
                placed_agents = True
                out += agent_blocks
                if used_skills and "skills" not in data:
                    out.append(te.new_block(("skills",), [("use", used_skills)], nl))
        elif path == ("flows",) and any(ln.kind == "kv" for ln in block.lines):
            out += _flows_from_flat(block, data.get("flows", {}), nl)
        elif path is not None and len(path) == 2 and path[0] == "flows" and path[1] != "pr":
            out.append(_flow_table(block, nl))
        elif path == ("style",):
            out.append(_style(block, nl))
        else:
            out.append(block)
    if agent_blocks and not placed_agents:  # roles in an unexpected place: put the agents after the last block
        out += agent_blocks
    parsed.blocks = te.spaced(_dedupe_blank(out), nl)
    new_text = parsed.render()
    for found in sorted((root / ".mush" / "flows").glob("*.toml")) if root is not None else []:
        notes.append(f"{found}: a flow override with `steps`. Flows are graphs from the next phase; no migration of "
                     "steps yet. Keep the file; it is read as before until then")
    moved, more = hooks_text(new_text)
    cleaned, last = agents_text(moved)
    slim, final = models_text(cleaned)
    return Result(slim, notes + more + last + final, slim != text)


def old_agents(data: dict[str, Any]) -> tuple[list[str], list[str]]:
    """The `[agents.<name>]` blocks of the old shape that can go: (names, notes). One can go when it holds only the
    old keys, its prompt is built in (or none), its model is "auto" (or none), and no flow node names it. Then each
    step uses its built-in agent and skills, and `[defaults] model = "auto"` keeps the model choice."""
    agents = data.get("agents") if isinstance(data.get("agents"), dict) else {}
    used = {n.get("agent") for f in (data.get("flows") or {}).values() if isinstance(f, dict)
            for n in (f.get("nodes") or []) if isinstance(n, dict)}
    gone, notes = [], []
    for name, spec in agents.items():
        if not isinstance(spec, dict):
            continue
        why = ("a flow node names it" if name in used else
               f"it has keys of its own: {', '.join(sorted(set(spec) - OLD_AGENT_KEYS))}" if set(spec) - OLD_AGENT_KEYS else
               "its prompt is a file of the workspace" if str(spec.get("prompt", "builtin:")).split(":")[0] != "builtin" else
               f"its model is {spec['model']!r}, not \"auto\"" if spec.get("model", AUTO) != AUTO else "")
        if why:
            notes.append(f"[agents.{name}] stays: {why}")
        else:
            gone.append(name)
    return gone, notes


def agents_text(text: str) -> tuple[str, list[str]]:
    """The text without the old agent blocks that can go (old_agents), and with `[defaults] model = "auto"`."""
    try:
        data = tomllib.loads(text.removeprefix(te.BOM))
    except tomllib.TOMLDecodeError:
        return text, []
    gone, notes = old_agents(data)
    if not gone:
        return text, []
    bom = text.startswith(te.BOM)
    parsed = te.parse_text(text.removeprefix(te.BOM))
    if parsed.problem:
        return text, [f"the old agents need the editor layout: {parsed.problem}; nothing removed"]
    lines = parsed.lines
    for name in sorted(gone, key=lambda n: parsed.blocks["agents"][n].start, reverse=True):
        block = parsed.blocks["agents"][name]
        start, end = block.start, block.end
        while start > 0 and lines[start - 1].lstrip().startswith("#"):
            start -= 1   # a comment line right above the header belongs to the block
        while end < len(lines) and not lines[end].strip():
            end += 1
        del lines[start:end]
    defaults = (data.get("defaults") or {}) if isinstance(data.get("defaults"), dict) else {}
    if defaults.get("model") is None:
        eol = te.eol_of(lines[0]) if lines else "\n"
        where = te.section(lines, "defaults")
        if where:
            at = where[1]
            while at > where[0] + 1 and not lines[at - 1].strip():
                at -= 1
            lines[at:at] = [f'model = "auto"   # every step: mush picks the model (the Models tab){eol}']
        else:
            lines[0:0] = [f"[defaults]{eol}", f'model = "auto"   # every step: mush picks the model (the Models tab){eol}', eol]
    out = "".join(lines)
    try:
        tomllib.loads(out)
    except tomllib.TOMLDecodeError as error:
        return text, [f"removing the old agents made invalid TOML ({error}); nothing removed. This is a bug in mush migrate"]
    return (te.BOM if bom else "") + out, [f"removed the old agents ({len(gone)}): {', '.join(gone)}; each step uses "
                                            "its built-in agent and skills, and [defaults] model = \"auto\"", *notes]


def effort_copies(models: dict[str, Any]) -> list[str]:
    """The models that only repeat another model with a higher `effort` (`claude-max`): mush escalates to more
    effort by itself (mush.pick)."""
    same = lambda spec: {k: v for k, v in spec.items() if k not in ("effort", "fallback", "escalate")}  # noqa: E731
    plain = [n for n, spec in models.items() if isinstance(spec, dict) and not spec.get("effort")]
    return [n for n, spec in models.items() if isinstance(spec, dict) and spec.get("effort")
            and any(same(models[p]) == same(spec) for p in plain if p != n)]


def _value_end(lines: list[str], at: int) -> int:
    """The line after a key's value: an array or inline table may go over several lines."""
    depth, i = 0, at
    while i < len(lines):
        code, _ = te.split_comment(lines[i])
        quote = None
        for c in code if i > at else code.split("=", 1)[-1]:
            if quote:
                quote = None if c == quote else quote
            elif c in "\"'":
                quote = c
            elif c in "[{":
                depth += 1
            elif c in "]}":
                depth -= 1
        i += 1
        if depth <= 0:
            return i
    return i


def models_text(text: str) -> tuple[str, list[str]]:
    """With `[defaults] model = "auto"` (plans/flows.md step 8): a model holds only what mush cannot know (the
    login, the model name, base_url). Its hand-written `fallback` and `escalate` go, and so does an effort copy
    that nothing names: mush makes every fallback and escalation itself (mush.pick)."""
    try:
        data = tomllib.loads(text.removeprefix(te.BOM))
    except tomllib.TOMLDecodeError:
        return text, []
    if ((data.get("defaults") or {}).get("model") if isinstance(data.get("defaults"), dict) else None) != AUTO:
        return text, []
    models = data.get("models") if isinstance(data.get("models"), dict) else {}
    bom = text.startswith(te.BOM)
    lines = te.split_lines(text.removeprefix(te.BOM))
    rest = lambda name: re.sub(rf"(?m)^\[models\.{re.escape(name)}\].*$", "", text)  # noqa: E731
    gone = [n for n in effort_copies(models) if not re.search(rf"[\"']{re.escape(n)}[\"']", rest(n))]
    keys = []
    for name in sorted(models, key=lambda n: (te.section(lines, f"models.{n}") or (0, 0))[0], reverse=True):
        where = te.section(lines, f"models.{name}")
        if where is None:
            continue
        start, end = where
        if name in gone:
            while start > 0 and lines[start - 1].lstrip().startswith("#"):
                start -= 1
            while end < len(lines) and not lines[end].strip():
                end += 1
            del lines[start:end]
            continue
        i = end - 1
        while i > start:
            if re.match(r"\s*(fallback|escalate)\s*=", lines[i]):
                del lines[i:_value_end(lines, i)]
                keys.append(name)
            i -= 1
    if not gone and not keys:
        return text, []
    out = "".join(lines)
    try:
        tomllib.loads(out)
    except tomllib.TOMLDecodeError as error:
        return text, [f"removing the model fallbacks made invalid TOML ({error}); nothing removed. A bug in mush migrate"]
    notes = []
    if keys:
        notes.append("removed the hand-written fallback and escalate of the models: mush makes them from the ranking "
                     "and the limits (the Models tab)")
    if gone:
        notes.append(f"removed the effort copies {', '.join(gone)}: mush raises the effort by itself on a stuck step")
    return (te.BOM if bom else "") + out, notes


def _one(names: list[str]) -> Any:
    return names[0] if len(names) == 1 else names


def hooks_plan(data: dict[str, Any]) -> tuple[dict[str, dict], dict[str, dict], list[str], list[str]]:
    """What moves to `[hooks]` (plans/hooks-ui.md): (flows changed, hooks changed or new, built-ins turned off,
    notes). The When of a flow's Start node (`on`, `match`) becomes a flow hook; `on_wait` and `on_end` become
    `on = ["run.wait"]` and `on = ["run.end"]` of their command hook, with `match.flow`."""
    from mush import triggers
    flows = data.get("flows") if isinstance(data.get("flows"), dict) else {}
    hooks = {n: dict(h) for n, h in (data.get("hooks") or {}).items() if isinstance(h, dict)}
    new_flows: dict[str, dict] = {}
    changed: dict[str, dict] = {}
    notes: list[str] = []
    uses: dict[str, dict[str, list[str]]] = {}  # hook -> event -> flows
    remind: dict[str, int] = {}
    for name, value in flows.items():
        if not isinstance(value, dict) or not isinstance(value.get("nodes"), list):
            continue
        flow = copy.deepcopy(value)
        start = next((n for n in flow["nodes"] if isinstance(n, dict) and "start" in n), None)
        if start is not None and isinstance(start.get("on"), list):
            hook = name if name not in hooks else f"{name}-hook"
            changed[hook] = {"flow": name, "on": start.pop("on"), **({"match": start.pop("match")} if start.get("match") else {})}
            start.pop("match", None)
            new_flows[name] = flow
        for key, event in (("on_wait", "run.wait"), ("on_end", "run.end")):
            if key not in flow:
                continue
            setting = flow.pop(key)
            hook = setting.get("hook") if isinstance(setting, dict) else setting
            if isinstance(setting, dict) and setting.get("remind_every"):
                remind[hook] = setting["remind_every"]
            if isinstance(hook, str) and hook in hooks:
                uses.setdefault(hook, {}).setdefault(event, []).append(name)
            new_flows[name] = flow
    for hook, events in uses.items():
        groups = list(events.items())
        first_flows = sorted(groups[0][1])
        same = all(sorted(f) == first_flows for _, f in groups)
        parts = [(hook, [e for e, _ in groups], first_flows)] if same else \
                [(hook if i == 0 else f"{hook}-{e.split('.')[1]}", [e], sorted(f)) for i, (e, f) in enumerate(groups)]
        for name, on, names in parts:
            base = hooks[hook] if name == hook else {k: v for k, v in hooks[hook].items() if k in ("run", "repo", "timeout")}
            spec = {**base, "on": sorted(set(base.get("on", [])) | set(on)), "match": {"flow": _one(names)}}
            if hook in remind and "run.wait" in on:
                spec["remind_every"] = remind[hook]
            if name in hooks and name != hook:
                notes.append(f"hooks.{name} exists; the {on[0]} part of hook {hook} was not moved")
                continue
            changed[name] = spec
    off = triggers.turned_off({"triggers": data.get("triggers")}) if isinstance(data.get("triggers"), dict) else set()
    for name in sorted(off):
        changed[name] = {**hooks.get(name, {}), "off": True}
    return new_flows, changed, sorted(off), notes


def hooks_text(text: str) -> tuple[str, list[str]]:
    """The text with the When of flows and the `[triggers] off` list moved to `[hooks]`; comments stay."""
    try:
        data = tomllib.loads(text.removeprefix(te.BOM))
    except tomllib.TOMLDecodeError:
        return text, []
    flows, hooks, off, notes = hooks_plan(data)
    if not flows and not hooks and not off:
        return text, []
    bom = text.startswith(te.BOM)
    body = text.removeprefix(te.BOM)
    parsed = te.parse_text(body)
    if parsed.problem:
        return text, [f"the move to [hooks] needs the editor layout: {parsed.problem}; nothing moved"]
    lines = parsed.lines
    edits = [("flows", n, s) for n, s in flows.items()] + [("hooks", n, s) for n, s in hooks.items() if n in parsed.blocks["hooks"]]
    for sec, name, spec in sorted(edits, key=lambda e: parsed.blocks[e[0]][e[1]].start, reverse=True):
        block = parsed.blocks[sec][name]
        lines[block.start + 1:block.keys_end] = te.render_body(te.ORDER[sec], spec, block.eol, lines[block.start + 1:block.keys_end])
    for name, spec in hooks.items():
        if name not in parsed.blocks["hooks"]:
            again = te.parse_text("".join(lines))
            te.put_new(lines, again, "hooks", name, spec, "moved from a flow's Start node" if "flow" in spec else "")
    if off:
        lines = te.split_lines("".join(lines))
        where = te.section(lines, "triggers")
        if where:
            start, end = where
            keep = [ln for ln in lines[start + 1:end] if not re.match(r"\s*off\s*=", ln)]
            if any(ln.strip() and not ln.lstrip().startswith("#") for ln in keep):
                lines[start + 1:end] = keep
            else:
                del lines[start:end]
    out = "".join(lines)
    try:
        if tomllib.loads(out) == data:
            return text, []
    except tomllib.TOMLDecodeError as error:
        return text, [f"the move to [hooks] made invalid TOML ({error}); nothing moved. This is a bug in mush migrate"]
    said = [f"the When moved to [hooks]: {', '.join(sorted(hooks))}"]
    if flows:
        said.append(f"flows without on, match, on_wait or on_end now: {', '.join(sorted(flows))}")
    return (te.BOM if bom else "") + out, [*said, *notes]


def _dedupe_blank(blocks: list[te.Block]) -> list[te.Block]:
    """Drop a trailing blank line of a block that already ends with one, so `spaced` adds no second blank line."""
    for b in blocks:
        while len(b.lines) > 1 and b.lines[-1].kind == "blank" and b.lines[-2].kind == "blank":
            b.lines.pop()
    return blocks


def _models_from_flat(block: te.Block, models: dict[str, Any], nl: str) -> list[te.Block]:
    """`[agents]` with one inline entry per line becomes one `[models.<name>]` block per entry."""
    out: list[te.Block] = []
    above: list[str] = []
    lead: list[te.Line] = []  # comments of the old header and the section: they stay above the first block
    for line in block.lines:
        if line.kind == "header":
            if line.comment:
                lead.append(te.Line("comment", line.comment + nl))
        elif line.kind == "comment":
            above.append(line.text)
        elif line.kind == "blank":
            lead += [te.Line("comment", c) for c in above] + ([te.Line("blank", line.text)] if lead else [])
            above = []
        elif line.kind == "kv" and line.key in models:
            blk = te.new_block(("models", line.key), model_items(models, line.key), nl, line.comment, above)
            if lead:
                blk.lines = lead + blk.lines
                lead = []
            out.append(blk)
            above = []
    if lead and out:
        out[0].lines = lead + out[0].lines
    return out


def _model_from_table(block: te.Block, models: dict[str, Any], nl: str) -> te.Block:
    """`[agents.<name>]` is `[models.<name>]`; a fallback list of names and an escalate name become entries."""
    name = block.path[1]  # type: ignore[index]
    items = dict(model_items(models, name))
    lines: list[te.Line] = []
    for line in block.lines:
        if line.kind == "header":
            text = f"[models.{te.key_text(name)}]" + (f"   {line.comment}" if line.comment else "") + nl
            lines.append(te.Line("header", text, comment=line.comment))
        elif line.kind == "kv" and line.key in ("fallback", "escalate"):
            if line.key in items:
                new = te.kv_lines([(line.key, items[line.key])], nl, {line.key: line.comment} if line.comment else None)
                lines += new
        else:
            lines.append(line)
    return te.Block(("models", name), lines)


def _flows_from_flat(block: te.Block, flows: dict[str, Any], nl: str) -> list[te.Block]:
    """`[flows]` with `build = { council = false, agent = "gpt" }` becomes `[flows.build]` with `solo_model`."""
    out: list[te.Block] = []
    above: list[str] = []
    for line in block.lines:
        if line.kind == "comment":
            above.append(line.text)
        elif line.kind == "blank":
            above = []
        elif line.kind == "kv" and line.key:
            value = flows.get(line.key, {})
            value = {("solo_model" if k == "agent" else k): v for k, v in value.items()} if isinstance(value, dict) else {}
            items = [(k, value[k]) for k in FLOW_ORDER if k in value] + [(k, v) for k, v in value.items()
                                                                          if k not in FLOW_ORDER]
            out.append(te.new_block(("flows", line.key), items, nl, line.comment, above))
            above = []
    return out


def _flow_table(block: te.Block, nl: str) -> te.Block:
    return te.Block(block.path, [_rewrite(ln, "solo_model", nl) if ln.kind == "kv" and ln.key == "agent" else ln
                                 for ln in block.lines])


def _style(block: te.Block, nl: str) -> te.Block:
    """`file = X` becomes `to_agents = X` and `to_user = X`: the two slots start equal, so no agent writes differently."""
    lines: list[te.Line] = []
    for line in block.lines:
        if line.kind == "kv" and line.key == "file":
            lines += [_rewrite(line, "to_agents", nl), te.Line("kv", f"to_user = {_parts(line)[2]}{nl}", key="to_user")]
        else:
            lines.append(line)
    return te.Block(block.path, lines)


# --- runs ---------------------------------------------------------------------------------------------------
def active_runs(root: Path) -> list[tuple[Path, dict]]:
    """The runs that are waiting, running or blocked: (folder, state)."""
    found = []
    for state in sorted((root / ".mush" / "runs").glob("*/state.json")):
        try:
            data = json.loads(state.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        if data.get("status") in ACTIVE:
            found.append((state.parent, data))
    return found


def stop_runs(root: Path, found: list[tuple[Path, dict]]) -> list[str]:
    """Mark each run `stopped` and lift the push block of its trees (SPEC: a push needs a stamp)."""
    from mush.gates import stamps
    from mush.workspace import Workspace

    space = Workspace(root, cfg.Config(root / cfg.FILE, {}))
    lines = []
    for folder, data in found:
        for tree in data.get("blocked", []):
            stamps.unblock(space, tree)
        data["blocked"] = []
        run = runs.Run(folder, data)
        run.event("stopped", "stopped by mush migrate: a run of the old format cannot resume")
        run.finish("stopped", "stopped by mush migrate")
        lines.append(f"stopped run {data['id']} ({data.get('flow', '?')}, was {data.get('status')})")
    return lines


# --- the command --------------------------------------------------------------------------------------------
def diff_lines(old: str, new: str, name: str = cfg.FILE) -> list[str]:
    return list(difflib.unified_diff(old.splitlines(), new.splitlines(), f"{name}", f"{name} (migrated)", lineterm="", n=2))


def run(path: Path, dry_run: bool = False, stop: bool = False, yes: bool = False,
        confirm: Callable[[str], bool | None] | None = None, say: Callable[[str], None] = print) -> int:
    """The exit code of `mush migrate`: 0 done or nothing to do, 1 refused or failed."""
    raw = path.read_bytes()
    text = raw.decode("utf-8")
    try:
        result = migrate_text(text, path.parent)
    except MigrateError as error:
        say(f"{path}: {error}")
        return 1
    if not result.changed:
        say(f"{path} is already in the new format; nothing to do")
        return 0
    try:
        data = tomllib.loads(result.text.removeprefix(te.BOM))
    except tomllib.TOMLDecodeError as error:
        say(f"the migrated text is not valid TOML ({error}); nothing is written. This is a bug in mush migrate")
        return 1
    found = cfg.problems(data, path.parent)
    for line in diff_lines(text.removeprefix(te.BOM), result.text.removeprefix(te.BOM)):
        say(line)
    for note in result.notes:
        say(f"note: {note}")
    if found:
        say("the migrated file has problems; nothing is written. Fix the old file by hand, or these keys:")
        for problem in found:
            say(f"- {problem}")
        return 1
    active = active_runs(path.parent) if result.backup == BACKUP else []  # moving the When does not break a run
    backup = path.with_name(result.backup)
    if dry_run:
        say(f"would write {path} and keep the old file as {backup.name}")
        if active:
            say(f"{len(active)} run(s) are waiting, running or blocked: migrate refuses until they end, or --stop-runs "
                "stops them")
        return 0
    if backup.exists():
        say(f"{backup} exists; mush migrate does not overwrite it. Move or delete it, then run again")
        return 1
    if active and not stop:
        say("these runs are waiting, running or blocked, and cannot resume after the switch:")
        for _, data in active:
            say(f"- {data['id']} ({data.get('flow', '?')}, {data.get('status')})")
        say("finish them, or run `mush migrate --stop-runs` to stop them and lift their push blocks")
        return 1
    if not yes:
        answer = (confirm or (lambda q: None))(f"write {path}?" + (f" This stops {len(active)} run(s)." if active else ""))
        if answer is None:
            say("not written; run again with --yes to write it")
            return 1
        if not answer:
            say("not written")
            return 1
    backup.write_bytes(raw)
    for line in stop_runs(path.parent, active) if active else []:
        say(line)
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_bytes(result.text.encode("utf-8"))
    os.replace(tmp, path)
    say(f"wrote {path}; the old file is {backup.name}")
    return 0
