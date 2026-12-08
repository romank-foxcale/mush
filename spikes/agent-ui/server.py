"""A local web UI to edit the setup of a mush.toml: models, agents, style and flows (spike).

Run: uv run python spikes/agent-ui/server.py [path/to/mush.toml] [--port 8790]

Python stdlib only. It does not import `mush`: these shapes are new and not yet in mush/config.py.
  [models.<name>]  a model: cli or api, model, effort, escalate, fallback
  [agents.<name>]  a role with a job: model(s), prompt, skills, output, tools, style
  [style]          to_agents and to_user
  [flows.<name>]   nodes and edges of a flow
The file is read with `tomllib` and written by editing its text: an add, an edit or a delete replaces only the
block of the one thing that changed (a rename also changes the lines that name it). Every other byte stays.
"""

from __future__ import annotations

import argparse
import copy
import difflib
import hashlib
import json
import os
import re
import shutil
import sys
import tempfile
import threading
import tomllib
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, unquote, urlparse

HERE = Path(__file__).parent
CATALOG = HERE / "models.toml"
CONNECTIONS = HERE / "connections.toml"
CONDITIONS = HERE / "conditions.toml"
MUSH = (HERE / ".." / ".." / "mush").resolve()
ROLES_DIR = MUSH / "roles"
SKILLS_DIR = ROLES_DIR / "skills"
PLAIN_STYLE = MUSH / "styles" / "plain.md"
BOM = b"\xef\xbb\xbf"
LOCK = threading.Lock()
MAX_TEXT = 200_000

# --- the rules --------------------------------------------------------------------------------------------
CLIS = ("claude", "codex", "cursor")
WRITING_CLIS = {"claude", "codex"}  # same as mush/config.py
APIS = ("anthropic", "openai")
PROVIDERS = {"cli": CLIS, "api": APIS}
ENTRY_KEYS = {"cli", "api", "model", "base_url", "key_env", "login", "effort"}
MODEL_KEYS = ENTRY_KEYS | {"escalate", "fallback"}
KEY_ORDER = ("cli", "api", "model", "base_url", "key_env", "login", "effort", "escalate", "fallback")
AGENT_ORDER = ("model", "prompt", "skills", "output", "tools", "style")
NODE_ORDER = ("id", "start", "on", "board", "list", "repo", "event", "label", "agent", "connect", "access", "read",
              "write", "target", "if", "end", "outcome", "gate", "loop", "x", "y")
NODE_KINDS = ("start", "agent", "if", "end", "connect")
# What starts a run (the `on` key of the start node) and with what input. The window of the Start node is built from this.
LABEL_ADDED = "label added"
TRIGGERS = {
    "manual": {"label": "Manual", "keys": [], "events": [],
               "hint": "You run `mush run <flow> \"<task>\"`; the task text is the input."},
    "trello": {"label": "Trello", "keys": ["board", "list"], "events": [],
               "hint": "A card moved to this list starts a run; the card is the input."},
    "github": {"label": "GitHub", "keys": ["repo", "event", "label"], "events": ["PR opened", "PR comment", LABEL_ADDED],
               "hint": "The PR or the comment is the input."},
}
TRIGGER_KEYS = ("board", "list", "repo", "event", "label")
OUTCOMES = ("done", "failed", "person")
ACCESS = ("read", "write")
WORD_OPS, NUMBER_OPS = ("==", "!="), (">", "<", "==")
WHOLE = re.compile(r"-?\d+")
EDGE_ORDER = ("from", "to", "when")
STYLE_ORDER = ("to_agents", "to_user")
ORDER = {"models": KEY_ORDER, "agents": AGENT_ORDER, "flows": ("nodes", "edges"), "style": STYLE_ORDER}
INLINE_ORDER = {"fallback": KEY_ORDER, "escalate": KEY_ORDER, "nodes": NODE_ORDER, "edges": EDGE_ORDER}
SECTIONS = ("models", "agents", "flows")
SINGLE = {"models": "model", "agents": "agent", "flows": "flow", "style": "style"}
EFFORTS = {"claude": ("low", "medium", "high", "xhigh", "max"),
           "codex": ("minimal", "low", "medium", "high", "xhigh", "max")}
TOOLS = ("read", "write")
NAME = re.compile(r"[A-Za-z0-9_-]+")
ENV_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
KEY_HINT = "the name of an environment variable, e.g. ANTHROPIC_API_KEY; never the key itself"


def _names(value: Any) -> list[Any]:
    return [value] if isinstance(value, str) else list(value) if isinstance(value, list) else []


def _err(where: str, message: str, item: str | None = None, field_: str | None = None,
         fb: int | None = None) -> dict[str, Any]:
    """One problem. `item` is the model, agent or flow it belongs to; `fb` the index of a fallback entry."""
    return {"where": where, "item": item, "field": field_, "fb": fb, "message": message}


# --- paths ------------------------------------------------------------------------------------------------
def inside(base: Path, rel: Any) -> Path | None:
    """The file `rel` inside the folder `base`; None for an absolute path, `..`, `~`, a drive or a URL."""
    if not isinstance(rel, str) or not rel.strip() or ":" in rel or rel[0] in "/\\~":
        return None
    if ".." in rel.replace("\\", "/").split("/") or Path(rel).is_absolute():
        return None
    full = (base / rel).resolve()
    return full if full.is_relative_to(base.resolve()) else None


def read_small(path: Path) -> str | None:
    try:
        return path.read_text("utf-8")[:MAX_TEXT]
    except (OSError, UnicodeDecodeError):
        return None


def context(base: Path) -> dict[str, list[str]]:
    """The built-in prompts and the skill references that an agent can name."""
    prompts = ["builtin:" + p.stem for p in sorted(ROLES_DIR.glob("*.md"))]
    return {"prompts": prompts, "skills": [s["ref"] for s in skill_list(base)]}


# --- skills: mush built-in ("name"), this project ("project:name"), global ("global:path") -----------------
GLOBAL_DEPTH = 3  # ~/.claude/skills/<group>/<id>/<skill>


def global_skills_dir() -> Path:
    return Path(os.environ.get("MUSH_UI_GLOBAL_SKILLS") or Path.home() / ".claude" / "skills")


def skill_description(text: str) -> str:
    """The `description:` line of the front matter (a `>` or `|` block gives its first line)."""
    lines = text.replace("\r\n", "\n").split("\n")
    if not lines or lines[0].strip() != "---":
        return ""
    for i, line in enumerate(lines[1:], 1):
        if line.strip() == "---":
            break
        m = re.match(r"description:\s*(.*)$", line)
        if m:
            value = m[1].strip()
            if value in (">", "|", ">-", "|-"):
                value = next((x.strip() for x in lines[i + 1:] if x.strip()), "")
            return value.strip("\"'")
    return ""


def skill_list(base: Path) -> list[dict[str, str]]:
    """Every skill of the three sources: {name, ref, source, group, description}."""
    out: list[dict[str, str]] = []

    def add(folder: Path, name: str, ref: str, source: str, group: str) -> None:
        out.append({"name": name, "ref": ref, "source": source, "group": group,
                    "description": skill_description(read_small(folder / "SKILL.md") or "")})

    def kids(folder: Path) -> list[Path]:
        try:
            return sorted(p for p in folder.iterdir() if p.is_dir() and not p.name.startswith("."))  # no .trash
        except OSError:
            return []

    for p in kids(SKILLS_DIR):
        add(p, p.name, p.name, "mush", "")
    for p in kids(base / "skills"):
        add(p, p.name, "project:" + p.name, "project", "")
    root = global_skills_dir()
    def walk(folder: Path, rel: list[str]) -> None:
        """A folder with SKILL.md is a skill; else look inside, up to GLOBAL_DEPTH levels
        (synced skills are at synced/<id>/<skill>). The group is the first folder (synced, deprecated)."""
        for p in kids(folder):
            parts = [*rel, p.name]
            if (p / "SKILL.md").is_file():
                add(p, p.name, "global:" + "/".join(parts), "global", parts[0] if len(parts) > 1 else "")
            elif len(parts) < GLOBAL_DEPTH:
                walk(p, parts)

    walk(global_skills_dir(), [])
    return out


def skill_dir(ref: Any, base: Path) -> tuple[Path | None, str]:
    """(folder, source) of a reference; folder is None when the reference is bad or the skill is missing."""
    if not isinstance(ref, str) or not ref:
        return None, ""
    if ref.startswith("project:"):
        source, rel, root = "project", ref[8:], base / "skills"
        ok = NAME.fullmatch(rel) is not None
    elif ref.startswith("global:"):
        source, rel, root = "global", ref[7:], global_skills_dir()
        parts = rel.split("/")
        ok = 1 <= len(parts) <= GLOBAL_DEPTH and all(NAME.fullmatch(p) for p in parts)
    else:
        source, rel, root = "mush", ref, SKILLS_DIR
        ok = NAME.fullmatch(rel) is not None
    folder = root / rel if ok else None
    return (folder if folder and (folder / "SKILL.md").is_file() else None), source


