"""Providers for the Connections tab: CLI subscriptions (status, log in) and API keys (check).

A key is read by its variable name: from the environment, else from the password store (`mush key`). It is sent
only to its own provider. "Set key" opens PowerShell with `mush key set <VAR>`, so the key never passes through the
page. The last check result (ok, time, message) is kept in `.mush/ui-api-checks.json`, never the key.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from mush import keys

# CLI -> (binary, status arguments, login command a person runs)
SUBSCRIPTIONS = {
    "claude": ("claude", ["auth", "status"], "claude auth login"),
    "codex": ("codex", ["login", "status"], "codex login"),
    "cursor": ("cursor-agent", ["status"], "cursor-agent login"),
}
LOGOUT = {"claude": "claude auth logout", "codex": "codex logout", "cursor": "cursor-agent logout"}
ADDED = "ui-api-keys.json"  # API keys added on the page: {VAR: {"name", "api"}}; names only, never a key

# API -> (default key variable, URL of a free request, headers made from the key)
APIS = {
    "anthropic": ("ANTHROPIC_API_KEY", "https://api.anthropic.com/v1/models?limit=1",
                  lambda key: {"x-api-key": key, "anthropic-version": "2023-06-01"}),
    "openai": ("OPENAI_API_KEY", "https://api.openai.com/v1/models",
               lambda key: {"Authorization": "Bearer " + key}),
}

CHECKS = "ui-api-checks.json"


def parse_status(output: str, code: int) -> str:
    """'logged_in' or 'disconnected' from the text of a status command."""
    text = output.lower()
    if code != 0 or "not logged in" in text or '"loggedin": false' in text.replace(" ", ""):
        return "disconnected"
    if "logged in" in text or '"loggedin":true' in text.replace(" ", ""):
        return "logged_in"
    return "disconnected"


def subscription_status(cli: str) -> dict[str, Any]:
    binary, args, login = SUBSCRIPTIONS[cli]
    found = shutil.which(binary)
    out: dict[str, Any] = {"cli": cli, "login_command": login, "status": "not_installed"}
    if not found:
        return out
    try:
        result = subprocess.run([found, *args], capture_output=True, text=True, encoding="utf-8", errors="replace",
                                timeout=30, check=False, stdin=subprocess.DEVNULL)
        out["status"] = parse_status(result.stdout + "\n" + result.stderr, result.returncode)
    except (OSError, subprocess.TimeoutExpired):
        out["status"] = "unknown"
    return out


def read_added(base: Path) -> dict[str, dict[str, str]]:
    """{VAR: {"name": ..., "api": ...}}. An old file ({VAR: api}) is read too."""
    try:
        data = json.loads((base / ".mush" / ADDED).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    out: dict[str, dict[str, str]] = {}
    for var, v in (data.items() if isinstance(data, dict) else []):
        entry = {"name": "", "api": v} if isinstance(v, str) else v
        if isinstance(entry, dict) and entry.get("api") in APIS:
            out[var] = {"name": str(entry.get("name") or ""), "api": entry["api"]}
    return out


def write_added(base: Path, added: dict[str, dict[str, str]]) -> None:
    (base / ".mush").mkdir(parents=True, exist_ok=True)
    (base / ".mush" / ADDED).write_text(json.dumps(added, indent=2), encoding="utf-8")


def key_names(data: dict[str, Any], api: str, base: Path | None = None) -> list[str]:
    """The key variables for an API: the default one, every `key_env` of a model that uses the API, and the
    variables added on the page."""
    names = [APIS[api][0]]
    if base is not None:
        names += [v for v, e in read_added(base).items() if e["api"] == api and v not in names]
    if base is not None:
        from mush.config import with_shared
        data = with_shared(data, base, strict=False)
    models = data.get("models") if isinstance(data.get("models"), dict) else {}
    for spec in models.values():
        entries = [spec, *(spec.get("fallback") or [])] if isinstance(spec, dict) else []
        for e in entries:
            if isinstance(e, dict) and e.get("api") == api and isinstance(e.get("key_env"), str) and e["key_env"] not in names:
                names.append(e["key_env"])
    return names


def read_checks(base: Path) -> dict[str, Any]:
    try:
        data = json.loads((base / ".mush" / CHECKS).read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def api_rows(base: Path, data: dict[str, Any]) -> list[dict[str, Any]]:
    checks = read_checks(base)
    added = read_added(base)
    defaults = {d for d, _, _ in APIS.values()}
    rows = []
    for api in APIS:
        for env in key_names(data, api, base):
            last = checks.get(f"{api}/{env}")
            source = "env" if os.environ.get(env) else "store" if keys.stored(env) else ""
            entry = added.get(env)
            name = entry["name"] if entry else "default" if env in defaults else "from mush.toml"
            rows.append({"api": api, "env": env, "name": name, "set": bool(source), "source": source, "added": entry is not None,
                         "check": last if isinstance(last, dict) else None})
    return rows


def providers(base: Path, data: dict[str, Any]) -> dict[str, Any]:
    with ThreadPoolExecutor(max_workers=len(SUBSCRIPTIONS)) as pool:
        subs = list(pool.map(subscription_status, SUBSCRIPTIONS))
    return {"subscriptions": subs, "apis": api_rows(base, data)}


def open_login(cli: str, logout: bool = False) -> tuple[int, dict[str, Any]]:
    """Open a PowerShell window that runs the login (or logout) command; the person goes on there."""
    if cli not in SUBSCRIPTIONS:
        return 404, {"ok": False, "errors": [{"message": f"unknown provider '{cli}'"}]}
    binary, _, command = SUBSCRIPTIONS[cli]
    command = LOGOUT[cli] if logout else command
    if not shutil.which(binary):
        return 422, {"ok": False, "errors": [{"message": f"{binary} is not installed or not on PATH"}]}
    if sys.platform != "win32":
        return 422, {"ok": False, "errors": [{"message": f"open a terminal and run: {command}"}], "command": command}
    shell = shutil.which("pwsh") or shutil.which("powershell") or "powershell"
    subprocess.Popen([shell, "-NoExit", "-Command", command], creationflags=subprocess.CREATE_NEW_CONSOLE)
    return 200, {"ok": True, "command": command}


def open_routine(base: Path, data: dict[str, Any], name: str) -> tuple[int, dict[str, Any]]:
    """"Run now" of a routine: open PowerShell with `mush run <hook>` in the workspace. The person sees the run and
    answers its questions there (a post to Slack waits for a yes)."""
    hook = (data.get("hooks") or {}).get(name)
    if not isinstance(hook, dict) or not hook.get("flow") or "routine.manual" not in (hook.get("on") or []):
        return 404, {"ok": False, "errors": [{"message": f"'{name}' is not a routine that starts by hand (routine.manual)"}]}
    if hook.get("off"):
        return 422, {"ok": False, "errors": [{"message": f"the routine '{name}' is off"}]}
    if not re.fullmatch(r"[A-Za-z0-9_-]+", name):
        return 422, {"ok": False, "errors": [{"message": "a hook name is letters, digits, '-' and '_'"}]}
    command = f"mush run {name}"
    if sys.platform != "win32":
        return 422, {"ok": False, "errors": [{"message": f"open a terminal and run: {command}"}], "command": command}
    shell = shutil.which("pwsh") or shutil.which("powershell") or "powershell"
    run = f"Set-Location -LiteralPath '{str(base).replace(chr(39), chr(39) * 2)}'; & '{sys.executable}' -m mush run {name}"
    subprocess.Popen([shell, "-NoExit", "-Command", run], creationflags=subprocess.CREATE_NEW_CONSOLE)
    return 200, {"ok": True, "command": command}


def api_for_var(var: str) -> str | None:
    """The API of a key variable: a default variable, else a `key_env` in the mush.toml of this folder or above."""
    for api, (default, _, _) in APIS.items():
        if var == default:
            return api
    try:
        from mush import config as cfg
        import tomllib
        path = cfg.find(Path.cwd())
        data = tomllib.loads(path.read_text(encoding="utf-8")) if path else {}
    except (OSError, ValueError):
        return None
    return next((api for api in APIS if var in key_names(data, api, path.parent if path else None)), None)


def probe(api: str, key: str, opener: Any = urllib.request.urlopen) -> tuple[bool, str]:
    """One free request (list models) with the key: (works, message)."""
    _, url, headers = APIS[api]
    try:
        with opener(urllib.request.Request(url, headers=headers(key)), timeout=20) as reply:
            return 200 <= reply.status < 300, f"HTTP {reply.status}"
    except urllib.error.HTTPError as error:
        return False, "the key is not valid" if error.code in (401, 403) else f"HTTP {error.code}"
    except (urllib.error.URLError, OSError) as error:
        return False, f"no connection: {getattr(error, 'reason', error)}"


def open_set_key(base: Path, data: dict[str, Any], var: str) -> tuple[int, dict[str, Any]]:
    """Open PowerShell with `mush key set <VAR>`: the person pastes the key there; it never passes the page."""
    if not keys.VAR.fullmatch(var) or not any(var in key_names(data, api, base) for api in APIS):
        return 404, {"ok": False, "errors": [{"message": f"unknown key variable '{var}'"}]}
    command = f"mush key set {var}"
    if sys.platform != "win32":
        return 422, {"ok": False, "errors": [{"message": f"open a terminal and run: {command}"}], "command": command}
    shell = shutil.which("pwsh") or shutil.which("powershell") or "powershell"
    run = f"& '{sys.executable}' -m mush key set {var}"  # this mush, whatever `mush` is on PATH
    subprocess.Popen([shell, "-NoExit", "-Command", run], creationflags=subprocess.CREATE_NEW_CONSOLE)
    return 200, {"ok": True, "command": command}


def save_api(base: Path, data: dict[str, Any], payload: dict[str, Any]) -> tuple[int, dict[str, Any]]:
    """Add an API key entry (name, provider, key variable), or edit one (`was`: its old variable). A name only;
    "Set key" stores the value. A rename of the variable moves a stored key to the new name."""
    name = str(payload.get("name") or "").strip()
    api = str(payload.get("api") or "")
    var = str(payload.get("env") or "").strip()
    was = str(payload.get("was") or "").strip()
    errors = []
    if not name:
        errors.append({"field": "name", "message": "give the key a name, for example team key"})
    if api not in APIS:
        errors.append({"field": "api", "message": f"choose a provider: {', '.join(APIS)}"})
    if not keys.VAR.fullmatch(var):
        errors.append({"field": "env", "message": "a variable name: A-Z, 0-9 and _, for example TEAM_ANTHROPIC_KEY"})
    added = read_added(base)
    if was and was not in added:
        return 404, {"ok": False, "errors": [{"message": f"{was} was not added on this page; it cannot be edited here"}]}
    if not errors and var != was and any(var in key_names(data, a, base) for a in APIS):
        errors.append({"field": "env", "message": f"{var} is in the list already"})
    if errors:
        return 422, {"ok": False, "errors": errors}
    moved = ""
    if was and var != was:
        try:
            old = keys.stored(was)
            if old is not None:
                keys.save(var, old)
                keys.remove(was)
                moved = was
        except keys.KeyError_ as error:
            return 422, {"ok": False, "errors": [{"message": str(error)}]}
        added.pop(was)
        checks = read_checks(base)
        if any(k.endswith("/" + was) for k in checks):
            (base / ".mush" / CHECKS).write_text(json.dumps({k: v for k, v in checks.items() if not k.endswith("/" + was)}, indent=2), encoding="utf-8")
    added[var] = {"name": name, "api": api}
    write_added(base, added)
    return 200, {"ok": True, "apis": api_rows(base, data), "moved": moved}


def remove_api(base: Path, data: dict[str, Any], var: str) -> tuple[int, dict[str, Any]]:
    """Remove the stored key and the check result; an added variable also leaves the list. A default variable or a
    `key_env` of mush.toml stays in the list (as "Not set"). The environment is not changed."""
    if not any(var in key_names(data, a, base) for a in APIS):
        return 404, {"ok": False, "errors": [{"message": f"unknown key variable '{var}'"}]}
    try:
        keys.remove(var)
    except keys.KeyError_ as error:
        return 422, {"ok": False, "errors": [{"message": str(error)}]}
    added = read_added(base)
    if added.pop(var, None) is not None:
        write_added(base, added)
    checks = read_checks(base)
    if any(k.endswith("/" + var) for k in checks):
        (base / ".mush" / CHECKS).write_text(json.dumps({k: v for k, v in checks.items() if not k.endswith("/" + var)}, indent=2), encoding="utf-8")
    note = f"{var} is still set in the environment of mush ui; remove it there too" if os.environ.get(var) else ""
    return 200, {"ok": True, "apis": api_rows(base, data), "note": note}


def check_api(base: Path, data: dict[str, Any], api: str, env: str, opener: Any = urllib.request.urlopen) -> tuple[int, dict[str, Any]]:
    """Send one free request (list models) with the key; keep the result, never the key."""
    if api not in APIS or env not in key_names(data, api, base):
        return 404, {"ok": False, "errors": [{"message": f"unknown API key '{api}/{env}'"}]}
    key = keys.value(env)
    if not key:
        result = {"ok": False, "message": f"{env} is not set; click Set key"}
    else:
        ok, why = probe(api, key, opener)
        result = {"ok": ok, "message": why}
    result["at"] = datetime.now(timezone.utc).isoformat(timespec="seconds")
    checks = read_checks(base)
    checks[f"{api}/{env}"] = result
    folder = base / ".mush"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / CHECKS).write_text(json.dumps(checks, indent=2), encoding="utf-8")
    return 200, {"ok": True, "check": result, "apis": api_rows(base, data)}
