"""How each model does each job class, from the run records of one workspace (plans/models.md, step 3).

Per model (`<cli>:<model>`, with its effort) and job class, over the last days (default 30):

| number | from |
|---|---|
| calls, failed, seconds, tokens | `calls` of each run |
| success | the share of calls that did the job, the same for every class. Not in it: calls that a limit, a login or the sandbox stopped (`outside`). A replaced model counts as failed once, also when its last call was ok but the work was stuck (`gave_up`) |
| new tokens per task | input and output without the cache reads (`cached`), over the tasks it worked on; retries count. A call that timed out has no token count (`uncounted`) |
| switched away | a call with `instead_of`: another model took over (a limit, an error, stuck) |
| escalated | a `<model>/escalate` call: the model was stuck |
| first-try gate | write: the gate of the first write attempt passed (`attempts.write[0]`) |
| picked | plan: the judge picked its proposal (a node result `pick`) out of its proposals |

mush never changes the ranking by itself. `proposals` names a model that does a class clearly better than a model
ranked above it (at least MIN_CALLS calls each, a gap of at least GAP); the person changes `[rank]`.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any

from mush import pick

DAYS = 30
MIN_CALLS, GAP = 10, 0.15
WRITE_ROLES = ("write", "test-first")
PROPOSE_ROLES = ("propose", "investigate", "assess")


@dataclass
class Stats:
    calls: int = 0
    failed: int = 0
    outside: int = 0  # failed calls that say nothing about the model: a limit, a login, the sandbox
    switched: int = 0
    gave_up: int = 0  # switched away after a call that was ok: the work was stuck
    escalated: int = 0
    seconds: float = 0.0
    tokens: int = 0
    cached: int = 0  # the part of `tokens` that was read from the cache
    uncounted: int = 0  # calls that ran and have no token count (a timeout)
    tasks: set[str] = field(default_factory=set)  # the tasks (or runs with no task) with a token count
    first: int = 0  # write: runs where it made the first attempt
    first_passed: int = 0
    proposed: int = 0  # plan: its proposals that a judge chose from
    picked: int = 0
    names: set[str] = field(default_factory=set)  # the workspace model names it ran as

    def score(self, cls: str) -> float | None:
        """The success rate: the share of the calls that did the job. It means the same for every model and class."""
        judged = self.calls - self.outside
        return max(0.0, 1 - (self.failed - self.outside + self.gave_up) / judged) if judged > 0 else None

    def quality(self, cls: str) -> tuple[int, int] | None:
        """(good, of): the first tries that passed the gate (write), the proposals that the judge picked (plan)."""
        found = {"write": (self.first_passed, self.first), "plan": (self.picked, self.proposed)}.get(cls)
        return found if found and found[1] else None

    def per_task(self) -> tuple[int, int] | None:
        """(new tokens, cache reads) per task."""
        return (round((self.tokens - self.cached) / len(self.tasks)), round(self.cached / len(self.tasks))) if self.tasks else None


def label(config, name: str) -> str:
    spec = config.models.get(name) or {}
    if not spec:
        return name
    return f"{spec.get('cli') or spec.get('api')}:{spec.get('model')}" + (f" {spec['effort']}" if spec.get("effort") else "")


def _outside(error: str) -> bool:
    """The call failed for a reason that says nothing about the model."""
    from mush import health
    return error.startswith("SandboxError") or health.classify(error) in ("quota", "login")


def collect(workspace, days: int = DAYS, now: datetime | None = None) -> dict[tuple[str, str], Stats]:
    from mush.flows import runs
    since = (now or datetime.now()) - timedelta(days=days)
    config = workspace.config
    out: dict[tuple[str, str], Stats] = {}

    def stats(cls: str, name: str) -> Stats:
        entry = out.setdefault((cls, label(config, name)), Stats())
        entry.names.add(name)
        return entry

    for run in runs.all_runs(workspace):
        data = run.data
        try:
            started = datetime.fromisoformat(str(data.get("started", ""))[:19])
        except ValueError:
            continue
        if started < since:
            continue
        calls = [c for c in data.get("calls", []) if isinstance(c, dict) and c.get("agent")]
        results = [n.get("result") for n in (data.get("nodes") or {}).values() if isinstance(n, dict)]
        picks = [r["pick"] for r in results if isinstance(r, dict) and isinstance(r.get("pick"), str) and r["pick"]]
        task, last = str(data.get("task_id") or data.get("id") or ""), {}   # last: (step, model) -> its last call was ok
        for call in calls:
            role = str(call.get("role", ""))
            cls = pick.class_of(role, role in WRITE_ROLES)
            entry = stats(cls, call["agent"])
            entry.calls += 1
            ok, tokens = call.get("ok", True), call.get("tokens") or {}
            entry.failed += not ok
            entry.outside += not ok and _outside(str(call.get("error") or ""))
            entry.seconds += float(call.get("seconds") or 0)
            entry.tokens += sum(int(v or 0) for v in tokens.values())
            entry.cached += int(tokens.get("cached") or 0)
            if tokens:
                entry.tasks.add(task)
            elif call.get("seconds"):
                entry.uncounted += 1
            if role in PROPOSE_ROLES and picks:  # only proposals that a judge chose from
                entry.proposed += 1
            if call.get("instead_of"):
                old = stats(cls, call["instead_of"])
                old.switched += 1
                old.gave_up += last.get((call.get("node"), call["instead_of"])) is True
            last[(call.get("node"), call["agent"])] = ok
            if str(call["agent"]).endswith("/escalate"):
                stats(cls, str(call["agent"]).split("/")[0]).escalated += 1
        writes = [c for c in calls if c.get("role") == "write"]
        first = (data.get("attempts") or {}).get("write") or []
        if writes and first and isinstance(first[0], dict) and first[0].get("gate"):
            entry = stats("write", writes[0]["agent"])
            entry.first += 1
            entry.first_passed += "\nFAIL " not in "\n" + str(first[0]["gate"])
        for chosen in picks:
            stats("plan", chosen).picked += 1
    return out


def _compared(cls: str, a: Stats, b: Stats) -> tuple[float | None, float | None, str]:
    """The same measure for both: the quality when each has enough tries, else the success rate."""
    qa, qb = a.quality(cls), b.quality(cls)
    if qa and qb and min(qa[1], qb[1]) >= MIN_CALLS:
        return qa[0] / qa[1], qb[0] / qb[1], {"write": "first try passed the checks", "plan": "picked by the judge"}[cls]
    return a.score(cls), b.score(cls), "success"


def better(workspace, found: dict[tuple[str, str], Stats]) -> list[dict[str, Any]]:
    """Each model that does a job class clearly better than a model ranked above it, by their names in `[models]`."""
    config = workspace.config
    out = []
    for cls in pick.CLASSES:
        ranked = pick.ranking(config, cls)
        for high_n, high in enumerate(ranked):
            a = found.get((cls, label(config, high)))
            for low in ranked[high_n + 1:]:
                b = found.get((cls, label(config, low)))
                if not a or not b or a.calls < MIN_CALLS or b.calls < MIN_CALLS:
                    continue
                sa, sb, of = _compared(cls, a, b)
                if sa is not None and sb is not None and sb - sa >= GAP:
                    out.append({"class": cls, "better": low, "worse": high, "score": sb, "worse_score": sa, "of": of,
                                "calls": b.calls, "worse_calls": a.calls})
    return out


def proposals(workspace, found: dict[tuple[str, str], Stats]) -> list[str]:
    config = workspace.config
    return [f"{x['class']}: {label(config, x['better'])} does better than {label(config, x['worse'])} ranked above it "
            f"({x['of']}: {x['score']:.0%} vs {x['worse_score']:.0%}, {x['calls']} and {x['worse_calls']} calls); to rank it first, "
            f"set [rank] {x['class']} in mush.toml" for x in better(workspace, found)]


def lines(workspace, days: int = DAYS, now: datetime | None = None) -> list[str]:
    """`mush usage models`: one table per job class, in ranking order."""
    found = collect(workspace, days, now)
    if not found:
        return [f"no calls in the last {days} days"]
    config = workspace.config
    out = [f"How each model did each job in the last {days} days (this workspace):"]
    for cls in pick.CLASSES:
        rows = {k[1]: v for k, v in found.items() if k[0] == cls}
        if not rows:
            continue
        order = [label(config, n) for n in pick.ranking(config, cls)]
        out.append("")
        extra = {"write": "first-try gate", "plan": "picked"}.get(cls, "")
        out.append(f"{cls}:")
        out.append(f"  {'model':<34} {'calls':>5} {'failed':>6} {'switched':>8} {'escalated':>9} {'success':>7} {'avg s':>6} "
                   f"{'new tokens/task':>15}  {extra}")
        for name in sorted(rows, key=lambda n: (order.index(n) if n in order else len(order), n)):
            s = rows[name]
            ratio = (f"{s.first_passed}/{s.first}" if cls == "write" and s.first else
                     f"{s.picked}/{s.proposed}" if cls == "plan" and s.proposed else "")
            score, spent = s.score(cls), s.per_task()
            out.append(f"  {name:<34} {s.calls:>5} {s.failed:>6} {s.switched:>8} {s.escalated:>9} "
                       f"{'-' if score is None else format(score, '.0%'):>7} {f'{s.seconds / s.calls:.0f}' if s.calls else '-':>6} "
                       f"{'-' if spent is None else spent[0]:>15}  {ratio}")
    ideas = proposals(workspace, found)
    if ideas:
        out += ["", "Proposed ranking changes (mush does not change the ranking by itself):", *(f"- {i}" for i in ideas)]
    return out
