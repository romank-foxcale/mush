"""The Models page (plans/models.md, step 4): each subscription's windows, the ranking per job class with each model's
numbers, and the order the person sets (`[rank]` of the workspace, or of `~/.mush/models.toml` for every hub)."""

from __future__ import annotations

from datetime import datetime
from itertools import islice
from pathlib import Path
from typing import Any

from mush import health, pick, records, usage


def _workspace(path: Path):
    from mush.config import Config, with_shared
    from mush.tomledit import parse_text, read_file
    from mush.workspace import Workspace
    parsed = parse_text(read_file(path)[2])
    return Workspace(path.parent, Config(path, with_shared(parsed.data, path.parent, strict=False) if not parsed.problem else {}))


def subscriptions(config, now: datetime) -> list[dict[str, Any]]:
    """One card per subscription: the ones with a report, the ones that are down, and the workspace's CLIs."""
    state = usage.current(now)
    marks = {k: m for k in health.load() if (m := health.down(k, now))}
    keys = {health.subscription(s) for s in config.data.get("models", {}).values() if isinstance(s, dict) and "cli" in s}
    reserve, margin = pick.settings(config.data)
    out = []
    for key in sorted({*state, *marks, *keys}):
        entry = state.get(key) or {}
        windows = [{"name": n, "used": w["used"], "pace": w.get("pace"), "resets": w.get("resets"),
                    "when": usage._when(w.get("resets"), now)}
                   for n, w in sorted((entry.get("windows") or {}).items(), key=lambda kv: (kv[0] != "5h", kv[0]))]
        out.append({"key": key, "updated": entry.get("updated"), "extra": bool(entry.get("extra")), "windows": windows,
                    "down": marks.get(key), "reported": bool(entry)})
    return out


def report(path: Path, now: datetime | None = None) -> tuple[int, dict[str, Any]]:
    from mush.tomledit import digest, read_file
    now = now or datetime.now()
    space = _workspace(path)
    config = space.config
    found = records.collect(space, now=now)
    reserve, margin = pick.settings(config.data)
    classes = []
    for cls in pick.CLASSES:
        rows = []
        for name in pick.ranking(config, cls):   # the saved order, without the temporary use-before-reset move
            label = records.label(config, name)
            stats = found.get((cls, label))
            able = pick._can(config, name, cls == "write")
            rows.append({"name": name, "label": label,
                         "blocked": pick.blocked(config, name, cls, now) if able else "cannot do this job (no file access or no write)",
                         "calls": stats.calls if stats else 0, "failed": stats.failed if stats else 0,
                         "switched": stats.switched if stats else 0, "escalated": stats.escalated if stats else 0,
                         "seconds": round(stats.seconds / stats.calls) if stats and stats.calls else None,
                         "score": stats.score(cls) if stats else None, "outside": stats.outside if stats else 0,
                         "quality": stats.quality(cls) if stats else None, "per_task": stats.per_task() if stats else None,
                         "tasks": len(stats.tasks) if stats else 0, "uncounted": stats.uncounted if stats else 0})
        hand = (config.data.get("rank") or {}).get(cls) if isinstance(config.data.get("rank"), dict) else None
        classes.append({"class": cls, "rows": rows, "workspace": list(hand or []), "person": pick.user_rank().get(cls, [])})
    switches = []
    from mush.flows import runs
    for run in islice(runs.iter_runs(space), 50):
        for line in run.data.get("switches", []) or []:
            switches.append({"run": run.data.get("id"), "started": run.data.get("started"), "line": line})
    return 200, {"ok": True, "subscriptions": subscriptions(config, now), "classes": classes,
                 "proposals": records.proposals(space, found), "ideas": records.better(space, found),
                 "reserve": reserve, "pace_margin": margin,
                 "switches": switches[:40], "base": digest(read_file(path)[0]), "days": records.DAYS}


def _with_rank(text: str, cls: str, names: list[str]) -> str:
    """The file text with `[rank] <cls>` set (an empty list removes the key, no key left removes the table)."""
    from mush.tomledit import new_block, parse, parse_text, spaced
    parsed = parse_text(text)
    rank = dict(parsed.data.get("rank") or {}) if not parsed.problem else {}
    if names:
        rank[cls] = names
    else:
        rank.pop(cls, None)
    doc = parse(text)
    blocks = [b for b in doc.blocks if b.path != ("rank",)]
    if rank:
        blocks.append(new_block(("rank",), [(c, rank[c]) for c in pick.CLASSES if c in rank]))
    doc.blocks = spaced(blocks)
    return doc.render()


def set_rank(path: Path, payload: dict[str, Any], dry: bool) -> tuple[int, dict[str, Any]]:
    """Write the order of one job class: `scope` "workspace" (`[rank]` of mush.toml) or "person" (`[rank]` of
    `~/.mush/models.toml`, every hub)."""
    from mush.tomledit import LOCK, _err, atomic_write, digest, file_diff, parse_text, read_file, require_base, save
    from mush.ui.state import state
    cls, names, scope = payload.get("class"), payload.get("names"), payload.get("scope", "workspace")
    if cls not in pick.CLASSES:
        return 422, {"ok": False, "errors": [_err("class", f"one of {', '.join(pick.CLASSES)}")]}
    if not isinstance(names, list) or not all(isinstance(n, str) and n for n in names):
        return 422, {"ok": False, "errors": [_err("names", "a list of model names")]}
    if scope not in ("workspace", "person"):
        return 422, {"ok": False, "errors": [_err("scope", "workspace or person")]}
    with LOCK:
        raw, bom, text = read_file(path)
        require_base(path, payload)
        if payload.get("base") != digest(raw):
            return 409, {"ok": False, "errors": [_err("file", "the file changed on disk; reload the page")]}
        parsed = parse_text(text)
        if parsed.problem:
            return 409, {"ok": False, "errors": [_err("file", parsed.problem)]}
        if scope == "workspace":
            from mush.config import with_shared
            trial = {**with_shared(parsed.data, path.parent, strict=False), "rank": {**(parsed.data.get("rank") or {}), cls: names}}
            found = [{"where": w, "message": m} for w, m in pick.problems(trial) if w.startswith("rank")]
            if found:
                return 422, {"ok": False, "errors": found}
            new_text = _with_rank(text, cls, names)
            body: dict[str, Any] = {"ok": True, "dry": dry, "diff": file_diff(text, new_text)}
            if not dry:
                save(path, raw, bom, new_text)
                body["state"] = state(path)
            return 200, body
        person = health.STATE / "models.toml"
        old = person.read_text(encoding="utf-8") if person.is_file() else ""
        if old and parse_text(old).problem:
            return 409, {"ok": False, "errors": [_err("file", f"{person}: {parse_text(old).problem}")]}
        new_text = _with_rank(old, cls, names)
        if not dry:
            atomic_write(person, new_text.encode("utf-8"))
        return 200, {"ok": True, "dry": dry, "diff": file_diff(old, new_text)}
