"""Deterministic final-request planning. Only runner-created slots are removable."""
from __future__ import annotations

import math
import re
from dataclasses import dataclass, replace

from mush import agents
from mush.agents import skills
from . import Blocked, catalog, digest


@dataclass(frozen=True)
class Candidate:
    id: str
    text: str
    kind: str
    score: float = 1
    scope: str = ""
    required: bool = False
    authority: str = "evidence"
    dependencies: tuple = ()
    conflict: tuple = ()
    trace: tuple = ()
    revision: str = ""
    compact: str = ""
    guard: str = ""


def tokens(text, encoding=""):
    if encoding:
        try:
            # Only use an already loaded encoding. Never download a vocabulary during a run.
            from tiktoken.registry import ENCODINGS
            if encoding in ENCODINGS:
                return len(ENCODINGS[encoding].encode_ordinary(text))
        except (ImportError, ValueError):
            pass
    # More headroom for punctuation, source code and CJK than len(text) / 4.
    nonascii = len(text) - len(text.encode("ascii", "ignore"))
    return math.ceil((len(text) - nonascii) / 3 + nonascii * 1.6 + len(re.findall(r"[^\w\s]", text)) * .35)


def capacity(policy, agent, access, session=False):
    spec = {**policy.get("defaults", {}), **policy.get("models", {}).get(agent, {})}
    defaults = dict(limit=32000, output=8192, tools=0 if access == "text" else 4000,
                    session=8000 if session else 0, margin=1600)
    costs = {k: int(spec.get(k, v)) for k, v in defaults.items()}
    if not session:
        costs["session"] = 0
    if any(v < 0 for v in costs.values()) or not costs["limit"]:
        raise Blocked("Invalid model context limits")
    costs["available"] = costs["limit"] - sum(v for k, v in costs.items() if k != "limit")
    costs["estimated"] = "limit" not in spec
    costs["session_unknown"] = bool(session)
    return costs


def select(items, budget, pin=(), exclude=(), count=tokens, *, required_only=False):
    """Atomic dependency groups, stable order, diversity and whole-unit shortening."""
    pin, exclude = set(pin), set(exclude)
    by_id, rows, chosen, seen, kinds = {}, [], {}, {}, set()
    for item in items:
        if not item.text.strip():
            if item.required:
                raise Blocked(f"Missing mandatory source {item.id}")
            continue
        prior = by_id.get(item.id)
        if prior and (prior.text, prior.scope, prior.authority) != (item.text, item.scope, item.authority):
            raise Blocked(f"Conflicting revisions of {item.id}")
        if not prior or item.required:
            by_id[item.id] = item
    if pin - by_id.keys():
        raise Blocked("Pinned evidence is unavailable. Refresh the preview.")
    costs = {k: count(v.text + "\n") for k, v in by_id.items()}
    reasons = {}

    def add(key, required):
        group = {}

        def visit(k, chain):
            if k in chain or k not in by_id or k in exclude:
                return False
            item = by_id[k]
            if k in chosen or k in group:
                return True
            if any(x in item.conflict or k in by_id[x].conflict for x in (*chosen, *group)):
                return False
            if not all(visit(dep, chain | {k}) for dep in item.dependencies):
                return False
            if any(x in item.conflict or k in by_id[x].conflict for x in group):
                return False
            group[k] = item.text
            return True

        nonlocal budget
        if not visit(key, set()):
            if required:
                raise Blocked(f"Required source {key} is excluded, conflicting or missing a dependency")
            reasons[key] = "excluded or incompatible"
            return
        total = sum(costs[k] for k in group)
        if total > budget and not required and by_id[key].compact and key in group:
            group[key] = by_id[key].compact
            total = total - costs[key] + count(group[key] + "\n")
        if total > budget:
            if required:
                raise Blocked(f"Required source {key} exceeds budget by {total - budget} tokens. Split the task.")
            reasons[key] = "budget"
            return
        budget -= total
        for k, body in group.items():
            chosen[k] = body
            kinds.add(by_id[k].kind)
            reasons[k] = ("dependency" if k != key else "pinned" if k in pin else
                          "mandatory" if required else "compact" if body != by_id[k].text else "relevance")

    for key, item in by_id.items():
        if item.required or key in pin:
            add(key, True)
    order = sorted(by_id, key=lambda k: (-by_id[k].score / math.sqrt(max(1, costs[k])), k))
    if required_only:
        return chosen, []
    for diverse in (True, False):
        for k in order:
            if k in chosen or (diverse and by_id[k].kind in kinds):
                continue
            add(k, False)
    for k, v in by_id.items():
        rows.append({"id": k, "guard": v.guard, "revision": v.revision or digest(v.text), "kind": v.kind, "scope": v.scope,
                     "authority": v.authority, "required": v.required, "selected": k in chosen, "reason": reasons[k],
                     "tokens": count(chosen.get(k, v.text)), "trace": list(v.trace), "score": round(v.score, 6)})
    return chosen, rows


