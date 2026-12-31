"""Load and validate mush.toml. Every problem is reported at once, each with the key it is about.

`validate(data)` gives strings and reads nothing from the disk. `problems(data, root)` gives `Problem` objects and
also checks what lives on the disk: a skill, a prompt file. `mush.flows.graph` checks a flow's nodes and edges.
"""

from __future__ import annotations

import re
import tomllib
from copy import deepcopy
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from mush.flows import graph

FILE = "mush.toml"

CLIS = {"claude", "codex", "cursor"}
WRITING_CLIS = {"claude", "codex"}  # Cursor runs read-only (SPEC: Agents)
APIS = {"openai", "anthropic"}
FLOWS = {"plan", "build", "fix", "review"}  # the core flows; builtin_flows() adds every other file in flows/builtin


def builtin_flows(folder: Path | None = None) -> tuple[str, ...]:
    """The built-in flows: the core four first, then each other mush/flows/builtin/<name>.toml (added in dev mode)."""
    core = ("plan", "build", "fix", "review", "do")
    folder = folder or Path(__file__).parent / "flows" / "builtin"
    return core + tuple(sorted(p.stem for p in folder.glob("*.toml") if p.stem not in core))
ENVS = {"none", "mise", "pixi", "nix", "docker"}
TARGETS = {"linux", "windows", "macos"}
GATE_KEYS = {"env", "image", "check", "services", "target", "timeout"}
ENGINES = {"docker", "podman"}
VIA_BUILTIN = {"mcp", "api", "paste", "auto"}
WINNER = graph.WINNER
AUTO = "auto"  # the model that mush picks (mush.pick)

# the skills mush ships (`mush/roles/skills/<name>/`): always available, so they need no [skills].use entry
BUILTIN_SKILLS = frozenset(p.name for p in (Path(__file__).parent / "roles" / "skills").iterdir() if p.is_dir())
# the built-in skills before the master skills with jobs (2026-12-18) -> what to name now: a skill, or skill#job
OLD_SKILLS = {"critique-plan": "plan#critique", "diagnose-bug": "debug#diagnose", "judge-critiques": "judge#critiques",
              "judge-diagnoses": "judge#diagnoses", "judge-proposals": "judge#proposals", "judge-risks": "judge#risks",
              "plan-steps": "plan", "pre-mortem": "plan#risks", "reuse-check": "review#reuse", "review-bar": "review",
              "security-review": "review#security", "tdd": "test", "verify-findings": "judge#findings",
              "writing-skills-from-sources": "skill#from-source"}


def old_skill(ref: str) -> str | None:
    """The message for an old built-in skill name (a skill, or the skill part of skill#job), else None."""
    old, _, job = ref.partition("#")
    new = OLD_SKILLS.get(old)
    if new is None:
        return None
    new = f"{new}#{job}" if job and "#" not in new else new
    skill, _, picked = new.partition("#")
    where = f"the skill '{skill}' and pick its job '{new}' on the step" if picked else f"'{skill}'"
    return f"'{ref}' is an old built-in skill; use {where}"
# The built-in agents: containers (model, tools, skills, memory, style, a role line). The task and the contract are
# on the flow node (`type`, `task`); a call outside a flow uses the agent of its role (ROLE_AGENT).
BUILTIN_AGENTS = {
    "agent": {"tools": "read"},   # the blank agent: a flow node sets its model, skills, role and task itself
    # each agent has the skills its roles use (plans/skills-coverage.md, section C); a file-reading call sees one line
    # per skill and opens a job itself, a call with no file access gets the SKILL.md bodies, so keep the lists short
    "planner": {"tools": "read", "skills": ["lean-code", "plan", "design"],
                "role": "Plans changes that another agent builds; asks only what the code cannot answer."},
    "thinker": {"tools": "read", "skills": ["lean-code", "plan", "debug", "design"],
                "role": "Studies the code and proposes, diagnoses or finds risks, each claim with evidence."},
    "judge": {"tools": "read", "skills": ["lean-code", "judge"],
              "role": "Checks every claim against the code before it chooses; never prefers the longer answer."},
    "writer": {"tools": "write", "skills": ["lean-code", "test", "debug", "cleanup"],
               "role": "Makes the smallest change that reuses existing code; the gate decides."},
    "reviewer": {"tools": "read", "skills": ["review"],
                 "role": "Finds only what must be fixed before merge, each with evidence."},
    "helper": {"tools": "read", "style": "user",
               "role": "Turns notes, chats and comments into tasks, notes and cards for the person to confirm."},
}
# the role a call has (its contract, `mush/roles/<role>.md`) -> the built-in agent that holds its settings
ROLE_AGENT = {
    "propose": "thinker", "investigate": "thinker", "assess": "thinker", "critique": "thinker",
    "judge": "judge", "review-judge": "judge", "assess-judge": "judge", "plan-judge": "judge", "check-judge": "judge",
    "planner": "planner", "draft": "planner", "write": "writer", "test-first": "writer", "free": "writer", "goals": "writer", "goal-judge": "judge",
    "check": "reviewer", "review": "reviewer", "security": "reviewer",
    "triage": "helper", "learn": "helper", "note": "helper", "digest": "helper", "skill-check": "helper",
    "skill-compare": "judge", "memory-lint": "helper", "calibrate": "helper", "slack-inbox": "helper",
    "trello-inbox": "helper", "notion-inbox": "helper", "inbox-knowledge": "helper", "inbox-ask": "helper", "knowledge-update": "helper",
    "knowledge-ask": "helper", "knowledge-summary": "helper", "code-explain": "helper", "task-summary": "helper",
    "card-draft": "helper", "card-comment": "helper"}
# the agents of the earlier shape, named by role: a file that still has them keeps its contract until it is migrated
LEGACY_AGENTS = {"propose": "propose", "investigate": "investigate", "assess": "assess", "review": "review",
                 "check": "check", "critique": "critique", "review-judge": "review-judge",
                 "assess-judge": "assess-judge", "plan-judge": "plan-judge", "check-judge": "check-judge",
                 "draft": "draft", "test-first": "test-first", "triage": "triage", "learn": "learn", "note": "note",
                 "digest": "digest"}


def role_agent(agents: dict[str, Any], role: str) -> str:
    """The agent that holds the settings of a role: an agent of the earlier shape named by the role, if the file
    still has one, else the built-in agent of the role."""
    old = {'write': 'writer', 'security': 'review'}.get(role, role)
    if old in agents and isinstance(agents[old], dict):
        return old
    return ROLE_AGENT.get(role, role)


# agents that take one model, not a pool
ONE_AGENTS = {"judge", "planner", "helper", "review-judge", "assess-judge", "plan-judge", "check-judge", "draft",
              "triage", "learn", "note", "digest"}
TEXT_ONLY_AGENTS = {"judge", "helper", "review-judge", "assess-judge", "plan-judge", "check-judge", "triage", "learn",
                    "note", "digest"}  # api models have no tools (plan D6)
PLANNERS, WRITERS = ("planner", "draft"), ("writer", "test-first")

