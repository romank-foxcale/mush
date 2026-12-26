"""The Cards view of the Inbox (mush/cards.py) and the keys of Slack, Trello and Notion on the Sources page (mush/apps).

| Request | What it does |
|---|---|
| GET /api/cards | the last comparison, the switch and the log |
| POST /api/cards/look | compare the board, GitHub and the tasks again; reads only |
| POST /api/cards/auto {on} | automatic moves on or off, on this computer |
| POST /api/cards/apply {key} | do one listed change; no key: all of them |
| POST /api/cards/draft {key, note} | a model drafts a card or a comment; nothing is written to Trello |
| POST /api/cards/create, link, comment, ignore {key, ...} | what the person confirmed |
| GET /api/keys | which keys are set, by name; never a value |
| POST /api/keys/set {name}, /api/keys/trello | open a terminal that asks for the key; open the Trello page that makes the write token |
"""

from __future__ import annotations

import re
import subprocess
import sys
import threading
import time
import urllib.parse
from pathlib import Path
from typing import Any

from mush import apps, cards, inbox


def _workspace(path: Path):
    from mush.ui.storage_api import _workspace as ws
    return ws(path)


def _err(message: str) -> dict[str, Any]:
    return {"ok": False, "errors": [{"where": "cards", "message": message}]}


def report(path: Path) -> tuple[int, dict[str, Any]]:
    ws = _workspace(path)
    data = cards.load(ws)
    return 200, {"ok": True, "auto": data["auto"], "can_write": cards.can_write(ws), "can_read": apps.ready("trello", cards.account(ws)),
                 "plan": data["plan"], "log": data["log"][::-1][:50], "now": time.time(), "lists": cards.LISTS}


def act(path: Path, action: str, payload: dict[str, Any]) -> tuple[int, dict[str, Any]]:
    ws, key, more = _workspace(path), str(payload.get("key") or ""), {}
    text = lambda name: str(payload.get(name) or "")  # noqa: E731
    try:
        if action == "look":
            with inbox._locked(ws.state / "cards.run.lock", 60):
                cards.look(ws)
        elif action == "auto":
            if payload.get("on") and not cards.can_write(ws):
                return 422, _err("mush has no Trello key that may write: add it on the Sources page")
            cards.change(ws, lambda d: d.update(auto=payload.get("on") is True))
            if payload.get("on") is True:
                more = cards.sync(ws)
        elif action == "apply":
            with inbox._locked(ws.state / "cards.run.lock", 60):
                if key:
                    more = {"done": [cards.confirm(ws, key)]}
                else:
                    wanted = {str(k) for k in payload.get("keys") or []}   # only what the person saw
                    _, found, _ = cards.look(ws)
                    done, problems = cards.apply(ws, [c for c in found if c.key in wanted])
                    more = {"done": done, "problems": problems}
                    cards.look(ws)
        elif action == "draft":
            from mush.flows import real_runtime
            more = {"draft": cards.draft(ws, key, real_runtime(ws, say=lambda s: None).call, text("note"))}
        elif action == "create":
            url, problems = cards.create(ws, key, text("title"), text("text"), text("stage"), text("due"), text("parent"))
            more = {"url": url, "problems": problems}
        elif action == "link":
            more = {"linked": cards.link(ws, key, text("card"))}
            cards.look(ws)
        elif action == "comment":
            more = {"commented": cards.comment(ws, key, text("text"))}
        elif action == "ignore":
            cards.ignore(ws, key)
        else:
            return 404, _err(f"no action '{action}'")
    except KeyError as error:
        return 404, _err(str(error).strip("'\""))
    except (ValueError, apps.AppError) as error:   # CardError, InboxError and TaskError too
        return 422, _err(str(error))
    except Exception as error:   # for example gh is missing
        return 422, _err(f"{type(error).__name__}: {error}"[:300])
    return 200, {**report(path)[1], **{k: v for k, v in more.items() if k not in ("changes", "asks")}}


WATCH = {"thread": None}


def watch(path: Path) -> None:
    """While `mush ui` is open: look every few minutes, so a merge moves its card. It does nothing while the switch is off."""
    def work() -> None:
        while True:
            try:
                ws = _workspace(path)
                if cards.load(ws)["auto"] and cards.can_write(ws):
                    cards.sync(ws)
            except Exception:   # no network now: the next look tries again
                pass
            time.sleep(cards.EVERY)
    WATCH["thread"] = threading.Thread(target=work, daemon=True)
    WATCH["thread"].start()


# ---------------------------------------------------------------- keys


def key_report() -> tuple[int, dict[str, Any]]:
    return 200, {"ok": True, "keys": {name: {"set": apps.key_name(name), "name": names[0]} for name, names in apps.NAMES.items()}}


def set_key(name: str) -> tuple[int, dict[str, Any]]:
    """Open a terminal with `mush key set <NAME>`: the key never passes the page."""
    if name not in {names[0] for names in apps.NAMES.values()}:
        return 404, _err("no such key")
    return open_key(name)


def open_key(name: str) -> tuple[int, dict[str, Any]]:
    from mush.keys import VAR
    if not VAR.fullmatch(name):   # it goes into a command line
        return 422, _err("not the name of a key")
    if sys.platform != "win32":
        return 422, _err(f"open a terminal and run: mush key set {name}")
    import shutil
    shell = shutil.which("pwsh") or shutil.which("powershell") or "powershell"
    subprocess.Popen([shell, "-NoExit", "-Command", f"& '{sys.executable}' -m mush key set {name}"], creationflags=subprocess.CREATE_NEW_CONSOLE)
    return 200, {"ok": True}


def allow_trello(account: str = "") -> tuple[int, dict[str, Any]]:
    """Open the page of Trello where the person allows mush to write. Trello shows the token there; mush does not see it."""
    import webbrowser
    key = apps.key("trello_key", account)
    if not key or not re.fullmatch(r"[0-9a-f]{32}", key):
        return 422, _err("no Trello API key is set: add it first")
    webbrowser.open("https://trello.com/1/authorize?" + urllib.parse.urlencode(
        {"expiration": "never", "name": "mush cards", "scope": "read,write", "response_type": "token", "key": key}))
    return 200, {"ok": True}
