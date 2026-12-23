"""Which model does a job (plans/models.md, step 2): a ranking per job class, and the limit rules of each subscription.

A job class is the kind of work of a call: plan, write, review, judge or light (triage, notes, digests, the memory
lint). The ranking is `mush/ranking.toml` ("<cli>:<model>", best first), mapped to the workspace's `[models.*]`; a
workspace's `[rank]` (model names) goes first. The limit rules read `mush.usage`:

| rule | what |
|---|---|
| reserve | no window may pass 1 - `[usage] reserve` (default 0.2): the rest is the person's |
| pace | a light job skips a subscription whose used share is more than `[usage] pace_margin` (0.15) ahead of the pace |
| use before reset | a window that resets within 1 hour with more than 30% unused moves its model up one place |
| no paid extra | a subscription that uses paid extra usage (Claude overage) is skipped |

`model = "auto"` on an agent or a node takes the first model of the ranking that may do the call and passes the
rules. A model with no `fallback` list gets the next models of its ranking (at most 3); a model with no `escalate`
gets the same model with a higher effort, else the model above it in the plan ranking.
"""

from __future__ import annotations

import tomllib
from datetime import datetime, timedelta
from functools import lru_cache
from pathlib import Path
from typing import Any

from mush import health, usage

AUTO = "auto"
CLASSES = ("plan", "write", "review", "judge", "light")
RESERVE, PACE_MARGIN = 0.2, 0.15
SOON, SOON_UNUSED = timedelta(hours=1), 0.3
MAX_FALLBACKS = 3
EFFORTS = ("minimal", "low", "medium", "high", "xhigh", "max")
# the built-in agents (config.ROLE_AGENT) and roles, by job class
AGENT_CLASS = {"planner": "plan", "thinker": "plan", "draft": "plan", "writer": "write", "write": "write",
               "test-first": "write", "free": "write", "goals": "write", "reviewer": "review", "critique": "review", "judge": "judge", "helper": "light"}


@lru_cache(maxsize=1)
def defaults() -> dict[str, list[str]]:
    data = tomllib.loads((Path(__file__).with_name("ranking.toml")).read_text(encoding="utf-8"))
    return {c: [str(x) for x in data.get(c, [])] for c in CLASSES}