SECTIONS = {
    "defaults": {"base_url", "model"},  # model: "auto" or a model name, for every agent that names none
    "models": None,
    "agents": None,
    "skills": {"use"},
    "hooks": None,
    "flows": None,
    "repos": None,
    "workspace": {"lead"},
    "mushers": None,
    "areas": None,
    "sources": None,
    "sandbox": {"engine", "install_hosts", "install"},
    "review": {"second"},  # second: "risky" (default) or "always": when a reviewer of the other model family checks too
    "plugins": {"use"},
    "dev": {"env"},
    "gate": None,  # checked by _gate (plan D14)
    "gates": None,
    "data": None,  # checked by _data (the data plugin)
    "sessions": {"quiet_minutes", "max_chars"},
    "napkin": {"max_lines"},
    "memory": {"recall", "budget", "lint_every", "lint_min", "graph", "graph_budget", "update", "history"},
    "notes": {"max_summary_chars", "max_body_bytes"},
    "style": {"to_agents", "to_user"},
    "clean": {"after_run", "cache_days", "image_days", "steps_days"},
    "storage": None,  # checked by mush.storage.problems
    "usage": None,  # checked by mush.pick.problems
    "rank": None,  # checked by mush.pick.problems
    "proof": None,  # checked by mush.goals.settings_problems: goals = true turns the goals step on (off by default)
    "context": None,  # checked by mush.context.problems: related, [context.<role>] debts and related
    "tasks": None,  # checked by mush.tasks.problems: share (default false: local), match (default true)
    "triggers": None,  # checked by mush.triggers.settings_problems; free mode: the built-in triggers turned off, the paths that are docs (mush.triggers)
}
ENTRY_KEYS = {"cli", "api", "model", "base_url", "key_env", "login", "effort", "timeout"}
MODEL_KEYS = ENTRY_KEYS | {"fallback", "escalate", "off"}  # off: mush never picks it (the Models tab switch)
# the reasoning effort each CLI takes; Cursor puts it in the model name (`grok-4.7-high-fast`)
EFFORTS = {"claude": ("low", "medium", "high", "xhigh", "max"), "codex": ("minimal", "low", "medium", "high", "xhigh", "max")}
AGENT_KEYS = {"prompt", "skills", "output", "tools", "style", "model", "role", "timeout", "tool_cap"}
# `jobs` on an agent is gone: a job is a file of a skill, and a step picks it (SPEC: Skills)
AGENT_JOBS_GONE = ("'jobs' is not an agent key any more: a job is a file jobs/<job>.md in a skill folder. Give the "
                   "agent that skill, and pick the job on the flow step: jobs = [\"skill#job\"]")
# the limits of one agent call (seconds, tool calls); a write call does more, so it gets more by default.
# `timeout` and `tool_cap` of an [agents.<name>] table set them for that agent.
# The seconds are only the maximum: a call that shows no step for IDLE seconds stops earlier, one that works goes on.
LIMITS = {"read": (3600, 100), "write": (7200, 250)}
IDLE = 900
WRITE_AGENTS = {"writer"}
ROLE_LINE_MAX = 300  # `role` of an agent: one line that says who it is; the task is on the node
TOOLS = ("read", "write")
STYLE_SLOTS = ("to_agents", "to_user")
FLOW_KEYS = set(graph.FLOW_KEYS)
REPO_KEYS = {"url", "after", "branch", "extra_checks", "protect"}
PR_KEYS = {"extra_checks", "max_rounds", "reviewers"}
EXTRA_CHECKS = ("ask", "always", "never")
MUSHER_KEYS = {"github"}
AREA_KEYS = {"repo", "in", "paths", "lead", "risky"}  # risky: globs whose change is always reviewed as risky (C)
HOOK_KEYS = {"run", "flow", "repo", "timeout", "on", "match", "remind_every", "off"}
HOOK_TIMEOUT = (1, 3600)  # seconds
REMIND_RANGE = (1, 1440)  # minutes: remind_every of a run.wait hook
PROTECT_MAX = 50
NAME = re.compile(r"[A-Za-z0-9_-]+")
ENV_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
KEY_HINT = "the name of an environment variable, e.g. ANTHROPIC_API_KEY; never the key itself"
OLD = "run `mush migrate`"
DERIVED = "/"  # a model made from an inline fallback or escalate entry is named `<model>/fallback1`, `<model>/escalate`


class ConfigError(Exception):
    def __init__(self, path: Path, errors: list[str]):
        self.path, self.errors = path, errors
        super().__init__(f"{path}: {len(errors)} problem(s)\n" + "\n".join(f"- {e}" for e in errors))


@dataclass(frozen=True)
class Problem:
    """One problem: `where` is the key path; `item` the model, agent or flow it belongs to; `field` the key; `fb`
    the index of a fallback entry. `mush ui` shows it next to the field."""

    where: str
    message: str
    item: str | None = None
    field: str | None = None
    fb: int | None = None

    def __str__(self) -> str:
        return f"{self.where}: {self.message}" if self.where else self.message


@dataclass
class Config:
    path: Path | None
    data: dict[str, Any] = field(default_factory=dict)

    @property
    def root(self) -> Path | None:
        return self.path.parent if self.path else None

    @property
    def sources(self) -> dict[str, Any]:
        """The task sources of this project: its own `[sources]`, and the shared ones of the person (mush.connections)."""
        from mush import connections
        own = self.data.get("sources")
        return connections.sources(self.root, own if isinstance(own, dict) else {})

    @property
    def models(self) -> dict[str, dict[str, Any]]:
        """Every model a call can name: the `[models.<name>]` tables, then the models made from their inline
        `fallback` and `escalate` entries (`<name>/fallback1`, `<name>/escalate`)."""
        named = self.data.get("models", {})
        out = dict(named)
        for name, spec in named.items():
            for n, entry in enumerate(spec.get("fallback", []), 1):
                out[f"{name}{DERIVED}fallback{n}"] = dict(entry)
            if "escalate" in spec:
                out[f"{name}{DERIVED}escalate"] = _escalated(spec)
        return out

    @property
    def agents(self) -> dict[str, dict[str, Any]]:
        """The agents: `[agents.<name>]` (prompt, skills, output, tools, style, model). Not the models."""
        return self.data.get("agents", {})

    def model_of(self, *names: str, role: str | None = None) -> str | list[str] | None:
        """The default `model` of the first of these agents that has one: a model name, a list (a pool) or "winner".
        None of them has one: `[defaults] model`; with "auto", the job class of `role` (when given) decides."""
        for name in names:
            value = self.agents.get(name, {}).get("model")
            if value == AUTO:  # mush picks it now, by job class and the subscription limits (mush.pick)
                return self._auto(name)
            if value is not None:
                return value
        fallback = self.data.get("defaults", {}).get("model") if isinstance(self.data.get("defaults"), dict) else None
        if fallback == AUTO and names:   # `[defaults] model = "auto"`: the built-in agents need no block of their own
            return self._auto(names[0], role)
        return fallback

    def _auto(self, name: str, role: str | None = None) -> str | list[str] | None:
        """The model of an agent with `model = "auto"`: the best writer for a writer, a council of providers for an
        agent with a pool, and for a planner or a judge the best model of another provider than the writer's."""
        from mush import pick
        agent = self.agents.get(name, {}) if isinstance(self.agents.get(name), dict) else {}
        writes = (agent.get("tools") or BUILTIN_AGENTS.get(name, {}).get("tools")) == "write" or name in WRITE_AGENTS
        cls = pick.class_of(role or name, writes)   # the role's job class (critique: review), else the agent's
        if writes:
            return pick.best(self, cls, True)
        if name not in ONE_AGENTS:
            return pick.council(self, cls)
        if cls in ("plan", "judge"):
            writer = self.agents.get("writer", {}).get("model") if isinstance(self.agents.get("writer"), dict) else None
            if writer is None and isinstance(self.data.get("defaults"), dict):
                writer = self.data["defaults"].get("model")
            writer = pick.best(self, "write", True) if writer == AUTO else writer if isinstance(writer, str) else None
            return pick.apart(self, cls, None if writer == WINNER else writer)
        return pick.best(self, cls, False)

    def default_model(self, *agents: str) -> str | None:
        """The model for a call with no flow node (`mush note`, triage, digest, learn): the first model of the first of
        these agents that has one, else the first model of the file."""
        names = _names(self.model_of(*agents))
        if names and names[0] != WINNER:
            return names[0]
        return next(iter(self.data.get("models", {})), None)

    def base_url(self, model: str) -> str | None:
        return self.models[model].get("base_url") or self.data.get("defaults", {}).get("base_url")

    def fallbacks(self, model: str) -> list[str]:
        """The models to try after `model`, in order (its inline `fallback` entries)."""
        count = len(self.data.get("models", {}).get(model, {}).get("fallback", []))
        return [f"{model}{DERIVED}fallback{n}" for n in range(1, count + 1)]

    def escalation(self, model: str) -> str | None:
        """The stronger model for a stuck step (its inline `escalate` entry), or None."""
        return f"{model}{DERIVED}escalate" if "escalate" in self.data.get("models", {}).get(model, {}) else None

    def limits(self, role: str) -> tuple[int, int]:
        """(timeout in seconds, tool-call cap) of one call of the role: the `timeout` and `tool_cap` of its agent,
        else the default of LIMITS (a writing agent gets the larger one)."""
        name = role_agent(self.agents, role)
        agent = self.agents.get(name, {}) if isinstance(self.agents.get(name), dict) else {}
        writes = name in WRITE_AGENTS or agent.get("tools") == "write"
        timeout, cap = LIMITS["write" if writes else "read"]
        return int(agent.get("timeout", timeout)), int(agent.get("tool_cap", cap))

    def style_slot(self, agent: str | None) -> str:
        """`to_user` when the agent's reply is read by the person (agent key `style = "user"`), else `to_agents`."""
        return "to_user" if agent and self.agents.get(agent, {}).get("style") == "user" else "to_agents"