def skill_info(ref: Any, base: Path) -> dict[str, Any] | None:
    folder, source = skill_dir(ref, base)
    if folder is None:
        return None
    files = sorted(p.relative_to(folder).as_posix() for p in folder.rglob("*") if p.is_file())[:200]
    return {"ref": ref, "source": source, "text": read_small(folder / "SKILL.md") or "",
            "files": [f for f in files if f != "SKILL.md"], "editable": source == "project"}


def skill_users(data: dict[str, Any], ref: str) -> list[str]:
    agents = data.get("agents", {}) if isinstance(data.get("agents"), dict) else {}
    return [a for a, v in agents.items() if isinstance(v, dict) and ref in _names(v.get("skills"))]


def skill_reply(status: int, message: str, **extra: Any) -> tuple[int, dict[str, Any]]:
    return status, {"ok": status < 300, "errors": [] if status < 300 else [_err("skill", message)], **extra}


def skill_customize(path: Path, payload: dict[str, Any]) -> tuple[int, dict[str, Any]]:
    """Copy a mush or global skill folder to skills/<name>/ next to the toml; never write anywhere else."""
    base, ref = path.parent, payload.get("ref")
    folder, source = skill_dir(ref, base)
    if folder is None:
        return skill_reply(404, f"no skill '{ref}'")
    if source == "project":
        return skill_reply(422, "this skill is already in this project")
    dest = inside(base, f"skills/{folder.name}")
    if dest is None or not NAME.fullmatch(folder.name):
        return skill_reply(422, "a skill name of letters, digits, '-' and '_'")
    new_ref = "project:" + folder.name
    if dest.exists():
        return skill_reply(409, f"skills/{folder.name} exists already; open it instead", exists=True, ref=new_ref)
    shutil.copytree(folder, dest)
    agent = payload.get("agent")
    if agent:
        with LOCK:
            raw, _, text = read_file(path)
            spec = (parse_text(text).data.get("agents", {}).get(agent) or {})
            skills = _names(spec.get("skills"))
        if ref in skills:
            skills = [new_ref if s == ref else s for s in skills]
            status, body = apply(path, "agents", "edit", agent, {"spec": {**spec, "skills": list(dict.fromkeys(skills))}}, False)
            if status >= 300:
                shutil.rmtree(dest, ignore_errors=True)
                return status, body
    return skill_reply(200, "", ref=new_ref)


def prompt_info(value: str, base: Path) -> dict[str, Any]:
    """The text behind an agent's `prompt`: built-in (read-only) or a file inside the toml folder (editable)."""
    if value.startswith("builtin:"):
        name = value[len("builtin:"):]
        path = ROLES_DIR / f"{name}.md"
        text = read_small(path) if NAME.fullmatch(name) else None
        return {"kind": "builtin", "text": text or "", "editable": False, "exists": text is not None}
    path = inside(base, value)
    if path is None:
        return {"kind": "file", "text": "", "editable": False, "exists": False,
                "error": "a path inside the folder of the toml file"}
    text = read_small(path)
    return {"kind": "file", "text": text or "", "editable": True, "exists": text is not None}


def style_info(value: Any, base: Path) -> dict[str, Any]:
    """What a style slot points to: plain, none, a file (editable only inside the toml folder) or a URL."""
    if not isinstance(value, str) or value in ("", "none"):
        return {"kind": "none", "text": None, "editable": False}
    if value == "plain":
        return {"kind": "plain", "text": read_small(PLAIN_STYLE) or "", "editable": False}
    if value.startswith(("https://", "http://")):
        return {"kind": "url", "text": None, "editable": False}
    if value.startswith("~"):
        text = read_small(Path(value).expanduser())
        return {"kind": "file", "text": text or "", "editable": False, "exists": text is not None}
    path = inside(base, value)
    if path is None:
        text = read_small(Path(value)) if Path(value).is_absolute() else None
        return {"kind": "file", "text": text or "", "editable": False, "exists": text is not None}
    text = read_small(path)
    return {"kind": "file", "text": text or "", "editable": True, "exists": text is not None}


# --- the model catalog (models.toml, edited by hand, read on every request) -------------------------------
def read_catalog(path: Path | None = None) -> tuple[dict[str, dict[str, list[str]]], str | None]:
    path = path or CATALOG
    out: dict[str, dict[str, list[str]]] = {kind: {p: [] for p in provs} for kind, provs in PROVIDERS.items()}
    try:
        data = tomllib.loads(path.read_text("utf-8"))
    except FileNotFoundError:
        return out, f"no {path.name}: the model lists are empty"
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError) as error:
        return out, f"cannot read {path.name}: {error}"
    for kind, provs in PROVIDERS.items():
        table = data.get(kind)
        for provider in provs:
            models = table.get(provider) if isinstance(table, dict) else None
            if isinstance(models, list):
                out[kind][provider] = [m for m in models if isinstance(m, str) and m]
    return out, None


def load_catalog() -> dict[str, dict[str, list[str]]]:
    return read_catalog()[0]


def _texts(value: Any) -> list[str]:
    return [v for v in value if isinstance(v, str) and v] if isinstance(value, list) else []


def read_toml_tables(path: Path, what: str) -> tuple[dict[str, dict[str, Any]], str | None]:
    """The tables of a hand-edited file next to server.py: {name: table}."""
    try:
        data = tomllib.loads(path.read_text("utf-8"))
    except FileNotFoundError:
        return {}, f"no {path.name}: no {what}"
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError) as error:
        return {}, f"cannot read {path.name}: {error}"
    return {k: v for k, v in data.items() if isinstance(v, dict) and NAME.fullmatch(k)}, None


def read_connections(path: Path | None = None) -> tuple[dict[str, dict[str, Any]], str | None]:
    """connections.toml: {service: {label, target, read, write}} (edited by hand, read on every request)."""
    tables, problem = read_toml_tables(path or CONNECTIONS, "connections")
    return {name: {"label": str(t.get("label") or name), "target": str(t.get("target") or ""),
                   "read": _texts(t.get("read")), "write": _texts(t.get("write"))}
            for name, t in tables.items()}, problem


def read_conditions(path: Path | None = None) -> tuple[dict[str, dict[str, Any]], str | None]:
    """conditions.toml: {test: {label, values, number}}: what an If node can test."""
    tables, problem = read_toml_tables(path or CONDITIONS, "conditions")
    return {name: {"label": str(t.get("label") or name), "values": _texts(t.get("values")),
                   "number": t.get("number") is True}
            for name, t in tables.items()}, problem


def condition_problem(text: str, conditions: dict[str, dict[str, Any]]) -> str | None:
    """None when `text` is `<test> <op> <value>` with a known test, a right op and a right value."""
    parts = text.split(None, 2)
    if len(parts) != 3:
        return "the condition is '<test> <op> <value>', for example group == C"
    test, op, value = parts
    cond = conditions.get(test)
    if cond is None:
        return f"'{test}' is not a test of conditions.toml: {sorted(conditions)}"
    if cond["number"]:
        if op not in NUMBER_OPS:
            return f"for '{test}' the op is one of {list(NUMBER_OPS)}"
        return None if WHOLE.fullmatch(value) else f"for '{test}' the value is a whole number"
    if op not in WORD_OPS:
        return f"for '{test}' the op is one of {list(WORD_OPS)}"
    return None if value in cond["values"] else f"for '{test}' the value is one of {cond['values']}"


def kind_of(entry: Any) -> tuple[str | None, str | None]:
    """("cli", "claude") or ("api", "openai"); (None, None) when the entry has no valid single provider."""
    if not isinstance(entry, dict) or ("cli" in entry) == ("api" in entry):
        return None, None
    kind = "cli" if "cli" in entry else "api"
    provider = entry[kind]
    return (kind, provider) if isinstance(provider, str) and provider in PROVIDERS[kind] else (None, None)


def models_for(data: dict[str, Any], catalog: dict[str, dict[str, list[str]]]) -> dict[str, dict[str, list[str]]]:
    """The catalog, plus every model that a model, a fallback entry or an escalate of the file already uses."""
    out = {kind: {p: list(catalog.get(kind, {}).get(p, [])) for p in provs} for kind, provs in PROVIDERS.items()}

    def add(entry: Any) -> None:
        kind, provider = kind_of(entry)
        model = entry.get("model") if kind else None
        if kind and isinstance(model, str) and model and model not in out[kind][provider]:
            out[kind][provider].append(model)

    models = data.get("models", {})
    for entry in (models.values() if isinstance(models, dict) else []):
        add(entry)
        if not isinstance(entry, dict):
            continue
        add(entry.get("escalate"))
        for fb in (entry["fallback"] if isinstance(entry.get("fallback"), list) else []):
            add(fb)
    return out


