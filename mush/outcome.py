"""What a run reached, for its color on the pages: from the saved state and events, with no model call. How it ended (closed
by the person, a killed process) does not matter; the status of the run stays as it is.

| Result | When |
|---|---|
| done | the run ended done, or only the person's last yes was missing and every check had passed |
| partial | it made something (changed files, a review, a plan), but its checks did not finish |
| none | it ended before it made anything, or the person said no |
| failed | a check failed, the agent was stuck, findings are open, or the run failed |

A run that works or waits has its status as result.
"""

from __future__ import annotations

import functools
import re
from pathlib import Path

from mush import recap
from mush.flows import runs

ACCEPT = "every check passed; accept the change?"
MISSING = "these checks did not run"
BY_PERSON = ("stopped by the person", "the person stopped the run", "stopped by the user", "stopped by hand", "stopped by mush migrate")
REPORTS = ("review.md", "plan.md")   # what a flow writes that changes no code
NO_CODE = ("review", "plan")
CHECK = re.compile(r"gate (passed|failed)$|(?:gate|proof|review)-on-done: (done|failed)")


def of(folder: Path, data: dict) -> tuple[str, str]:
    """(result, why) of a run; `data` may be its summary."""
    status, reason = runs.shown_status(folder, data)
    if status in ("done", "running", "waiting", ""):
        return status, ""
    if status not in ("stopped", "interrupted"):
        return "failed", reason
    if status == "stopped" and reason.startswith("not approved:"):
        return "none", "you did not approve it" + reason.removeprefix("not approved").rstrip()
    if status == "stopped" and reason != recap.CLOSED and not reason.startswith(BY_PERSON):
        return "failed", reason
    marks = []
    for name in ("state.json", runs.PACKED, "events.jsonl"):
        try:
            stat = (folder / name).stat()
            marks.append((stat.st_mtime_ns, stat.st_size))
        except OSError:
            marks.append(None)
    return _ended(folder, tuple(marks))


@functools.lru_cache(maxsize=1024)
def _ended(folder: Path, marks: tuple) -> tuple[str, str]:
    """A run that nobody finished: what it had at that time. `marks`: a changed file is read again."""
    data = runs.read_state(folder) or {}
    texts = _texts(folder, data)
    last = texts[-1].removeprefix("run.wait: ") if texts else ""
    if ACCEPT in last:
        return "done", "every check passed; only your last yes was missing"
    if last.startswith("stuck:"):
        return "failed", last.split(" Resume with ")[0].split(" The person decides")[0][:300]
    if last.startswith("the security review rates"):
        return "failed", "the security review rates a finding high"
    free = data.get("free") or {}
    # The events come first: a process that was killed did not save the result of its last check in the state.
    checks = [m.group(1) or m.group(2) for text in texts if (m := CHECK.match(text))]
    if (checks[-1] if checks else free.get("gate")) == "failed":
        return "failed", "its last check failed"
    flow = data.get("flow", "")
    if flow in NO_CODE:
        if any((folder / name).is_file() for name in REPORTS):
            return "partial", "it wrote its result, but " + ("some checks did not run" if last.startswith(MISSING) else "it did not end")
        return "none", "it ended before it wrote a result"
    wrote = any(t.get("files") for t in free.get("turns") or [] if isinstance(t, dict))
    wrote = wrote or any(c.get("role") in recap.WRITES and c.get("role") != "free" and c.get("ok") for c in data.get("calls") or [])
    if wrote:
        return "partial", "code changed, but its checks did not finish"
    return "none", "it ended before it changed anything"


def _texts(folder: Path, data: dict) -> list[str]:
    """What happened before the run was closed, oldest first."""
    try:
        events = runs.Run(folder, data).events()
    except (OSError, ValueError):   # a line that was cut when the process ended
        return []
    texts = [str(event.get("text") or "") for event in events]
    return [t for t in texts if t and not t.startswith((recap.CLOSED, *BY_PERSON))]
