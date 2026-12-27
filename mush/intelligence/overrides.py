"""One-shot local context preferences. Match task, areas, role and model without keeping the brief."""
from contextlib import closing
import json
import sqlite3
import time

from . import digest, Blocked


def key(task, areas):
    return digest([task.strip(), sorted(areas)])


def enqueue(ws, args, report):
    if args.get("snapshot") != report["snapshot"]:
        raise Blocked("Preview changed. Review a fresh preview before applying.")
    ids = set(args.get("pin", [])) | set(args.get("exclude", []))
    revisions = {x["id"]:x["revision"] for x in report["sources"] if x["id"] in ids}
    if ids != revisions.keys():
        raise Blocked("A source is no longer eligible")
    ws.state.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(ws.state / "preferences.sqlite")) as db, db:
        db.execute("CREATE TABLE IF NOT EXISTS once_only(task TEXT PRIMARY KEY,expiry REAL,value TEXT)")
        step = report.get("step") or {}
        value = dict(schema=1, flow=step.get("flow"), node=step.get("node"), job=report.get("job"), model=report["model"], role=report["role"], revisions=revisions,
                     pin=args.get("pin", []), exclude=args.get("exclude", []), snapshot=report["snapshot"])
        db.execute("INSERT OR REPLACE INTO once_only VALUES(?,?,?)",
                   (key(args["task"], args.get("areas", [])), time.time()+86400, json.dumps(value)))


def claim(ws, task, areas, flow=""):
    path = ws.state / "preferences.sqlite"
    if path.is_file():
        with closing(sqlite3.connect(path)) as db, db:
            db.execute("DELETE FROM once_only WHERE expiry<?", (time.time(),))
            for_flow = (key(task, areas),)
            row = db.execute("SELECT value FROM once_only WHERE task=?", for_flow).fetchone()
            if row:
                item = json.loads(row[0])
                if not item.get("flow") or item["flow"] == flow:
                    db.execute("DELETE FROM once_only WHERE task=?", for_flow)
                    return item


def resolve(item, agent, role, slots, prompt, node=None, job=None):
    if item and (item.get("node") and item["node"] != node or item.get("job") and item["job"] != job):
        return {}
    if not item or item["role"] != role or item["model"] != agent:
        return {}
    actual = {x.id:x.revision or digest(x.text) for k, group in slots.items() if k in prompt for x in group}
    if any(actual.get(k) != v for k, v in item["revisions"].items()):
        raise Blocked("Pinned or excluded source changed. Refresh preview and start a new run.")
    return dict(pin=item["pin"], exclude=item["exclude"])