def model_list(models: dict[str, dict[str, list[str]]]) -> list[dict[str, str]]:
    """One list of every (kind, provider, model). When a CLI model name is listed by more than one provider,
    the first provider keeps the plain name and the others get `model (provider)`. An API entry is always
    `model (<provider> API)`."""
    out: list[dict[str, str]] = []
    seen: set[str] = set()
    for kind, provs in PROVIDERS.items():
        for provider in provs:
            for model in models[kind][provider]:
                if kind == "api":
                    label = f"{model} ({provider} API)"
                else:
                    label = f"{model} ({provider})" if model in seen else model
                    seen.add(model)
                out.append({"kind": kind, "provider": provider, "model": model, "label": label})
    return out


# --- the checks -------------------------------------------------------------------------------------------
def entry_problems(entry: dict[str, Any], top: bool) -> list[tuple[str | None, str]]:
    """(field, message) for a model (top) or a fallback entry. fallback and escalate are checked by the caller."""
    out: list[tuple[str | None, str]] = []
    for key in sorted(set(entry) - (MODEL_KEYS if top else ENTRY_KEYS)):
        out.append((key, f"unknown key '{key}'"))
    kinds = [k for k in ("cli", "api") if k in entry]
    if len(kinds) != 1:
        out.append(("cli" if "api" not in entry else "api", "set exactly one of 'cli' or 'api'"))
    elif "cli" in entry and entry["cli"] not in CLIS:
        out.append(("cli", f"'{entry['cli']}' is not one of {sorted(CLIS)}"))
    elif "api" in entry and entry["api"] not in APIS:
        out.append(("api", f"'{entry['api']}' is not one of {sorted(APIS)}"))
    if not isinstance(entry.get("model"), str) or not entry.get("model"):
        out.append(("model", "'model' is required"))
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
        cli = entry.get("cli")
        levels = EFFORTS.get(cli) if isinstance(cli, str) else None
        if levels is None:
            out.append(("effort", "only for claude and codex models; a cursor model has its effort in its name"))
        elif entry["effort"] not in levels:
            out.append(("effort", f"'{entry['effort']}' is not one of {list(levels)}"))
    return out


def escalate_problems(model: dict[str, Any]) -> list[str]:
    """`escalate` is `{ effort = ".." }` (same model, more effort) or `{ cli|api = "..", model = ".." }` (any model)."""
    esc = model["escalate"]
    shape = ["effort = \"...\" alone, or model = \"...\" with exactly one of cli = \"...\" or api = \"...\""]
    if not isinstance(esc, dict) or set(esc) - {"effort", "model", "cli", "api"}:
        return shape
    if not all(isinstance(v, str) and v for v in esc.values()):
        return ["every value must be text"]
    if "effort" in esc:
        if len(esc) != 1:
            return shape
        cli = model.get("cli")
        levels = EFFORTS.get(cli) if isinstance(cli, str) else None
        if levels is None:
            return ["escalate by effort is only for claude and codex models"]
        if esc["effort"] not in levels:
            return [f"'{esc['effort']}' is not one of {list(levels)}"]
        own = model.get("effort")
        if own in levels and levels.index(esc["effort"]) <= levels.index(own):
            return [f"'{esc['effort']}' is not higher than the model's own effort '{own}'"]
        return []
    if "model" not in esc or len(esc) != 2 or ("cli" in esc) == ("api" in esc):
        return shape
    kind = "cli" if "cli" in esc else "api"
    if esc[kind] not in PROVIDERS[kind]:
        return [f"'{esc[kind]}' is not one of {sorted(PROVIDERS[kind])}"]
    if kind_of(model) == (kind, esc[kind]) and esc["model"] == model.get("model"):
        return ["a model other than the model's own (the same provider and model)"]
    return []


def model_errors(models: dict[str, Any]) -> list[dict[str, Any]]:
    errors: list[dict[str, Any]] = []
    for name, model in models.items():
        where = f"models.{name}"
        if not isinstance(model, dict):
            errors.append(_err(where, "must be a table", name))
            continue
        for field_, message in entry_problems(model, True):
            errors.append(_err(f"{where}.{field_}" if field_ else where, message, name, field_))
        if "fallback" in model:
            fallback = model["fallback"]
            if not isinstance(fallback, list) or not all(isinstance(e, dict) for e in fallback):
                errors.append(_err(f"{where}.fallback", "a list of tables, tried in order when this model fails",
                                   name, "fallback"))
            else:
                for i, entry in enumerate(fallback):
                    for field_, message in entry_problems(entry, False):
                        errors.append(_err(f"{where}.fallback[{i}].{field_}", message, name, field_, i))
        if "escalate" in model:
            for message in escalate_problems(model):
                errors.append(_err(f"{where}.escalate", message, name, "escalate"))
    return errors


def agent_errors(agents: dict[str, Any], models: dict[str, Any], ctx: dict[str, list[str]]) -> list[dict[str, Any]]:
    errors: list[dict[str, Any]] = []
    for name, agent in agents.items():
        where = f"agents.{name}"

        def bad(field_: str, message: str) -> None:
            errors.append(_err(f"{where}.{field_}", message, name, field_))

        if not isinstance(agent, dict):
            errors.append(_err(where, "must be a table", name))
            continue
        for key in sorted(set(agent) - set(AGENT_ORDER)):
            bad(key, f"unknown key '{key}'")
        used = _names(agent.get("model"))
        value = agent.get("model")
        if not used or not all(isinstance(m, str) for m in used) or not isinstance(value, (str, list)):
            bad("model", "a model name, or a list of model names")
        for m in used:
            if isinstance(m, str) and m not in models:
                bad("model", f"unknown model '{m}'")
        prompt = agent.get("prompt")
        if not isinstance(prompt, str) or not prompt:
            bad("prompt", "'prompt' is required: \"builtin:<name>\" or a file path")
        elif prompt.startswith("builtin:"):
            if prompt not in ctx["prompts"]:
                bad("prompt", f"no built-in prompt '{prompt}'")
        elif inside(Path("."), prompt) is None:
            bad("prompt", "a path inside the folder of the toml file (no '..', no absolute path)")
        if "skills" in agent:
            skills = agent["skills"]
            if not isinstance(skills, list) or not all(isinstance(s, str) for s in skills):
                bad("skills", "a list of skill references: \"name\", \"project:name\" or \"global:path\"")
            else:
                for s in skills:
                    if s not in ctx["skills"]:
                        bad("skills", f"unknown skill '{s}'")
        if "output" in agent and (not isinstance(agent["output"], str) or not agent["output"]):
            bad("output", "text: the fixed first line of the reply")
        if "tools" in agent and agent["tools"] not in TOOLS:
            bad("tools", f"one of {list(TOOLS)}")
        if agent.get("tools") == "write":
            for m in used:
                cli = models[m].get("cli") if isinstance(m, str) and isinstance(models.get(m), dict) else None
                if isinstance(m, str) and m in models and cli not in WRITING_CLIS:
                    bad("tools", f"a write agent needs claude or codex models; '{m}' cannot write")
        if "style" in agent and agent["style"] not in ("agents", "user"):
            bad("style", "agents or user")
    return errors


