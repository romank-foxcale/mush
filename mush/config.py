"""Load and validate mush.toml. Every problem is reported at once, each with the key it is about."""

from __future__ import annotations

import re
import tomllib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

FILE = "mush.toml"

CLIS = {"claude", "codex", "cursor"}
WRITING_CLIS = {"claude", "codex"}  # Cursor runs read-only (SPEC: Agents)
APIS = {"openai", "anthropic"}
LIST_ROLES = {"propose", "review", "assess", "critique"}
ONE_ROLES = {"judge", "triage", "learn", "note", "planner", "digest"}
TEXT_ONLY_ROLES = {"judge", "triage", "learn", "note", "digest"}  # API agents have no tools (plan D6)
FLOWS = {"plan", "build", "fix", "review"}
ENVS = {"none", "mise", "pixi", "nix", "docker"}
TARGETS = {"linux", "windows", "macos"}
GATE_KEYS = {"env", "image", "check", "services", "target"}
ENGINES = {"docker", "podman"}
VIA_BUILTIN = {"mcp", "api", "paste"}

SECTIONS = {
    "defaults": {"base_url"},
    "agents": None,
    "roles": LIST_ROLES | ONE_ROLES | {"write"},
    "flows": None,
    "repos": None,
    "workspace": {"lead"},
    "mushers": None,
    "areas": None,
    "sources": None,
    "sandbox": {"engine", "install_hosts", "install"},
    "plugins": {"use"},
    "dev": {"env"},
    "gate": None,  # checked by _gate (plan D14)
    "gates": None,
    "data": None,  # checked by _data (the data plugin)
    "sessions": {"quiet_minutes", "max_chars"},
    "napkin": {"max_lines"},
    "notes": {"max_summary_chars", "max_body_bytes"},
    "style": {"file"},
    "clean": {"after_run", "cache_days", "image_days"},
}
AGENT_KEYS = {"cli", "api", "model", "base_url", "key_env", "login", "effort", "fallback", "escalate"}
# the reasoning effort each CLI takes; Cursor puts it in the model name (`grok-4.7-high-fast`)
EFFORTS = {"claude": ("low", "medium", "high", "xhigh", "max"), "codex": ("minimal", "low", "medium", "high", "xhigh", "max")}
FLOW_KEYS = {"council", "agent"}
REPO_KEYS = {"url", "after", "branch", "extra_checks"}
PR_KEYS = {"extra_checks", "max_rounds", "reviewers"}
EXTRA_CHECKS = ("ask", "always", "never")
MUSHER_KEYS = {"github"}
AREA_KEYS = {"repo", "in", "paths", "lead"}


class ConfigError(Exception):
    def __init__(self, path: Path, errors: list[str]):
        self.path, self.errors = path, errors
        super().__init__(f"{path}: {len(errors)} problem(s)\n" + "\n".join(f"- {e}" for e in errors))


@dataclass
class Config:
    path: Path | None
    data: dict[str, Any] = field(default_factory=dict)

    @property
    def root(self) -> Path | None:
        return self.path.parent if self.path else None

    @property
    def agents(self) -> dict[str, dict[str, Any]]:
        return self.data.get("agents", {})

    def base_url(self, agent: str) -> str | None:
        return self.agents[agent].get("base_url") or self.data.get("defaults", {}).get("base_url")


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
    errors = validate(data)
    if errors:
        raise ConfigError(path, errors)
    return Config(path, data)


def _names(value: Any) -> list[str]:
    return [value] if isinstance(value, str) else list(value) if isinstance(value, list) else []