def _escalated(spec: dict[str, Any]) -> dict[str, Any]:
    """The model a stuck step goes to: `{ effort = ".." }` is the same model with more effort."""
    esc = spec["escalate"]
    if set(esc) == {"effort"}:
        return {k: v for k, v in spec.items() if k not in ("fallback", "escalate")} | {"effort": esc["effort"]}
    return dict(esc)


def find(start: Path) -> Path | None:
    """The nearest mush.toml at or above start."""
    for folder in (start, *start.parents):
        if (folder / FILE).is_file():
            return folder / FILE
    return None


def load(path: Path) -> Config:
    try:
        data = tomllib.loads(path.read_text(encoding="utf-8-sig"))  # Windows editors and PowerShell 5.1 add a BOM
    except tomllib.TOMLDecodeError as error:
        raise ConfigError(path, [f"not valid TOML: {error}"]) from None
    from mush.connections import ConnectionsError
    try:
        data = with_shared(data, path.parent)
    except ConnectionsError as error:
        raise ConfigError(path, [str(error)]) from None
    errors = validate(data)
    if errors:
        raise ConfigError(path, errors)
    return Config(path, data)


def with_shared(data: dict[str, Any], root: Path | None, strict: bool = True) -> dict[str, Any]:
    """The values of mush.toml with the shared models of the person for this project (mush.connections). An own model wins.
    Not strict: a file that cannot be read gives no models, and the caller shows the problem another way."""
    from mush import connections
    own = data.get("models", {})
    if not isinstance(own, dict) or root is None:
        return data
    try:
        found = connections.models(root, own)
    except connections.ConnectionsError:
        if strict:
            raise
        return data
    return {**data, "models": found} if len(found) > len(own) else data


def _names(value: Any) -> list[str]:
    return [value] if isinstance(value, str) else list(value) if isinstance(value, list) else []


def old_format(data: dict[str, Any]) -> list[Problem]:
    """What only the old shape has: `[roles]`, a model entry in `[agents]`, `[style] file`, `agent` in a flow."""
    out: list[Problem] = []
    if "roles" in data:
        out.append(Problem("roles", f"[roles] is gone: an agent has its own `model` now; {OLD}", "roles"))
    agents = data.get("agents")
    for name, agent in (agents.items() if isinstance(agents, dict) else []):
        if isinstance(agent, dict) and ({"cli", "api"} & set(agent)):
            out.append(Problem(f"agents.{name}", f"[agents.{name}] is a model now: [models.{name}]; {OLD}", name))
    style = data.get("style")
    if isinstance(style, dict) and "file" in style:
        out.append(Problem("style.file", f"[style] file is gone: use to_agents and to_user; {OLD}", "", "file"))
    flows = data.get("flows")
    for name, flow in (flows.items() if isinstance(flows, dict) else []):
        if isinstance(flow, dict) and "agent" in flow:
            out.append(Problem(f"flows.{name}.agent", f"'agent' is now 'solo_model'; {OLD}", name, "agent"))
    return out


def validate(data: dict[str, Any]) -> list[str]:
    """The problems in the file's values, as text. It reads nothing from the disk (see `problems`)."""
    return [str(p) for p in _check(data)]


def agent_defaults(agents: dict[str, Any]) -> dict[str, Any]:
    """The built-in agent contracts, with workspace overrides. This reads no files."""
    out = deepcopy(agents)
    for name, base in BUILTIN_AGENTS.items():
        configured = out.get(name, {})
        if isinstance(configured, dict):
            out[name] = {**deepcopy(base), **configured}
    for name, role in LEGACY_AGENTS.items():
        spec = out.get(name)
        if isinstance(spec, dict) and 'prompt' not in spec:
            spec['prompt'] = f'builtin:{role}'
            spec.setdefault('tools', 'write' if name in WRITERS else 'read')
    security, review = out.get('security'), out.get('review')
    if isinstance(security, dict) and isinstance(review, dict) and 'model' in review and 'model' not in security:
        security['model'] = review['model']  # the earlier shape: security reviews use the reviewers' models
    return out


def problems(data: dict[str, Any], root: Path | None = None) -> list[Problem]:
    """All problems: the checks of `validate`, then the ones that read the disk. `root` is the folder of mush.toml:
    a project prompt (`roles/x.md`) and a project skill (`skills/<name>/`) are looked up there."""
    from mush.connections import ConnectionsError
    extra: list[Problem] = []
    try:
        data = with_shared(data, root)
    except ConnectionsError as error:
        extra = [Problem("connections", str(error))]
    found = extra + _check(data)
    if old_format(data):
        return found
    return found + disk_problems(data, root)


# --- the checks that need only the values -----------------------------------------------------------------
def entry_problems(entry: dict[str, Any], top: bool) -> list[tuple[str | None, str]]:
    """(field, message) for a model (top) or a fallback entry. fallback and escalate are checked by the caller."""
    out: list[tuple[str | None, str]] = []
    for key in sorted(set(entry) - (MODEL_KEYS if top else ENTRY_KEYS)):
        out.append((key, f"unknown key '{key}'"))
    if "off" in entry and not isinstance(entry["off"], bool):
        out.append(("off", "must be true or false"))
    kinds = [k for k in ("cli", "api") if k in entry]
    if len(kinds) != 1:
        out.append(("cli" if "api" not in entry else "api", "set exactly one of 'cli' or 'api'"))
    elif "cli" in entry and entry["cli"] not in CLIS:
        out.append(("cli", f"'{entry['cli']}' is not one of {sorted(CLIS)}"))
    elif "api" in entry and entry["api"] not in APIS:
        out.append(("api", f"'{entry['api']}' is not one of {sorted(APIS)}"))
    if not isinstance(entry.get("model"), str) or not entry.get("model"):
        out.append(("model", "'model' is required"))
    if "timeout" in entry and (type(entry["timeout"]) is not int or entry["timeout"] < 1):
        out.append(("timeout", "a positive whole number of seconds"))
    if "base_url" in entry and (not isinstance(entry["base_url"], str) or not entry["base_url"]):
        out.append(("base_url", "a URL, as text"))
    if "key_env" in entry:
        value = entry["key_env"]
        if not isinstance(value, str) or value.startswith("sk-"):
            out.append(("key_env", "this looks like a key; " + KEY_HINT))
        elif not ENV_NAME.fullmatch(value):
            out.append(("key_env", KEY_HINT))
        if "api" not in entry:
            out.append(("key_env", "'key_env' is only for API key models; a CLI model uses its own login"))
    if "login" in entry and ("cli" not in entry or not isinstance(entry["login"], str) or not entry["login"]):
        out.append(("login", "a path to the CLI's login file (\"wsl:~/...\" inside WSL), only for CLI models"))
    if "effort" in entry:
        levels = EFFORTS.get(entry["cli"]) if isinstance(entry.get("cli"), str) else None
        if levels is None:
            out.append(("effort", "only for claude and codex models; a cursor model has its effort in its name"))
        elif entry["effort"] not in levels:
            out.append(("effort", f"'{entry['effort']}' is not one of {list(levels)}"))
    return out