def flow_errors(name: str, flow: dict[str, Any], agents: dict[str, Any],
                connections: dict[str, dict[str, Any]] | None = None,
                conditions: dict[str, dict[str, Any]] | None = None) -> list[dict[str, Any]]:
    connections = read_connections()[0] if connections is None else connections
    conditions = read_conditions()[0] if conditions is None else conditions
    where = f"flows.{name}"
    errors: list[dict[str, Any]] = []

    def bad(message: str, field_: str | None = None) -> None:
        errors.append(_err(where, message, name, field_))

    for key in sorted(set(flow) - {"nodes", "edges"}):
        bad(f"unknown key '{key}'", key)
    nodes, edges = flow.get("nodes"), flow.get("edges", [])
    if not isinstance(nodes, list) or not all(isinstance(n, dict) for n in nodes):
        return errors + [_err(where, "nodes must be a list of tables", name, "nodes")]
    if not isinstance(edges, list) or not all(isinstance(e, dict) for e in edges):
        return errors + [_err(where, "edges must be a list of tables", name, "edges")]
    ids: set[str] = set()
    kinds: dict[str, str] = {}
    for n in nodes:
        nid = n.get("id")
        label = f"node '{nid}'"
        if not isinstance(nid, str) or not NAME.fullmatch(nid):
            bad("a node id is letters, digits, '-' and '_'")
            continue
        if nid in ids:
            bad(f"{label}: the id is used twice")
        ids.add(nid)
        for key in sorted(set(n) - set(NODE_ORDER)):
            bad(f"{label}: unknown key '{key}'")
        kind = [k for k in NODE_KINDS if k in n]
        if len(kind) != 1:
            bad(f"{label}: set exactly one of {', '.join(NODE_KINDS)}")
            continue
        kinds[nid] = kind[0]
        if kind[0] == "agent":
            if not isinstance(n["agent"], str) or n["agent"] not in agents:
                bad(f"{label}: no agent '{n['agent']}'")
        elif kind[0] == "connect":
            connect_problems(n, connections, bad, label)
        elif kind[0] == "if":
            problem = condition_problem(n["if"], conditions) if isinstance(n["if"], str) else "the condition must be text"
            if problem:
                bad(f"{label}: {problem}")
        elif kind[0] in ("end", "start") and n[kind[0]] is not True:
            bad(f"{label}: {kind[0]} must be true")
        if kind[0] == "start":
            trigger_problems(n, bad, label)
        else:
            for key in ("on", *TRIGGER_KEYS):
                if key in n:
                    bad(f"{label}: '{key}' is only for the Start node")
        if kind[0] == "end":
            if "outcome" in n and n["outcome"] not in OUTCOMES:
                bad(f"{label}: outcome is one of {list(OUTCOMES)}")
        elif "outcome" in n:
            bad(f"{label}: 'outcome' is only for an End node")
        if kind[0] != "connect":
            for key in ("access", "read", "write", "target"):
                if key in n:
                    bad(f"{label}: '{key}' is only for a connect node")
        if kind[0] != "agent":
            for key in ("gate", "loop"):
                if key in n:
                    bad(f"{label}: '{key}' is only for an agent node")
        if "gate" in n and not isinstance(n["gate"], bool):
            bad(f"{label}: gate must be true or false")
        if "loop" in n and (isinstance(n["loop"], bool) or not isinstance(n["loop"], int) or not 1 <= n["loop"] <= 100):
            bad(f"{label}: loop must be a whole number from 1 to 100")
        for key in ("x", "y"):
            if key in n and (isinstance(n[key], bool) or not isinstance(n[key], int)):
                bad(f"{label}: {key} must be a whole number")
    incoming: set[str] = set()
    outgoing: dict[str, list[str]] = {}
    whens: dict[str, list[Any]] = {}
    for e in edges:
        for key in sorted(set(e) - set(EDGE_ORDER)):
            bad(f"edge: unknown key '{key}'")
        a, b = e.get("from"), e.get("to")
        if a not in ids or b not in ids:
            bad(f"edge {a} -> {b}: a node does not exist")
            continue
        incoming.add(b)
        outgoing.setdefault(a, []).append(b)
        if "when" in e:
            if kinds.get(a) != "if":
                bad(f"edge {a} -> {b}: 'when' is only for an edge from an if node")
            elif e["when"] not in ("yes", "no"):
                bad(f"edge {a} -> {b}: when is \"yes\" or \"no\"")
        if kinds.get(a) == "if":
            whens.setdefault(a, []).append(e.get("when"))
    for nid, kind in kinds.items():
        if kind == "if" and sorted(map(str, whens.get(nid, []))) != ["no", "yes"]:
            bad(f"node '{nid}': an if node needs exactly one yes edge and one no edge")
    starts = [nid for nid, kind in kinds.items() if kind == "start"]
    if len(starts) != 1:
        bad("the flow needs exactly one Start node; found " + (", ".join(starts) or "none"))
    for nid in starts:
        if nid in incoming:
            bad(f"node '{nid}': the Start node has no incoming edge")
        if len(outgoing.get(nid, [])) != 1:
            bad(f"node '{nid}': the Start node has exactly one outgoing edge")
    for nid, kind in kinds.items():
        if kind != "start" and nid not in incoming:
            bad(f"not connected: {nid}")
    if len(starts) == 1:
        seen, todo = {starts[0]}, [starts[0]]
        while todo:
            for nxt in outgoing.get(todo.pop(), []):
                if nxt not in seen:
                    seen.add(nxt)
                    todo.append(nxt)
        for nid in kinds:
            if nid not in seen and nid in incoming:
                bad(f"node '{nid}': not reachable from Start")
    return errors


def trigger_problems(n: dict[str, Any], bad: Any, label: str) -> None:
    """The trigger of a Start node: `on` is in TRIGGERS; only the keys of that trigger are set and required."""
    on = n.get("on", "manual")
    if not isinstance(on, str) or on not in TRIGGERS:
        bad(f"{label}: on is one of {list(TRIGGERS)}")
        return
    keys = TRIGGERS[on]["keys"]
    for key in TRIGGER_KEYS:
        if key in n and key not in keys:
            bad(f"{label}: '{key}' is not for the {on} trigger")
    for key in keys:
        if key == "label" and n.get("event") != LABEL_ADDED:
            if key in n:
                bad(f"{label}: 'label' is only for the event \"{LABEL_ADDED}\"")
            continue
        if key not in n or not isinstance(n[key], str) or not n[key].strip():
            bad(f"{label}: '{key}' is required for the {on} trigger (text)")
        elif key == "event" and n[key] not in TRIGGERS[on]["events"]:
            bad(f"{label}: event is one of {TRIGGERS[on]['events']}")


def connect_problems(n: dict[str, Any], connections: dict[str, dict[str, Any]], bad: Any, label: str) -> None:
    """A connection node: the service, `access`, the ticked `read` and `write` items, the optional `target`."""
    service = connections.get(n["connect"]) if isinstance(n["connect"], str) else None
    if service is None:
        bad(f"{label}: no connection '{n['connect']}' in connections.toml")
    access = n.get("access")
    if access not in ACCESS:
        bad(f"{label}: access is \"read\" or \"write\"")
    if "target" in n and (not isinstance(n["target"], str) or not n["target"].strip()):
        bad(f"{label}: target is text")
    ticked = 0
    for key in ("read", "write"):
        items = n.get(key, [])
        if not isinstance(items, list) or not all(isinstance(i, str) for i in items):
            bad(f"{label}: {key} is a list of names")
            continue
        ticked += len(items)
        if key == "write" and items and access != "write":
            bad(f"{label}: write items need access = \"write\"")
        if service is not None:
            for item in items:
                if item not in service[key]:
                    bad(f"{label}: '{item}' is not in the {key} list of {n['connect']}: {service[key]}")
    if not ticked:
        bad(f"{label}: tick at least one read or write item")


def style_errors(style: dict[str, Any]) -> list[dict[str, Any]]:
    errors: list[dict[str, Any]] = []
    for key, value in style.items():
        where = f"style.{key}"
        if key not in STYLE_ORDER:
            errors.append(_err(where, f"unknown key '{key}'", "", key))
        elif not isinstance(value, str) or not value.strip():
            errors.append(_err(where, "text: plain, none, a file path or an https URL", "", key))
        elif value in ("plain", "none") or value.startswith(("~", "https://")):
            continue
        elif value.startswith("http://"):
            errors.append(_err(where, "a URL must start with https://", "", key))
        elif Path(value).is_absolute() or value.startswith(("/", "\\")):
            continue
        elif inside(Path("."), value) is None:
            errors.append(_err(where, "a relative path must stay inside the folder of the toml file", "", key))
    return errors


def check(data: dict[str, Any], ctx: dict[str, list[str]] | None = None) -> list[dict[str, Any]]:
    """All rules of the new shapes. One dict per problem."""
    ctx = ctx or context(HERE)
    errors: list[dict[str, Any]] = []
    tables = {}
    for sec in ("models", "agents"):
        tables[sec] = data.get(sec, {})
        if not isinstance(tables[sec], dict):
            return [_err(sec, f"[{sec}] must be a table")]
    errors += model_errors(tables["models"])
    errors += agent_errors(tables["agents"], tables["models"], ctx)
    flows = data.get("flows", {})
    for name, flow in (flows.items() if isinstance(flows, dict) else []):
        if isinstance(flow, dict) and "nodes" in flow:
            errors += flow_errors(name, flow, tables["agents"])
    if isinstance(data.get("style"), dict):
        errors += style_errors(data["style"])
    return errors


def used_by(data: dict[str, Any], sec: str, name: str) -> dict[str, list[str]]:
    """The things that name a model (agents) or an agent (flows)."""
    agents = data.get("agents", {}) if isinstance(data.get("agents"), dict) else {}
    flows = data.get("flows", {}) if isinstance(data.get("flows"), dict) else {}
    if sec == "models":
        return {"agents": [a for a, v in agents.items() if isinstance(v, dict) and name in _names(v.get("model"))]}
    if sec == "agents":
        return {"flows": [f for f, v in flows.items() if isinstance(v, dict) and any(
            isinstance(n, dict) and n.get("agent") == name for n in (v["nodes"] if isinstance(v.get("nodes"), list) else []))]}
    return {}


# --- the text of the file ---------------------------------------------------------------------------------
HEADER = re.compile(r"^[ \t]*\[{1,2}[ \t]*([^\[\]\"']+?)[ \t]*\]{1,2}[ \t]*(?:#.*)?$")
BLOCK_HEADER = re.compile(r"^\[(?P<sec>models|agents|flows)\.(?P<name>[A-Za-z0-9_-]+)\](?P<tail>[ \t]*(?:#.*)?)$")
STYLE_HEADER = re.compile(r"^\[style\](?P<tail>[ \t]*(?:#.*)?)$")


