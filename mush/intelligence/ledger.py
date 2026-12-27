"""Revision-bound source facts and human decisions. Never execute imported evidence."""
from contextlib import closing
import json
import math
import sqlite3
import time

from . import Blocked, digest

SCHEMA = """
CREATE TABLE IF NOT EXISTS provenance(id TEXT PRIMARY KEY, rev TEXT, first_seen REAL, ingested REAL);
CREATE TABLE IF NOT EXISTS dependency(claim TEXT, evidence TEXT, verified_rev TEXT, PRIMARY KEY(claim,evidence));
CREATE INDEX IF NOT EXISTS dependent ON dependency(evidence);
CREATE TABLE IF NOT EXISTS confirmation(id TEXT PRIMARY KEY,stamp TEXT);
CREATE TABLE IF NOT EXISTS symbol_ref(claim TEXT,evidence TEXT,rev TEXT,PRIMARY KEY(claim,evidence));
CREATE TABLE IF NOT EXISTS vector(id TEXT,rev TEXT,model TEXT,data TEXT,PRIMARY KEY(id,model));
"""
STATES = {"proposed": {"verified", "rejected"}, "verified": {"active", "rejected"},
          "active": {"check", "superseded"}, "check": {"active", "superseded", "archived"},
          "rejected": {"archived"}, "superseded": {"archived"}}


def sync(db, parts, ws):
    """Called under the graph writer transaction. Retain missing evidence IDs for dependent claims."""
    now = time.time()
    for part in parts:
        for r in db.execute("SELECT * FROM node WHERE part=?", (part,)):
            rev = digest([r[k] for k in ("id", "area", "title", "text", "extra", "path", "source", "date")])
            db.execute("""INSERT INTO provenance VALUES (?,?,?,?) ON CONFLICT(id) DO UPDATE
                        SET rev=excluded.rev,ingested=excluded.ingested WHERE rev<>excluded.rev""", (r["id"], rev, now, now))
    db.execute("DELETE FROM provenance WHERE id NOT IN (SELECT id FROM node)")
    db.execute("DELETE FROM vector WHERE NOT EXISTS (SELECT 1 FROM provenance p WHERE p.id=vector.id AND p.rev=vector.rev)")
    db.execute("DELETE FROM dependency WHERE claim NOT IN (SELECT id FROM node)")
    db.execute("""DELETE FROM dependency WHERE evidence IN (SELECT id FROM node) AND NOT EXISTS
                (SELECT 1 FROM edge e WHERE e.src=claim AND e.dst=evidence AND e.kind='evidence')""")
    if any(p.startswith("code:") or p == "memory" for p in parts):
        db.execute("DELETE FROM symbol_ref")
        db.executemany("INSERT OR REPLACE INTO symbol_ref VALUES(?,?,?)", symbol_revisions(db, ws))
    db.execute("""INSERT OR IGNORE INTO dependency SELECT e.src,e.dst,coalesce(s.rev,p.rev) FROM edge e
                JOIN provenance p ON e.dst=p.id LEFT JOIN symbol_ref s ON s.claim=e.src AND s.evidence=e.dst
                WHERE e.kind='evidence'""")
    db.execute("""UPDATE node SET state='current',why='' WHERE state='check' AND why LIKE '%changed on%'
               AND id IN (SELECT claim FROM dependency) AND NOT EXISTS
               (SELECT 1 FROM dependency d LEFT JOIN symbol_ref s USING(claim,evidence)
                WHERE d.claim=node.id AND (s.rev IS NULL OR s.rev!=d.verified_rev))""")
    from mush import keep
    try:
        marks = keep.load(ws)["marks"]
    except keep.KeepError:
        marks = {}
    for r in db.execute("SELECT DISTINCT n.id,n.extra,n.part FROM node n JOIN dependency d ON d.claim=n.id"):
        value = marks.get(r["id"], {}).get("checked") or json.loads(r["extra"]).get("confirmed", "")
        previous = db.execute("SELECT stamp FROM confirmation WHERE id=?", (r["id"],)).fetchone()
        if previous and value and value != previous[0]:
            db.execute("UPDATE dependency SET verified_rev=coalesce((SELECT rev FROM symbol_ref s WHERE s.claim=dependency.claim AND s.evidence=dependency.evidence),(SELECT rev FROM provenance WHERE id=evidence)) WHERE claim=?", (r["id"],))
        if not previous or value != previous[0]:
            db.execute("INSERT OR REPLACE INTO confirmation VALUES(?,?)", (r["id"], value))
    db.execute("DELETE FROM confirmation WHERE id NOT IN (SELECT claim FROM dependency)")
    db.execute("""UPDATE node SET state='check',why='Evidence changed or was removed. Check the source before relying on it.'
                WHERE state='current' AND id IN (SELECT claim FROM dependency d LEFT JOIN provenance p
                ON p.id=d.evidence LEFT JOIN symbol_ref s USING(claim,evidence) WHERE p.rev IS NULL OR coalesce(s.rev,p.rev)<>d.verified_rev)""")