def user_rank() -> dict[str, list[str]]:
    """`[rank]` of `~/.mush/models.toml` (the file of the UI model catalog): the person's order for every hub. Names
    that a workspace does not have are left out there."""
    try:
        data = tomllib.loads((health.STATE / "models.toml").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    rank = data.get("rank") if isinstance(data.get("rank"), dict) else {}
    return {c: [n for n in v if isinstance(n, str)] for c, v in rank.items() if c in CLASSES and isinstance(v, list)}


def class_of(name: str, writes: bool = False) -> str:
    """The job class of an agent or a role name."""
    if writes:
        return "write"
    from mush.config import ROLE_AGENT
    return AGENT_CLASS.get(name) or AGENT_CLASS.get(ROLE_AGENT.get(name, name), "review")


def settings(data: dict[str, Any]) -> tuple[float, float]:
    table = data.get("usage") if isinstance(data.get("usage"), dict) else {}

    def share(key: str, default: float) -> float:
        value = table.get(key, default)
        return float(value) if isinstance(value, (int, float)) and not isinstance(value, bool) and 0 <= value < 1 else default
    return share("reserve", RESERVE), share("pace_margin", PACE_MARGIN)


def problems(data: dict[str, Any]) -> list[tuple[str, str]]:
    """(where, message) for `[usage]` and `[rank]`."""
    out: list[tuple[str, str]] = []
    table = data.get("usage", {})
    if not isinstance(table, dict):
        return [("usage", "a table")]
    for key in ("reserve", "pace_margin"):
        value = table.get(key)
        if key in table and not (isinstance(value, (int, float)) and not isinstance(value, bool) and 0 <= value < 1):
            out.append((f"usage.{key}", "a share from 0 to below 1, for example 0.2"))
    for key in set(table) - {"reserve", "pace_margin"}:
        out.append((f"usage.{key}", "unknown key; the keys are reserve and pace_margin"))
    rank = data.get("rank", {})
    if not isinstance(rank, dict):
        return [*out, ("rank", "a table of job classes")]
    models = data.get("models", {}) if isinstance(data.get("models"), dict) else {}
    for cls, names in rank.items():
        if cls not in CLASSES:
            out.append((f"rank.{cls}", f"unknown job class; the classes are {', '.join(CLASSES)}"))
        elif not isinstance(names, list) or not all(isinstance(n, str) for n in names):
            out.append((f"rank.{cls}", "a list of model names"))
        else:
            out += [(f"rank.{cls}", f"unknown model '{n}'") for n in names if n not in models]
    return out


def _named(config) -> dict[str, dict[str, Any]]:
    """The models mush may pick: `off = true` (the switch on the Models tab) keeps a model in the file, unused."""
    models = config.data.get("models", {})
    return {k: v for k, v in models.items() if isinstance(v, dict) and not v.get("off")} if isinstance(models, dict) else {}


def ranking(config, cls: str, others: bool = True) -> list[str]:
    """The workspace's model names for a job class, best first: its `[rank]`, then the person's `[rank]` of
    `~/.mush/models.toml`, then the defaults that the workspace has (an entry with no `effort` before one with an
    effort), then its other models with no effort."""
    named = _named(config)
    order: list[str] = []
    hand = (config.data.get("rank") or {}).get(cls) if isinstance(config.data.get("rank"), dict) else None
    order += [n for n in hand or [] if n in named]
    order += [n for n in user_rank().get(cls, []) if n in named]
    for item in defaults().get(cls, []):
        cli, _, model = item.partition(":")
        matches = [n for n, s in named.items() if s.get("cli", s.get("api")) == cli and s.get("model") == model]
        order += sorted(matches, key=lambda n: "effort" in named[n])
    if others:
        order += [n for n, s in named.items() if "effort" not in s]
    return list(dict.fromkeys(order))


def blocked(config, name: str, cls: str, now: datetime | None = None) -> str | None:
    """Why a limit rule stops this model for this job class now, or None."""
    spec = config.models.get(name)
    if not spec or "cli" not in spec:
        return None  # an api model has no windows
    key = health.subscription(spec)
    entry = usage.current(now).get(key)
    if not entry:
        return None
    now = now or datetime.now()
    if entry.get("extra"):
        return f"{key} is on paid extra usage"
    reserve, margin = settings(config.data)
    for window, state in entry["windows"].items():
        if state["used"] >= 1 - reserve:
            return (f"{key} {window} window at {state['used']:.0%} (reserve {reserve:.0%}), "
                    f"{usage._when(state['resets'], now)}")
    if cls == "light":
        for window, state in entry["windows"].items():
            if state.get("pace") is not None and state["used"] - state["pace"] > margin:
                return f"{key} {window} window at {state['used']:.0%}, ahead of its pace {state['pace']:.0%} (a light job)"
    return None


def _soon(config, name: str, now: datetime) -> bool:
    spec = config.models.get(name) or {}
    entry = usage.current(now).get(health.subscription(spec)) if "cli" in spec else None
    for state in (entry or {}).get("windows", {}).values():
        if state.get("resets") and datetime.fromisoformat(state["resets"]) - now <= SOON and state["used"] < 1 - SOON_UNUSED:
            return True
    return False


def order(config, cls: str, now: datetime | None = None) -> list[str]:
    """The ranking with the use-before-reset rule: such a model moves up one place."""
    now = now or datetime.now()
    names = ranking(config, cls)
    for i in range(1, len(names)):
        if _soon(config, names[i], now) and not _soon(config, names[i - 1], now):
            names[i - 1], names[i] = names[i], names[i - 1]
    return names


def _can(config, name: str, writes: bool) -> bool:
    from mush import agents
    from mush.agents import Access
    try:
        agents.check_access(config, name, Access.WRITE if writes else Access.READ)
    except agents.AgentError:
        return False
    return True


def best(config, cls: str, writes: bool | None = None, now: datetime | None = None) -> str | None:
    """`model = "auto"`: the first model of the job class that may do the call and passes the limit rules; when
    every one is stopped, the first that may do the call."""
    writes = cls == "write" if writes is None else writes
    able = [n for n in order(config, cls, now) if _can(config, n, writes)]
    return next((n for n in able if blocked(config, n, cls, now) is None), able[0] if able else None)


def able(config, cls: str, access, allowed=lambda name: True, now: datetime | None = None) -> list[str]:
    """The models that may do a call with this access, in the order to try them: first the ones that no limit stops
    now (a limit rule, or a subscription that is down), then the others."""
    from mush import agents

    def can(name: str) -> bool:
        try:
            agents.check_access(config, name, access)
        except agents.AgentError:
            return False
        return allowed(name)

    names = [n for n in order(config, cls, now) if can(n)]
    stopped = {n for n in names if blocked(config, n, cls, now) or health.down(health.subscription(config.models[n]), now)}
    return [n for n in names if n not in stopped] + [n for n in names if n in stopped]


def ask(config, cls: str, call, request, allowed=lambda name: True, pinned: str = "", say=lambda text: None):
    """One call outside a flow with `model = "auto"`: returns (model, reply). The choice is made new for each call,
    from the used share and the reset time of each subscription. A failed call goes to the next model; a usage limit or
    a broken login marks the subscription, as in a run. `pinned` is a model that the person named: only that one."""
    names = [pinned] if pinned else able(config, cls, request.access, allowed)[:MAX_FALLBACKS]
    if not names:
        raise ValueError("no model can do this; add one on the Models tab")
    dead: set[str] = set()
    name = reply = None
    for n, candidate in enumerate(names):
        key = health.subscription(config.models[candidate])
        if key in dead:
            continue
        if reply is not None:
            say(f"{name} failed ({' '.join(reply.error.split())[:100]}); {candidate} does it")
        name, reply = candidate, call(candidate, request)
        if reply.ok:
            health.ok(key)
            break
        kind = health.classify(reply.error)
        if kind in ("quota", "login"):
            health.mark(key, kind, reply.error)
            dead.add(key)
    return name, reply


def council(config, cls: str, now: datetime | None = None, size: int = 3) -> list[str]:
    """`model = "auto"` on a council (an agent with a pool of models): one model per provider, in ranking order (only
    the ranked models, not the workspace's other ones), each the best of its provider that passes the limit rules;
    at least 2 members (the best one twice when only one provider is left)."""
    now = now or datetime.now()
    ranked = [n for n in order(config, cls, now) if n in ranking(config, cls, others=False)] or order(config, cls, now)
    able = [n for n in ranked if _can(config, n, False)]
    members: list[str] = []
    for name in able:
        provider = (config.models.get(name) or {}).get("cli")
        if any((config.models.get(m) or {}).get("cli") == provider for m in members):
            continue
        if blocked(config, name, cls, now) is None:
            members.append(name)
        if len(members) == size:
            break
    if not members and able:
        members = [able[0]]
    return members * 2 if len(members) == 1 else members


def apart(config, cls: str, writer: str | None, now: datetime | None = None) -> str | None:
    """`model = "auto"` on a planner or a judge: the best ranked model of another provider than the writer's, so that
    the planner does not plan for itself and the judge does not judge its own work; else the best one."""
    cli = (config.models.get(writer) or {}).get("cli") if writer else None
    ranked = ranking(config, cls, others=False)
    for name in [n for n in order(config, cls, now) if n in ranked]:
        if cli and (config.models.get(name) or {}).get("cli") == cli:
            continue
        if _can(config, name, False) and blocked(config, name, cls, now) is None:
            return name
    return best(config, cls, False, now)


def chain(config, cls: str, after: str) -> list[str]:
    """The generated fallback list of a model that has none: the next models of its job class, at most 3."""
    spec = config.models.get(after) or {}
    same = lambda n: {k: v for k, v in (config.models.get(n) or {}).items() if k not in ("fallback", "escalate")} == \
        {k: v for k, v in spec.items() if k not in ("fallback", "escalate")}  # noqa: E731
    return [n for n in ranking(config, cls) if n != after and not same(n)][:MAX_FALLBACKS]


def stronger(config, name: str) -> str | None:
    """The generated escalation of a model that has none: the same model with a higher effort, else the model above
    it in the plan ranking."""
    named = _named(config)
    spec = config.models.get(name) or {}
    level = EFFORTS.index(spec["effort"]) if spec.get("effort") in EFFORTS else -1
    higher = [n for n, s in named.items() if n != name and s.get("cli") == spec.get("cli") and s.get("model") == spec.get("model")
              and s.get("effort") in EFFORTS and EFFORTS.index(s["effort"]) > level]
    if higher:
        return max(higher, key=lambda n: EFFORTS.index(named[n]["effort"]))
    plan = ranking(config, "plan")
    if name in plan and plan.index(name) > 0:
        return plan[plan.index(name) - 1]
    return None