def split_lines(text: str) -> list[str]:
    """Lines with their line endings (a line ending is `\\n` or `\\r\\n`)."""
    return re.findall(r"[^\n]*\n|[^\n]+", text)


def eol_of(line: str) -> str:
    return "\r\n" if line.endswith("\r\n") else "\n" if line.endswith("\n") else ""


def split_comment(line: str) -> tuple[str, str]:
    """(code, comment): the comment starts at the first `#` that is outside a string."""
    quote, i = None, 0
    while i < len(line):
        c = line[i]
        if quote:
            if quote == '"' and c == "\\":
                i += 2
                continue
            if c == quote:
                quote = None
        elif c in "\"'":
            quote = c
        elif c == "#":
            return line[:i], line[i:]
        i += 1
    return line, ""


@dataclass
class Block:
    name: str
    start: int  # the header line
    end: int  # the line after the block (the blank lines before the next table are not in it)
    tail: str  # what follows `]` on the header line: the spaces and the comment
    comment: str  # the comment without its `#`
    eol: str


@dataclass
class Parsed:
    lines: list[str]
    data: dict[str, Any] = field(default_factory=dict)
    blocks: dict[str, dict[str, Block]] = field(default_factory=lambda: {s: {} for s in (*SECTIONS, "style")})
    problem: str | None = None


def headers(lines: list[str]) -> list[tuple[str, int]]:
    return [(re.sub(r"\s+", "", m.group(1)), i) for i, line in enumerate(lines)
            if (m := HEADER.match(line.rstrip("\r\n")))]


def section(lines: list[str], name: str) -> tuple[int, int] | None:
    """(header line, line after the section) of `[name]`."""
    found = headers(lines)
    for n, (title, i) in enumerate(found):
        if title == name:
            return i, found[n + 1][1] if n + 1 < len(found) else len(lines)
    return None


def comment_text(raw: Any) -> str:
    return re.sub(r"\s+", " ", raw).strip() if isinstance(raw, str) else ""


def parse_text(text: str) -> Parsed:
    lines = split_lines(text)
    parsed = Parsed(lines)
    try:
        parsed.data = tomllib.loads(text)
    except tomllib.TOMLDecodeError as error:
        parsed.problem = f"not valid TOML: {error}"
        return parsed
    found = headers(lines)
    for n, (title, i) in enumerate(found):
        sec = title.split(".")[0]
        if title in ("models", "agents", "roles"):
            parsed.problem = f"old [{title}] shape; convert it"
            return parsed
        if title == "style":
            m, name = STYLE_HEADER.match(lines[i].rstrip("\r\n")), ""
        elif sec in SECTIONS and "." in title:
            m = BLOCK_HEADER.match(lines[i].rstrip("\r\n"))
            name = m["name"] if m else ""
        else:
            continue
        if not m:
            parsed.problem = f"line {i + 1}: the header must be `[{sec}.<name>]`; this spike edits only that layout"
            return parsed
        sec = "style" if title == "style" else m["sec"]
        end = found[n + 1][1] if n + 1 < len(found) else len(lines)
        while end - 1 > i and (not lines[end - 1].strip() or lines[end - 1].lstrip().startswith("#")):
            end -= 1  # blank lines and comments before the next table do not belong to this block
        parsed.blocks[sec][name] = Block(name, i, end, m["tail"], comment_text(m["tail"].strip().lstrip("#")),
                                         eol_of(lines[i]))
    data = parsed.data
    for sec in ("models", "agents"):
        got = data.get(sec)
        if got is not None and not isinstance(got, dict) or set(got or {}) != set(parsed.blocks[sec]):
            parsed.problem = f"the {sec} are not all `[{sec}.<name>]` tables; this spike edits only that layout"
            return parsed
    flows = data.get("flows")
    for name, value in (flows.items() if isinstance(flows, dict) else []):
        if isinstance(value, dict) and "nodes" in value and name not in parsed.blocks["flows"]:
            parsed.problem = f"flow '{name}' is not a `[flows.{name}]` table; this spike edits only that layout"
            return parsed
    if "style" in data and "" not in parsed.blocks["style"]:
        parsed.problem = "[style] must be a `[style]` table; this spike edits only that layout"
    return parsed


def header_column(parsed: Parsed, sec: str) -> int:
    """The column of the comment on the last header of this section that has one; 0 when none has one."""
    for block in sorted(parsed.blocks[sec].values(), key=lambda b: b.start, reverse=True):
        if block.comment:
            return len(head_of(sec, block.name)) + len(block.tail) - len(block.tail.lstrip())
    return 0


def head_of(sec: str, name: str) -> str:
    return "[style]" if sec == "style" else f"[{sec}.{name}]"


def value_text(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False)


def render_inline(spec: dict[str, Any], order: tuple[str, ...]) -> str:
    parts = [f"{k} = {value_text(spec[k])}" for k in (*order, *[k for k in spec if k not in order]) if k in spec]
    return "{ " + ", ".join(parts) + " }" if parts else "{}"


def with_comment(code: str, comment: tuple[int, str] | None) -> str:
    """Put a kept comment back at its old column, or 3 spaces after the code when the code is longer now."""
    if not comment:
        return code
    column, text = comment
    return code + (" " * (column - len(code)) if len(code) < column else "   ") + text


def entry_key(code: str) -> str | None:
    """A list entry line (`  { ... },`) as a stable key, so its comment follows the entry."""
    try:
        return json.dumps(tomllib.loads("x = " + code.strip().rstrip(","))["x"], sort_keys=True)
    except (tomllib.TOMLDecodeError, KeyError):
        return None


def old_comments(body: list[str]) -> dict[str, tuple[list[str], tuple[int, str] | None]]:
    """The comments of a block's old key lines: per key (and per list entry), the full-line comments above it
    and the trailing comment with its column. An edit puts them back."""
    found: dict[str, tuple[list[str], tuple[int, str] | None]] = {}
    above: list[str] = []
    in_list: str | None = None
    for line in body:
        code, comment = split_comment(line.rstrip("\r\n"))
        trailing = (len(code), comment) if comment and code.strip() else None
        if not code.strip():
            if comment:
                above.append(line.rstrip("\r\n"))
            continue
        if in_list and code.strip().startswith("]"):
            key, in_list = in_list + "]", None
        elif in_list:
            key = "entry:" + (entry_key(code) or code.strip())
        else:
            m = re.match(r"\s*([A-Za-z_][A-Za-z0-9_-]*)\s*=", code)
            if not m:
                continue
            key = m[1]
            in_list = key if code.rstrip().endswith("[") else None
        found[key] = (above, trailing)
        above = []
    return found


def render_body(order: tuple[str, ...], spec: dict[str, Any], eol: str, old: list[str] | None = None) -> list[str]:
    """The key lines of a block: the `=` aligned, a list of tables one entry per line.
    With `old` (the block's old key lines), each comment stays with its key or list entry."""
    kept = old_comments(old or [])
    out: list[str] = []

    def emit(key: str, code: str) -> None:
        above, trailing = kept.get(key, ([], None))
        out.extend(c + eol for c in above)
        out.append(with_comment(code, trailing) + eol)

    keys = [k for k in order if k in spec]
    width = max((len(k) for k in keys), default=0)
    for key in keys:
        head, value = key + " " * (width - len(key)) + " = ", spec[key]
        if isinstance(value, list) and value and all(isinstance(e, dict) for e in value):
            emit(key, f"{head}[")
            for entry in value:
                emit("entry:" + json.dumps(entry, sort_keys=True), f"  {render_inline(entry, INLINE_ORDER[key])},")
            emit(key + "]", "]")
        elif isinstance(value, dict):
            emit(key, f"{head}{render_inline(value, INLINE_ORDER.get(key, KEY_ORDER))}")
        else:
            emit(key, f"{head}{value_text(value)}")
    return out


# --- the form payloads ------------------------------------------------------------------------------------
def clean_entry(raw: Any, top: bool, where: str = "spec", fb: int | None = None) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """A model or a fallback entry as typed in the form: blank values are left out; unknown keys and wrong
    types are errors."""
    spec: dict[str, Any] = {}
    errors: list[dict[str, Any]] = []
    if not isinstance(raw, dict):
        return spec, [_err(where, "must be an object", None, None, fb)]
    for key, value in raw.items():
        at = f"{where}.{key}"
        if key not in (MODEL_KEYS if top else ENTRY_KEYS):
            errors.append(_err(at, f"unknown key '{key}'", None, key, fb))
        elif key == "fallback":
            if value in (None, []):
                continue
            if not isinstance(value, list):
                errors.append(_err(at, "a list of tables", None, key, fb))
                continue
            items = []
            for i, item in enumerate(value):
                entry, found = clean_entry(item, False, f"{at}[{i}]", i)
                items.append(entry)
                errors += found
            if items:
                spec[key] = items
        elif key == "escalate":
            if value in (None, {}):
                continue
            if not isinstance(value, dict) or not all(v is None or isinstance(v, str) for v in value.values()):
                errors.append(_err(at, "a table of text values", None, key, fb))
                continue
            esc = {k: v.strip() for k, v in value.items() if isinstance(v, str) and v.strip()}
            if esc:
                spec[key] = esc
        elif value is None or (isinstance(value, str) and not value.strip()):
            continue
        elif not isinstance(value, str):
            errors.append(_err(at, "must be text", None, key, fb))
        else:
            spec[key] = value.strip()
    return spec, errors