def escalate_problems(model: dict[str, Any]) -> list[str]:
    """`escalate` is `{ effort = ".." }` (same model, more effort) or a full entry like a fallback entry
    (`{ cli|api = "..", model = "..", effort = ".." }`): the model a stuck step goes to."""
    esc = model["escalate"]
    if not isinstance(esc, dict) or not esc:
        return ["effort = \"...\" alone, or a model entry: model = \"...\" with exactly one of cli or api"]
    if set(esc) == {"effort"}:
        levels = EFFORTS.get(model["cli"]) if isinstance(model.get("cli"), str) else None
        if levels is None:
            return ["escalate by effort is only for claude and codex models"]
        if esc["effort"] not in levels:
            return [f"'{esc['effort']}' is not one of {list(levels)}"]
        own = model.get("effort")
        if own in levels and levels.index(esc["effort"]) <= levels.index(own):
            return [f"'{esc['effort']}' is not higher than the model's own effort '{own}'"]
        return []
    found = [f"{k}: {m}" if k else m for k, m in entry_problems(esc, False)]
    if found:
        return found
    if all(esc.get(k) == model.get(k) for k in ENTRY_KEYS | set(esc)):
        return ["a model other than the model's own (the same entry)"]
    return []


def skill_ref_problem(ref: Any) -> str | None:
    """None when `ref` has the form of a skill reference: `name`, `project:name` or `global:path`."""
    if not isinstance(ref, str) or not ref:
        return "a skill reference is text"
    if old_skill(ref):
        return old_skill(ref)
    kind, _, rest = ref.partition(":") if ":" in ref else ("", "", ref)
    if kind and kind not in ("project", "global"):
        return f"'{ref}': a skill reference is \"name\", \"project:name\" or \"global:path\""
    if kind == "global":
        parts = rest.replace("\\", "/").split("/")
        if not rest or rest.startswith(("/", "~")) or ".." in parts or "" in parts or re.match(r"[A-Za-z]:", rest):
            return f"'{ref}': \"global:path\" is a path under a global skills folder, with no '..'"
    elif not NAME.fullmatch(rest):
        return f"'{ref}': a skill name is letters, digits, '-' and '_'"
    return None


def inside(rel: Any) -> bool:
    """True for a relative path with no `..`, no drive, no `~` and no URL."""
    if not isinstance(rel, str) or not rel.strip() or ":" in rel or rel[0] in "/\\~":
        return False
    return ".." not in rel.replace("\\", "/").split("/") and not Path(rel).is_absolute()


