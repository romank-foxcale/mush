"""Which subscriptions are down, shared by every hub of this user: ~/.mush/health.json (SPEC: Agents, Fallback).

A usage limit or a broken login is a fact about a subscription, not about one run: when Cursor is out of tokens in
one hub, it is out in all of them. So a failed call is classified first:

| class     | example                                    | what mush does                                         |
|-----------|--------------------------------------------|--------------------------------------------------------|
| quota     | usage limit, 429, quota exceeded           | the subscription is down until its reset (default 1 h) |
| login     | OAuth token revoked, not logged in         | the subscription is down until `mush health clear`     |
| transient | 5xx, overloaded, connection reset          | the same agent once more after a short wait            |
| stuck     | mush's timeout, the tool-call cap          | the next agent; only this run skips the agent          |
| other     | anything else                              | the next agent; only this run skips the agent          |

A subscription is the CLI and its login (two claude agents with other models share one), or an api and its key.
A successful call clears its mark: the limit was reset earlier than mush thought.
"""

from __future__ import annotations

import json
import os
import re
import tempfile
import threading
import time
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

STATE = Path.home() / ".mush"
QUOTA_COOLDOWN = timedelta(hours=1)  # when the error does not say when the limit resets
LOGIN_COOLDOWN = timedelta(days=7)  # a broken login does not heal itself; `mush health clear` ends it
MIN_COOLDOWN, MAX_COOLDOWN = timedelta(minutes=5), timedelta(days=8)
TRANSIENT_WAIT = 20.0  # seconds before the one retry of a transient error
# Windows cannot replace or open a file while another reader or writer has it open (parallel reviewers, two hubs):
# each file operation tries again for up to RETRY_SECONDS
RETRY_SECONDS = 3.0
LOCK = threading.Lock()  # one read-modify-write at a time in this process

QUOTA = re.compile(r"usage limit|rate[ _-]?limit|hit your limit|limit reached|quota|too many requests|\b429\b|"
                   r"insufficient[ _]credits|out of (credits|tokens)|credit balance|resource[ _]exhausted|"
                   r"exceeded your|weekly limit|spend limit", re.I)
LOGIN = re.compile(r"authenticat|oauth|not logged in|log ?in again|unauthori[sz]ed|\b401\b|\b403\b|invalid api key|"
                   r"token (revoked|expired)|no login", re.I)
TRANSIENT = re.compile(r"\b5\d\d\b|overloaded|internal server error|bad gateway|service unavailable|"
                       r"connection (reset|refused|closed|error)|econnreset|network|reconnecting|temporarily", re.I)
STUCK = re.compile(r"^timed out after \d+ s(?: without progress)?$|^stopped at the cap of \d+ tool calls$")
UNITS = {"s": 1, "sec": 1, "second": 1, "m": 60, "min": 60, "minute": 60, "h": 3600, "hr": 3600, "hour": 3600,
         "d": 86400, "day": 86400}


def classify(error: str) -> str:
    """quota, login, transient, stuck or other. The order matters: a 429 may say "temporarily", a quota error may
    mention the network."""
    text = " ".join(error.split())
    if STUCK.match(text):
        return "stuck"
    if QUOTA.search(text):
        return "quota"
    if LOGIN.search(text):
        return "login"
    if TRANSIENT.search(text):
        return "transient"
    return "other"