def clean_agent(raw: Any) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    spec: dict[str, Any] = {}
    errors: list[dict[str, Any]] = []
    if not isinstance(raw, dict):
        return spec, [_err("spec", "must be an object")]
    for key, value in raw.items():
        if key not in AGENT_ORDER:
            errors.append(_err(f"spec.{key}", f"unknown key '{key}'", None, key))
        elif key in ("model", "skills"):
            if isinstance(value, str):
                value = [value]
            if value is None:
                continue
            if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
                errors.append(_err(f"spec.{key}", "a list of names", None, key))
                continue
            names = [v.strip() for v in value if v.strip()]
            if names:
                spec[key] = names[0] if key == "model" and len(names) == 1 else names
        elif value is None or (isinstance(value, str) and not value.strip()):
            continue
        elif not isinstance(value, str):
            errors.append(_err(f"spec.{key}", "must be text", None, key))
        else:
            spec[key] = value.strip()
    return spec, errors


def clean_flow(raw: Any) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    spec: dict[str, Any] = {}
    errors: list[dict[str, Any]] = []
    if not isinstance(raw, dict):
        return spec, [_err("spec", "must be an object")]
    for key in ("nodes", "edges"):
        items = raw.get(key, [])
        if not isinstance(items, list) or not all(isinstance(i, dict) for i in items):
            errors.append(_err(f"spec.{key}", "a list of objects", None, key))
            continue
        order = NODE_ORDER if key == "nodes" else EDGE_ORDER
        spec[key] = []
        for item in items:
            for k in sorted(set(item) - set(order)):
                errors.append(_err(f"spec.{key}", f"unknown key '{k}'", None, key))
            spec[key].append({k: item[k] for k in order if k in item and item[k] is not None and item[k] != ""
                              and item[k] is not False})  # x = 0 stays: `0 in (False,)` is true
    for key in sorted(set(raw) - {"nodes", "edges"}):
        errors.append(_err(f"spec.{key}", f"unknown key '{key}'", None, key))
    return spec, errors


def clean_style(raw: Any) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    spec: dict[str, Any] = {}
    errors: list[dict[str, Any]] = []
    if not isinstance(raw, dict):
        return spec, [_err("spec", "must be an object")]
    for key, value in raw.items():
        if key not in STYLE_ORDER:
            errors.append(_err(f"spec.{key}", f"unknown key '{key}'", "", key))
        elif isinstance(value, str) and value.strip():
            spec[key] = value.strip()
        elif value not in (None, ""):
            errors.append(_err(f"spec.{key}", "must be text", "", key))
    return spec, errors


CLEAN = {"models": lambda raw: clean_entry(raw, True), "agents": clean_agent, "flows": clean_flow, "style": clean_style}
ALLOWED = {"models": MODEL_KEYS, "agents": set(AGENT_ORDER), "flows": {"nodes", "edges"}, "style": set(STYLE_ORDER)}


def rename_ref(value: Any, old: str, new: str) -> Any:
    if value == old:
        return new
    return [new if v == old else v for v in value] if isinstance(value, list) else value


def retarget(lines: list[str], block: Block, fix: Any) -> None:
    """Change the code part of the lines of a block with `fix`; comments and line endings stay."""
    for i in range(block.start + 1, block.end):
        code, comment = split_comment(lines[i].rstrip("\r\n"))
        lines[i] = fix(code) + comment + eol_of(lines[i])


# --- one edit ---------------------------------------------------------------------------------------------
@dataclass
class Result:
    ok: bool
    status: int = 200
    errors: list[dict[str, Any]] = field(default_factory=list)
    text: str | None = None
    used_by: dict[str, list[str]] | None = None
    target: str | None = None  # the name that was added or edited ("" for style)
    writes: list[tuple[Path, str]] = field(default_factory=list)  # prompt and style files to write


def refuse(status: int, *errors: dict[str, Any], text: str | None = None, users: dict | None = None,
           target: str | None = None) -> Result:
    return Result(False, status, list(errors), text, users, target)


def get_items(data: dict[str, Any], sec: str) -> dict[str, Any]:
    if sec == "style":
        return {"": data["style"]} if isinstance(data.get("style"), dict) else {}
    return data[sec] if isinstance(data.get(sec), dict) else {}


def plan_files(sec: str, spec: dict[str, Any], payload: dict[str, Any], base: Path) -> tuple[list[tuple[Path, str]], list[dict[str, Any]]]:
    """The prompt file of an agent, or the style files, that the save also writes. Only inside the toml folder."""
    files = payload.get("files") or {}
    own = {spec.get("prompt")} if sec == "agents" else {spec.get(k) for k in STYLE_ORDER} if sec == "style" else set()
    writes: list[tuple[Path, str]] = []
    errors: list[dict[str, Any]] = []
    for rel, content in (files.items() if isinstance(files, dict) else []):
        path = inside(base, rel)
        if rel not in own or not isinstance(content, str):
            errors.append(_err(f"files.{rel}", "not a file of this item"))
        elif path is None or path.is_relative_to(ROLES_DIR):
            errors.append(_err(f"files.{rel}", "a file inside the folder of the toml file only (no '..', no absolute path)"))
        else:
            writes.append((path, content.replace("\r\n", "\n")))
    return writes, errors


def run_op(text: str, sec: str, op: str, name: str | None, payload: dict[str, Any], base: Path = HERE) -> Result:
    """Apply add / edit / delete to the text. Nothing is written here; the result holds the new text."""
    parsed = parse_text(text)
    if parsed.problem:
        return refuse(422, _err("file", parsed.problem))
    data, blocks, lines = parsed.data, parsed.blocks[sec], list(parsed.lines)
    items = get_items(data, sec)
    if sec == "style":
        op, name = ("edit" if "" in blocks else "add"), ""
    if op in ("edit", "delete") and (name not in blocks or (sec == "flows" and "nodes" not in items.get(name, {}))):
        return refuse(404, _err(sec, f"no {SINGLE[sec]} '{name}'"))
    expected = copy.deepcopy(data)
    target: str | None = None
    writes: list[tuple[Path, str]] = []

    if op == "delete":
        users = used_by(data, sec, name)
        if any(users.values()):
            return refuse(409, _err(f"{sec}.{name}", "cannot delete: " + describe_users(users), name), users=users)
        block = blocks[name]
        start, end = block.start, block.end
        if end < len(lines) and not lines[end].strip():
            end += 1  # the blank line that followed the block goes with it
        elif end == len(lines) and start > 0 and not lines[start - 1].strip():
            start -= 1  # the last block of the file: the blank line before it goes with it
        del lines[start:end]
        del expected[sec][name]
    else:
        spec, errors = CLEAN[sec](payload.get("spec"))
        comment = comment_text(payload.get("comment"))
        if sec == "style":
            target = ""
        else:
            target = name if op == "add" else (payload.get("new_name") or name)
            target = target.strip() if isinstance(target, str) else ""
            if not NAME.fullmatch(target):
                errors.append(_err("name", "a name of letters, digits, '-' and '_'", target, "name"))
            elif target in items and (op == "add" or target != name):
                errors.append(_err(f"{sec}.{target}", f"a {SINGLE[sec]} named '{target}' exists", target, "name"))
        if op == "edit" and set(items[name]) - ALLOWED[sec]:
            extra = sorted(set(items[name]) - ALLOWED[sec])
            errors.append(_err(head_of(sec, name), f"has keys this page does not edit ({', '.join(extra)}); "
                                                   "nothing written", target))
        writes, file_errors = plan_files(sec, spec, payload, base)
        errors += file_errors
        for e in errors:
            e["item"] = e["item"] if e["item"] is not None else target
        if errors:
            return refuse(422, *errors, target=target)
        if op == "add":
            put_new(lines, parsed, sec, target, spec, comment)
            expected.setdefault(sec, {})
            if sec == "style":
                expected["style"] = spec
            else:
                expected[sec][target] = spec
        else:
            old = blocks[name]
            if sec == "style":
                comment = old.comment
            header = head_of(sec, target)
            if comment == old.comment and target == name:
                tail = old.tail
            else:  # keep the comment's old column when there is one
                column = len(head_of(sec, name)) + len(old.tail) - len(old.tail.lstrip()) if old.comment else len(header) + 1
                tail = with_comment(header, (column, f"# {comment}"))[len(header):] if comment else ""
            old_body = lines[old.start + 1:old.end]
            body = old_body if spec == items[name] else render_body(ORDER[sec], spec, old.eol, old_body)
            block_lines = [f"{header}{tail}{old.eol}", *body]
            if old.end == len(lines) and not lines[-1].endswith("\n"):
                block_lines[-1] = block_lines[-1].rstrip("\r\n")
            if sec == "style":
                expected["style"] = spec
            else:
                expected[sec] = {(target if k == name else k): (spec if k == name else v) for k, v in expected[sec].items()}
            if target != name:
                rename_everywhere(lines, parsed, expected, sec, name, target)
            lines[old.start:old.end] = block_lines

    new_text = "".join(lines)
    try:
        after = tomllib.loads(new_text)
    except tomllib.TOMLDecodeError as error:
        return refuse(422, _err("file", f"the edit would make the file invalid: {error}"), text=new_text, target=target)
    ctx = context(base)
    seen = {(e["where"], e["message"]) for e in check(data, ctx)}
    errors = [e for e in check(after, ctx) if (e["where"], e["message"]) not in seen]
    if errors:
        return refuse(422, *errors, text=new_text, target=target)
    if after != expected:  # a text edit that changed more than it should: never write it
        return refuse(500, _err("file", "internal error: the edit would change more than the one item; nothing written"),
                      text=new_text, target=target)
    return Result(True, 200, [], new_text, target=target, writes=writes)