def store_vector(db, key, revision, model, values):
    if not 0 < len(values) <= 4096 or not all(math.isfinite(v) for v in values):
        raise Blocked("Invalid local vector")
    if db.execute("""INSERT OR REPLACE INTO vector SELECT id,rev,?,? FROM provenance WHERE id=? AND rev=?""",
                  (model, json.dumps(values), key, revision)).rowcount != 1:
        raise Blocked("Source changed during embedding")


def journal(ws):
    ws.state.mkdir(exist_ok=True, parents=True)
    db = sqlite3.connect(ws.state / "decisions.sqlite")
    db.row_factory = sqlite3.Row
    db.execute("""CREATE TABLE IF NOT EXISTS decisions(seq INTEGER PRIMARY KEY, id TEXT, rev TEXT, state TEXT,
               origin TEXT, verifier TEXT, method TEXT, stamp REAL, evidence TEXT, replacement TEXT)""")
    db.execute("CREATE INDEX IF NOT EXISTS recent ON decisions(id,seq)")
    return db


def version(db, key):
    sources = list(db.execute("""SELECT d.evidence,coalesce(s.rev,p.rev) FROM dependency d LEFT JOIN provenance p ON p.id=d.evidence LEFT JOIN symbol_ref s USING(claim,evidence)
                             WHERE d.claim=? ORDER BY d.evidence""", (key,)))
    row = db.execute("SELECT rev FROM provenance WHERE id=?", (key,)).fetchone()
    if not row:
        raise Blocked("Source was removed")
    return digest([row[0], [tuple(r) for r in sources]])


def decide(ws, db, key, rev, previous, state, actor, method, origin="import", replacement=""):
    if not actor.strip() or not method.strip() or origin not in ("import", "inference", "observation", "human"):
        raise Blocked("Record a verifier, method and origin")
    with closing(journal(ws)) as audit, audit:
        audit.execute("BEGIN IMMEDIATE")
        if rev != version(db, key):
            raise Blocked("Evidence changed. Review the current sources.")
        prior = audit.execute("SELECT * FROM decisions WHERE id=? ORDER BY seq DESC LIMIT 1", (key,)).fetchone()
        current = prior["state"] if prior else ""
        if prior and prior["rev"] != rev and current in ("active", "verified"):
            current = "check" if current == "active" else "proposed"
        if previous != current or state not in STATES.get(current, {"proposed"}):
            raise Blocked("Stale or disallowed decision")
        if state == "superseded" and (not replacement or replacement == key or not version(db, replacement)):
            raise Blocked("Name a current replacement")
        evidence = [r[0] for r in db.execute("SELECT evidence FROM dependency WHERE claim=?", (key,))]
        audit.execute("INSERT INTO decisions VALUES(NULL,?,?,?,?,?,?,?,?,?)",
                      (key, rev, state, prior["origin"] if prior else origin, actor, method, time.time(), json.dumps(evidence), replacement))
    db.execute("INSERT OR REPLACE INTO dispositions VALUES (?,?)", (key, state))
    if state not in ("active", "check"):
        db.execute("DELETE FROM vector WHERE id=?", (key,))
    if state == "active":
        db.execute("""UPDATE dependency SET verified_rev=coalesce((SELECT rev FROM symbol_ref s WHERE s.claim=dependency.claim AND s.evidence=dependency.evidence),(SELECT rev FROM provenance WHERE id=evidence))
                   WHERE claim=?""", (key,))
        db.execute("UPDATE node SET state='current',why='' WHERE id=? AND state='check'", (key,))


