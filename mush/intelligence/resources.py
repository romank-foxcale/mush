"""Machine-wide admission with FIFO queues, renewable leases, and RAM hysteresis."""
from __future__ import annotations

import ctypes
from contextlib import contextmanager, closing
import os
from pathlib import Path
import sqlite3
import threading
import time
from uuid import uuid4

from . import Blocked, digest

GB = 1024 ** 3


def memory():
    """Working set is a subset of host usage. Do not add host, WSL and container sizes."""
    free = rss = None
    try:
        if os.name == "nt":
            class Status(ctypes.Structure):
                _fields_ = [("size", ctypes.c_uint32), ("load", ctypes.c_uint32)] + [
                    (f"n{i}", ctypes.c_uint64) for i in range(7)]
            stats = Status()
            stats.size = ctypes.sizeof(stats)
            if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(stats)):
                free = stats.n1
            class Counters(ctypes.Structure):
                _fields_ = [("size", ctypes.c_uint32), ("faults", ctypes.c_uint32)] + [
                    (f"n{i}", ctypes.c_size_t) for i in range(8)]
            c = Counters()
            c.size = ctypes.sizeof(c)
            if ctypes.windll.psapi.GetProcessMemoryInfo(ctypes.c_void_p(-1), ctypes.byref(c), c.size):
                rss = c.n1
        else:
            info = Path("/proc/meminfo").read_text().splitlines()
            free = int(next(x for x in info if x.startswith("MemAvailable:")).split()[1]) * 1024
            rss = int(Path("/proc/self/statm").read_text().split()[1]) * os.sysconf("SC_PAGE_SIZE")
            cap = Path("/sys/fs/cgroup/memory.max")
            if cap.exists() and cap.read_text().strip().isdigit():
                free = min(free, int(cap.read_text()) - int(cap.with_name("memory.current").read_text()))
    except (OSError, ValueError, AttributeError, StopIteration):
        pass
    children = None
    if os.name != "nt":
        try:
            ids = Path(f"/proc/self/task/{os.getpid()}/children").read_text().split()
            children = round(sum(int(Path(f"/proc/{pid}/statm").read_text().split()[1]) for pid in ids)
                             * os.sysconf("SC_PAGE_SIZE") / 2**20, 1)
        except (OSError, IndexError, ValueError, AttributeError):
            pass
    return {"free_gb": round(free / GB, 3) if free is not None else None,
            "process_mb": round(rss / 2**20, 1) if rss else None, "children_mb": children,
            "wsl_mb": None, "docker_mb": None, "timestamp": time.time()}


def pressure(samples, prior, floor):
    if not samples or samples[-1] is None:
        return True
    if len(samples) >= 3:
        if all(x is not None and x >= floor + .5 for x in samples[-3:]):
            return False
        if all(x is None or x < floor for x in samples[-3:]):
            return True
    return prior