def validate(data: dict[str, Any]) -> list[str]:
    errors: list[str] = []

    def table(key: str) -> dict[str, Any]:
        value = data.get(key, {})
        if not isinstance(value, dict):
            errors.append(f"[{key}] must be a table")
            return {}
        return value

    def keys(where: str, value: Any, allowed: set[str]) -> dict[str, Any]:
        if not isinstance(value, dict):
            errors.append(f"{where} must be a table")
            return {}
        errors.extend(f"{where}: unknown key '{k}'" for k in sorted(set(value) - allowed))
        return value

    for key in sorted(set(data) - set(SECTIONS)):
        errors.append(f"unknown section [{key}]")
    for key, allowed in SECTIONS.items():
        if allowed is not None and key in data:
            keys(f"[{key}]", data[key], allowed)

    agents = table("agents")
    for name, agent in agents.items():
        agent = keys(f"agents.{name}", agent, AGENT_KEYS)
        if not agent:
            continue
        kinds = [k for k in ("cli", "api") if k in agent]
        if len(kinds) != 1:
            errors.append(f"agents.{name}: set exactly one of 'cli' or 'api'")
        elif "cli" in agent and agent["cli"] not in CLIS:
            errors.append(f"agents.{name}.cli: '{agent['cli']}' is not one of {sorted(CLIS)}")
        elif "api" in agent and agent["api"] not in APIS:
            errors.append(f"agents.{name}.api: '{agent['api']}' is not one of {sorted(APIS)}")
        if not isinstance(agent.get("model"), str) or not agent.get("model"):
            errors.append(f"agents.{name}: 'model' is required")
        if "key_env" in agent and not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", str(agent["key_env"])):
            errors.append(f"agents.{name}.key_env: the name of an environment variable, e.g. ZAI_API_KEY")
        if "key_env" in agent and "api" not in agent:
            errors.append(f"agents.{name}: 'key_env' is only for api agents; CLI agents use their own login")
        if "login" in agent and ("cli" not in agent or not isinstance(agent["login"], str) or not agent["login"]):
            errors.append(f"agents.{name}.login: a path to the CLI's login file (\"wsl:~/...\" inside WSL), "
                          "only for cli agents")
        if "effort" in agent:
            levels = EFFORTS.get(agent.get("cli"))
            if levels is None:
                errors.append(f"agents.{name}.effort: only for claude and codex agents; a cursor model has its "
                              "effort in its name")
            elif agent["effort"] not in levels:
                errors.append(f"agents.{name}.effort: '{agent['effort']}' is not one of {list(levels)}")
        fallback = agent.get("fallback", [])
        if not isinstance(fallback, list) or not all(isinstance(f, str) for f in fallback):
            errors.append(f"agents.{name}.fallback: a list of agent names, tried in order when this agent fails")
        else:
            errors.extend(f"agents.{name}.fallback: unknown agent '{f}'" for f in fallback if f not in agents)
            if name in fallback:
                errors.append(f"agents.{name}.fallback: an agent cannot be its own fallback")
        if "escalate" in agent:
            if not isinstance(agent["escalate"], str) or agent["escalate"] not in agents:
                errors.append(f"agents.{name}.escalate: one agent name, the stronger agent for a stuck step")
            elif agent["escalate"] == name:
                errors.append(f"agents.{name}.escalate: an agent cannot escalate to itself")

    def agent_ref(where: str, name: Any) -> None:
        if name not in agents:
            errors.append(f"{where}: unknown agent '{name}'")

    roles = table("roles")
    for role, value in roles.items():
        if role in LIST_ROLES and not isinstance(value, (str, list)):
            errors.append(f"roles.{role}: must be an agent name or a list of agent names")
        if role in ONE_ROLES and not isinstance(value, str):
            errors.append(f"roles.{role}: must be one agent name")
        if role == "write":
            if value != "winner":
                agent_ref("roles.write", value)
                if value in agents and agents[value].get("cli") not in WRITING_CLIS:
                    errors.append(f"roles.write: agent '{value}' cannot write; use a claude or codex agent, or \"winner\"")
            continue
        for name in _names(value):
            agent_ref(f"roles.{role}", name)
            if name in agents and "api" in agents[name] and role not in TEXT_ONLY_ROLES:
                errors.append(f"roles.{role}: api agent '{name}' has no file access; api agents may only be {sorted(TEXT_ONLY_ROLES)}")

    planner = roles.get("planner")
    if isinstance(planner, str) and roles.get("write") == planner:
        errors.append(f"roles.write: '{planner}' is the planner; the writer must be another agent")

    for flow, value in table("flows").items():
        if flow == "pr":  # `mush pr`: extra checks before a PR is ready for review
            value = keys("flows.pr", value, PR_KEYS)
            if "extra_checks" in value and value["extra_checks"] not in EXTRA_CHECKS:
                errors.append(f"flows.pr.extra_checks: one of {', '.join(EXTRA_CHECKS)}")
            rounds = value.get("max_rounds", 1)
            if isinstance(rounds, bool) or not isinstance(rounds, int) or rounds < 1:
                errors.append("flows.pr.max_rounds: a whole number, 1 or more")
            who = value.get("reviewers", [])
            if not isinstance(who, list) or not all(isinstance(w, str) and w for w in who):
                errors.append("flows.pr.reviewers: a list of musher ids or GitHub logins")
            continue
        if flow not in FLOWS:
            errors.append(f"flows.{flow}: unknown flow; flows are {sorted(FLOWS)}")
            continue
        value = keys(f"flows.{flow}", value, FLOW_KEYS | ({"comments"} if flow == "review" else set()))
        if "council" in value and not isinstance(value["council"], bool):
            errors.append(f"flows.{flow}.council: must be true or false")
        if "comments" in value and not (isinstance(value["comments"], str) and value["comments"].strip()):
            errors.append("flows.review.comments: the language of the drafted review comments, e.g. \"Japanese\"")
        if "agent" in value:
            agent_ref(f"flows.{flow}.agent", value["agent"])

    repos = table("repos")
    for name, repo in repos.items():
        repo = keys(f"repos.{name}", repo, REPO_KEYS)
        if "branch" in repo and not (isinstance(repo["branch"], str) and repo["branch"].strip()):
            errors.append(f"repos.{name}.branch: the branch that trails start from, e.g. \"develop\"")
        if "extra_checks" in repo and repo["extra_checks"] not in EXTRA_CHECKS:
            errors.append(f"repos.{name}.extra_checks: one of {', '.join(EXTRA_CHECKS)}")
        for dep in repo.get("after", []):
            if dep not in repos:
                errors.append(f"repos.{name}.after: unknown repo '{dep}'")

    mushers = table("mushers")
    for name, musher in mushers.items():
        keys(f"mushers.{name}", musher, MUSHER_KEYS)

    def musher_ref(where: str, name: Any) -> None:
        if name not in mushers:
            errors.append(f"{where}: unknown musher '{name}'")

    if "lead" in data.get("workspace", {}):
        musher_ref("workspace.lead", data["workspace"]["lead"])

    areas = table("areas")
    for name, area in areas.items():
        area = keys(f"areas.{name}", area, AREA_KEYS)
        if not area:
            continue
        if "repo" in area and "in" in area:
            errors.append(f"areas.{name}: set 'repo' or 'in', not both")
        if not ({"repo", "in", "paths"} & set(area)):
            errors.append(f"areas.{name}: needs 'repo', 'in' or 'paths'")
        if "repo" in area and repos and area["repo"] not in repos:
            errors.append(f"areas.{name}.repo: unknown repo '{area['repo']}'")
        if "in" in area and area["in"] not in areas:
            errors.append(f"areas.{name}.in: unknown area '{area['in']}'")
        if not isinstance(area.get("paths", []), list):
            errors.append(f"areas.{name}.paths: must be a list")
        if "lead" not in area:
            errors.append(f"areas.{name}: 'lead' is required")
        else:
            musher_ref(f"areas.{name}.lead", area["lead"])
    claims: dict[tuple[Any, str], str] = {}
    for name in areas:
        seen, current = set(), name
        while isinstance(areas.get(current), dict) and "in" in areas[current] and current not in seen:
            seen.add(current)
            current = areas[current]["in"]
        if current in seen:
            errors.append(f"areas.{name}: 'in' forms a loop")
        elif isinstance(areas.get(current), dict) and isinstance(areas[name].get("paths", []), list):
            repo = areas[current].get("repo") if repos else None  # the repo part counts only in a hub
            for path in areas[name].get("paths") or [""]:
                claim = (repo, str(path).replace("\\", "/").strip("/"))
                if claim in claims:
                    errors.append(f"areas.{name}: path '{claim[1] or '(whole repo)'}' is already in area "
                                  f"'{claims[claim]}'; one path belongs to one area")
                else:
                    claims[claim] = name

    for name, source in table("sources").items():
        if not isinstance(source, dict):
            errors.append(f"sources.{name} must be a table")
            continue
        via = source.get("via")
        if via is None:
            errors.append(f"sources.{name}: 'via' is required")
        elif via not in VIA_BUILTIN:
            agent_ref(f"sources.{name}.via", via)
            if via in agents and "api" in agents[via]:
                errors.append(f"sources.{name}.via: api agent '{via}' has no connector tools")

    hosts = data.get("sandbox", {}).get("install_hosts", []) if isinstance(data.get("sandbox"), dict) else []
    if not isinstance(hosts, list) or not all(isinstance(h, str) and h and "/" not in h for h in hosts):
        errors.append("sandbox.install_hosts: a list of host names, e.g. [\"pypi.org\", \".npmjs.org\"]")
    install = data.get("sandbox", {}).get("install", {}) if isinstance(data.get("sandbox"), dict) else {}
    if not isinstance(install, dict) or not all(isinstance(k, str) and isinstance(v, str) and v.strip()
                                                for k, v in install.items()):
        errors.append('sandbox.install: a table of manifest file name = command, e.g. { "Cargo.toml" = '
                      '"cargo generate-lockfile" }')
    use = data.get("plugins", {}).get("use", []) if isinstance(data.get("plugins"), dict) else []
    if not isinstance(use, list) or not all(isinstance(u, str) and u for u in use):
        errors.append("plugins.use: a list of plugin names, e.g. [\"stats\", \"learn\", \"threads\"]")
    if data.get("sandbox", {}).get("engine", "docker") not in ENGINES:
        errors.append(f"sandbox.engine: must be one of {sorted(ENGINES)}")
    dev_env = data.get("dev", {}).get("env", "none") if isinstance(data.get("dev"), dict) else "none"
    if dev_env not in ENVS:
        errors.append(f"dev.env: '{dev_env}' is not one of {sorted(ENVS)}")
    if "gate" in data:
        errors.extend(_gate("gate", data["gate"]))
    gates = table("gates")
    if gates and not repos:
        errors.append("[gates.<repo>] is for a hub with [repos]; use [gate]")
    for name, gate in gates.items():
        if repos and name not in repos:
            errors.append(f"gates.{name}: unknown repo '{name}'")
        errors.extend(_gate(f"gates.{name}", gate))
    if "data" in data:
        errors.extend(_data(data["data"]))
    sessions = data.get("sessions", {}) if isinstance(data.get("sessions"), dict) else {}
    lines = data.get("napkin", {}).get("max_lines", 1) if isinstance(data.get("napkin"), dict) else 1
    if isinstance(lines, bool) or not isinstance(lines, int) or lines < 1:
        errors.append("napkin.max_lines: a whole number, 1 or more")
    note_limits = data.get("notes", {}) if isinstance(data.get("notes"), dict) else {}
    for key, value in note_limits.items():
        if isinstance(value, bool) or not isinstance(value, int) or value < 1:
            errors.append(f"notes.{key}: a whole number, 1 or more")
    style = data.get("style", {}) if isinstance(data.get("style"), dict) else {}
    if "file" in style and (not isinstance(style["file"], str) or not style["file"].strip()):
        errors.append("style.file: \"plain\", \"none\", a path or an https URL")
    cleaning = data.get("clean", {}) if isinstance(data.get("clean"), dict) else {}
    if "after_run" in cleaning and cleaning["after_run"] not in ("ask", "yes", "no"):
        errors.append('clean.after_run: "ask", "yes" or "no"')
    for key in ("cache_days", "image_days"):
        value = cleaning.get(key, 1)
        if isinstance(value, bool) or not isinstance(value, int) or value < 1:
            errors.append(f"clean.{key}: a whole number, 1 or more")
    for key in ("quiet_minutes", "max_chars"):
        if key in sessions and (not isinstance(sessions[key], int) or isinstance(sessions[key], bool)
                                or sessions[key] < 0):
            errors.append(f"sessions.{key}: a whole number, 0 or more")
    return errors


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
