"""How each model does each job class, from the run records of one workspace (plans/models.md, step 3).

Per model (`<cli>:<model>`, with its effort) and job class, over the last days (default 30):

| number | from |
|---|---|
| calls, failed, seconds, tokens | `calls` of each run |
| switched away | a call with `instead_of`: the model it replaced did not do the job (a limit, an error, stuck) |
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
    switched: int = 0
    escalated: int = 0
    seconds: float = 0.0
    tokens: int = 0
    first: int = 0  # write: runs where it made the first attempt
    first_passed: int = 0
    proposed: int = 0  # plan: its proposals that a judge chose from
    picked: int = 0
    names: set[str] = field(default_factory=set)  # the workspace model names it ran as

    def score(self, cls: str) -> float | None:
        """The number the proposals compare: the first-try gate (write), the pick rate (plan), else the share of
        calls that did the job."""
        if cls == "write" and self.first:
            return self.first_passed / self.first
        if cls == "plan" and self.proposed:
            return self.picked / self.proposed
        return 1 - (self.failed + self.switched) / self.calls if self.calls else None


def label(config, name: str) -> str:
    spec = config.models.get(name) or {}
    if not spec:
        return name
    return f"{spec.get('cli') or spec.get('api')}:{spec.get('model')}" + (f" {spec['effort']}" if spec.get("effort") else "")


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
        for call in calls:
            role = str(call.get("role", ""))
            cls = pick.class_of(role, role in WRITE_ROLES)
            entry = stats(cls, call["agent"])
            entry.calls += 1
            entry.failed += not call.get("ok", True)
            entry.seconds += float(call.get("seconds") or 0)
            entry.tokens += sum(int(v or 0) for v in (call.get("tokens") or {}).values())
            if role in PROPOSE_ROLES and picks:  # only proposals that a judge chose from
                entry.proposed += 1
            if call.get("instead_of"):
                stats(cls, call["instead_of"]).switched += 1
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
                sa, sb = a.score(cls), b.score(cls)
                if sa is not None and sb is not None and sb - sa >= GAP:
                    out.append({"class": cls, "better": low, "worse": high, "score": sb, "worse_score": sa,
                                "calls": b.calls, "worse_calls": a.calls})
    return out


def proposals(workspace, found: dict[tuple[str, str], Stats]) -> list[str]:
    config = workspace.config
    return [f"{x['class']}: {label(config, x['better'])} does better than {label(config, x['worse'])} ranked above it "
            f"({x['score']:.0%} vs {x['worse_score']:.0%}, {x['calls']} and {x['worse_calls']} calls); to rank it first, "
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
        out.append(f"  {'model':<34} {'calls':>5} {'failed':>6} {'switched':>8} {'escalated':>9} {'avg s':>6} "
                   f"{'avg tokens':>10}  {extra}")
        for name in sorted(rows, key=lambda n: (order.index(n) if n in order else len(order), n)):
            s = rows[name]
            ratio = (f"{s.first_passed}/{s.first}" if cls == "write" and s.first else
                     f"{s.picked}/{s.proposed}" if cls == "plan" and s.proposed else "")
            avg = lambda total: f"{total / s.calls:.0f}" if s.calls else "-"  # noqa: E731
            out.append(f"  {name:<34} {s.calls:>5} {s.failed:>6} {s.switched:>8} {s.escalated:>9} {avg(s.seconds):>6} "
                       f"{avg(s.tokens):>10}  {ratio}")
    ideas = proposals(workspace, found)
    if ideas:
        out += ["", "Proposed ranking changes (mush does not change the ranking by itself):", *(f"- {i}" for i in ideas)]
    return out