def prepare(config, agent, request, role, task, files, policy, slots, pin=(), exclude=(), risk="standard", cache=None):
    access = request.access.value
    spec = config.models[agent]
    resumed = bool(request.session and request.session.get("resume") and
                   request.session.get("cli") == spec.get("cli"))
    available = capacity(policy, agent, access, resumed)
    encoding = policy.get("models", {}).get(agent, {}).get("encoding", "")
    def count(value):
        return tokens(value, encoding)

    base = request.prompt
    active = {key: values for key, values in slots.items() if key in base}
    original = skills.refs(base)
    if policy.get("skills") and skills.pending(base) and any(n in (".", "..") for n in original):
        raise Blocked("Invalid required skill")
    pin = set(pin) | set(policy.get("pin", []))
    exclude = set(exclude) | set(policy.get("exclude", []))
    options = policy.get("optional_skills", []) if policy.get("skills") else []
    if policy.get("skills"):
        mandatory, names, skill_rows, meta = catalog.resolve(original, options, config.root, task, role, files, policy, risk)
    else:
        mandatory, names, skill_rows, meta = original, original, [], {}
    versions = {n: catalog.revision(catalog.folder(n, config.root)) for n in names}
    for name, rev in versions.items():
        if name in policy.get("versions", {}) and policy["versions"][name] != rev:
            raise Blocked(f"Skill {name} changed after this snapshot. Start a fresh run.")
    items = [item for values in active.values() for item in values]
    ceiling = available["available"]
    text_only = access == "text" or "api" in spec

    def render(refs, chosen):
        body = base
        for token, group in active.items():
            lines = [chosen[c.id] for c in group if c.id in chosen]
            body = body.replace(token, "\n".join(lines) if lines else "No optional evidence selected.")
        if policy.get("skills"):
            body = catalog.activate(body, refs, meta, config.root, text_only)
        planned = replace(request, prompt=body)
        marker = skills.pending(body)
        if cache is not None and marker:
            key = digest([config.root, agent, spec, access, policy, [(n, versions[n]) for n in refs], marker.group()])
            def expand():
                return agents.with_skills(config, agent, replace(planned, prompt=marker.group()))[0].prompt
            fragment, _ = cache.obtain(key, expand, lambda x:len(x.encode()) <= 128000)
            expanded = replace(planned, prompt=body[:marker.start()]+fragment + body[marker.end():])
        else:
            expanded, _ = agents.with_skills(config, agent, planned)
        final = agents.styled(config, expanded).prompt
        return planned, final, count(final)

    _, fixed, minimum = render(mandatory, {})
    protected, _ = select(items, 2**60, pin, exclude, count, required_only=True)
    required = render(mandatory, protected)[2] if protected else minimum
    if required > ceiling:
        reserved = available["limit"] - ceiling
        raise Blocked(f"Mandatory prompt exceeds available input by {required - ceiling:,} estimated tokens. "
                      f"Minimum total {required + reserved:,} = {required:,} required input + {reserved:,} reserved "
                      f"(output {available['output']:,}, tools {available['tools']:,}, session {available['session']:,}, "
                      f"margin {available['margin']:,}). Current limit {available['limit']:,}. "
                      "Split the task or use a compatible larger model.")
    selected = list(mandatory)
    for row in sorted(skill_rows, key=lambda r: (-r["score"], r["id"])):
        if not row["selected"]:
            continue
        name = row["id"]
        group, _, _, _ = catalog.resolve([*selected, name], [], config.root, task, role, files, policy)
        _, _, size = render(group, {})
        cost = max(0, size - minimum)
        soft = meta[name].get("budget", 0)
        if size > ceiling or soft and cost > soft:
            row.update(selected=False, reason="skill budget")
        else:
            selected, minimum = list(group), size
        row["tokens"] = cost
    # Pins and mandatory groups take priority over optional skills.
    try:
        chosen, rows = select(items, ceiling - minimum, pin, exclude, count)
    except Blocked:
        if selected == list(mandatory):
            raise
        selected = list(mandatory)
        minimum = count(fixed)
        chosen, rows = select(items, ceiling - minimum, pin, exclude, count)
    planned, final, size = render(selected, chosen)
    allowance = ceiling - minimum
    while size > ceiling and chosen and allowance >= 0:
        allowance = min(allowance - 1, sum(count(v + "\n") for v in chosen.values()) - (size - ceiling) - 1)
        chosen, rows = select(items, allowance, pin, exclude, count)
        planned, final, size = render(selected, chosen)
    if size > ceiling:
        raise Blocked(f"Rendered prompt exceeds the limit by {size - ceiling} tokens. Split the task.")
    prefix = final.partition("\n---\n")[0]
    chosen_versions = {n: versions[n] for n in selected}
    for row in skill_rows:
        if row["selected"] and row["id"] not in selected:
            row.update(selected=False, reason="mandatory evidence takes priority")
    report = dict(schema=1, model=agent, model_revision=digest(spec), access=access, role=role, budget=available,
                  estimate=size, required_tokens=required, prefix=digest(prefix), prompt=digest(final),
                  skills=chosen_versions, skills_detail=skill_rows, sources=rows, policy=digest(policy),
                  prefix_tokens=count(prefix), section_tokens=[count(x) for x in final.split("\n## ")],
                  session_usage=None, reads=None, compression="none", cache_write_cost=None)
    report["language"] = "ja/mixed" if re.search("[ぁ-ヿ一-鿿]", task) else "other"
    report["size_band"] = "short" if size <= 4000 else "medium" if size <= 16000 else "long"
    if "api" in spec and agent in policy.get("usd_per_million", {}):
        report["rates"] = policy["usd_per_million"][agent]
    report["route"] = "custom" if config.base_url(agent) else "provider default"
    report["compression"] = "external unknown" if config.base_url(agent) else "none"
    report["delivery"] = "inline" if text_only else "listed with read-only mount"
    report["snapshot"] = digest([report["prompt"], chosen_versions, available, report["model_revision"], rows])
    return replace(planned, planned_digest=report["prompt"], planned_skills=chosen_versions), final, report