def _check(data: dict[str, Any]) -> list[Problem]:
    old = old_format(data)
    if old:
        return old
    out: list[Problem] = []

    def bad(where: str, message: str, item: str | None = None, field_: str | None = None, fb: int | None = None) -> None:
        out.append(Problem(where, message, item, field_, fb))

    fallback = data.get("defaults", {}).get("model") if isinstance(data.get("defaults"), dict) else None
    if fallback is not None and fallback != AUTO and not (isinstance(fallback, str) and fallback in (data.get("models") or {})):
        bad("defaults.model", "\"auto\" or the name of a model in [models]", "defaults", "model")

    def table(key: str) -> dict[str, Any]:
        value = data.get(key, {})
        if not isinstance(value, dict):
            bad(key, f"[{key}] must be a table", key)
            return {}
        return value

    def keys(where: str, value: Any, allowed: set[str], item: str | None = None) -> dict[str, Any]:
        if not isinstance(value, dict):
            bad(where, "must be a table", item or where)
            return {}
        for k in sorted(set(value) - allowed):
            bad(f"{where}.{k}", f"unknown key '{k}'", item or where, k)
        return value

    for key in sorted(set(data) - set(SECTIONS)):
        bad("", f"unknown section [{key}]", key)
    for key, allowed in SECTIONS.items():
        if allowed is not None and key in data:
            keys(key, data[key], allowed, key)

    models = table("models")
    _models(models, bad)
    agents = table("agents")
    use = data.get("skills", {}).get("use", []) if isinstance(data.get("skills"), dict) else []
    use = [u for u in use if isinstance(u, str)] if isinstance(use, list) else []
    _agents(agents, models, use, bad)
    if isinstance(data.get("skills"), dict) and "use" in data["skills"]:
        listed = data["skills"]["use"]
        if not isinstance(listed, list) or not all(isinstance(u, str) for u in listed):
            bad("skills.use", "a list of skill references: \"name\", \"project:name\" or \"global:path\"", "", "use")
        else:
            for u in listed:
                if skill_ref_problem(u):
                    bad("skills.use", str(skill_ref_problem(u)), "", "use")

    hooks = table("hooks")
    repos = table("repos")
    flow_names = set(builtin_flows()) | {f for f, v in table("flows").items() if isinstance(v, dict) and "nodes" in v}
    for name, hook in hooks.items():
        _hook(name, hook, repos, flow_names, bad)

    for flow, value in table("flows").items():
        if flow == "pr":  # `mush pr`: extra checks before a PR is ready for review
            value = keys("flows.pr", value, PR_KEYS, "pr")
            if "extra_checks" in value and value["extra_checks"] not in EXTRA_CHECKS:
                bad("flows.pr.extra_checks", f"one of {', '.join(EXTRA_CHECKS)}", "pr", "extra_checks")
            rounds = value.get("max_rounds", 1)
            if isinstance(rounds, bool) or not isinstance(rounds, int) or rounds < 1:
                bad("flows.pr.max_rounds", "a whole number, 1 or more", "pr", "max_rounds")
            who = value.get("reviewers", [])
            if not isinstance(who, list) or not all(isinstance(w, str) and w for w in who):
                bad("flows.pr.reviewers", "a list of musher ids or GitHub logins", "pr", "reviewers")
            continue
        if not isinstance(value, dict):
            bad(f"flows.{flow}", "must be a table", flow)
            continue
        if "nodes" not in value and flow not in builtin_flows():
            bad(f"flows.{flow}", f"unknown flow; flows are {sorted(builtin_flows())}, or a flow with `nodes`", flow)
            continue
        if not NAME.fullmatch(flow):
            bad(f"flows.{flow}", "a flow name is letters, digits, '-' and '_'", flow, "name")
        value = keys(f"flows.{flow}", value, FLOW_KEYS - ({"comments"} if "nodes" not in value and flow != "review"
                                                           else set()), flow)
        if "council" in value and not isinstance(value["council"], bool):
            bad(f"flows.{flow}.council", "must be true or false", flow, "council")
        if "comments" in value and not (isinstance(value["comments"], str) and value["comments"].strip()):
            bad(f"flows.{flow}.comments", "the language of the drafted review comments, e.g. \"Japanese\"", flow,
                "comments")
        if "solo_model" in value and value["solo_model"] not in models:
            bad(f"flows.{flow}.solo_model", f"unknown model '{value['solo_model']}'", flow, "solo_model")
        if "nodes" in value:
            for message, field_ in graph.flow_problems(value, agent_defaults(agents), models, hooks, WRITING_CLIS):
                bad(f"flows.{flow}", message, flow, field_)
            for nid, section, wanted in graph.named(value):
                if wanted not in (data.get(section) or {}):
                    bad(f"flows.{flow}", f"node '{nid}': '{wanted}' is not in [{section}]", flow, "nodes")
            for node in value["nodes"] if isinstance(value["nodes"], list) else []:
                own = node.get("skills") if isinstance(node, dict) else None
                for s in own if isinstance(own, list) else []:
                    problem = skill_ref_problem(s) if isinstance(s, str) else None
                    if problem:
                        bad(f"flows.{flow}", f"node '{node.get('id')}': {problem}", flow, "skills")
                    elif isinstance(s, str) and s not in use and s not in BUILTIN_SKILLS:
                        bad(f"flows.{flow}", f"node '{node.get('id')}' uses skill '{s}', which is not in [skills].use",
                            flow, "skills")

    for name, repo in repos.items():
        _repo(name, repo, repos, bad)

    mushers = table("mushers")
    for name, musher in mushers.items():
        keys(f"mushers.{name}", musher, MUSHER_KEYS)

    def musher_ref(where: str, name: Any, item: str, field_: str) -> None:
        if name not in mushers:
            bad(where, f"unknown musher '{name}'", item, field_)

    if "lead" in data.get("workspace", {}):
        musher_ref("workspace.lead", data["workspace"]["lead"], "workspace", "lead")

    second = data.get("review", {}).get("second", "risky") if isinstance(data.get("review"), dict) else "risky"
    if second not in ("risky", "always"):
        bad("review.second", "must be \"risky\" or \"always\"")
    areas = table("areas")
    for name, area in areas.items():
        area = keys(f"areas.{name}", area, AREA_KEYS)
        if not area:
            continue
        if "repo" in area and "in" in area:
            bad(f"areas.{name}", "set 'repo' or 'in', not both")
        if not ({"repo", "in", "paths"} & set(area)):
            bad(f"areas.{name}", "needs 'repo', 'in' or 'paths'")
        if "repo" in area and repos and area["repo"] not in repos:
            bad(f"areas.{name}.repo", f"unknown repo '{area['repo']}'")
        if "in" in area and area["in"] not in areas:
            bad(f"areas.{name}.in", f"unknown area '{area['in']}'")
        if not isinstance(area.get("paths", []), list):
            bad(f"areas.{name}.paths", "must be a list")
        if not isinstance(area.get("risky", []), list) or not all(isinstance(g, str) for g in area.get("risky", [])):
            bad(f"areas.{name}.risky", "must be a list of globs, e.g. [\"src/billing/**\"]")
        if "lead" in area:  # optional: an area with no lead takes the lead of its parent, then the workspace lead
            musher_ref(f"areas.{name}.lead", area["lead"], f"areas.{name}", "lead")
    claims: dict[tuple[Any, str], str] = {}
    for name in areas:
        seen, current = set(), name
        while isinstance(areas.get(current), dict) and "in" in areas[current] and current not in seen:
            seen.add(current)
            current = areas[current]["in"]
        if current in seen:
            bad(f"areas.{name}", "'in' forms a loop")
        elif isinstance(areas.get(current), dict) and isinstance(areas[name].get("paths", []), list):
            repo = areas[current].get("repo") if repos else None  # the repo part counts only in a hub
            for path in areas[name].get("paths") or [""]:
                claim = (repo, str(path).replace("\\", "/").strip("/"))
                if claim in claims:
                    bad(f"areas.{name}", f"path '{claim[1] or '(whole repo)'}' is already in area "
                                          f"'{claims[claim]}'; one path belongs to one area")
                else:
                    claims[claim] = name

    for name, source in table("sources").items():
        if not isinstance(source, dict):
            bad(f"sources.{name}", "must be a table")
            continue
        if "me" in source and not isinstance(source["me"], str):
            bad(f"sources.{name}.me", "your name in this app, as text")
        if "account" in source and not (isinstance(source["account"], str) and source["account"].strip()):
            bad(f"sources.{name}.account", "the name of an account of this computer (~/.mush/connections.toml)")
        teams = source.get("teams", [])
        if not isinstance(teams, list) or not all(isinstance(t, str) and t.strip() for t in teams):
            bad(f"sources.{name}.teams", 'a list of your teams, e.g. ["@ai-team: search, ranking"]')
        labels, lists = source.get("labels", []), source.get("card_lists", {})
        if not isinstance(labels, list) or not all(isinstance(x, str) and x.strip() for x in labels):
            bad(f"sources.{name}.labels", 'a list of Trello labels, e.g. ["AI"]')
        if not isinstance(lists, dict) or not all(k in ("todo", "doing", "review", "done") and isinstance(v, str) for k, v in lists.items()):
            bad(f"sources.{name}.card_lists", 'the names of the lists, e.g. { doing = "In progress" }; keys: todo, doing, review, done')
        via = source.get("via", "auto")   # auto: mush picks a Claude model by its limits (sources.reader)
        if via not in VIA_BUILTIN:
            if via not in models:
                bad(f"sources.{name}.via", f"unknown model '{via}'")
            elif "api" in models[via]:
                bad(f"sources.{name}.via", f"api model '{via}' has no connector tools")

    sandbox = data.get("sandbox", {}) if isinstance(data.get("sandbox"), dict) else {}
    hosts = sandbox.get("install_hosts", [])
    if not isinstance(hosts, list) or not all(isinstance(h, str) and h and "/" not in h for h in hosts):
        bad("sandbox.install_hosts", "a list of host names, e.g. [\"pypi.org\", \".npmjs.org\"]")
    install = sandbox.get("install", {})
    if not isinstance(install, dict) or not all(isinstance(k, str) and isinstance(v, str) and v.strip()
                                                for k, v in install.items()):
        bad("sandbox.install", 'a table of manifest file name = command, e.g. { "Cargo.toml" = '
                               '"cargo generate-lockfile" }')
    use_plugins = data.get("plugins", {}).get("use", []) if isinstance(data.get("plugins"), dict) else []
    if not isinstance(use_plugins, list) or not all(isinstance(u, str) and u for u in use_plugins):
        bad("plugins.use", "a list of plugin names, e.g. [\"stats\", \"learn\", \"threads\"]")
    if sandbox.get("engine", "docker") not in ENGINES:
        bad("sandbox.engine", f"must be one of {sorted(ENGINES)}")
    dev_env = data.get("dev", {}).get("env", "none") if isinstance(data.get("dev"), dict) else "none"
    if dev_env not in ENVS:
        bad("dev.env", f"'{dev_env}' is not one of {sorted(ENVS)}")
    if "gate" in data:
        out.extend(_located(m, "gate") for m in _gate("gate", data["gate"]))
    gates = table("gates")
    if gates and not repos:
        bad("", "[gates.<repo>] is for a hub with [repos]; use [gate]", "gates")
    for name, gate in gates.items():
        if repos and name not in repos:
            bad(f"gates.{name}", f"unknown repo '{name}'")
        out.extend(_located(m, f"gates.{name}") for m in _gate(f"gates.{name}", gate))
    if "data" in data:
        out.extend(_located(m, "data") for m in _data(data["data"]))
    from mush import storage
    for where, message in storage.problems(data):
        bad(where, message, where.split(".")[1] if "." in where else "storage")
    from mush import recall
    for where, message in recall.problems(data):
        bad(where, message)
    from mush import pick
    for where, message in pick.problems(data):
        bad(where, message)
    from mush import triggers
    for where, message in triggers.settings_problems(data):
        bad(where, message)
    from mush import goals as goal_files
    for where, message in goal_files.settings_problems(data):
        bad(where, message)
    from mush import tasks as task_files
    for message in task_files.problems(data):
        bad("tasks", message)
    from mush import context as context_pack
    for where, message in context_pack.problems(data):
        bad(where, message)
    sessions = data.get("sessions", {}) if isinstance(data.get("sessions"), dict) else {}
    lines = data.get("napkin", {}).get("max_lines", 1) if isinstance(data.get("napkin"), dict) else 1
    if isinstance(lines, bool) or not isinstance(lines, int) or lines < 1:
        bad("napkin.max_lines", "a whole number, 1 or more")
    note_limits = data.get("notes", {}) if isinstance(data.get("notes"), dict) else {}
    for key, value in note_limits.items():
        if isinstance(value, bool) or not isinstance(value, int) or value < 1:
            bad(f"notes.{key}", "a whole number, 1 or more")
    for key, value in (data.get("style", {}) if isinstance(data.get("style"), dict) else {}).items():
        problem = _style_problem(value) if key in STYLE_SLOTS else None
        if problem:
            bad(f"style.{key}", problem, "", key)
    cleaning = data.get("clean", {}) if isinstance(data.get("clean"), dict) else {}
    if "after_run" in cleaning and cleaning["after_run"] not in ("ask", "yes", "no"):
        bad("clean.after_run", '"ask", "yes" or "no"')
    for key in ("cache_days", "image_days", "steps_days"):
        value = cleaning.get(key, 1)
        if isinstance(value, bool) or not isinstance(value, int) or value < 1:
            bad(f"clean.{key}", "a whole number, 1 or more")
    for key in ("quiet_minutes", "max_chars"):
        if key in sessions and (not isinstance(sessions[key], int) or isinstance(sessions[key], bool)
                                or sessions[key] < 0):
            bad(f"sessions.{key}", "a whole number, 0 or more")
    return out


