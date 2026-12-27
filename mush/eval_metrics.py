"""Deterministic, provider-free measurements shared by the evaluation commands."""

from __future__ import annotations

import hashlib
import json
import math
import platform
import sqlite3
import subprocess
from pathlib import Path
from statistics import mean

STAGES = ("candidates", "selected", "rendered")
PROFILES = ("micro", "small", "standard", "complex", "critical", "research")


def digest(value) -> str:
    return hashlib.sha256(json.dumps(value, sort_keys=True, default=str, ensure_ascii=False).encode()).hexdigest()


def tools() -> dict:
    root = Path(__file__).parent
    # Include built-in jobs, styles and flows even when installed from a wheel without git metadata.
    files = [(p.relative_to(root).as_posix(), hashlib.sha256(p.read_bytes()).hexdigest())
             for p in sorted(root.rglob("*")) if p.is_file() and p.suffix in (".py", ".md", ".toml")]
    git_version = subprocess.check_output(["git", "--version"], text=True).strip()
    return {"python": platform.python_version(), "sqlite": sqlite3.sqlite_version,
            "git": git_version, "implementation": digest(files)}


def canonical(name: str) -> str:
    return "memory/" + name[6:] if name.startswith("notes/") else name


def question(data: dict) -> dict:
    from mush import know

    if not isinstance(data, dict) or not isinstance(data.get("q"), str) or not data["q"].strip():
        raise ValueError("expected a nonempty question in q")
    q = {"areas": [], "files": [], "optional": [], "forbidden": [], "constraints": [], "grades": {},
         "language": "unspecified", "job": "plan", "access": "text", **data}
    q["required"] = q.get("required", q.get("expect"))
    for key in ("required", "optional", "forbidden", "areas", "files", "constraints"):
        if not isinstance(q[key], list) or not all(isinstance(x, str) and x.strip() for x in q[key]):
            raise ValueError(f"{key} must be a list of nonempty strings")
    if not q["required"] and (q.get("no_answer") is not True or q["optional"]):
        raise ValueError("use no_answer=true with required=[] for an unanswerable question")
    if q["required"] and q.get("no_answer"):
        raise ValueError("a no-answer question cannot require sources")
    if not isinstance(q["job"], str) or q["job"] not in know.JOBS or q["access"] not in ("text", "read"):
        raise ValueError("unsupported job or access")
    if not isinstance(q["language"], str) or not q["language"].strip():
        raise ValueError("language must be text")
    sources = [canonical(x) for k in ("required", "optional", "forbidden") for x in q[k]]
    if len(set(sources)) != len(sources):
        raise ValueError("duplicate or conflicting source IDs")
    relevant = {canonical(x) for x in q["required"] + q["optional"]}
    if not isinstance(q["grades"], dict) or any(canonical(k) not in relevant or type(v) is not int or not 1 <= v <= 3
                                              for k, v in q["grades"].items()):
        raise ValueError("grades must map relevant IDs to integers from 1 to 3")
    q["expect"] = q["required"]
    return q


def score(q: dict, sources: list[str], evidence: str | None = None) -> dict:
    """Coverage counts required IDs only. Optional hits improve ranking but cannot replace required items."""
    ids = list(dict.fromkeys(map(canonical, sources)))
    required = set(map(canonical, q["required"]))
    forbidden = set(map(canonical, q["forbidden"]))
    grades = {**dict.fromkeys(map(canonical, q["optional"]), 1), **dict.fromkeys(required, 2),
              **{canonical(k): v for k, v in q["grades"].items()}}
    rank = next((i for i, key in enumerate(ids, 1) if key in grades), None)
    found = required.intersection(ids)
    result = {"ids": ids, "any_hit": bool(found), "required_count": len(required), "found": len(found),
              "coverage": len(found) / len(required) if required else None,
              "forbidden_hits": sorted(forbidden.intersection(ids)),
              "false_positive": bool(ids) if not required else None,
              "rr": (1 / rank if rank else 0) if grades else None}
    if evidence is not None:
        result["constraints_found"] = sum(c in evidence for c in q["constraints"])
        result["constraints_total"] = len(q["constraints"])
    for k in (5, 10):
        def dcg(values):
            return sum((2**v - 1) / math.log2(i + 2) for i, v in enumerate(values))
        ideal = dcg(sorted(grades.values(), reverse=True)[:k])
        result[f"precision@{k}"] = sum(key in grades for key in ids[:k]) / k if grades else None
        result[f"recall@{k}"] = len(required.intersection(ids[:k])) / len(required) if required else None
        result[f"ndcg@{k}"] = dcg(grades.get(key, 0) for key in ids[:k]) / ideal if ideal else None
    return result


def aggregate(rows: list[dict]) -> dict:
    out = {}
    for stage in STAGES:
        scores = [row["stages"][stage] for row in rows]
        def average(key):
            values = [s[key] for s in scores if s[key] is not None]
            return round(mean(values), 6) if values else None
        totals = {key: average(key) for key in ("coverage", "precision@5", "precision@10", "recall@5", "recall@10",
                                                "ndcg@5", "ndcg@10", "false_positive")}
        totals["mrr"] = average("rr")
        totals["forbidden_cases"] = sum(bool(s["forbidden_hits"]) for s in scores)
        for key in ("constraints_found", "constraints_total"):
            totals[key] = sum(s.get(key, 0) for s in scores) if stage != "candidates" else None
        out[stage] = totals
    return out