@contextmanager
def transaction():
    home = Path.home() / ".mush"
    home.mkdir(parents=True, exist_ok=True, mode=0o700)
    with closing(sqlite3.connect(home / "admission.sqlite", timeout=5)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        db.execute("""CREATE TABLE IF NOT EXISTS lease(ticket TEXT PRIMARY KEY,space TEXT,kind TEXT,
                    created REAL,beat REAL,active INT,pid INT)""")
        db.execute("CREATE TABLE IF NOT EXISTS sample(at REAL,free REAL,slow INT)")
        db.execute("CREATE TABLE IF NOT EXISTS paused(space TEXT PRIMARY KEY)")
        db.execute("CREATE TABLE IF NOT EXISTS cancelled(ticket TEXT PRIMARY KEY)")
        db.execute("DELETE FROM cancelled WHERE ticket NOT IN (SELECT ticket FROM lease)")
        for ticket, pid in db.execute("SELECT ticket,pid FROM lease WHERE beat<?", (time.time()-120,)).fetchall():
            if not alive(pid):
                db.execute("DELETE FROM lease WHERE ticket=?", (ticket,))
        yield db


def alive(pid):
    if os.name == "nt":
        # On Windows os.kill(pid,0) can terminate a process. Query a synchronization handle instead.
        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel.OpenProcess.restype = ctypes.c_void_p
        handle = kernel.OpenProcess(0x100000, False, pid)
        if not handle:
            return ctypes.get_last_error() != 87
        try:
            return kernel.WaitForSingleObject(ctypes.c_void_p(handle), 0) != 0
        finally:
            kernel.CloseHandle(ctypes.c_void_p(handle))
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True


def status(root, opts, pause=None, cancel=None):
    data = memory()
    space = digest(str(root.resolve()))
    with transaction() as db:
        if cancel is not None:
            changed = db.execute("""INSERT OR IGNORE INTO cancelled SELECT ticket FROM lease
                                 WHERE space=? AND ticket=? AND NOT active AND kind!='writer'""", (space, cancel))
            if not changed.rowcount:
                raise Blocked("That request is no longer queued in this workspace")
        if pause is not None:
            db.execute("INSERT OR IGNORE INTO paused VALUES(?)" if pause else "DELETE FROM paused WHERE space=?", (space,))
        data["paused"] = bool(db.execute("SELECT 1 FROM paused WHERE space=?", (space,)).fetchone())
        data["active"], data["queued"] = db.execute("SELECT count(*) FILTER (WHERE active),count(*) FILTER (WHERE NOT active) FROM lease").fetchone()
        data["waiting"] = [dict(ticket=t, kind=k, seconds=max(0, int(time.time()-start)))
                           for t,k,start in db.execute("""SELECT ticket,kind,created FROM lease WHERE space=?
                               AND NOT active AND kind!='writer' AND ticket NOT IN (SELECT ticket FROM cancelled)
                               ORDER BY created,rowid LIMIT 20""", (space,))]
        samples = list(db.execute("SELECT free,slow FROM sample ORDER BY at"))
        data["trend"] = [r[0] for r in samples]
        data["under_pressure"] = bool(samples and samples[-1][1])
    data["mode"] = opts.get("mode", "observe")
    data["reason"] = ("Manually paused" if data["paused"] else "RAM low or unknown" if
                      data["under_pressure"] or data["free_gb"] is None else "Waiting for a slot" if data["waiting"]
                      else "No admission delay reported")
    return data


def admit(db, ticket, space, kind, opts, now, available):
    if db.execute("SELECT 1 FROM cancelled WHERE ticket=?", (ticket,)).fetchone():
        raise Blocked("Queued request cancelled from the Inspector. Resume when ready.")
    db.execute("INSERT OR IGNORE INTO lease VALUES (?,?,?,?,?,0,?)", (ticket, space, kind, now, now, os.getpid()))
    db.execute("UPDATE lease SET beat=? WHERE ticket=?", (now, ticket))
    rows = db.execute("SELECT * FROM sample ORDER BY at").fetchall()
    slow = bool(rows and rows[-1][2])
    if not rows or now - rows[-1][0] >= .9:
        slow = pressure([r[1] for r in rows]+[available], slow, opts.get("minimum_free_ram_gb", 3))
        db.execute("INSERT INTO sample VALUES (?,?,?)", (now, available, slow))
        db.execute("DELETE FROM sample WHERE rowid NOT IN (SELECT rowid FROM sample ORDER BY at DESC LIMIT 6)")
    if kind == "writer":
        first = db.execute("SELECT ticket FROM lease WHERE kind='writer' AND space=? ORDER BY active DESC,created,rowid LIMIT 1", (space,)).fetchone()
        if first and first[0] != ticket:
            return False
    else:
        if db.execute("SELECT 1 FROM paused WHERE space=?", (space,)).fetchone():
            return False
        if opts.get("mode") == "adaptive":
            limit = 1 if slow else opts.get("max_parallel_agents", 4)
            if kind == "background":
                if slow and opts.get("pause_background_indexing_on_pressure", True):
                    return False
                limit = min(limit, opts.get("max_background_workers", 2))
            if db.execute("SELECT count(*) FROM lease WHERE active AND kind!='writer'").fetchone()[0] >= limit:
                return False
            first = db.execute("""SELECT ticket FROM lease WHERE NOT active AND kind=? AND space NOT IN
                                  (SELECT space FROM paused) ORDER BY created,rowid LIMIT 1""", (kind,)).fetchone()
            if first and first[0] != ticket:
                return False
    db.execute("UPDATE lease SET active=1 WHERE ticket=?", (ticket,))
    return True


@contextmanager
def reserve(root, opts, kind="agent", cancelled=lambda:False):
    ticket, space, start = uuid4().hex, digest(str(root.resolve())), time.monotonic()
    stop = threading.Event()
    def renew():
        while not stop.wait(10):
            try:
                with transaction() as db:
                    db.execute("UPDATE lease SET beat=? WHERE ticket=?", (time.time(), ticket))
            except sqlite3.Error:
                continue
    try:
        while True:
            if cancelled() or time.monotonic()-start > opts.get("wait_seconds", 300):
                raise Blocked("Admission cancelled or timed out. Check Resources, resume the queue or free RAM.")
            with transaction() as db:
                if admit(db, ticket, space, kind, opts, time.time(), memory()["free_gb"]):
                    break
            time.sleep(.25)
        thread = threading.Thread(target=renew, daemon=True)
        thread.start()
        yield time.monotonic()-start
    finally:
        stop.set()
        with transaction() as db:
            db.execute("DELETE FROM lease WHERE ticket=?", (ticket,))