def _located(message: str, item: str) -> Problem:
    """A problem from `_gate` or `_data`: their messages start with the key path, `gate.check: ...`."""
    where, sep, rest = message.partition(": ")
    if sep and " " not in where and not where.startswith("["):
        return Problem(where, rest, item, where.rpartition(".")[2] if where != item else None)
    return Problem(item, message, item)


def _style_problem(value: Any) -> str | None:
    if not isinstance(value, str) or not value.strip():
        return "\"plain\", \"none\", a path or an https URL"
    if value in ("plain", "none") or value.startswith(("~", "https://")):
        return None
    if value.startswith("http://"):
        return "a URL must start with https://"
    if Path(value).is_absolute() or value.startswith(("/", "\\")):
        return None
    return None if inside(value) else "a relative path must stay inside the folder of the toml file"


def validate_models(models: dict[str, Any]) -> list[Problem]:
    """The problems of model tables that are not in a mush.toml (the shared ones of the person)."""
    out: list[Problem] = []
    _models(models, lambda where, message, *rest: out.append(Problem(where, message)))
    return out


def _models(models: dict[str, Any], bad: Any) -> None:
    for name, model in models.items():
        where = f"models.{name}"
        if name == WINNER:
            bad(where, f"'{WINNER}' is a reserved word (a write agent's model = \"{WINNER}\")", name, "name")
        if DERIVED in name:
            bad(where, f"a model name has no '{DERIVED}'", name, "name")
        if not isinstance(model, dict):
            bad(where, "must be a table", name)
            continue
        for field_, message in entry_problems(model, True):
            bad(f"{where}.{field_}", message, name, field_)
        if "fallback" in model:
            fallback = model["fallback"]
            if not isinstance(fallback, list) or not all(isinstance(e, dict) for e in fallback):
                bad(f"{where}.fallback", "a list of tables, tried in order when this model fails", name, "fallback")
            else:
                for i, entry in enumerate(fallback):
                    for field_, message in entry_problems(entry, False):
                        bad(f"{where}.fallback[{i}].{field_}", message, name, field_, i)
        if "escalate" in model:
            for message in escalate_problems(model):
                bad(f"{where}.escalate", message, name, "escalate")


def _agents(agents: dict[str, Any], models: dict[str, Any], use: list[str], bad: Any) -> None:
    for name, agent in agents.items():
        where = f"agents.{name}"
        if not isinstance(agent, dict):
            bad(where, "must be a table", name)
            continue
        for key in sorted(set(agent) - AGENT_KEYS):
            bad(f"{where}.{key}", AGENT_JOBS_GONE if key == "jobs" else f"unknown key '{key}'", name, key)
        prompt = agent.get("prompt")
        if "prompt" in agent and (not isinstance(prompt, str) or not prompt):
            bad(f"{where}.prompt", "\"builtin:<name>\" or a file path; leave it out for an agent whose nodes set "
                "their type", name, "prompt")
        elif isinstance(prompt, str) and not prompt.startswith("builtin:") and not inside(prompt):
            bad(f"{where}.prompt", "a path inside the folder of the toml file (no '..', no absolute path)", name,
                "prompt")
        if "skills" in agent:
            skills = agent["skills"]
            if not isinstance(skills, list) or not all(isinstance(s, str) for s in skills):
                bad(f"{where}.skills", "a list of skill references: \"name\", \"project:name\" or \"global:path\"",
                    name, "skills")
            else:
                for s in skills:
                    problem = skill_ref_problem(s)
                    if problem:
                        bad(f"{where}.skills", problem, name, "skills")
                    elif s not in use and s not in BUILTIN_SKILLS:
                        bad(f"{where}.skills", f"agent '{name}' uses skill '{s}', which is not in [skills].use",
                            name, "skills")
        if "role" in agent:
            line = agent["role"]
            if not isinstance(line, str) or not line.strip() or "\n" in line.strip() or len(line) > ROLE_LINE_MAX:
                bad(f"{where}.role", f"one line of text (at most {ROLE_LINE_MAX} characters): who the agent is",
                    name, "role")
        if "output" in agent and (not isinstance(agent["output"], str) or not agent["output"]):
            bad(f"{where}.output", "text: the fixed first line of the reply", name, "output")
        if "tools" in agent and agent["tools"] not in TOOLS:
            bad(f"{where}.tools", f"one of {list(TOOLS)}", name, "tools")
        if "style" in agent and agent["style"] not in ("agents", "user"):
            bad(f"{where}.style", "agents or user", name, "style")
        for key, what in (("timeout", "seconds"), ("tool_cap", "tool calls")):
            if key in agent and (type(agent[key]) is not int or agent[key] < 1):
                bad(f"{where}.{key}", f"a positive whole number of {what}", name, key)
        if "model" in agent:
            _agent_model(name, agent, models, bad)
    for planner in PLANNERS:
        for writer in WRITERS:
            one, other = agents.get(planner), agents.get(writer)
            if (isinstance(one, dict) and isinstance(other, dict) and isinstance(one.get("model"), str)
                    and one["model"] == other.get("model") and one["model"] not in (WINNER, AUTO)):  # auto keeps them apart
                bad(f"agents.{writer}.model", f"'{one['model']}' is the model of agent '{planner}'; "
                                              "the writer must be another model", writer, "model")


