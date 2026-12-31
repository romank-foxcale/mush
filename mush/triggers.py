"""Events and hooks (plans/triggers.md, plans/hooks-ui.md).

An event is a thing that happens at a border that mush controls. The list is closed: a flow cannot invent one.
A hook is When -> Does: `[hooks.<name>]` with `on = [<event>, ...]`, an optional `match` filter, and `run` (a command
on the host) or `flow` (a flow; its agents run in Docker). When an event of a run matches, mush runs the hook in the
run's folder and waits for its result. (Before hooks, a flow's Start node held `on` and `match`; that still works for
one release, and `mush migrate` moves it.)

| result | what |
|---|---|
| the trigger run ends `done` | a pass |
| it ends another way | a fail: its last output goes back (for `agent.done` in a step flow, as the gate output of the attempt) |

Rules: the matching flows run in name order, and the first that fails stops the rest. A trigger run never starts
another trigger (no loops). Every event and every trigger, with why it ran or why not, is in the run record
(`triggers`) and in the Activity feed.
"""

from __future__ import annotations

import fnmatch
from datetime import datetime
from typing import Any

EVENTS: dict[str, str] = {
    "task.start": "a task comes in, before the work starts",
    "agent.done": "an agent says its work is done",
    "gate.fail": "the gate fails",
    "gate.pass": "the gate passes",
    "before.push": "a push or a pull request is about to go out",
    "memory.change": "a fact, a lesson or a dictionary row is proposed",
    "run.wait": "the run stops and waits for the person",
    "run.end": "the run ends",
    "agent.stuck": "an agent makes no progress",
    "routine.manual": "the person starts a routine",
    "routine.timer": "a timer starts a routine",
    "proof.fail": "a result does not meet its fixed test goals",
}
MATCH_KEYS = ("flow", "area", "files", "model", "try")
BUILTIN = ("gate-on-done", "review-on-done", "debts-on-done", "goal-on-start", "task-on-run", "lessons-on-end")  # the checks on agent.done that can be turned off
OLD_NAMES = {"intake": "goal-on-start"}   # an old name in a mush.toml still works
BUILTIN_HOOKS: dict[str, tuple[str, str]] = {  # name -> (event, what it does); only `off` can be set
    "task-on-run": ("task.start", "a chat that works on one task and starts a run for another one: mush asks the person "
                                  "first (\"This leaves T022 and starts T018\")"),
    "goal-on-start": ("task.start", "you agree on the goal before any code: what must be there at the end, what is not part "
                                    "of it, and how to check it; a task that has a goal gets no question"),
    "debts-on-done": ("agent.done", "the plan and the final reply must name each open debt and issue of the task "
                                    "(fixed, or left with a reason); one not named goes back to the agent"),
    "gate-on-done": ("agent.done", "run the gate, only for the changed repos; a change of docs only skips it"),
    "proof-on-done": ("agent.done", "check the result against the agreed goal and the fixed test goals; one not met goes "
                                    "back to the agent"),
    "review-on-done": ("agent.done", "after the gate passes, one reviewer checks the change against the task and its "
                                      "\"Done when\"; a risky change also gets a reviewer of the other model family; "
                                      "the judge verifies each finding"),
    "yes-on-push": ("before.push", "ask the person before a push or a pull request"),
    "ship-check": ("before.push", "the gate result is for the commit that goes out (else the gate runs again), no "
                                  "secret in the branch, the files outside the task's areas, the evidence in the PR body"),
    "yes-on-memory": ("memory.change", "ask the person before a fact, a lesson or a word is saved"),
    "lessons-on-end": ("run.end", "a review finding seen in two tasks is proposed as a rule; one a rule already "
                                  "says, as a check; the proposals wait in `mush calibrate`"),
}
ALWAYS_ON = ("proof-on-done", "yes-on-push", "ship-check", "yes-on-memory")
DOCS = ("*.md", "docs/*", "plans/*", "memory/*", "notes/*")  # changed files that are docs: no gate, no review
LEGACY = ("manual", "trello", "github")  # `on` as one text: the triggers that exist before events


def listens(node: dict[str, Any]) -> list[str]:
    """The events a Start node listens to (none for a legacy `on`)."""
    on = node.get("on")
    return [e for e in on if isinstance(e, str)] if isinstance(on, list) else []