def apply_decisions(ws, db):
    # Connection-local overrides never leak into a legacy view of the index.
    db.execute("CREATE TEMP TABLE IF NOT EXISTS dispositions(id TEXT PRIMARY KEY, state TEXT)")
    db.execute("DELETE FROM dispositions")
    if (ws.state / "decisions.sqlite").is_file():
        with closing(journal(ws)) as audit:
            for r in audit.execute("SELECT * FROM decisions WHERE seq IN (SELECT max(seq) FROM decisions GROUP BY id)"):
                try:
                    state = r["state"]
                    if state in ("active", "verified") and r["rev"] != version(db, r["id"]):
                        state = "check" if state == "active" else "proposed"
                    db.execute("INSERT INTO dispositions VALUES(?,?)", (r["id"], state))
                except Blocked:
                    continue
    return dict(db.execute("SELECT * FROM dispositions"))


def guard(db, key):
    row = db.execute("""SELECT n.state,n.area,coalesce(d.state,'active') FROM node n
                        LEFT JOIN dispositions d ON n.id=d.id WHERE n.id=?""", (key,)).fetchone()
    return digest([version(db, key), *row]) if row else ""


def rule_stamp(db):
    """Unrelated lesson or debt edits should not stop the next step."""
    return digest([tuple(row) for row in db.execute("""SELECT n.id,p.rev,n.state FROM node n
                   JOIN provenance p ON n.id=p.id WHERE n.part='memory' AND n.kind='rule' ORDER BY n.id""")])


def memory_stamp(db):
    row = db.execute("SELECT stamp FROM part WHERE name='memory'").fetchone()
    return row[0] if row else ""


def allowed(ws, sources, stamp=""):
    """Revalidate rendered evidence after admission, even without a decision journal."""
    from mush import graph
    try:
        with closing(graph.refresh(ws, pilot=True)) as db:
            if stamp and stamp != rule_stamp(db):
                return False
            states = dict(db.execute("SELECT * FROM dispositions"))
            for item in sources:
                key = item["id"]
                if not item["selected"] or key.startswith("shared:"):
                    continue
                if item["kind"] != "rule" and states.get(key, "active") not in ("active", "check"):
                    return False
                if item.get("guard") and guard(db, key) != item["guard"]:
                    return False
        return True
    except (Blocked, OSError, sqlite3.Error):
        return False


def symbol_revisions(db, ws):
    """Resolve explicit file::symbol links against indexed Git blobs, never the mutable working tree."""
    from mush import graph
    repos = ws.repos()
    for row in db.execute("""SELECT a.id,a.extra,b.id target,b.path,b.extra code FROM edge e
                JOIN node a ON e.src=a.id JOIN node b ON e.dst=b.id
                WHERE e.kind='evidence' AND b.kind='code' AND a.extra LIKE '%symbol_evidence%'"""):
        items = json.loads(row["extra"]).get("symbol_evidence", [])
        names = sorted({x.partition("::")[2] for x in items if row["path"] == x.partition("::")[0]
                        or row["path"].endswith("/" + x.partition("::")[0])})
        if not names:
            continue
        detail = json.loads(row["code"])
        blob = detail.get("blob", "").split(":")[-1]
        repo = repos.get(detail.get("repo"))
        if not repo or not blob:
            continue
        lines = graph._git(repo, "cat-file", "blob", blob).splitlines()
        revisions = []
        for name in names:
            spans = db.execute("SELECT line,end FROM symbol WHERE file=? AND name=?", (row["target"], name)).fetchall()
            if len(spans) != 1:
                revisions = []
                break
            start, end = spans[0]
            revisions.append((name, digest(b"\n".join(lines[start - 1:end]))))
        if revisions:
            yield row["id"], row["target"], digest(revisions)
