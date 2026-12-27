"""Opt-in workspace intelligence. New runs freeze the choices; legacy runs keep their renderer."""
from __future__ import annotations

import hashlib
import json
import os
import tempfile
import tomllib
from pathlib import Path

FILE = "mush.intelligence.toml"


class Blocked(ValueError):
    """An obligation cannot be honored with the available evidence or capacity."""


def digest(value):
    raw = value if isinstance(value, bytes) else json.dumps(value, sort_keys=True, ensure_ascii=False, default=str).encode()
    return hashlib.sha256(raw).hexdigest()


def save(path: Path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=path.parent) as tmp:
        pending = Path(tmp) / "record"
        pending.write_text(json.dumps(data, ensure_ascii=False, sort_keys=True), encoding="utf-8")
        pending.replace(path)


def policy(root):
    path = root / FILE
    master = os.environ.get("MUSH_INTELLIGENCE")
    if master == "0":
        return {}
    if path.is_symlink():
        raise Blocked("Linked intelligence configuration is not supported")
    data = tomllib.loads(path.read_text(encoding="utf-8-sig")) if path.is_file() else {}
    on = master == "1" or data.get("enabled") is True
    if not on:
        return {}
    flags = {"enabled", "context", "skills", "retrieval", "tracking", "stalls", "semantic", "sharing", "deduplicate"}
    if set(data) - flags - {"usd_per_million", "defaults", "models", "resources", "optional_skills", "allow_skills", "pin", "exclude"}:
        raise Blocked("Unknown intelligence setting")
    if any(type(data[k]) is not bool for k in flags & data.keys()):
        raise Blocked("Intelligence switches must be booleans")
    for key in ("optional_skills", "allow_skills", "pin", "exclude"):
        values = data.get(key, [])
        if not isinstance(values, list) or len(values) > 128 or any(not isinstance(v, str) or not v for v in values):
            raise Blocked(f"Invalid list {key}")
    if not isinstance(data.get("models", {}), dict):
        raise Blocked("Invalid model settings")
    for spec in [data.get("defaults", {}), *data.get("models", {}).values()]:
        if not isinstance(spec, dict) or set(spec)-{"limit", "output", "tools", "session", "margin", "encoding"}:
            raise Blocked("Invalid model context settings")
        if any(type(v) is not int or v < 0 for k, v in spec.items() if k != "encoding") or not isinstance(spec.get("encoding", ""), str):
            raise Blocked("Invalid token allowance")
    pricing = data.get("usd_per_million", {})
    if not isinstance(pricing, dict):
        raise Blocked("Expected a table of model rates")
    for rates in pricing.values():
        if (not isinstance(rates, dict) or set(rates) != {"fresh", "cached", "write", "output"}
                or any(type(x) not in (float, int) or not 0 <= x <= 1_000_000 for x in rates.values())):
            raise Blocked("Specify finite nonnegative fresh, cached, write and output rates")
    res = data.get("resources", {})
    if not isinstance(res, dict) or set(res)-{"mode", "max_parallel_agents", "minimum_free_ram_gb", "wait_seconds",
            "max_background_workers", "pause_background_indexing_on_pressure", "max_parallel_writers"}:
        raise Blocked("Invalid resource settings")
    if res.get("mode", "observe") not in ("observe", "adaptive") or res.get("max_parallel_writers", 1) != 1:
        raise Blocked("Select observe or adaptive and a single writer")
    for k in ("max_parallel_agents", "max_background_workers", "wait_seconds", "minimum_free_ram_gb"):
        if k in res and (type(res[k]) not in (int, float) or not 0 < res[k] <= 86400):
            raise Blocked(f"Invalid resource limit {k}")
    return {"context": True, "skills": True, "retrieval": True, "tracking": True,
            "stalls": False, "resources": {"mode": "observe"}, **data, "enabled": True}


def safe_child(root, name):
    if not isinstance(name, str) or not name or any(x in name for x in ("\\", ":", "\0")):
        raise Blocked("Invalid relative source")
    path = root
    for part in name.split("/"):
        if not part.strip(" .") or part != part.rstrip(" .") or part.casefold() in (".git", ".mush"):
            raise Blocked("Unsafe source component")
        path = path / part
        if path.is_symlink() or path.is_junction():
            raise Blocked("Linked source outside the approved snapshot")
    if not path.resolve().is_relative_to(root.resolve()):
        raise Blocked("Source outside the workspace")
    return path