def problems(node: dict[str, Any]) -> list[str]:
    """What is wrong with an event Start node (`on` is a list)."""
    out = []
    on = node.get("on")
    if not on or not all(isinstance(e, str) for e in on):
        return ["on is a list of events: " + ", ".join(EVENTS)]
    out += [f"unknown event '{e}'; the events are {', '.join(EVENTS)}" for e in on if e not in EVENTS]
    match = node.get("match", {})
    if not isinstance(match, dict):
        return [*out, "match is a table: " + ", ".join(MATCH_KEYS)]
    for key, value in match.items():
        if key not in MATCH_KEYS:
            out.append(f"match.{key}: unknown test; the tests are {', '.join(MATCH_KEYS)}")
        elif key == "try":
            if type(value) is not int or value < 1:
                out.append("match.try: a whole number from 1 (the try number at least)")
        elif not (isinstance(value, str) and value) and not (isinstance(value, list) and value and all(isinstance(v, str) and v for v in value)):
            out.append(f"match.{key}: a text or a list of texts")
    return out


def _many(value: Any) -> list[str]:
    return [value] if isinstance(value, str) else list(value)


def matches(match: dict[str, Any], context: dict[str, Any]) -> tuple[bool, str]:
    """Whether the event's context passes every test of `match`, and why (for the record)."""
    why = []
    for key, want in match.items():
        if key == "try":
            have = int(context.get("try") or 1)
            if have < want:
                return False, f"try {have} < {want}"
            why.append(f"try {have} >= {want}")
        elif key == "files":
            files = [str(f) for f in context.get("files") or []]
            hit = [f for f in files if any(fnmatch.fnmatch(f, g) for g in _many(want))]
            if not hit:
                return False, f"no changed file matches {', '.join(_many(want))}"
            why.append(f"files {', '.join(hit[:3])}" + (f" and {len(hit) - 3} more" if len(hit) > 3 else ""))
        elif key == "area":
            have = set(context.get("areas") or [])
            if not have & set(_many(want)):
                return False, f"area is not {', '.join(_many(want))}"
            why.append(f"area {', '.join(sorted(have & set(_many(want))))}")
        else:
            have = context.get(key)
            if have not in _many(want):
                return False, f"{key} {have or 'none'} is not {', '.join(_many(want))}"
            why.append(f"{key} {have}")
    return True, "; ".join(why) or "no match tests"


def listeners(config, event: str) -> list[tuple[str, dict[str, Any]]]:
    """(flow name, Start node) of each configured flow that listens to the event, in name order."""
    out = []
    flows = config.data.get("flows", {}) if isinstance(config.data.get("flows"), dict) else {}
    for name in sorted(flows):
        nodes = flows[name].get("nodes") if isinstance(flows[name], dict) else None
        start = next((n for n in nodes or [] if isinstance(n, dict) and n.get("start")), None)
        if start and event in listens(start):
            out.append((name, start))
    return out


def docs(data: dict[str, Any]) -> tuple[str, ...]:
    table = data.get("triggers") if isinstance(data.get("triggers"), dict) else {}
    value = table.get("docs")
    return tuple(value) if isinstance(value, list) and all(isinstance(v, str) for v in value) else DOCS


def is_doc(path: str, patterns: tuple[str, ...]) -> bool:
    name = path.replace("\\", "/")
    return any(fnmatch.fnmatch(name, p) or fnmatch.fnmatch(name.rsplit("/", 1)[-1], p) for p in patterns)


def turned_off(data: dict[str, Any]) -> set[str]:
    """The built-in hooks that are off: `off = true` in `[hooks.<name>]`, or the old `[triggers] off` list."""
    table = data.get("triggers") if isinstance(data.get("triggers"), dict) else {}
    value = table.get("off")
    out = {v for v in value if isinstance(v, str)} if isinstance(value, list) else set()
    hooks = data.get("hooks") if isinstance(data.get("hooks"), dict) else {}
    return {OLD_NAMES.get(n, n) for n in out} | {OLD_NAMES.get(n, n) for n, h in hooks.items() if OLD_NAMES.get(n, n) in BUILTIN and isinstance(h, dict) and h.get("off") is True}


