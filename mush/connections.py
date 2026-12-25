"""The person's accounts, task sources and models, set once on this computer for every project: `~/.mush/connections.toml`.

```toml
[accounts.slack-foxcale]
app   = "slack"
token = "MUSH_SLACK_FOXCALE"      # the name of the key (`mush key set <NAME>`), never the key
me    = "Aki Tanaka"              # Slack: the person's name and teams
teams = ["@ai-team: search"]

[sources.dev-chat]
kind     = "slack"
account  = "slack-foxcale"        # none: the default account of the app
channels = ["#dev"]
projects = ["C:/code/shop_mush"]  # the projects that use it
# teams  = ["@shop-team"]          # Slack: other teams than those of the account

[models.claude]                    # the keys of a model in mush.toml, and who uses it
cli   = "claude"
model = "claude-opus-5-5"
all   = true                       # every project, also a new one; or projects = [...]
```

A Trello account has `key`, `token` and, to change cards, `write_token`. Each app has a default account with the name of
the app; without a table it uses the keys of `mush.apps.NAMES`. A source in the `mush.toml` of a project works as before,
and wins over a shared source with the same name. The same is true for a model.
"""

from __future__ import annotations

import os
import re
import tomllib
from pathlib import Path
from typing import Any

from mush.apps import NAMES, AppError

APPS = {"slack": ("token",), "notion": ("token",), "trello": ("key", "token", "write_token")}
FIELD = {"slack": "token", "notion": "token", "trello_key": "key", "trello": "token", "trello_write": "write_token"}   # apps.NAMES -> the key of an account
PLACE = {"slack": "channels", "notion": "meetings", "trello": "board"}
SOURCE_KEYS = {"kind", "account", "projects", "label", "since", "board", "labels", "card_lists", "area_by", "add_list", "list",
               "channels", "mentions", "meetings", "teams"}
NAME = re.compile(r"[A-Za-z0-9_-]+")
SECS = ("accounts", "sources", "models")


class ConnectionsError(AppError, ValueError):
    pass


def file() -> Path:
    from mush import health
    return health.STATE / "connections.toml"


def _texts(value: Any) -> bool:
    return isinstance(value, list) and all(isinstance(x, str) and x.strip() for x in value)


def problems(data: dict[str, Any]) -> list[str]:
    """What is wrong in the file. A value is never repeated here: a person may have pasted a key."""
    from mush.keys import VAR
    out = [f"unknown table '{k}'" for k in data if k not in SECS]
    tables = {}
    for sec in SECS:
        table = data.get(sec, {})
        if not isinstance(table, dict) or not all(isinstance(v, dict) for v in table.values()):
            return [*out, f"{sec}: each entry must be a table, [{sec}.<name>]"]
        out += [f"{sec}: a name has only letters, digits, hyphens and underscores" for n in table if not NAME.fullmatch(n)]
        tables[sec] = table
    for name, spec in tables["accounts"].items():
        where, app = f"accounts.{name}", spec.get("app")
        if app not in APPS:
            out.append(f"{where}.app: one of {', '.join(APPS)}")
            continue
        if name in APPS and name != app:
            out.append(f"{where}: this name is for the default {name} account")
        out += [f"{where}: unknown key '{k}'" for k in spec if k not in {"app", *APPS[app], *(("me", "teams") if app == "slack" else ())}]
        for k in APPS[app]:
            if k in spec and not (isinstance(spec[k], str) and VAR.fullmatch(spec[k])):
                out.append(f"{where}.{k}: the NAME of a key (A-Z, 0-9, _), not the key; save the key with `mush key set <NAME>`")
            elif k not in spec and name != app and k != "write_token":
                out.append(f"{where}.{k}: missing; give the name of a key")
        if not isinstance(spec.get("me", ""), str):
            out.append(f"{where}.me: your name in Slack, as text")
        if not _texts(spec.get("teams", [])):
            out.append(f"{where}.teams: a list of your teams")
    for name, spec in tables["sources"].items():
        where, kind = f"sources.{name}", spec.get("kind")
        if kind not in APPS:
            out.append(f"{where}.kind: one of {', '.join(APPS)}")
            continue
        out += [f"{where}: unknown key '{k}'" for k in spec if k not in SOURCE_KEYS]
        account = spec.get("account", kind)
        found = tables["accounts"].get(account, {"app": account}) if isinstance(account, str) else {}
        if found.get("app") != kind:
            out.append(f"{where}.account: no {kind} account with this name")
        place = spec.get(PLACE[kind])
        good = isinstance(place, str) and place.strip() if kind != "slack" else place and (
            _texts(place) or isinstance(place, dict) and all(isinstance(v, str) for v in place.values()))
        if not good:
            out.append(f"{where}.{PLACE[kind]}: missing")
        if not _texts(spec.get("projects", [])):
            out.append(f"{where}.projects: a list of project folders")
        if "teams" in spec and (kind != "slack" or not _texts(spec["teams"])):
            out.append(f"{where}.teams: a list of your teams, only for Slack")
        if not _texts(spec.get("labels", [])):
            out.append(f"{where}.labels: a list of Trello labels")
        lists = spec.get("card_lists", {})
        if not isinstance(lists, dict) or not all(k in ("todo", "doing", "review", "done") and isinstance(v, str) for k, v in lists.items()):
            out.append(f"{where}.card_lists: the names of the lists; keys: todo, doing, review, done")
    if tables["models"]:
        from mush import config
        specs = {n: _spec(s) for n, s in tables["models"].items()}
        out += [str(p) for p in config.validate_models(specs)]
        for name, spec in tables["models"].items():
            if not _texts(spec.get("projects", [])):
                out.append(f"models.{name}.projects: a list of project folders")
            if not isinstance(spec.get("all", False), bool):
                out.append(f"models.{name}.all: true or false")
    return out


