"""`mush doctor`: check the setup without any model call."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from dataclasses import dataclass
from urllib import error as urlerror
from urllib import request as urlrequest
from urllib.parse import urlsplit

from mush.config import Config
from mush.sandbox import logins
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


def checked(config: Config) -> dict[str, dict]:
    """The models to check: every `[models.<name>]`, then each inline fallback or escalate entry that has a login,
    key or address the lines above do not cover. A fallback to a model of another name is not a second line."""
    def route(spec: dict) -> tuple:
        return tuple(spec.get(k) for k in ("cli", "api", "login", "key_env", "base_url"))

    named = config.data.get("models", {})
    found = dict(named)
    seen = {route(spec) for spec in named.values()}
    for name, spec in config.models.items():
        if name not in named and route(spec) not in seen:
            seen.add(route(spec))
            found[name] = spec
    return found


def checks(config: Config) -> list[Check]:
    found: list[Check] = [Check("git", shutil.which("git") is not None, "on PATH" if shutil.which("git") else "not found")]

    for name, agent in sorted(checked(config).items()):
        if agent.get("cli") == "cursor":  # plan D11
            found.append(Check(f"route {name}", True, "direct to the Cursor hosts, not through Headroom"))
        if "cli" in agent:  # the CLI runs in the sandbox image (D1); the call needs only the login (D12)
            cli = agent["cli"]
            variable = logins.TOKENS.get(cli)
            if variable and os.environ.get(variable):
                found.append(Check(f"model {name}", True, f"{cli}: token variable {variable} is set"))
            else:
                where = logins.source(cli, agent.get("login"))
                ok = where.read() is not None
                found.append(Check(f"model {name}", ok, f"{cli}: login at {where.spec}" if ok else
                                   f"{cli}: no login at {where.spec}; log in with {BINARIES[cli]} or set `login`"))
        else:
            variable = agent.get("key_env")
            ok = variable is None or bool(os.environ.get(variable))
            found.append(Check(f"model {name}", ok, f"{variable} is set" if variable and ok else
                               f"{variable} is not set" if variable else "no key_env"))

    found.extend(upstreams(config))
    found.extend(hooks(config))
    found.extend(style_checks(config))
    found.append(files_check(config))
    found.extend(skill_checks(config))

    engine = config.data.get("sandbox", {}).get("engine", "docker")
    binary = find_binary(engine)
    if binary is None:
        found.append(Check(f"engine {engine}", False, "not found"))
    else:
        result = run([binary, "version", "--format", "{{.Server.Version}}"])
        ok = result is not None and result.returncode == 0 and bool(result.stdout.strip())
        found.append(Check(f"engine {engine}", ok, f"server {result.stdout.strip()}" if ok else "installed, but the engine is not running"))
    return found


def files_check(config: Config) -> Check:
    """The prompt files and skills that mush.toml names exist (the checks that read the disk)."""
    from mush import config as cfg

    found = cfg.disk_problems(config.data, config.root)
    return Check("files", not found, "; ".join(str(p) for p in found) or "prompts and skills found")


def skill_checks(config: Config) -> list[Check]:
    """Part 1 of the skill check (`mush.skillcheck`, no model) for each skill that mush.toml names. Only errors
    fail; warnings are listed. A reference that names no folder is the files check's problem."""
    from mush import skillcheck
    from mush.agents import skills

    found = []
    for ref in skillcheck.used(config.data):
        folder = skills.locate(ref, config.root)
        if folder is None:
            continue
        problems = skillcheck.check(folder)
        detail = skillcheck.summary(problems)
        if problems:
            shown = "; ".join(str(p) for p in problems[:3])
            detail += f": {shown}" + (f"; and {len(problems) - 3} more (`mush skills check {ref}`)" if len(problems) > 3 else "")
        found.append(Check(f"skill {ref}", not skillcheck.errors(problems), detail))
    return found


