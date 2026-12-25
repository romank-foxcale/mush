"""The Storage page: the report, the clean preview and run, and the rules of one item (`[storage.<id>]`)."""

from __future__ import annotations

from dataclasses import asdict
from pathlib import Path
from typing import Any

from mush import graph, storage


def _workspace(path: Path):
    from mush.config import Config, with_shared
    from mush.tomledit import parse_text, read_file
    from mush.workspace import Workspace
    parsed = parse_text(read_file(path)[2])
    return Workspace(path.parent, Config(path, with_shared(parsed.data, path.parent, strict=False) if not parsed.problem else {}))


def report(path: Path) -> tuple[int, dict[str, Any]]:
    from mush.ui import knowledge_api
    ws = _workspace(path)
    body = storage.report(ws)
    body["plan"] = [asdict(a) for a in storage.plan(ws)]
    body["graph"] = {**graph.status(ws), "job": knowledge_api.job()}
    return 200, {"ok": True, **body}


def clean(path: Path) -> tuple[int, dict[str, Any]]:
    """Apply the rules now: the same actions as the preview, computed again under the lock."""
    from mush.tomledit import LOCK
    with LOCK:
        ws = _workspace(path)
        done = storage.apply(ws, storage.plan(ws))
    return 200, {"ok": True, **done, **storage.report(ws)}


def set_rules(path: Path, item_id: str, payload: dict[str, Any], dry: bool) -> tuple[int, dict[str, Any]]:
    """Write `[storage.<id>]`: the item's rules; an empty value removes the key, no key left removes the block."""
    from mush.tomledit import (LOCK, _err, digest, file_diff, new_block, parse, parse_text, read_file, require_base,
                               save, spaced)
    from mush.ui.state import state
    item = storage.BY_ID.get(item_id)
    if item is None or not item.rules:
        return 404, {"ok": False, "errors": [_err("item", f"'{item_id}' has no rules to set")]}
    rules = payload.get("rules") if isinstance(payload.get("rules"), dict) else {}
    clean_rules = {k: v for k, v in rules.items() if k in item.rules and v not in (None, "")}
    with LOCK:
        raw, bom, text = read_file(path)
        require_base(path, payload)
        if payload.get("base") != digest(raw):
            return 409, {"ok": False, "errors": [_err("file", "the file changed on disk; reload the page")]}
        parsed = parse_text(text)
        if parsed.problem:
            return 409, {"ok": False, "errors": [_err("file", parsed.problem)]}
        trial = {**parsed.data, "storage": {**(parsed.data.get("storage") or {}), item_id: clean_rules}}
        found = [{"where": w, "message": m} for w, m in storage.problems(trial)]
        if found:
            return 422, {"ok": False, "errors": found}
        doc = parse(text)
        blocks = [b for b in doc.blocks if b.path != ("storage", item_id)]
        if clean_rules:
            blocks.append(new_block(("storage", item_id), [(k, clean_rules[k]) for k in item.rules if k in clean_rules]))
        doc.blocks = spaced(blocks)
        new_text = doc.render()
        body: dict[str, Any] = {"ok": True, "dry": dry, "diff": file_diff(text, new_text)}
        if not dry:
            save(path, raw, bom, new_text)
            body["state"] = state(path)
        return 200, body
