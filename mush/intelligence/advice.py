"""Explainable advice. These signals never change the authorized flow, model or gate."""
from collections import defaultdict
import json
import re

from . import digest

PROFILES = {
    "micro": "One writer and applicable validation",
    "small": "Reproduce, patch and run targeted checks",
    "standard": "Plan, implement, prove and review",
    "complex": "Investigate dependencies, stage changes and verify independently",
    "critical": "Preserve fixed checks, approvals and specialist review",
    "research": "Read-only investigation, synthesis and source verification",
}


def profile(task, files=(), flags=(), areas=()):
    text = task + " " + " ".join(files)
    def has(pattern):
        return bool(re.search(pattern, text, re.I))
    if flags or has(r"auth|migrat|payment|credentials?|permissions?|data integrity|\.github/|security|認証|決済|権限"):
        key, why = "critical", "Sensitive scope or weakened checks"
    elif len(files) > 8 or len(areas) > 1 or has("architect|cross.repo|refactor|multiple services|設計変更"):
        key, why = "complex", "Large or cross-area change"
    elif not files and has("investigate|compare|research|explain|調査|比較") and not has("edit|implement|fix|patch|変更|修正"):
        key, why = "research", "No change requested"
    elif len(files) <= 1 and has(r"typo|wording|label|誤字") and len(task) < 160:
        key, why = "micro", "Bounded wording change"
    elif len(files) <= 3 and has("bug|defect|repro|regression|不具合"):
        key, why = "small", "Localized defect"
    else:
        key, why = "standard", "General change or unclear scope"
    return dict(profile=key, reason=why, suggestion=PROFILES[key])


def failure(message):
    text = re.sub(r"\b(?:\d+(?:\.\d+)?(?:ms|s)?|[\da-f]{12,})\b", "#", message.casefold())
    kind = ("infrastructure" if re.search("timeout|docker|quota|provider|connection refused|rate.limit", text) else
            "contract" if re.search("schema|format|malformed", text) else
            "evidence" if re.search("missing evidence|not found|unverified", text) else
            "constraints" if re.search("debt|goal|proof|weaken", text) else "check")
    return kind, digest(" ".join(text.split())[-1800:])


def stall(attempts):
    rows = attempts[-3:]
    if len(rows) < 2 or any(r.get("gate_ok") for r in rows[-2:]):
        return ""
    failures = [failure(r.get("gate", "")) for r in rows]
    if failures[-1] != failures[-2] or failures[-1][0] == "infrastructure":
        return ""
    changes = [x.get("patch") for x in rows]
    if len(rows) == 3 and failures[0] == failures[-1] and changes[0] and changes[0] == changes[2] != changes[1]:
        return "replan"
    if changes[-1] == changes[-2]:
        return "hypothesis"
    return ""


def records(ws, maximum=100):
    from mush.flows import runs
    from itertools import islice
    for run in islice(runs.iter_runs(ws), maximum):
        attempts = {a["call"]:a for group in run.data.get("attempts", {}).values()
                    for a in group if isinstance(a, dict) and a.get("call")}
        for call in reversed(run.data.get("calls", [])):
            path = run.folder / "context" / "plans" / (digest(call["id"])+".json")
            try:
                row = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            attempt = attempts.get(call["id"], {})
            row.update(run=run.id, flow=run.data["flow"], task=run.data.get("task_id"), result=run.data["status"],
                       gate=attempt.get("gate_ok") if attempt.get("verified") else None, patch=attempt.get("patch"),
                       gate_revision=attempt.get("gate_revision"), first=attempt.get("n") == 1)
            if call.get("error") or attempt.get("gate_ok") is False:
                row["category"], row["signature"] = failure(call.get("error") or attempt.get("gate", ""))
            yield row


def interval(passed, n):
    """Wilson 95% interval for an observed task pass fraction."""
    from math import sqrt
    z = 1.96
    p = passed / n
    center = p + z*z/(2*n)
    margin = z*sqrt((p*(1-p)+z*z/(4*n))/n)
    return [max(0, (center-margin)/(1+z*z/n)), min(1, (center+margin)/(1+z*z/n))]


def models(config, role, access, rows, profile_name, target=None, options=None):
    from mush import pick, health
    from .planner import capacity
    cls = pick.class_of(role, access.value == "write")
    names = pick.able(config, cls, access)
    out = []
    for name in names:
        if pick.blocked(config, name, cls) or health.down(health.subscription(config.models[name])):
            continue
        budget = capacity(options or {}, name, access.value)
        if target and budget["available"] < target["required_tokens"]:
            continue
        revision = digest(config.models[name])
        sample = {}
        for r in rows:
            if (r["role"] == role and r["model_revision"] == revision and r["model"] == name
                    and r.get("first") and type(r.get("gate")) is bool and r["access"] == access.value
                    and r.get("advice", {}).get("profile") == profile_name
                    and (not target or all(r.get(k) == target.get(k) for k in
                                           ("language", "size_band", "gate_revision", "node", "flow")))):
                sample.setdefault(r.get("task") or r.get("task_digest") or r["run"], r)
        n = len(sample)
        passed = sum(r["gate"] for r in sample.values())
        priced = [r["net_cost"] for r in sample.values() if r.get("net_cost") is not None]
        out.append(dict(name=name, samples=n, pass_rate=passed / n if n >= 10 else None,
                        interval95=interval(passed, n) if n >= 10 else None,
                        mean_seconds=sum(r["seconds"] for r in sample.values()) / n if n else None,
                        mean_usd=sum(priced)/n if n and len(priced) == n else None,
                        available=budget["available"], estimated=budget["estimated"], preferred=False))
    if len(out) > 1 and all(x["interval95"] for x in out):
        best = max(out, key=lambda x:x["interval95"][0])
        best["preferred"] = all(best["interval95"][0] > x["interval95"][1] for x in out if x is not best)
    return out


def patterns(rows):
    groups = defaultdict(list)
    for row in rows:
        if row.get("signature"):
            groups[(row["signature"], row.get("advice", {}).get("profile"), row["category"])].append(row)
    return [dict(signature=key, profile=profile_name, category=kind, runs=sorted(set(r["run"] for r in group)),
                 remedy={"constraints":"gate", "contract":"skill", "infrastructure":"flow",
                         "evidence":"fact"}.get(kind, "reproduction test"), approval="required")
            for (key, profile_name, kind), group in groups.items()
            if len({r.get("task") or r["run"] for r in group}) >= 2]


def dashboard(rows):
    """Only direct checks count as validation. Group revisions, not just human-readable names."""
    skills = {}
    for row in rows:
        for name, version in row["skills"].items():
            key = (name, version)
            item = skills.setdefault(key, dict(name=name, revision=version, calls=0, reads=0, checks=0, passed=0,
                                               roles={}, runs=[], estimated_tokens=0))
            item["calls"] += 1
            item["reads"] += int(name in (row.get("reads") or []))
            if row.get("gate") is not None:
                item["checks"] += 1
                item["passed"] += int(row["gate"])
            item["roles"][row["role"]] = item["roles"].get(row["role"], 0)+1
            if row["run"] not in item["runs"]:
                item["runs"].append(row["run"])
            item["estimated_tokens"] += next((x.get("tokens", 0) for x in row["skills_detail"] if x["id"] == name), 0)
    for item in skills.values():
        item["reads"] = item["reads"] or None
        item["estimated_tokens"] = item["estimated_tokens"] or None
        item["confidence"] = "sparse" if item["checks"] < 10 else "descriptive only"
    return sorted(skills.values(), key=lambda x:(-x["calls"], x["name"]))