def _spec(model: dict[str, Any]) -> dict[str, Any]:
    """The model as mush.toml would have it."""
    return {k: v for k, v in model.items() if k not in ("projects", "all")}


def load() -> dict[str, dict[str, dict[str, Any]]]:
    """{"accounts": ..., "sources": ..., "models": ...}; all are empty when there is no file."""
    try:
        data = tomllib.loads(file().read_text(encoding="utf-8-sig"))
    except FileNotFoundError:
        data = {}
    except (OSError, ValueError) as error:
        # the text of a TOML error can repeat a part of the file
        raise ConnectionsError(f"{file()}: cannot read it ({type(error).__name__})") from None
    if found := problems(data):
        raise ConnectionsError(f"{file()}: " + "; ".join(found))
    return {sec: data.get(sec, {}) for sec in SECS}


def same(a: str | Path, b: str | Path) -> bool:
    """The same folder, however it is written."""
    def plain(p):
        return os.path.normcase(os.path.realpath(os.path.expanduser(p)))
    return plain(a) == plain(b)


def sources(root: Path | None, own: dict[str, Any] | None) -> dict[str, Any]:
    """The sources of a project: its own (`mush.toml`), then the shared ones that name it. A Slack source gets the name
    and the teams of its account when it has none itself."""
    data, out = load(), dict(own or {})
    if root is not None:
        for name, spec in data["sources"].items():
            if name not in out and any(same(p, root) for p in spec.get("projects", [])):
                out[name] = {k: v for k, v in spec.items() if k != "projects"}
    for name, spec in out.items():
        if isinstance(spec, dict) and spec.get("kind", name) == "slack":
            account = data["accounts"].get(spec.get("account") or "slack", {})
            out[name] = {**{k: account[k] for k in ("me", "teams") if account.get(k)}, **spec}
    return out


def models(root: Path | None, own: dict[str, Any] | None) -> dict[str, Any]:
    """The models of a project: its own (`mush.toml`), then the shared ones for it."""
    out = dict(own or {})
    if root is not None:
        for name, spec in load()["models"].items():
            if name not in out and (spec.get("all") or any(same(p, root) for p in spec.get("projects", []))):
                out[name] = _spec(spec)
    return out


def key_names(name: str, account: str = "") -> tuple[str, ...]:
    """The variables that may hold a key (`name` as in apps.NAMES) of an account; '' is the default account."""
    app = name.partition("_")[0]
    account = account or app
    spec = load()["accounts"].get(account)
    if spec is None and account != app or spec is not None and spec["app"] != app:
        raise AppError(f"no {app.title()} account '{account}' on this computer: add it in {file()}")
    var = (spec or {}).get(FIELD[name])
    return (var,) if var else NAMES[name] if account == app else ()


def show() -> list[str]:
    """The accounts and the shared sources as lines; key names only, never a value."""
    from mush import keys
    data, out = load(), ["Accounts"]
    for name in dict.fromkeys([*APPS, *data["accounts"]]):
        app = data["accounts"].get(name, {"app": name})["app"]
        out.append(f"  {name} ({app})")
        for field, part in FIELD.items():
            if field.partition("_")[0] == app and (names := key_names(field, name)):
                found = next((n for n in names if keys.value(n)), "")
                out.append(f"    {part}: {found or names[0] + ' is not set'}")
    out.append("Shared sources")
    for name, spec in data["sources"].items():
        out.append(f"  {name} ({spec.get('account') or spec['kind']}): {', '.join(spec.get('projects', [])) or 'no project'}")
    out += [] if data["sources"] else ["  none"]
    out.append("Shared models")
    for name, spec in data["models"].items():
        out.append(f"  {name} ({spec.get('cli', spec.get('api'))} {spec['model']}): {'every project' if spec.get('all') else ', '.join(spec.get('projects', [])) or 'no project'}")
    return out + ([] if data["models"] else ["  none"]) + [f"File: {file()}"]