def _agent_model(name: str, agent: dict[str, Any], models: dict[str, Any], bad: Any) -> None:
    """The default `model` of an agent (plan U5): a model name, a list of names (a pool) or "winner" (write agents)."""
    where, value = f"agents.{name}.model", agent["model"]
    writes = agent.get("tools") == "write"
    if value == WINNER:
        if not writes:
            bad(where, f"\"{WINNER}\" is only for a Read and write agent (tools = \"write\")", name, "model")
        return
    if value == AUTO:
        return
    if not (isinstance(value, str) and value) and not (
            isinstance(value, list) and value and all(isinstance(v, str) and v for v in value)):
        bad(where, "a model name, or a list of model names", name, "model")
        return
    if isinstance(value, list):
        if writes:
            bad(where, "a Read and write agent has one model, or \"winner\"", name, "model")
        if name in ONE_AGENTS:
            bad(where, "this agent takes one model, not a list", name, "model")
    for model in _names(value):
        if model not in models:
            bad(where, f"unknown model '{model}'", name, "model")
            continue
        entry = models[model] if isinstance(models[model], dict) else {}
        if writes and entry.get("cli") not in WRITING_CLIS:
            bad(where, f"a Read and write agent needs a claude or codex model; '{model}' cannot write", name, "model")
        if "api" in entry and name not in TEXT_ONLY_AGENTS:
            bad(where, f"api model '{model}' has no file access; api models may only be for the agents "
                       f"{sorted(TEXT_ONLY_AGENTS)}", name, "model")


def _hook(name: str, hook: Any, repos: dict[str, Any], flows: set[str], bad: Any) -> None:
    """A hook: When (`on`, `match`) -> Does (`run`: a host command, or `flow`: a flow). plans/hooks-ui.md."""
    from mush import triggers
    where = f"hooks.{name}"
    if not NAME.fullmatch(name):
        bad(where, "a name of letters, digits, '-' and '_'", where, "name")
    if not isinstance(hook, dict):
        bad(where, "must be a table", where)
        return
    if "off" in hook and not isinstance(hook["off"], bool):
        bad(f"{where}.off", "off is true or false", where, "off")
    if name in triggers.BUILTIN_HOOKS or name in triggers.OLD_NAMES:  # a built-in hook: mush owns the When and the Does; only `off` is yours
        for key in sorted(set(hook) - {"off"}):
            bad(f"{where}.{key}", f"'{name}' is a built-in hook: only `off` can be set", where, key)
        if hook.get("off") is True and name in triggers.ALWAYS_ON:
            bad(f"{where}.off", f"'{name}' cannot be turned off", where, "off")
        return
    for key in sorted(set(hook) - HOOK_KEYS):
        bad(f"{where}.{key}", f"unknown key '{key}'", where, key)
    run, flow = hook.get("run"), hook.get("flow")
    if run is not None and flow is not None:
        bad(where, "a hook has run (a command) or flow (a flow), not both", where, "flow")
    elif flow is not None:
        if not (isinstance(flow, str) and flow in flows):
            bad(f"{where}.flow", f"flow '{flow}' is not a flow; the flows are {', '.join(sorted(flows))}", where, "flow")
        if "on" not in hook:
            bad(f"{where}.on", "a flow hook needs on: the events that start it", where, "on")
        for key in ("repo", "timeout", "remind_every"):
            if key in hook:
                bad(f"{where}.{key}", f"{key} is only for a command hook (run)", where, key)
    elif not (isinstance(run, str) and run.strip()):
        bad(f"{where}.run", "run is the command to run, e.g. \"ruff format .\"", where, "run")
    elif "\n" in run or "\r" in run:
        bad(f"{where}.run", "run is one line", where, "run")
    if "on" in hook or "match" in hook:
        for message in triggers.problems(hook):
            bad(f"{where}.on" if message.startswith(("on ", "unknown event")) else f"{where}.match", message, where,
                "on" if message.startswith(("on ", "unknown event")) else "match")
        on = hook.get("on") if isinstance(hook.get("on"), list) else []
        if run is not None and {"routine.manual", "routine.timer"} & set(on):
            bad(f"{where}.on", "a routine is a flow hook: set flow, not run", where, "on")
    if "remind_every" in hook:
        value, (low, high) = hook["remind_every"], REMIND_RANGE
        if isinstance(value, bool) or not isinstance(value, int) or not low <= value <= high:
            bad(f"{where}.remind_every", f"remind_every is a whole number of minutes from {low} to {high}", where, "remind_every")
        elif "run.wait" not in (hook.get("on") or []):
            bad(f"{where}.remind_every", "remind_every needs on = [\"run.wait\"]", where, "remind_every")
    if "repo" in hook and not (isinstance(hook["repo"], str) and hook["repo"] in repos):
        bad(f"{where}.repo", f"repo '{hook['repo']}' is not a repo of [repos]", where, "repo")
    if "timeout" in hook:
        value, (low, high) = hook["timeout"], HOOK_TIMEOUT
        if isinstance(value, bool) or not isinstance(value, int) or not low <= value <= high:
            bad(f"{where}.timeout", f"timeout is a whole number of seconds from {low} to {high}", where, "timeout")


def protect_problems(value: Any) -> list[str]:
    """The `protect` list of a repo: paths a writer may not change. One message per problem."""
    if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
        return ["a list of paths (text)"]
    out: list[str] = []
    if len(value) > PROTECT_MAX:
        out.append(f"at most {PROTECT_MAX} paths; found {len(value)}")
    seen: set[str] = set()
    for path in value:
        if not path.strip():
            out.append("a path is empty")
        elif path.startswith(("/", "\\")) or re.match(r"[A-Za-z]:", path):
            out.append(f"'{path}': a path inside the repo, with no leading '/' and no drive letter")
        elif "\\" in path or "\n" in path or "\r" in path:
            out.append(f"'{path}': use '/' between folders; one line")
        elif ".." in path.split("/"):
            out.append(f"'{path}': no '..' in a path")
        elif path in seen:
            out.append(f"'{path}': the path is listed twice")
        seen.add(path)
    return out


def _repo(name: str, repo: Any, repos: dict[str, Any], bad: Any) -> None:
    where = f"repos.{name}"
    if not isinstance(repo, dict):
        bad(where, "must be a table", where)
        return
    for k in sorted(set(repo) - REPO_KEYS):
        bad(f"{where}.{k}", f"unknown key '{k}'", where, k)
    if "url" in repo and not (isinstance(repo["url"], str) and repo["url"].strip()):
        bad(f"{where}.url", "the repo to clone, e.g. \"github.com/acme/api\"", where, "url")
    if "branch" in repo and not (isinstance(repo["branch"], str) and repo["branch"].strip()):
        bad(f"{where}.branch", "the branch that trails start from, e.g. \"develop\"", where, "branch")
    if "extra_checks" in repo and repo["extra_checks"] not in EXTRA_CHECKS:
        bad(f"{where}.extra_checks", f"one of {', '.join(EXTRA_CHECKS)}", where, "extra_checks")
    if "protect" in repo:
        for message in protect_problems(repo["protect"]):
            bad(f"{where}.protect", message, where, "protect")
    after = repo.get("after", [])
    if not isinstance(after, list) or not all(isinstance(a, str) for a in after):
        bad(f"{where}.after", "a list of repo names", where, "after")
        return
    for dep in after:
        if dep == name:
            bad(f"{where}.after", "a repo cannot come after itself", where, "after")
        elif dep not in repos:
            bad(f"{where}.after", f"unknown repo '{dep}'", where, "after")
    # a cycle is reported once, at the smallest name of the cycle
    seen, todo = set(), [d for d in after if d in repos and d != name]
    while todo:
        current = todo.pop()
        if current in seen:
            continue
        seen.add(current)
        spec = repos.get(current)
        todo += [d for d in (spec.get("after", []) if isinstance(spec, dict) and isinstance(spec.get("after"), list)
                             else []) if isinstance(d, str) and d in repos]
    if name in seen and name == min(seen) and all(isinstance(repos.get(s), dict) for s in seen):
        bad(f"{where}.after", f"a cycle through {', '.join(sorted(seen))}; a repo cannot wait for itself", where,
            "after")