def rename_everywhere(lines: list[str], parsed: Parsed, expected: dict[str, Any], sec: str, old: str, new: str) -> None:
    """A model rename changes `model` of the agents that name it; an agent rename changes `agent` of flow nodes.
    Only those lines change (the line count stays the same)."""
    data = parsed.data
    if sec == "models":
        for agent in used_by(data, "models", old)["agents"]:
            retarget(lines, parsed.blocks["agents"][agent],
                     lambda code: code.replace(json.dumps(old), json.dumps(new)) if re.match(r"\s*model\s*=", code) else code)
            expected["agents"][agent]["model"] = rename_ref(expected["agents"][agent]["model"], old, new)
    elif sec == "agents":
        pattern = re.compile(r"(\bagent\s*=\s*)" + re.escape(json.dumps(old)))
        for flow in used_by(data, "agents", old)["flows"]:
            retarget(lines, parsed.blocks["flows"][flow], lambda code: pattern.sub(lambda m: m[1] + json.dumps(new), code))
            for node in expected["flows"][flow]["nodes"]:
                if node.get("agent") == old:
                    node["agent"] = new


def put_new(lines: list[str], parsed: Parsed, sec: str, name: str, spec: dict[str, Any], comment: str) -> None:
    """Insert a new block after the last block of the section, or before [repos] when there is none."""
    blocks = parsed.blocks[sec]
    last = max(blocks.values(), key=lambda b: b.start) if blocks else None
    eol = last.eol if last else eol_of(lines[0]) if lines else ""
    eol = eol or "\n"
    header = head_of(sec, name)
    pad = max(header_column(parsed, sec) - len(header), 1) if comment else 1
    block_lines = [header + (" " * pad + f"# {comment}" if comment else "") + eol, *render_body(ORDER[sec], spec, eol)]
    if last:
        if not lines[last.end - 1].endswith("\n"):  # the file ends here without a line ending
            lines[last.end - 1] += eol
            block_lines[-1] = block_lines[-1].removesuffix(eol)
        lines[last.end:last.end] = [eol, *block_lines]
        return
    repos = section(lines, "repos")
    if repos:
        at = repos[0]
        lead = [eol] if at > 0 and lines[at - 1].strip() else []
        lines[at:at] = [*lead, *block_lines, eol]
        return
    if lines and not lines[-1].endswith("\n"):
        lines[-1] += eol
    lines += ([eol] if lines else []) + block_lines


def describe_users(users: dict[str, list[str]]) -> str:
    return "; ".join(f"{k}: {', '.join(v)}" for k, v in users.items() if v)


# --- the file ---------------------------------------------------------------------------------------------
def read_file(path: Path) -> tuple[bytes, bool, str]:
    raw = path.read_bytes()
    bom = raw.startswith(BOM)
    return raw, bom, (raw[len(BOM):] if bom else raw).decode("utf-8")


def atomic_write(path: Path, content: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=path.name + ".", suffix=".tmp")
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(content)
            handle.flush()
            os.fsync(handle.fileno())
        if path.exists():
            shutil.copymode(path, tmp)
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise


def save(path: Path, old_raw: bytes, bom: bool, text: str) -> None:
    """Write the new text; keep the previous version in `<file>.bak`."""
    new = (BOM if bom else b"") + text.encode("utf-8")
    if new == old_raw:
        return
    atomic_write(path.with_name(path.name + ".bak"), old_raw)
    atomic_write(path, new)


def unix(text: str) -> str:
    return text.replace("\r\n", "\n")


def sec_text(text: str, sec: str) -> str:
    """All the blocks of a section as saved, from the first header to the end of the last block."""
    parsed = parse_text(text)
    blocks = parsed.blocks[sec]
    if parsed.problem or not blocks:
        return ""
    first, last = min(b.start for b in blocks.values()), max(b.end for b in blocks.values())
    return unix("".join(parsed.lines[first:last])).rstrip("\n") + "\n"


def block_text(text: str, sec: str, name: str | None) -> str:
    parsed = parse_text(text)
    block = parsed.blocks[sec].get(name if name is not None else "")
    if parsed.problem or block is None:
        return ""
    return unix("".join(parsed.lines[block.start:block.end])).rstrip("\n") + "\n"


def changed_lines(old: str, new: str) -> list[int]:
    """The indexes of the lines of `new` that are not in `old` (new or changed)."""
    a, b = old.split("\n"), new.split("\n")
    out: list[int] = []
    for tag, _, _, j1, j2 in difflib.SequenceMatcher(None, a, b, autojunk=False).get_opcodes():
        if tag in ("replace", "insert"):
            out.extend(range(j1, j2))
    return out


def file_diff(old: str, new: str) -> str:
    return "".join(difflib.unified_diff(unix(old).splitlines(True), unix(new).splitlines(True), "current", "new", n=0))


