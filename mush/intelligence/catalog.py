"""Portable sidecars for skill dependencies, eligibility, and deterministic activation."""
from __future__ import annotations

import re
import tomllib

from mush.agents import skills
from . import Blocked, digest, safe_child

META = "mush.skill.toml"
LISTS = {"requires", "recommends", "conflicts", "languages", "frameworks", "tasks", "roles",
         "exclude", "examples", "near_misses", "references", "jobs", "risks"}


def folder(name, root):
    kind, _, tail = name.partition(":")
    if not re.fullmatch(r"(?:project:|global:)?[\w.-]+(?:/[\w.-]+)*", name):
        raise Blocked(f"Invalid skill {name}")
    if kind == "global" and tail:
        if any(x in (".", "..") for x in tail.split("/")):
            raise Blocked("Invalid global skill")
        path = skills.locate(name, root)
    elif tail:
        path = safe_child(root, "skills/" + tail)
    else:
        path = safe_child(skills.SKILLS, name)
    if path is None or not safe_child(path, "SKILL.md").is_file():
        raise Blocked(f"Missing skill {name}")
    return path


def revision(path):
    files, size = [], 0
    for p in sorted(path.rglob("*")):
        if p.is_symlink() or p.is_junction():
            raise Blocked("Skills cannot include linked files")
        if p.is_file():
            size += p.stat().st_size
            if size > 16 * 1024 * 1024 or len(files) >= 2048:
                raise Blocked(f"Skill {path.name} is too large to freeze")
            files.append((p.relative_to(path).as_posix(), digest(p.read_bytes())))
    return digest(files)


def metadata(name, root):
    path = folder(name, root)
    f = safe_child(path, META)
    if not f.exists():
        return {}
    data = tomllib.loads(f.read_text(encoding="utf-8-sig"))
    if set(data) - LISTS - {"budget"} or type(data.get("budget", 0)) is not int or data.get("budget", 0) < 0:
        raise Blocked(f"Invalid {META} in {name}")
    for k in LISTS:
        if not isinstance(data.get(k, []), list) or not all(isinstance(x, str) and x.strip() for x in data.get(k, [])):
            raise Blocked(f"{name}.{k} must be a list of strings")
    for ref in data.get("references", ()):
        source = safe_child(path, ref)
        if not source.is_file() or source.stat().st_size > 65536:
            raise Blocked(f"{name} needs a readable reference under 64 KiB: {ref}")
    for job in data.get("jobs", ()):
        if job not in skills.job_files(name, root):
            raise Blocked(f"Unknown job {name}#{job}")
    return data


def resolve(required, optional, root, task, role, files=(), policy=None, risk="standard"):
    policy = policy or {}
    allowed = policy.get("allow_skills")
    known, signal = {}, (task + "\n" + "\n".join(files)).casefold()
    extensions = {".py": "python", ".xlsx": "spreadsheet", ".ts": "typescript", ".js": "javascript", ".cs": "csharp"}
    signal += " " + " ".join(v for k, v in extensions.items() if k in signal)

    def info(name):
        if allowed is not None and name not in allowed:
            raise Blocked(f"Skill {name} is outside the allowlist")
        if name not in known:
            known[name] = metadata(name, root)
            for field in ("requires", "recommends", "conflicts"):
                known[name][field] = [policy.get("aliases", {}).get(x, x) for x in known[name].get(field, [])]
        return known[name]

    def visit(name, order, chain=()):
        if name in chain:
            raise Blocked("Skill cycle " + " → ".join((*chain, name)))
        if name in order:
            return
        meta = info(name)
        for dep in meta.get("requires", ()):
            visit(dep, order, (*chain, name))
        for other in order:
            if other in meta.get("conflicts", ()) or name in info(other).get("conflicts", ()):
                raise Blocked(f"Incompatible skills {name} and {other}")
            if skills.slug(other) == skills.slug(name):
                raise Blocked(f"Ambiguous mounted skill names {name} and {other}")
        order.append(name)

    selected, rows = [], []
    for name in required:
        visit(name, selected)
    mandatory = tuple(selected)
    recommended = {d for n in selected for d in known[n].get("recommends", ())}
    if policy.get("no_optional"):
        recommended.clear()
    for name in sorted((set(optional) | recommended) - set(selected)):
        try:
            meta = info(name)
            terms = [s for key in ("tasks", "languages", "frameworks") for s in meta.get(key, ())]
            hits = [s for s in terms if s.casefold() in signal]
            excluded = (any(s.casefold() in signal for s in meta.get("exclude", ())) or
                        bool(meta.get("roles") and role not in meta["roles"]) or
                        bool(meta.get("risks") and risk not in meta["risks"]))
            score = 0 if excluded else len(hits) + int(name in recommended)
            why = "excluded by metadata" if excluded else ", ".join(hits) or ("recommended" if score else "no match")
        except (ValueError, OSError) as error:
            score, why = 0, str(error)
        rows.append(dict(id=name, score=score, reason=why, selected=False))
    for row in sorted(rows, key=lambda r: (-r["score"], r["id"])):
        if not row["score"]:
            continue
        trial = list(selected)
        try:
            visit(row["id"], trial)
        except Blocked as error:
            row["reason"] = str(error)
            continue
        selected = trial
        row["selected"] = True
    return mandatory, selected, rows, known


def activate(prompt, names, meta, root, text_only):
    marker = skills.pending(prompt)
    if marker:
        prompt = prompt[:marker.start()] + skills.marker(names) + prompt[marker.end():]
    elif names:
        boundary = prompt.find("\n---\n")
        if boundary < 0:
            raise Blocked("No role boundary for optional skills")
        prompt = prompt[:boundary] + "\n" + skills.marker(names) + prompt[boundary:]
    for name in names:
        for job in meta[name].get("jobs", ()):
            full = name + "#" + job
            if "\n## Your job\n\n" + skills.job_text(full, root) not in prompt:
                prompt += "\n## Additional job\n\n" + skills.job_text(full, root) + "\n"
        if text_only:
            for ref in meta[name].get("references", ()):
                body = safe_child(folder(name, root), ref).read_text(encoding="utf-8")
                prompt += f"\n## Supporting material for {name}\n\n{body}\n"
    return prompt
