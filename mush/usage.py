"""How much of each subscription is used, shared by every hub of this user: ~/.mush/usage.json (plan: models, step 1).

After each call, the CLI reports the windows of its subscription: the share used and the reset time.

| CLI    | where                                                          | windows                         |
|--------|----------------------------------------------------------------|---------------------------------|
| claude | `rate_limit_event` in the stream-json output                   | five_hour, seven_day            |
| codex  | the `rate_limits` of the last `token_count` line of the session | primary (300 min), secondary    |
|        | log; the call prints it after codex ends (`agents.command`)     | (10,080 min)                    |

The numbers include the person's own use outside mush (the same account). A window whose reset time has passed
counts as empty. A subscription key is the one of `mush.health`.
"""

from __future__ import annotations

import json
import os
import tempfile
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from mush import health

LENGTH = {"5h": timedelta(hours=5), "7d": timedelta(days=7)}
CLAUDE_NAMES = {"five_hour": "5h", "seven_day": "7d"}


def path() -> Path:
    return health.STATE / "usage.json"


def _name(minutes: int) -> str:
    if minutes == 300:
        return "5h"
    if minutes == 10080:
        return "7d"
    return f"{minutes // 60}h" if minutes % 60 == 0 else f"{minutes}m"


def _time(epoch: Any) -> str | None:
    try:
        return datetime.fromtimestamp(float(epoch)).isoformat(timespec="minutes")
    except (TypeError, ValueError, OverflowError, OSError):
        return None


def _share(value: Any) -> float | None:
    return float(value) if isinstance(value, (int, float)) and not isinstance(value, bool) and 0 <= value <= 1 else None


def windows(cli: str, event: dict[str, Any]) -> dict[str, Any] | None:
    """{"windows": {"5h": {"used": 0.02, "resets": "2026-12-19T03:00"}, ...}, "extra": bool} from one CLI event,
    or None when the event has no limits."""
    if cli == "claude" and event.get("type") == "rate_limit_event":
        info = event.get("rate_limit_info") or {}
        found: dict[str, dict[str, Any]] = {}
        for raw, window in (info.get("unifiedWindows") or {}).items():
            if not isinstance(window, dict):
                continue
            used = _share(window.get("utilization"))
            if used is not None:
                found[CLAUDE_NAMES.get(raw, raw)] = {"used": used, "resets": _time(window.get("resetsAt"))}
        if not found and (kind := info.get("rateLimitType")) and (used := _share(info.get("utilization"))) is not None:
            found[CLAUDE_NAMES.get(kind, kind)] = {"used": used, "resets": _time(info.get("resetsAt"))}
        return {"windows": found, "extra": bool(info.get("isUsingOverage"))} if found else None
    if cli == "codex":
        payload = event.get("payload") if isinstance(event.get("payload"), dict) else event
        limits = payload.get("rate_limits") if isinstance(payload, dict) else None
        if not isinstance(limits, dict):
            return None
        found = {}
        for key in ("primary", "secondary"):
            window = limits.get(key)
            if not isinstance(window, dict) or not isinstance(window.get("used_percent"), (int, float)):
                continue
            minutes = int(window.get("window_minutes") or 0)
            found[_name(minutes) if minutes else key] = {"used": min(max(window["used_percent"] / 100, 0.0), 1.0),
                                                        "resets": _time(window.get("resets_at"))}
        return {"windows": found, "extra": False} if found else None
    return None


def load() -> dict[str, dict[str, Any]]:
    try:
        data = json.loads(health._retry(lambda: path().read_text(encoding="utf-8")))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def _save(data: dict[str, dict[str, Any]]) -> None:
    path().parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path().parent, prefix="usage-", suffix=".tmp")
    with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as out:
        json.dump(data, out, indent=2, sort_keys=True)
    try:
        health._retry(lambda: os.replace(tmp, path()))
    finally:
        Path(tmp).unlink(missing_ok=True)


def record(key: str, report: dict[str, Any], now: datetime | None = None) -> None:
    """Keep the newest report of a subscription. Windows the report does not name stay as they were."""
    now = now or datetime.now()
    with health.LOCK:
        data = load()
        entry = data.get(key) if isinstance(data.get(key), dict) else {}
        old = entry.get("windows") if isinstance(entry.get("windows"), dict) else {}
        data[key] = {"windows": {**old, **report["windows"]}, "extra": report.get("extra", False),
                     "updated": now.isoformat(timespec="minutes")}
        _save(data)


def pace(name: str, resets: str | None, now: datetime) -> float | None:
    """The share of the window that is gone by now: the used share is on pace when it is the same."""
    length = LENGTH.get(name)
    if length is None or not resets:
        return None
    try:
        left = datetime.fromisoformat(resets) - now
    except ValueError:
        return None
    return min(max(1 - left / length, 0.0), 1.0)


def current(now: datetime | None = None) -> dict[str, dict[str, Any]]:
    """The saved state, with each window whose reset time has passed shown as empty."""
    now = now or datetime.now()
    out: dict[str, dict[str, Any]] = {}
    for key, entry in load().items():
        if not isinstance(entry, dict) or not isinstance(entry.get("windows"), dict):
            continue
        shown = {}
        for name, window in entry["windows"].items():
            resets = window.get("resets")
            try:
                passed = bool(resets) and datetime.fromisoformat(resets) <= now
            except ValueError:
                passed = False
            shown[name] = {"used": 0.0 if passed else float(window.get("used") or 0), "resets": None if passed else resets,
                           "pace": None if passed else pace(name, resets, now), "reset": passed}
        out[key] = {**entry, "windows": shown}
    return out


def _when(resets: str | None, now: datetime) -> str:
    if not resets:
        return "reset"
    at = datetime.fromisoformat(resets)
    left = at - now
    hours, minutes = divmod(max(int(left.total_seconds() // 60), 0), 60)
    span = f"{hours // 24}d {hours % 24}h" if hours >= 24 else f"{hours}h {minutes:02d}m"
    day = at.strftime("%H:%M") if at.date() == now.date() else at.strftime("%a %H:%M")
    return f"resets in {span} ({day})"


def lines(now: datetime | None = None) -> list[str]:
    """`mush usage`: one block per subscription."""
    now = now or datetime.now()
    state = current(now)
    marks = {key: mark for key in health.load() if (mark := health.down(key, now))}
    if not state and not marks:
        return ["no usage yet: the windows show after the first call of each subscription"]
    out: list[str] = []
    for key in sorted({*state, *marks}):
        entry = state.get(key) or {"windows": {}, "updated": "never (this CLI does not report its limits)"}
        extra = "; paid extra usage is ON" if entry.get("extra") else ""
        out.append(f"{key} (updated {str(entry.get('updated', '?')).replace('T', ' ')}{extra})")
        if key in marks:
            out.append(f"  DOWN until {marks[key]['until'].replace('T', ' ')}: {marks[key]['why'][:100]}")
        for name in sorted(entry["windows"], key=lambda n: (LENGTH.get(n, timedelta.max), n)):
            window = entry["windows"][name]
            bar = "#" * round(window["used"] * 20)
            on_pace = f", pace {window['pace']:.0%}" if window.get("pace") is not None else ""
            out.append(f"  {name:>3} [{bar:<20}] {window['used']:>4.0%} used{on_pace}, {_when(window['resets'], now)}")
    return out