def note_candidates(picked, team, versions=None, check=()):
    from mush import notes
    out = []
    for note in picked:
        kind = note.get("kind")
        text = notes.render([note], team).strip()
        if note.path in check:
            text += " [Evidence needs rechecking.]"
        out.append(Candidate(note.path, text, kind, .03, note.area or "", kind in ("rule", "debt", "issue"),
                             "workspace", guard=(versions or {}).get(note.path, ""), revision=(versions or {}).get(note.path, "")))
    return out


def evidence(text, hits):
    return [Candidate(h.id, line, h.kind, h.score, h.area, authority=h.state,
                      trace=tuple(h.why), guard=getattr(h, "guard", ""), revision=digest([h.id, h.text, h.snippet, h.extra, line]))
            for line, h in zip(text.split("\n"), hits, strict=True)]


def complete(path, report, reply):
    usage = reply.tokens
    total = usage.input + usage.cached if usage else None
    report.update(status="returned" if reply.ok else "failed", seconds=reply.seconds,
                  input=total, output=usage.output if usage else None, fresh=usage.input if usage else None,
                  cached=usage.cached if usage else None, cache_ratio=usage.cached / total if total else None,
                  net_cost=None, tool_calls=reply.tool_calls)
    provider = report.get("provider_usage")
    if provider:
        report.update(fresh=provider.get("input"), cached=provider.get("cached"), output=provider.get("output"),
                      cache_writes=provider.get("cache_write"))
        known = all(report[k] is not None for k in ("fresh", "cached"))
        report["input"] = report["fresh"]+report["cached"] if known else None
        report["cache_ratio"] = report["cached"] / report["input"] if report["input"] else None
    if provider and report.get("rates") and not report.get("usage_incomplete"):
        price(report)
    from . import save
    try:
        save(path, report)
    except OSError:
        # Never repeat a completed provider call because metrics storage failed.
        pass


def price(row):
    """Use metered units only. New input already includes writes."""
    rates = row["rates"]
    fresh, cached, output, writes = (row.get(k) for k in ("fresh", "cached", "output", "cache_writes"))
    if not all(type(x) is int and 0 <= x < 2**63 for x in (fresh, cached, output)):
        return
    if writes is None and rates["write"] == rates["fresh"]:
        writes = 0
    elif type(writes) is not int or not 0 <= writes <= fresh:
        return
    else:
        row["cache_write_cost"] = rates["write"] * writes / 1e6
    row["net_cost"] = ((fresh - writes) * rates["fresh"] + writes * rates["write"] +
                       cached * rates["cached"] + output * rates["output"]) / 1e6
    row["cost_basis"] = "USD estimate at configured rates"