def hooks_for(config, event: str) -> list[tuple[str, dict[str, Any]]]:
    """(hook name, hook) of each hook that listens to the event and is on, in name order. A flow whose Start node
    still holds `on` (the shape before hooks) counts as a hook with the flow's name."""
    data = config.data
    table = data.get("hooks") if isinstance(data.get("hooks"), dict) else {}
    out = {name: hook for name, hook in table.items()
           if name not in BUILTIN_HOOKS and name not in OLD_NAMES and isinstance(hook, dict) and not hook.get("off")
           and event in (hook.get("on") if isinstance(hook.get("on"), list) else [])}
    for name, start in listeners(config, event):
        out.setdefault(name, {"flow": name, "on": start.get("on"), "match": start.get("match") or {}, "legacy": True})
    return sorted(out.items())


def routine_hooks(config, flow: str, event: str) -> list[str]:
    """The hooks that start this flow on a routine event (`mush run` and `mush poll` use them)."""
    return [name for name, hook in hooks_for(config, event) if hook.get("flow") == flow]


def settings_problems(data: dict[str, Any]) -> list[tuple[str, str]]:
    """`[triggers]`: `off` (built-in triggers) and `docs` (path patterns)."""
    table = data.get("triggers", {})
    if not isinstance(table, dict):
        return [("triggers", "a table: off, docs")]
    out = []
    off = table.get("off", [])
    if not isinstance(off, list) or not all(isinstance(v, str) for v in off):
        out.append(("triggers.off", f"a list of built-in triggers: {', '.join(BUILTIN)}"))
    else:
        out += [("triggers.off", f"'{v}' is not a built-in trigger that can be turned off; they are {', '.join(BUILTIN)}")
                for v in off if v not in BUILTIN and v not in OLD_NAMES]
    docs_value = table.get("docs", [])
    if not isinstance(docs_value, list) or not all(isinstance(v, str) and v for v in docs_value):
        out.append(("triggers.docs", "a list of path patterns, for example \"*.md\" or \"docs/*\""))
    return out


def changed_repos(repos: dict[str, str], folder, files: list[str]) -> set[str] | None:
    """The repos a change touches (the gate checks only them); None when the trail is one repo."""
    if len(repos) <= 1:
        return None
    return {repo for repo, prefix in prefixes(repos, folder).items()
            if not prefix or any(f.replace("\\", "/").startswith(prefix + "/") for f in files)} or None


def prefixes(repos: dict[str, str], folder) -> dict[str, str]:
    """repo -> its folder in the trail, "" when the repo is the trail itself. A repo outside the trail is left out."""
    from pathlib import Path
    out = {}
    for repo, path in repos.items():
        try:
            prefix = Path(path).resolve().relative_to(Path(folder).resolve()).as_posix()
        except ValueError:
            continue
        out[repo] = "" if prefix == "." else prefix
    return out


def summary(event: str, data: dict[str, Any]) -> str:
    text = str(data.get("text") or data.get("reason") or "").strip().splitlines()
    files = data.get("files") or []
    parts = [text[0][:160]] if text else []
    if files:
        parts.append(f"{len(files)} changed file(s)")
    return f"{event}: " + ("; ".join(parts) or EVENTS[event])


