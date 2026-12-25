"""The Connections window of the app: the accounts and the shared sources of the person (mush.connections).

The page gets the names of the keys and never a value. A key is typed in a terminal of its own (`mush key set`).
"""

from __future__ import annotations

import os
import re
import tomllib
from pathlib import Path
from typing import Any

from mush import apps, keys
from mush import connections as con
from mush.connections import ConnectionsError

PARTS = {"slack": [("slack", "Key")], "notion": [("notion", "Key")],
         "trello": [("trello_key", "API key"), ("trello", "Token to read"), ("trello_write", "Token to change cards")]}


def _read() -> tuple[bytes, bool, str]:
    from mush.tomledit import read_file
    return read_file(con.file()) if con.file().exists() else (b"", False, "")


def _spec(data: dict[str, Any], account: str) -> dict[str, Any]:
    spec = data["accounts"].get(account) or ({"app": account} if account in con.APPS else None)
    if spec is None:
        raise ConnectionsError("this account does not exist any more")
    return spec


def _keys(app: str, account: str) -> list[dict[str, Any]]:
    out = []
    for name, title in PARTS[app]:
        names = con.key_names(name, account)
        found = next((n for n in names if keys.value(n)), "")
        # a variable of Windows wins over the password store, so a new key would change nothing
        out.append({"part": name, "title": title, "name": found or (names[0] if names else ""), "set": bool(found),
                    "can_set": bool(names) and not os.environ.get(names[0])})
    return out


def report(opened: list[Path]) -> dict[str, Any]:
    from mush.app import setup
    from mush.tomledit import digest
    out: dict[str, Any] = {"file": str(con.file()), "base": digest(_read()[0]), "accounts": [], "sources": [], "projects": [], "problem": ""}
    try:
        data = con.load()
    except ConnectionsError as error:
        return {**out, "problem": str(error)}
    for name in dict.fromkeys([*con.APPS, *data["accounts"]]):
        spec = _spec(data, name)
        out["accounts"].append({"name": name, "app": spec["app"], "default": name in con.APPS, "keys": _keys(spec["app"], name), "me": spec.get("me", ""),
                                "teams": spec.get("teams", []), "sources": [n for n, s in data["sources"].items() if s.get("account", s["kind"]) == name]})
    folders = [Path(p["folder"]) for p in setup.found(opened)["projects"]]
    for folder in [*opened, *(Path(p) for s in data["sources"].values() for p in s.get("projects", []))]:
        if not any(con.same(folder, f) for f in folders):
            folders.append(folder)
    own = {}
    for folder in folders:
        try:
            table = tomllib.loads((folder / "mush.toml").read_text(encoding="utf-8-sig")).get("sources")
        except (OSError, ValueError):
            table = None
        own[folder] = set(table) if isinstance(table, dict) else set()
    out["projects"] = [{"name": f.name, "folder": str(f)} for f in folders]
    for name, spec in data["sources"].items():
        used = [f for f in folders if any(con.same(f, p) for p in spec.get("projects", []))]
        out["sources"].append({"name": name, "kind": spec["kind"], "account": spec.get("account", spec["kind"]), "label": spec.get("label", name),
                               "place": "\n".join(p) if not isinstance(p := spec[con.PLACE[spec["kind"]]], str) else p, "labels": spec.get("labels", []), "teams": spec.get("teams", []),
                               "projects": [str(f) for f in used], "hidden": [f.name for f in used if name in own[f]]})
    return out


# ---------------------------------------------------------------- changes


def _write(base: Any, sec: str, name: str, changes: dict[str, Any] | None) -> None:
    """Change one table of the file; a value None removes its key, and no changes at all removes the table. Comments stay."""
    from mush.tomledit import LOCK, Line, WriteConflict, atomic_write, digest, kv_lines, new_block, parse, save
    with LOCK:
        raw, bom, text = _read()
        if digest(raw) != base:
            raise ConnectionsError("the connections changed in the meantime; close this window, open it again and repeat your change")
        doc = parse(text)
        block = doc.find(sec, name)
        if any(b.path and len(b.path) > 2 and b.path[:2] == (sec, name) for b in doc.blocks) or block is None and name in tomllib.loads(text).get(sec, {}):
            raise ConnectionsError(f"[{sec}.{name}] is written in a way that this window cannot change; edit {con.file()}")
        if changes is None:
            if block is not None:
                doc.blocks.remove(block)
        elif block is None:
            last = doc.blocks[-1].lines if doc.blocks else []
            if last and not last[-1].text.endswith("\n"):
                last[-1].text += doc.newline
            if last and last[-1].kind != "blank":
                last.append(Line("blank", doc.newline))
            doc.blocks.append(new_block((sec, name), [(k, v) for k, v in changes.items() if v is not None], doc.newline))
        else:
            for key, value in changes.items():
                line = block.get(key)
                if value is None:
                    if line is not None:
                        block.lines.remove(line)
                    continue
                new = kv_lines([(key, value)], doc.newline, {key: line.comment} if line and line.comment else None)[0]
                if line is not None:
                    block.lines[block.lines.index(line)] = new
                    continue
                at = max(i for i, x in enumerate(block.lines) if x.kind in ("header", "kv"))
                if not block.lines[at].text.endswith("\n"):
                    block.lines[at].text += doc.newline
                block.lines.insert(at + 1, new)
        new_text = doc.render()
        try:
            found = con.problems(tomllib.loads(new_text))
        except tomllib.TOMLDecodeError:
            raise ConnectionsError(f"cannot change this layout; edit {con.file()}") from None
        if found:
            raise ConnectionsError("; ".join(found))
        try:
            save(con.file(), raw, bom, new_text) if con.file().exists() else atomic_write(con.file(), new_text.encode("utf-8"))
        except WriteConflict as error:
            raise ConnectionsError(error.message) from None