def style_checks(config: Config) -> list[Check]:
    """Each [style] slot loads: agents write in it. A URL is read from the copy `mush sync` keeps, or fetched once."""
    from mush import style

    found = []
    for slot in style.SLOTS:
        chosen = style.choice(config, slot)
        try:
            text = style.load(config, slot=slot)
        except style.StyleError as error:
            found.append(Check(f"style {slot}", False, f"{error}; agents get the built-in style until it is fixed"))
            continue
        found.append(Check(f"style {slot}", True, f"{chosen}: {len(text.encode())} bytes" if text else "none"))
    return found


def hooks(config: Config) -> list[Check]:
    """Each repo has mush's git hooks (WP7), so push needs a stamp and commits carry no attribution."""
    if config.root is None:
        return []
    from mush import githooks
    from mush.workspace import Workspace

    found = []
    for repo, names in githooks.workspace_hooks(Workspace(config.root, config)).items():
        problems = githooks.missing(repo, names)
        found.append(Check(f"hooks {repo.name}", not problems,
                           "; ".join(problems) + "; run `mush init`" if problems else ", ".join(names)))
    return found


LOCAL = {"localhost", "127.0.0.1", "::1"}


def fetch(url: str, timeout: float = 10) -> tuple[int | None, str]:
    """(HTTP status or None when unreachable, body or the reason)."""
    try:
        with urlrequest.urlopen(url, timeout=timeout) as response:
            return response.status, response.read(200_000).decode("utf-8", "replace")
    except urlerror.HTTPError as error:
        return error.code, ""
    except (urlerror.URLError, OSError, ValueError) as error:
        return None, str(getattr(error, "reason", error))


def upstreams(config: Config) -> list[Check]:
    """Where each agent's model calls go (M14, M23), without a model call. A local base_url is Headroom: its
    /health must answer and names the Anthropic upstream. Codex with a ChatGPT login goes to chatgpt.com through
    Headroom (S2), which /health cannot show. Cursor goes direct (D11)."""
    found: list[Check] = []
    cache: dict[str, tuple[int | None, str]] = {}

    def get(url: str) -> tuple[int | None, str]:  # one request per address
        if url not in cache:
            # "localhost" tries IPv6 first; Headroom listens on 127.0.0.1 only, so each call lost 2 s
            cache[url] = fetch(url.replace("://localhost:", "://127.0.0.1:", 1))
        return cache[url]

    for name, agent in sorted(checked(config).items()):
        if agent.get("cli") == "cursor":
            continue
        base = config.base_url(name)
        if not base:
            found.append(Check(f"upstream {name}", False, "no base_url: set [defaults] base_url to Headroom"))
            continue
        parts = urlsplit(base)
        origin = f"{parts.scheme}://{parts.netloc}"
        if parts.hostname not in LOCAL:
            status, detail = get(origin)
            found.append(Check(f"upstream {name}", status is not None,
                               f"{base}: not Headroom, direct to this host" + ("" if status else f"; unreachable: {detail}")))
            continue
        status, body = get(origin + "/health")
        if status != 200:
            found.append(Check(f"upstream {name}", False, f"Headroom at {origin} does not answer /health "
                                                          f"({status or body})"))
            continue
        try:
            data = json.loads(body)
        except json.JSONDecodeError:
            data = {}
        upstream = ((data.get("checks") or {}).get("upstream") or {}) if isinstance(data, dict) else {}
        version = data.get("version", "?") if isinstance(data, dict) else "?"
        if agent.get("cli") == "codex" or agent.get("api") == "openai":
            route = "OpenAI-style: with a ChatGPT login Headroom forwards to chatgpt.com/backend-api/codex"
            openai = ((data.get("config") or {}).get("openai_api_url")) if isinstance(data, dict) else None
            if openai:
                route = f"OpenAI-style: Headroom forwards to {openai}"
            found.append(Check(f"upstream {name}", True, f"Headroom {version} at {origin}; {route}"))
        else:
            ok = upstream.get("status") == "healthy"
            found.append(Check(f"upstream {name}", ok, f"Headroom {version} at {origin}; Anthropic upstream "
                                                       f"{upstream.get('url', '?')} ({upstream.get('status', 'unknown')})"))
    return found