def fire(flow, event: str, data: dict[str, Any] | None = None) -> list[dict[str, Any]]:
    """Record the event in the run and run the trigger flows that match it. Returns the trigger results
    ({flow, run, status, why, output}); a failed one is the last."""
    from mush.flows import engine
    assert event in EVENTS, event
    data = dict(data or {})
    builtin = data.pop("builtin", [])  # [(name, check)]: built-in checks that run first; check() -> (status, why, output)
    context = {"flow": flow.data.get("flow"), "areas": flow.data.get("areas") or [], "files": data.get("files") or [],
               "model": data.get("model"), "try": data.get("try")}
    record = {"event": event, "time": datetime.now().isoformat(timespec="seconds"),
              "node": (getattr(flow, "node", None) or {}).get("id"), "summary": summary(event, data), "triggers": []}
    with flow.lock:
        flow.data.setdefault("triggers", []).append(record)
    flow.event("event", record["summary"])
    if flow.data.get("trigger_of"):  # a trigger run never starts another trigger
        flow.run.save()
        return []
    results = []
    off = turned_off(flow.config.data)
    for name, check in builtin:
        entry = {"flow": name, "builtin": True}
        record["triggers"].append(entry)
        if name in off:
            entry.update(status="skipped", why="turned off")
            flow.event("trigger", f"{name} not run: turned off")
            continue
        flow.event("trigger", f"{name} runs on {event}")
        try:
            status, why, text = check()
        except engine.Stop:
            raise
        except Exception as error:
            status, why, text = "failed", "the check could not run", f"{type(error).__name__}: {error}"
        entry.update(status=status, why=why, output=text)
        flow.event("trigger", f"{name}: {status}: {why}")
        results.append(entry)
        if status != "done":
            flow.run.save()
            return results
    for name, hook in hooks_for(flow.config, event):
        ok, why = matches(hook.get("match") or {}, context)
        target = hook.get("flow")
        entry = {"hook": name, "flow": target or name, "why": why, "status": "skipped" if not ok else "running"}
        if not target:
            entry["command"] = True
        record["triggers"].append(entry)
        if not ok:
            flow.event("trigger", f"{name} not run: {why}")
            continue
        flow.event("trigger", f"{name} runs on {event}: {why}")
        flow.run.save()
        if not target:  # a command hook: on the host, with the trust rule of mush.hooks
            from mush import hooks as commands
            try:
                done, text = commands.run(flow, [name])
                entry.update(status="done" if done else "failed", output=text)
            except Exception as error:
                entry.update(status="failed", output=f"{type(error).__name__}: {error}")
        else:
            task = f"{record['summary']}\n\n{data.get('text') or ''}".strip()
            try:
                sub = engine.start(flow.rt, target, task, engine.Options(yes=flow.opts.yes, new=True),
                                   extra={"folder": flow.data["folder"], "repos": flow.data.get("repos", {}),
                                          "trigger": event, "trigger_of": flow.run.id, "hook": name,
                                          "event": {**data, "event": event}})
                entry.update(run=sub.id, status=sub.data["status"], output=output(sub))
            except Exception as error:  # a broken hook fails, it does not crash the run
                entry.update(status="failed", output=f"{type(error).__name__}: {error}")
        flow.event("trigger", f"{name}: {entry['status']}" + (f": {entry['output'][:200]}" if entry["status"] != "done" else ""))
        results.append(entry)
        if entry["status"] != "done":
            break
    flow.run.save()
    return results


class Host:
    """A run outside the engine (`mush pr` pushes the trail of a finished run): enough of a Flow for `fire`."""

    def __init__(self, rt, run, yes: bool = False):
        import threading
        from mush.flows import engine
        from pathlib import Path
        self.rt, self.run, self.data = rt, run, run.data
        self.config, self.ws = rt.workspace.config, rt.workspace
        self.folder = Path(run.data.get("folder") or rt.workspace.root)
        self.lock, self.question_lock = threading.Lock(), threading.Lock()
        self.node: dict[str, Any] = {}
        self.opts = engine.Options(yes=yes)

    def event(self, step: str, text: str) -> None:
        self.run.event(step, text, self.rt.say)


def before_push(rt, trail: str, data: dict[str, Any], yes: bool = False) -> dict[str, Any] | None:
    """`before.push` for the run that made the trail (the newest one): record it and run the matching triggers.
    Returns the failed trigger, or None. A trail that no run made has no record and no triggers."""
    from mush.flows import runs
    owner = next((r for r in runs.all_runs(rt.workspace) if r.data.get("trail") == trail and not r.data.get("trigger_of")), None)
    if owner is None:
        return None
    return failed(fire(Host(rt, owner, yes), "before.push", data))


def output(run) -> str:
    """The last text a trigger run produced (its reason when it did not end done)."""
    from mush.flows import inputs
    last = ""
    states = sorted((s for s in run.data.get("nodes", {}).values() if s.get("status") == "done"),
                    key=lambda s: s.get("seq", 0), reverse=True)
    for state in states:
        last = inputs.result_text(state.get("result"))
        if last.strip():
            break
    reason = str(run.data.get("reason") or "")
    return (f"{reason}\n\n{last}" if reason and run.data.get("status") != "done" else last).strip()


def failed(results: list[dict[str, Any]]) -> dict[str, Any] | None:
    return next((r for r in results if r.get("status") != "done"), None)