def _lines(value: Any) -> list[str]:
    if not isinstance(value, list) or not all(isinstance(x, str) for x in value):
        raise ConnectionsError("a list of texts is expected")
    return list(dict.fromkeys(" ".join(x.split()) for x in value if x.strip()))


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")


def save_account(body: dict[str, Any]) -> dict[str, Any]:
    data = con.load()
    if body.get("new"):
        app, name = body.get("app"), _slug(str(body.get("name") or ""))
        if app not in con.APPS:
            raise ConnectionsError("unknown app")
        if not name:
            raise ConnectionsError("Give the account a name with letters a-z or digits, for example the name of the company.")
        name = name if name.startswith(app + "-") else f"{app}-{name}"
        stem = "MUSH_" + name.upper().replace("-", "_")
        if name in data["accounts"] or any(stem == "MUSH_" + n.upper().replace("-", "_") for n in data["accounts"]):
            raise ConnectionsError("There is an account with this name already.")
        changes: dict[str, Any] = {"app": app, **{k: f"{stem}_{k.upper()}" for k in con.APPS[app]}}
    else:
        name = str(body.get("name") or "")
        changes = {"app": _spec(data, name)["app"]}
        if changes["app"] == "slack":
            changes |= {"me": " ".join(str(body.get("me") or "").split()) or None, "teams": _lines(body.get("teams") or []) or None}
    _write(body.get("base"), "accounts", name, changes)
    return {"name": name}


def save_source(body: dict[str, Any]) -> dict[str, Any]:
    data = con.load()
    label = " ".join(str(body.get("label") or "").split())
    if body.get("new"):
        kind = body.get("kind")
        if kind not in con.APPS:
            raise ConnectionsError("unknown app")
        if not label:
            raise ConnectionsError("Give it a name.")
        stem = name = _slug(label) or kind   # a Japanese name has no letters for the id; the label keeps it
        n = 2
        while name in data["sources"]:
            name, n = f"{stem}-{n}", n + 1
        old: dict[str, Any] = {}
    else:
        name = str(body.get("name") or "")
        if name not in data["sources"]:
            raise ConnectionsError("this source does not exist any more")
        old = data["sources"][name]
        kind = old["kind"]
    place: Any = str(body.get("place") or "").strip()
    if kind == "slack":
        place = _lines(place.splitlines())
        if isinstance(old.get("channels"), dict):   # a table gives each channel its area
            place = {c: old["channels"].get(c, "") for c in place}
    if not place:
        raise ConnectionsError({"slack": "Enter at least one channel.", "trello": "Enter the address of the board.", "notion": "Enter the address of the page."}[kind])
    account = body.get("account") or kind
    changes = {"kind": kind, "account": None if account == kind else account, "label": label or None, con.PLACE[kind]: place, "projects": _lines(body.get("projects") or [])}
    if kind == "trello":
        changes["labels"] = _lines(body.get("labels") or []) or None
    if kind == "slack":
        changes["teams"] = _lines(body.get("teams") or []) or None
    _write(body.get("base"), "sources", name, changes)
    return {"name": name}


def remove(body: dict[str, Any]) -> None:
    data, name, sec = con.load(), body.get("name"), body.get("what")
    if sec not in ("accounts", "sources") or name not in data[sec]:
        raise ConnectionsError("this does not exist any more")
    if sec == "accounts" and (used := [s.get("label", n) for n, s in data["sources"].items() if s.get("account", s["kind"]) == name]) and name not in con.APPS:
        raise ConnectionsError("These sources use this account: " + ", ".join(used) + ". Change or remove them first.")
    _write(body.get("base"), sec, name, None)


# ---------------------------------------------------------------- keys


def set_key(body: dict[str, Any]) -> None:
    from mush.ui.cards_api import open_key
    names = con.key_names(str(body["part"]), str(body["name"])) if body.get("part") in con.FIELD else ()
    if not names:
        raise ConnectionsError("this account has no such key")
    _done(open_key(names[0]))


def allow(body: dict[str, Any]) -> None:
    from mush.ui.cards_api import allow_trello
    _done(allow_trello(str(body["name"])))


def _done(result: tuple[int, dict[str, Any]]) -> None:
    if result[0] != 200:
        raise ConnectionsError("; ".join(e["message"] for e in result[1]["errors"]))


def check(body: dict[str, Any]) -> dict[str, Any]:
    """One read with the key of the account: whose account is it?"""
    name = str(body["name"])
    app = _spec(con.load(), name)["app"]
    try:
        if app == "slack":
            from mush.apps.slack import Slack
            who = Slack(account=name).call("auth.test")
            return {"who": f"{who.get('user', '')} in {who.get('team', '')}"}
        if app == "trello":
            from mush.apps.trello import Trello
            who = Trello(account=name).me()
            return {"who": f"{who.get('fullName', '')} ({who.get('username', '')})"}
        from mush.apps.notion import Notion
        who = Notion(account=name).get("users/me")
        return {"who": (who.get("bot") or {}).get("workspace_name") or who.get("name") or "the integration"}
    except apps.AppError as error:
        raise ConnectionsError(str(error)) from None
