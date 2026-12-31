"""The steps that really ran in a run, for the map of a task: read from its events, with no model call. A step that ran
again is there again: work, gate failed, work, gate, review, your yes.

Each step is {name, state, note}. States: done, failed, running, waiting, none (it did not end, or nobody answered)."""

from __future__ import annotations

import functools
import re
from pathlib import Path

from mush.flows import runs

STEP = re.compile(r"^\d+ ([\w-]+)")            # "4 write", "5 review round 1", "1 work review"
AGAIN = re.compile(r"^(attempt|turn) \d+ of")  # a step starts, or starts again after a check
CHECK = re.compile(r"^(gate|proof|review|debts)-on-done(?: runs on|: (done|failed): ?(.*))", re.S)
YES, STUCK, GATE, GOAL = "your yes", "stuck", "gate", "your yes to the goal"
NAMES = {"planner": "interview", "critique": "plan review", "review-judge": "judge", "approve": YES}
NO_GOAL = re.compile(r"no test goals|has no goal|no goal check")
ENDS = ("blocked", "failed", "rejected")       # events of mush itself: the run cannot go on
MOST, HEAD = 14, 4                             # a longer run shows its first and its last steps


def of(folder: Path) -> list[dict[str, str]]:
    data = runs.summary(folder) or {}
    if not data or data.get("flow") == runs.CHAT:
        return []
    try:
        stat = (folder / "events.jsonl").stat()
    except OSError:
        return []
    return [dict(s) for s in _steps(folder, runs.shown_status(folder, data)[0], stat.st_mtime_ns, stat.st_size)]


@functools.lru_cache(maxsize=1024)
def _steps(folder: Path, status: str, changed: int, size: int) -> list[dict[str, str]]:
    """`changed` and `size`: a log that grew is read again."""
    try:
        events = runs.Run(folder, {}).events()
    except (OSError, ValueError):   # a line that was cut when the process ended
        return []
    return fold(read(events, status))


def read(events: list[dict], status: str) -> list[dict[str, str]]:
    out: list[dict[str, str]] = []
    main = ""   # the step of the flow that works; its checks come after it

    def add(name: str, state: str = "running", note: str = "") -> None:
        if out and (out[-1]["state"] == "running" or out[-1]["state"] == "waiting" and out[-1]["name"] != YES):   # the next step starts: this one ended
            out[-1]["state"] = "done"
        out.append({"name": name, "state": state, "note": note[:200]})

    def result(name: str, state: str, note: str = "") -> None:
        """The result of a check: it can have a step already, from its start."""
        if out and out[-1]["name"] == name and out[-1]["state"] == "running":
            out[-1].update(state=state, note=note[:200])
        else:
            add(name, state, note)

    for event in events:
        step, text = str(event.get("step") or ""), str(event.get("text") or "")
        if check := CHECK.match(text) if step == "trigger" else None:
            name, state, note = check[1], check[2], check[3] or ""
            if name == "review":
                result(name, state or "running", note)
            elif state == "failed" and name != GATE:   # the gate writes its own lines
                result(name, state, note)
            elif name == "proof" and state and not NO_GOAL.search(note):
                result("goal check", state, note)
        elif text.startswith("agent.stuck"):
            if not out or out[-1]["name"] != STUCK:
                add(STUCK, "failed", text.removeprefix("agent.stuck: "))
        elif step == "waiting":
            if text.startswith("Is this the goal?"):
                add(GOAL, "waiting")
                main = GOAL
            elif "accept the change?" in text or text.startswith("approve and continue"):
                if not out or out[-1]["name"] != YES:
                    add(YES, "waiting")
                main = YES
            elif out and out[-1]["state"] == "running":
                out[-1]["state"] = "waiting"
        elif step == "goal" and text.startswith("agreed: "):
            if out and out[-1]["name"] == GOAL:
                out[-1].update(state="done", note=text[8:208])
            else:
                add(GOAL, "done", text[8:])
            main = GOAL
        elif step in ENDS:
            if not out or out[-1]["state"] != "failed":
                add("secret check" if text.startswith("a secret") else step, "failed", text)
        elif found := STEP.match(step):
            name = NAMES.get(found[1], found[1])
            if text == "running the gate" or text.startswith("running the gate of"):
                if name not in (main, GATE):
                    add(name)
                    main = name
                add(GATE)
            elif text in ("gate passed", "gate failed"):
                result(GATE, "failed" if text == "gate failed" else "done")
                if main == "test-first" and text == "gate failed":   # the new test must fail before the fix
                    out[-1].update(name="test fails first", state="done")
            elif name == YES:
                if not out or out[-1]["name"] != YES:
                    add(YES)
                out[-1]["state"], main = "done" if "? yes" in text else "none", YES
            elif name != main or AGAIN.match(text) and out[-1]["name"] != name:
                add(name)
                main = name
            elif out[-1]["name"] == name and out[-1]["state"] == "waiting":   # the person answered
                out[-1]["state"] = "running"
            if name == "review" and re.match(r"\d+ finding\(s\) to fix", text) and out[-1]["name"] == name:
                out[-1].update(state="failed", note=text)
    return _end(out, status)


def _end(out: list[dict[str, str]], status: str) -> list[dict[str, str]]:
    asked = [i for i, s in enumerate(out) if s["name"] == YES and s["state"] == "waiting"]
    for i in asked:
        rest = out[i + 1:]
        if not rest:
            break
        if i == asked[-1] and status != "running" and all(s["name"] in ("work", GATE, "review", "proof") and s["state"] != "failed" for s in rest):
            del out[i + 1:]   # after the yes mush runs the same checks once more
            break
        out[i].update(name="your answer", state="done")
    if out and out[-1]["state"] in ("running", "waiting") and status not in ("running", out[-1]["state"]):
        out[-1]["state"] = {"done": "done", "failed": "failed", "waiting": "waiting"}.get(status, "none")
    return out


def fold(steps: list[dict[str, str]]) -> list[dict[str, str]]:
    if len(steps) <= MOST:
        return steps
    tail = MOST - HEAD - 1
    return [*steps[:HEAD], {"name": f"{len(steps) - HEAD - tail} more steps", "state": "none", "note": "Open the run to see all steps."}, *steps[-tail:]]