def digest(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()[:16]


def project(path: Path) -> str:
    """The project name: the hub folder without `_mush` (di_mush/mush.toml -> di), or the file name (mock_mush.toml -> mock)."""
    name = path.parent.name if path.name == "mush.toml" else path.stem
    return name.removesuffix("_mush") or name


def state(path: Path) -> dict[str, Any]:
    raw, _, text = read_file(path)
    parsed = parse_text(text)
    catalog, catalog_problem = read_catalog()
    ctx = context(path.parent)
    out: dict[str, Any] = {"path": str(path), "project": project(path), "base": digest(raw), "problem": parsed.problem,
                           "errors": [] if parsed.problem else check(parsed.data, ctx),
                           "models": [], "agents": [], "flows": [], "style": {"values": {}, "info": {}, "comment": ""},
                           "saved": {s: sec_text(text, s) for s in (*SECTIONS, "style")},
                           "prompts": ctx["prompts"], "skills": ctx["skills"], "catalog_problem": catalog_problem,
                           "connections": read_connections()[0], "conditions": read_conditions()[0],
                           "triggers": TRIGGERS}
    out["skill_items"] = skill_list(path.parent)
    if not parsed.problem:
        for sec in ("models", "agents"):
            for name, block in parsed.blocks[sec].items():
                out[sec].append({"name": name, "spec": parsed.data[sec][name], "comment": block.comment,
                                 "line": block.start + 1})
        for name, block in parsed.blocks["flows"].items():
            flow = parsed.data["flows"][name]
            if "nodes" in flow:
                out["flows"].append({"name": name, "spec": flow, "comment": block.comment, "line": block.start + 1})
        values = parsed.data.get("style", {})
        out["style"] = {"values": values, "comment": "",
                        "info": {k: style_info(values.get(k), path.parent) for k in STYLE_ORDER}}
    out["options"] = {"providers": {k: list(v) for k, v in PROVIDERS.items()},
                      "efforts": {k: list(v) for k, v in EFFORTS.items()},
                      "models": models_for(parsed.data, catalog),
                      "model_list": model_list(models_for(parsed.data, catalog)),
                      "key_hint": KEY_HINT, "tools": list(TOOLS)}
    return out


def apply(path: Path, sec: str, op: str, name: str | None, payload: dict[str, Any], dry: bool) -> tuple[int, dict[str, Any]]:
    with LOCK:
        raw, bom, text = read_file(path)
        base = payload.get("base")
        if base and base != digest(raw):
            return 409, {"ok": False, "errors": [_err("file", "the file changed on disk; reload the page")]}
        result = run_op(text, sec, op, name, payload, path.parent)
        body: dict[str, Any] = {"ok": result.ok, "errors": result.errors, "dry": dry}
        if result.used_by is not None:
            body["used_by"] = result.used_by
        if result.text is not None:
            if result.target is not None:
                body["preview"] = block_text(result.text, sec, result.target)
                body["changed"] = changed_lines(block_text(text, sec, name) if op == "edit" or sec == "style" else "",
                                                body["preview"])
            else:
                body["preview"], body["changed"] = sec_text(result.text, sec), []
            body["diff"] = file_diff(text, result.text)
        if result.ok and not dry:
            for file_path, content in result.writes:
                atomic_write(file_path, content.encode("utf-8"))
            save(path, raw, bom, result.text or text)
            body["state"] = state(path)
        return (200 if result.ok else result.status), body


# --- HTTP -------------------------------------------------------------------------------------------------
class Handler(BaseHTTPRequestHandler):
    server_version = "agent-ui"

    def log_message(self, fmt: str, *args: Any) -> None:
        sys.stderr.write(f"{self.command} {self.path} -> {fmt % args}\n")

    def reply(self, status: int, body: Any, kind: str = "application/json") -> None:
        data = body if isinstance(body, bytes) else json.dumps(body, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", kind + "; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def allowed(self) -> bool:
        """Only this machine's own page may call the API (no other site, no DNS rebinding)."""
        port = self.server.server_address[1]
        hosts = {f"127.0.0.1:{port}", f"localhost:{port}"}
        origin = self.headers.get("Origin")
        return self.headers.get("Host") in hosts and (origin is None or urlparse(origin).netloc in hosts)

    def route(self, method: str) -> None:
        if not self.allowed():
            return self.reply(403, {"ok": False, "errors": [_err("request", "forbidden host or origin")]})
        url = urlparse(self.path)
        parts = [unquote(p) for p in url.path.strip("/").split("/")]
        query = parse_qs(url.query)
        dry = query.get("dry", ["0"])[0] not in ("0", "", "false")
        path: Path = self.server.config_path  # type: ignore[attr-defined]
        try:
            if method == "GET" and parts == [""]:
                return self.reply(200, (HERE / "index.html").read_bytes(), "text/html")
            if method == "GET" and parts == ["api", "version"]:
                return self.reply(200, {"version": version()})
            if method == "GET" and parts == ["api", "state"]:
                return self.reply(200, state(path))
            if method == "GET" and parts == ["api", "prompt"]:
                return self.reply(200, prompt_info(query.get("path", [""])[0], path.parent))
            if method == "GET" and parts == ["api", "style"]:
                return self.reply(200, style_info(query.get("value", [""])[0], path.parent))
            if method == "GET" and parts == ["api", "skills"]:
                return self.reply(200, {"skills": skill_list(path.parent)})
            if parts[:2] == ["api", "skill"] and len(parts) <= 3:
                return self.skill_route(method, parts, query, path)
            if len(parts) >= 2 and parts[0] == "api" and parts[1] in (*SECTIONS, "style") and len(parts) <= 3:
                sec, name = parts[1], parts[2] if len(parts) == 3 else None
                payload = self.body(method)
                if payload is None:
                    return
                if query.get("base"):
                    payload["base"] = query["base"][0]
                if sec == "style" and method == "PUT" and name is None:
                    status, body = apply(path, "style", "edit", "", payload, dry)
                elif sec != "style" and method == "POST" and name is None:
                    status, body = apply(path, sec, "add", payload.get("name"), payload, dry)
                elif sec != "style" and method == "PUT" and name:
                    status, body = apply(path, sec, "edit", name, payload, dry)
                elif sec != "style" and method == "DELETE" and name:
                    status, body = apply(path, sec, "delete", name, payload, dry)
                else:
                    return self.reply(405, {"ok": False, "errors": [_err("request", "method not allowed")]})
                return self.reply(status, body)
            self.reply(404, {"ok": False, "errors": [_err("request", "not found")]})
        except (OSError, UnicodeDecodeError) as error:
            self.reply(500, {"ok": False, "errors": [_err("file", f"cannot read or write the file: {error}")]})

    def skill_route(self, method: str, parts: list[str], query: dict[str, list[str]], path: Path) -> None:
        base, ref = path.parent, query.get("ref", [""])[0]
        if parts == ["api", "skill", "customize"] and method == "POST":
            payload = self.body(method)
            return None if payload is None else self.reply(*skill_customize(path, payload))
        if parts != ["api", "skill"] or method not in ("GET", "PUT", "DELETE"):
            return self.reply(405, {"ok": False, "errors": [_err("request", "method not allowed")]})
        if method == "GET":
            info = skill_info(ref, base)
            return self.reply(*((200, info) if info else skill_reply(404, f"no skill '{ref}'")))
        if not ref.startswith("project:"):
            return self.reply(*skill_reply(403, "only a skill of this project can be changed"))
        folder, _ = skill_dir(ref, base)
        if folder is None:
            return self.reply(*skill_reply(404, f"no skill '{ref}'"))
        if method == "PUT":
            payload = self.body(method)
            if payload is None:
                return None
            text = payload.get("text")
            if not isinstance(text, str) or len(text) > MAX_TEXT:
                return self.reply(*skill_reply(422, "text: the new SKILL.md"))
            atomic_write(folder / "SKILL.md", text.replace("\r\n", "\n").encode("utf-8"))
            return self.reply(200, {"ok": True, "errors": []})
        with LOCK:
            users = skill_users(parse_text(read_file(path)[2]).data, ref)
            if users:
                return self.reply(*skill_reply(409, "cannot delete: used by agents: " + ", ".join(users), used_by=users))
            shutil.rmtree(folder)
        return self.reply(200, {"ok": True, "errors": []})

    def body(self, method: str) -> dict[str, Any] | None:
        if method not in ("POST", "PUT"):
            return {}
        if self.headers.get("Content-Type", "").split(";")[0].strip() != "application/json":
            self.reply(415, {"ok": False, "errors": [_err("request", "send Content-Type: application/json")]})
            return None
        length = int(self.headers.get("Content-Length") or 0)
        try:
            if length > 1_000_000:
                raise ValueError("body too large")
            payload = json.loads(self.rfile.read(length) or b"{}")
            if not isinstance(payload, dict):
                raise ValueError("the body must be a JSON object")
            return payload
        except ValueError as error:
            self.reply(400, {"ok": False, "errors": [_err("request", f"bad JSON: {error}")]})
            return None

    def do_GET(self) -> None: self.route("GET")
    def do_POST(self) -> None: self.route("POST")
    def do_PUT(self) -> None: self.route("PUT")
    def do_DELETE(self) -> None: self.route("DELETE")


WATCHED = ("server.py", "index.html")
CHILD = "AGENT_UI_CHILD"


def version() -> str:
    """Changes when a watched file changes; the page polls it and reloads itself."""
    return ":".join(str((HERE / name).stat().st_mtime_ns) for name in WATCHED)


def supervise() -> None:
    """Run the server as a child and start it again when server.py changes (no manual restart)."""
    import subprocess
    import time

    script = HERE / "server.py"
    env = {**os.environ, CHILD: "1"}
    while True:
        seen = script.stat().st_mtime_ns
        child = subprocess.Popen([sys.executable, str(script), *sys.argv[1:]], env=env)
        try:
            while child.poll() is None and script.stat().st_mtime_ns == seen:
                time.sleep(0.5)
        except KeyboardInterrupt:
            child.terminate()
            return
        if child.poll() is None:
            print("server.py changed: restarting", flush=True)
            child.terminate()
            child.wait()
        elif script.stat().st_mtime_ns == seen:
            print(f"server stopped (exit {child.returncode}); waiting for a change to server.py", flush=True)
            try:
                while script.stat().st_mtime_ns == seen:
                    time.sleep(0.5)
            except KeyboardInterrupt:
                return


def make_server(path: Path, port: int) -> ThreadingHTTPServer:
    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    server.config_path = path  # type: ignore[attr-defined]
    return server


def main() -> None:
    parser = argparse.ArgumentParser(description="Edit the models, agents, style and flows of a mush.toml in the browser.")
    parser.add_argument("path", nargs="?", type=Path, default=HERE / "mock_mush.toml")
    parser.add_argument("--port", type=int, default=8790)
    parser.add_argument("--no-reload", action="store_true", help="do not restart when server.py changes")
    args = parser.parse_args()
    if not args.no_reload and not os.environ.get(CHILD):
        return supervise()
    if not args.path.is_file():
        parser.error(f"no such file: {args.path}")
    server = make_server(args.path.resolve(), args.port)
    print(f"Editing {args.path.resolve()}\nOpen http://127.0.0.1:{server.server_address[1]}/  (Ctrl+C to stop)", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