# --- the checks that read the disk -------------------------------------------------------------------------
def disk_problems(data: dict[str, Any], root: Path | None) -> list[Problem]:
    from mush.agents import skills as skill_files
    from mush.flows import prompts

    def missing(ref: Any) -> bool:
        """A reference that has the right form but names no folder. With no root, a project skill is not looked up."""
        if not isinstance(ref, str) or skill_ref_problem(ref) or (root is None and ref.startswith("project:")):
            return False
        return skill_files.locate(ref, root) is None

    out: list[Problem] = []
    agents = data.get("agents", {}) if isinstance(data.get("agents"), dict) else {}
    for name, agent in agents.items():
        if not isinstance(agent, dict):
            continue
        prompt = agent.get("prompt")
        if isinstance(prompt, str) and prompt.startswith("builtin:"):
            if not (prompts.ROLES / f"{prompt[8:]}.md").is_file():
                out.append(Problem(f"agents.{name}.prompt", f"no built-in prompt '{prompt}'", name, "prompt"))
        elif isinstance(prompt, str) and inside(prompt) and root is not None:
            if not (root / prompt).is_file():
                out.append(Problem(f"agents.{name}.prompt", f"no prompt file '{prompt}' next to mush.toml", name,
                                   "prompt"))
        for ref in agent.get("skills", []) if isinstance(agent.get("skills"), list) else []:
            if missing(ref):
                out.append(Problem(f"agents.{name}.skills", f"unknown skill '{ref}'", name, "skills"))
    use = data.get("skills", {}).get("use", []) if isinstance(data.get("skills"), dict) else []
    for ref in use if isinstance(use, list) else []:
        if missing(ref):
            out.append(Problem("skills.use", f"unknown skill '{ref}'", "", "use"))
    flows = data.get("flows", {}) if isinstance(data.get("flows"), dict) else {}
    defaults = agent_defaults(agents)
    for name, flow in flows.items():   # the jobs of a step with a project or global skill: `validate` reads no such file
        nodes = flow.get("nodes") if isinstance(flow, dict) else None
        for node in nodes if isinstance(nodes, list) and root is not None else []:
            if isinstance(node, dict) and "agent" in node and graph.job_problems(node, defaults) is None:
                for message in graph.job_problems(node, defaults, root) or []:
                    out.append(Problem(f"flows.{name}", f"node '{node.get('id')}': {message}", name, "jobs"))
    return out


DATA_KEYS = {"path", "budget_gb", "sensitive", "rebuild"}


def _data(value: Any) -> list[str]:
    """[data]: `backup` (a folder outside the workspace) and one table per local data set."""
    if not isinstance(value, dict):
        return ["[data] must be a table"]
    errors = []
    if "backup" in value and not (isinstance(value["backup"], str) and value["backup"].strip()):
        errors.append("data.backup: a folder for `mush data backup`, e.g. \"~/mush-backups\"")
    for name, entry in value.items():
        if name == "backup":
            continue
        if not isinstance(entry, dict):
            errors.append(f"data.{name}: a table with 'path'")
            continue
        errors.extend(f"data.{name}: unknown key '{k}'" for k in sorted(set(entry) - DATA_KEYS))
        path = entry.get("path")
        if not (isinstance(path, str) and path.strip()) or path.startswith(("/", "\\")) or Path(path).is_absolute() \
                or ".." in Path(path).parts:
            errors.append(f"data.{name}.path: a folder inside the workspace, e.g. \".mush/data/{name}\"")
        budget = entry.get("budget_gb")
        if budget is not None and (isinstance(budget, bool) or not isinstance(budget, (int, float)) or budget <= 0):
            errors.append(f"data.{name}.budget_gb: a number above 0")
        if "sensitive" in entry and not isinstance(entry["sensitive"], bool):
            errors.append(f"data.{name}.sensitive: true or false")
        if "rebuild" in entry and not isinstance(entry["rebuild"], str):
            errors.append(f"data.{name}.rebuild: how to make the data again, as text")
    return errors


def _gate(where: str, gate: Any) -> list[str]:
    """One repo's gate: the table itself is a target when it has `check`; each sub-table is one more target,
    named after its platform (plan D14)."""
    if not isinstance(gate, dict):
        return [f"{where} must be a table"]
    errors: list[str] = []
    subs = {k: v for k, v in gate.items() if isinstance(v, dict)}
    top = {k: v for k, v in gate.items() if not isinstance(v, dict)}
    errors.extend(f"{where}: unknown key '{k}'" for k in sorted(set(top) - GATE_KEYS))
    errors.extend(f"{where}.{k}: unknown target; targets are {sorted(TARGETS)}" for k in sorted(set(subs) - TARGETS))
    if top:
        errors.extend(_target(where, top))
        name = top.get("target", "linux")
        if name in subs:
            errors.append(f"{where}: target '{name}' is set twice (the table and [{where}.{name}])")
    elif not set(subs) & TARGETS:
        errors.append(f"{where}: needs 'check' or a target table such as [{where}.linux]")
    for name, sub in subs.items():
        if name in TARGETS:
            errors.extend(f"{where}.{name}: unknown key '{k}'" for k in sorted(set(sub) - (GATE_KEYS - {"target"})))
            errors.extend(_target(f"{where}.{name}", sub))
    return errors


def _target(where: str, gate: dict[str, Any]) -> list[str]:
    errors = []
    env = gate.get("env", "none")
    if "timeout" in gate and (type(gate["timeout"]) is not int or gate["timeout"] < 1):
        errors.append(f"{where}.timeout: a positive whole number of seconds")
    if env not in ENVS:
        errors.append(f"{where}.env: '{env}' is not one of {sorted(ENVS)}")
    if gate.get("target", "linux") not in TARGETS:
        errors.append(f"{where}.target: '{gate.get('target')}' is not one of {sorted(TARGETS)}")
    check = gate.get("check")
    if not (isinstance(check, str) and check.strip()) and not (
            isinstance(check, list) and check and all(isinstance(c, str) and c.strip() for c in check)):
        errors.append(f"{where}.check: a command, or a list of commands that must all pass")
    if env == "docker" and not (isinstance(gate.get("image"), str) and gate["image"]):
        errors.append(f"{where}.image: a docker gate needs an image: a Dockerfile in the repo or a pinned image")
    for key, example in (("image", "gates/api/Dockerfile"), ("services", "gates/api/compose.yml")):
        value = gate.get(key)
        if isinstance(value, str) and value.startswith("hub:"):
            rel = value[4:]
            if not rel or rel.startswith(("/", "\\")) or Path(rel).is_absolute() or ".." in Path(rel).parts:
                errors.append(f"{where}.{key}: \"hub:<path>\" names a file inside the workspace, e.g. "
                              f"\"hub:{example}\"")
    if "image" in gate and env != "docker":
        errors.append(f"{where}.image: only for env = \"docker\"")
    if "services" in gate and env != "docker":
        errors.append(f"{where}.services: only for env = \"docker\"")
    if env == "docker" and gate.get("target", "linux") != "linux":
        errors.append(f"{where}: a docker gate runs Linux containers; its target is linux")
    return errors
