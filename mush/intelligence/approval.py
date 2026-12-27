"""One-target calibration. Stage and validate before writing a recoverable intent record."""
from base64 import b64decode, b64encode
from contextlib import closing, contextmanager
import difflib
import json
from pathlib import Path
import sqlite3
import tempfile
import time

from mush import calibrate as cal, dictionary, napkin, tomledit
from mush.config import Config
from mush.workspace import Workspace
from . import digest, safe_child, save


def target(ws, p):
    kind, _, value = p.edit.strip().partition(" ")
    if kind == "dependency":
        from . import dependencies
        path = ws.root / dependencies.FILE
    elif kind == "word":
        path = dictionary.location(ws.root)
    elif kind == "lesson":
        path = napkin.location(ws)
    elif kind == "toml":
        path = ws.config.path
    elif kind == "replace":
        rel = value.split("\n")[0].strip()
        if not (ws.root / rel).resolve().is_relative_to(ws.root.resolve()):
            return None
        path = safe_child(ws.root, rel)
        if path.suffix.lower() not in (".md", ".toml", ".txt", ".yaml", ".yml", ".json"):
            raise cal.CalibrationError("Review this source change manually")
    else:
        return None
    return safe_child(ws.root, path.relative_to(ws.root).as_posix())


def raw(path):
    if not path.exists():
        return None
    if not path.is_file() or path.stat().st_size > 2_000_000:
        raise cal.CalibrationError("Calibration target must be one small file")
    return path.read_bytes()


def stamp(path):
    data = raw(path)
    return "absent" if data is None else digest(data)


def bind(ws, p):
    if not p.revision:
        path = target(ws, p)
        if path:
            p.revision = stamp(path)
            p.target = path.relative_to(ws.root).as_posix()


def stage(ws, p, meaning=""):
    path = target(ws, p)
    if not path or not p.revision or path.relative_to(ws.root).as_posix() != p.target or stamp(path) != p.revision:
        raise cal.CalibrationError("Target changed. Refresh the proposal and evaluate it again.")
    before = raw(path)
    from mush import redact
    if before and redact.text(before.decode("utf-8")) != before.decode("utf-8"):
        raise cal.CalibrationError("Move credentials out of this file before journaling changes")
    with tempfile.TemporaryDirectory(prefix="mush-change-") as tmp:
        root = Path(tmp)
        copy = Workspace(root, Config(root / "mush.toml", ws.config.data))
        dest = root / p.target
        dest.parent.mkdir(parents=True, exist_ok=True)
        if before is not None:
            dest.write_bytes(before)
        cal.apply_edit(copy, p, meaning)
        after = dest.read_bytes()
        if redact.text(after.decode("utf-8")) != after.decode("utf-8"):
            raise cal.CalibrationError("A proposal cannot introduce credentials")
    if after == before:
        raise cal.CalibrationError("No change to apply")
    return path, before, after


def diff(ws, p):
    try:
        _, old, new = stage(ws, p)
        return "".join(difflib.unified_diff((old or b"").decode().splitlines(True), new.decode().splitlines(True),
                                              p.target, p.target, n=1))[:8000]
    except (OSError, ValueError):
        return ""


def encode(data):
    return b64encode(data).decode() if data is not None else None


def finish(ws, intent):
    record = intent["record"]
    items = cal.changes(ws)
    if intent["op"] == "apply":
        if not any(x.get("id") == record["id"] for x in items):
            cal.write_changes(ws, items + [record])
        cal.save_pending(ws, [x for x in cal.pending(ws) if x.id != record["id"]])
    else:
        cal.write_changes(ws, [record if x["id"] == record["id"] else x for x in items])
    (cal.folder(ws) / "intent.json").unlink(missing_ok=True)


def recover(ws):
    file = cal.folder(ws) / "intent.json"
    if file.is_file():
        intent = json.loads(file.read_text(encoding="utf-8"))
        value = stamp(safe_child(ws.root, intent["path"]))
        if value == intent["after"]:
            finish(ws, intent)
        elif value == intent["before"]:
            file.unlink()
        else:
            raise cal.CalibrationError("Interrupted change conflicts with disk. Inspect calibration/intent.json.")


@contextmanager
def locked(ws):
    folder = cal.folder(ws)
    folder.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(folder / "lock.sqlite")) as db, db:
        db.execute("BEGIN IMMEDIATE")
        recover(ws)
        yield


def commit(ws, record, op, expected, data):
    rel = record["undo"]["path"]
    path = safe_child(ws.root, rel)
    intent = dict(op=op, path=rel, record=record, before=expected, after=digest(data) if data is not None else "absent")
    if stamp(path) != expected:
        raise cal.CalibrationError("Intervening edit. Re-evaluate before applying or undoing.")
    save(cal.folder(ws) / "intent.json", intent)
    tomledit.verify_write()
    if stamp(path) != expected:
        raise cal.CalibrationError("Concurrent edit. Review before continuing.")
    if data is None:
        path.unlink()
    else:
        original = raw(path)
        if (digest(original) if original is not None else "absent") != expected:
            raise cal.CalibrationError("File changed before replacement")
        tomledit.atomic_write(path, data, base=tomledit.digest(original) if original is not None else None)
    guard = tomledit.WRITE_GUARD.get()
    if guard and path == guard[0]:
        guard[1] = tomledit.digest(data)
    finish(ws, intent)
    return record


def approve(ws, p, record, meaning):
    if any(x.get("rollout_suspended") and x.get("status") == "applied" and x.get("undo", {}).get("path") == p.target
           for x in cal.changes(ws)):
        raise cal.CalibrationError("A regression on this target is unresolved. Review or undo the change first.")
    if p.trial and (p.trial.get("decision") != "eligible" or p.trial.get("edit") != digest([p.edit, p.revision, meaning])):
        raise cal.CalibrationError("Comparison failed or expired. Run a new comparison.")
    _, before, after = stage(ws, p, meaning)
    record.update(status="applied", before=cal.metric(cal.detect.all_logs(ws), p.number), after=None,
                  undo=dict(kind="revision", path=p.target, prior=encode(before), applied=digest(after)))
    return commit(ws, record, "apply", p.revision, after)


def undo(ws, record):
    saved = record["undo"]
    record.update(status="undone", undone=time.strftime("%Y-%m-%dT%H:%M:%S"))
    old = b64decode(saved["prior"]) if saved["prior"] is not None else None
    return commit(ws, record, "undo", saved["applied"], old)
