"""Machine-local, bilateral publication. Explicit terminal actions only. No workspace file lookup."""
from contextlib import closing
from pathlib import Path
import argparse
import json
import re
import sqlite3
import time

from mush import redact
from . import Blocked, digest


def identity(root):
    return digest(str(root.resolve(strict=True)))


def connect():
    home = Path.home() / ".mush"
    home.mkdir(parents=True, exist_ok=True, mode=0o700)
    db = sqlite3.connect(home / "published.sqlite")
    db.row_factory = sqlite3.Row
    db.execute("""CREATE TABLE IF NOT EXISTS publication(id TEXT PRIMARY KEY,origin TEXT,destination TEXT,
               owner TEXT,kind TEXT,name TEXT,body TEXT,scope TEXT,version TEXT,issued REAL,accepted REAL,revoked REAL)""")
    return db


def draft(root, destination, owner, kind, name, body, scope, version):
    if not (root / "mush.toml").is_file() or not (destination / "mush.toml").is_file() or root.samefile(destination):
        raise Blocked("Choose two distinct Mush workspaces")
    if kind == "dependency":
        from mush import workspace, calibrate
        from . import dependencies
        identifier = digest(["dependency", name])[:8]
        if (not re.fullmatch(r"[a-z][-a-z0-9]{0,78}[a-z0-9]", name) or name not in dependencies.read(root)
                or not dependencies.controls(name) or not any(
                    row.get("id") == identifier and row.get("part") == "gate" and row.get("status") == "applied"
                    and not row.get("rollout_suspended") and row.get("undo", {}).get("path") == dependencies.FILE
                    for row in calibrate.changes(workspace.load(root)))):
            raise Blocked("Publish only an evaluated, approved project dependency check")
        body = "Block new requirements.txt declarations of " + name
    elif kind not in ("glossary", "convention", "skill"):
        raise Blocked("Only reviewed terms, conventions and skill guidance are eligible")
    for value in (owner, name, scope, version, body):
        if not value.strip() or len(value) > 480 or value != redact.text(value) or not re.fullmatch(
                r"[\w ,、。().–ー’'-]+", value) or re.search(r"[A-Za-z0-9_]{32,}", value):
            raise Blocked("Only brief generalized prose is permitted")
    item = dict(origin=identity(root), destination=identity(destination), owner=owner, kind=kind, name=name,
                body=body, scope=scope, version=version)
    return {"id":digest(item), **item}


def publish(item):
    with closing(connect()) as db, db:
        db.execute("BEGIN IMMEDIATE")
        if db.execute("""SELECT 1 FROM publication WHERE id=:id OR (origin=:origin AND destination=:destination
                AND kind=:kind AND name=:name AND scope=:scope AND revoked IS NULL)""", item).fetchone():
            raise Blocked("Revoke any prior publication and use a new version")
        db.execute("""INSERT INTO publication VALUES (:id,:origin,:destination,:owner,:kind,:name,:body,:scope,
                    :version,:issued,NULL,NULL)""", dict(item, issued=time.time()))


def change(root, key, action):
    with closing(connect()) as db, db:
        if action == "accept":
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT * FROM publication WHERE id=? AND destination=?", (key, identity(root))).fetchone()
            if row and row["kind"] == "dependency":
                from mush import workspace
                from . import dependencies
                if (row["scope"] not in workspace.load(root).config.data.get("areas", {})
                        or not dependencies.controls(row["name"])):
                    raise Blocked("Verify the destination area and dependency controls")
            sql = "UPDATE publication SET accepted=? WHERE id=? AND destination=? AND revoked IS NULL AND accepted IS NULL"
        elif action == "withdraw":
            sql = "UPDATE publication SET revoked=?,body='' WHERE id=? AND destination=? AND revoked IS NULL"
        elif action == "revoke":
            sql = "UPDATE publication SET revoked=?,body='' WHERE id=? AND origin=? AND revoked IS NULL"
        else:
            raise Blocked("Unknown action")
        if not db.execute(sql, (time.time(), key, identity(root))).rowcount:
            raise Blocked("Permission or version changed")


def visible(root, scopes, pending=False):
    try:
        if not (Path.home() / ".mush" / "published.sqlite").is_file():
            return []
        with closing(connect()) as db:
            return [dict(r) for r in db.execute("""SELECT * FROM publication WHERE destination=? AND revoked IS NULL
                    AND (? OR (accepted IS NOT NULL AND scope IN (SELECT value FROM json_each(?))))
                    ORDER BY issued DESC""", (identity(root), pending, json.dumps(sorted(scopes))))]
    except (OSError, sqlite3.Error):
        return []


def checks(root, scopes):
    # Store identifiers only. Shared gates do not carry scripts or prompt instructions.
    return [item["id"] for item in visible(root, scopes) if item["kind"] == "dependency"]


def denied(root, scopes, options):
    result = set(options.get("denied_dependencies", []))
    initial = set(options.get("shared_checks", []))
    if options.get("sharing") and initial:
        result.update(item["name"] for item in visible(root, scopes)
                      if item["id"] in initial and item["kind"] == "dependency")
    return sorted(result)


def outbox(root):
    with closing(connect()) as db:
        return [dict(row) for row in db.execute("SELECT * FROM publication WHERE origin=? ORDER BY issued DESC",
                                               (identity(root),))]


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("action", choices=["publish", "inbox", "outbox", "accept", "revoke", "withdraw"])
    p.add_argument("--destination", type=Path)
    for k in ("owner", "kind", "name", "body", "scope", "version", "confirm"):
        p.add_argument("--" + k, default="")
    a, root = p.parse_args(), Path.cwd()
    if a.action == "publish":
        if not a.destination:
            p.error("--destination is required")
        item = draft(root, a.destination, a.owner, a.kind, a.name, a.body, a.scope, a.version)
        print(json.dumps(item, ensure_ascii=False, indent=2))
        if a.confirm == item["id"]:
            publish(item)
        else:
            print("Review this exact text. Repeat with --confirm and the displayed ID to publish.")
    elif a.action == "outbox":
        print(json.dumps(outbox(root), ensure_ascii=False, indent=2))
    elif a.action == "inbox":
        print(json.dumps(visible(root, [], True), ensure_ascii=False, indent=2))
    else:
        change(root, a.confirm, a.action)


if __name__ == "__main__":
    main()