def reset_time(error: str, now: datetime) -> datetime | None:
    """When the limit resets, if the error says so: an epoch after `|` (Claude), "in 2 hours 5 minutes", "after 90
    seconds", or a clock time ("at 3:45 PM", "resets 3pm"; the next one after now). None: the error does not say."""
    epoch = re.search(r"\|(\d{10})\b", error)
    if epoch:
        return datetime.fromtimestamp(int(epoch.group(1)))
    span = re.search(r"(?:in|after)\s+((?:\d+\s*[a-z]+[\s,]*(?:and\s+)?)+)", error, re.I)
    if span:
        seconds = 0
        for amount, unit in re.findall(r"(\d+)\s*([a-z]+)", span.group(1), re.I):
            factor = UNITS.get(unit.lower().rstrip("s") or "s", UNITS.get(unit.lower()))
            if factor is None:
                break
            seconds += int(amount) * factor
        else:
            if seconds:
                return now + timedelta(seconds=seconds)
    clock = re.search(r"(?:at|resets?)\s+(\d{1,2})(?::(\d{2}))?\s*([ap]\.?m\.?)?(?![\d:])", error, re.I)
    if clock:
        hour, minute, half = int(clock.group(1)), int(clock.group(2) or 0), (clock.group(3) or "").lower()
        if half.startswith("p") and hour < 12:
            hour += 12
        if half.startswith("a") and hour == 12:
            hour = 0
        if hour < 24 and minute < 60:
            at = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
            return at if at > now else at + timedelta(days=1)
    return None


def subscription(spec: dict[str, Any]) -> str:
    """The key of the agent's subscription in health.json."""
    if "cli" in spec:
        return spec["cli"] + (f" ({spec['login']})" if spec.get("login") else "")
    return f"{spec['api']} api ({spec.get('key_env') or spec.get('base_url') or 'default key'})"


def path() -> Path:
    return STATE / "health.json"


def _retry(action):
    """Run a file action; a PermissionError (Windows: the file is open elsewhere) is tried again for a while."""
    end = time.monotonic() + RETRY_SECONDS
    while True:
        try:
            return action()
        except PermissionError:
            if time.monotonic() > end:
                raise
            time.sleep(0.05)


def load() -> dict[str, dict[str, str]]:
    try:
        data = json.loads(_retry(lambda: path().read_text(encoding="utf-8")))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def save(data: dict[str, dict[str, str]]) -> None:
    """Write through a temporary file and a rename: another hub may read it at the same time."""
    path().parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path().parent, prefix="health-", suffix=".tmp")
    with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as out:
        json.dump(data, out, indent=2, sort_keys=True)
    try:
        _retry(lambda: os.replace(tmp, path()))
    finally:
        Path(tmp).unlink(missing_ok=True)


def down(key: str, now: datetime | None = None) -> dict[str, str] | None:
    """The mark of a subscription that is down now ({"why", "until", "class"}), or None."""
    mark = load().get(key)
    if not mark:
        return None
    try:
        until = datetime.fromisoformat(mark["until"])
    except (KeyError, ValueError):
        return None
    return mark if until > (now or datetime.now()) else None


def mark(key: str, kind: str, error: str, now: datetime | None = None) -> dict[str, str]:
    """Mark a subscription down after a quota or login error; returns the mark."""
    now = now or datetime.now()
    if kind == "login":
        until = now + LOGIN_COOLDOWN
    else:
        until = reset_time(error, now) or now + QUOTA_COOLDOWN
        until = min(max(until, now + MIN_COOLDOWN), now + MAX_COOLDOWN)
    entry = {"class": kind, "why": " ".join(error.split())[:200], "until": until.isoformat(timespec="minutes"),
             "since": now.isoformat(timespec="minutes")}
    with LOCK:
        data = load()
        data[key] = entry
        save(data)
    return entry


def clear(key: str | None = None) -> list[str]:
    """Clear one subscription's mark, or all of them; returns the cleared keys."""
    with LOCK:
        data = load()
        keys = [k for k in data if key is None or k == key]
        for k in keys:
            del data[k]
        if keys:
            save(data)
    return keys


def ok(key: str) -> None:
    """A call on this subscription worked: it is not down any more."""
    if key in load():
        clear(key)


def describe(mark: dict[str, str]) -> str:
    """"usage limit reached (until 14:00)" for a switch line."""
    until = mark["until"].replace("T", " ")
    if until[:10] == datetime.now().isoformat()[:10]:
        until = until[11:]
    hint = "; log in again, then `mush health clear`" if mark.get("class") == "login" else ""
    return f"{mark['why'][:120]} (down until {until}{hint})"
