"""How much memory the app, each of its terminals and the computer use (Windows only, no extra package).

The number of a process is what it reserved for itself (private bytes): that is what fills the memory of the computer,
also when Windows moved a part of it to the disk.
"""

from __future__ import annotations

import ctypes
import os
import sys
import time
from ctypes import wintypes
from typing import Any


class _Entry(ctypes.Structure):
    _fields_ = [("size", wintypes.DWORD), ("usage", wintypes.DWORD), ("pid", wintypes.DWORD), ("heap", ctypes.c_size_t),
                ("module", wintypes.DWORD), ("threads", wintypes.DWORD), ("parent", wintypes.DWORD),
                ("priority", wintypes.LONG), ("flags", wintypes.DWORD), ("exe", wintypes.WCHAR * 260)]


class _Counters(ctypes.Structure):
    _fields_ = [("size", wintypes.DWORD), ("faults", wintypes.DWORD), *[(n, ctypes.c_size_t) for n in (
        "peak_set", "working_set", "peak_paged", "paged", "peak_nonpaged", "nonpaged", "pagefile", "peak_pagefile", "private")]]


class _Status(ctypes.Structure):
    _fields_ = [("size", wintypes.DWORD), ("load", wintypes.DWORD), *[(n, ctypes.c_ulonglong) for n in (
        "total", "free", "total_page", "free_page", "total_virtual", "free_virtual", "free_extended")]]


def _kernel() -> Any:
    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.CreateToolhelp32Snapshot.restype = k.OpenProcess.restype = wintypes.HANDLE
    k.CreateToolhelp32Snapshot.argtypes = [wintypes.DWORD, wintypes.DWORD]
    k.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    k.CloseHandle.argtypes = [wintypes.HANDLE]
    k.Process32FirstW.argtypes = k.Process32NextW.argtypes = [wintypes.HANDLE, ctypes.POINTER(_Entry)]
    k.K32GetProcessMemoryInfo.argtypes = [wintypes.HANDLE, ctypes.POINTER(_Counters), wintypes.DWORD]
    k.GetProcessTimes.argtypes = [wintypes.HANDLE, *[ctypes.POINTER(ctypes.c_ulonglong)] * 4]
    k.GlobalMemoryStatusEx.argtypes = [ctypes.POINTER(_Status)]
    return k


def _children(k: Any) -> dict[int, list[int]]:
    out: dict[int, list[int]] = {}
    snapshot = k.CreateToolhelp32Snapshot(2, 0)   # 2: the processes
    if snapshot in (None, wintypes.HANDLE(-1).value):
        return out
    try:
        entry = _Entry(size=ctypes.sizeof(_Entry))
        more = k.Process32FirstW(snapshot, ctypes.byref(entry))
        while more:
            out.setdefault(entry.parent, []).append(entry.pid)
            more = k.Process32NextW(snapshot, ctypes.byref(entry))
    finally:
        k.CloseHandle(snapshot)
    return out


def _look(k: Any, pid: int) -> tuple[int, int] | None:
    """(start time, private bytes) of a process, or None: it ended, or it belongs to an administrator."""
    handle = k.OpenProcess(0x1000, False, pid)   # PROCESS_QUERY_LIMITED_INFORMATION
    if not handle:
        return None
    try:
        started, *rest = (ctypes.c_ulonglong() for _ in range(4))
        counters = _Counters(size=ctypes.sizeof(_Counters))
        if not k.GetProcessTimes(handle, ctypes.byref(started), *map(ctypes.byref, rest)) \
                or not k.K32GetProcessMemoryInfo(handle, ctypes.byref(counters), counters.size):
            return None
        return started.value, counters.private
    finally:
        k.CloseHandle(handle)


def _tree(k: Any, root: int, children: dict[int, list[int]]) -> dict[int, int]:
    """Process id -> private bytes, for a process and all below it. Windows uses the id of an ended process again, so
    a "child" that is older than its parent is not one."""
    first = _look(k, root)
    if first is None:
        return {}
    out, todo = {root: first[1]}, [(root, first[0])]
    while todo:
        parent, born = todo.pop()
        for pid in children.get(parent, []):
            seen = None if pid in out else _look(k, pid)
            if seen and seen[0] >= born:
                out[pid] = seen[1]
                todo.append((pid, seen[0]))
    return out


def programs(terms: list[Any]) -> dict[str, set[int]]:
    """{terminal: the processes in it}, with one look at the computer."""
    if sys.platform != "win32":
        return {}
    k = _kernel()
    children = _children(k)
    return {t.id: set(_tree(k, t.pty.pid, children)) for t in terms if t.pty is not None and t.pty.pid}


def inside(term: Any, pid: int) -> bool:
    """Whether a process runs in this terminal."""
    if sys.platform != "win32" or term.pty is None or not term.pty.pid:
        return False
    k = _kernel()
    return pid in _tree(k, term.pty.pid, _children(k))


def report(terms: list[Any]) -> dict[str, Any]:
    """{free, total: of the computer; app: without the terminals; terms: {id: {bytes, quiet: seconds}}}."""
    if sys.platform != "win32":
        return {"free": 0, "total": 0, "app": 0, "terms": {}}
    k = _kernel()
    children, now = _children(k), time.monotonic()
    out, inside = {}, set()
    for term in terms:
        pid = term.pty.pid if term.pty is not None else None
        if not pid or term.info["state"] == "done":
            continue
        tree = _tree(k, pid, children)
        inside |= tree.keys()
        out[term.id] = {"bytes": sum(tree.values()), "quiet": int(now - max(term.last_out, term.last_in))}
    status = _Status(size=ctypes.sizeof(_Status))
    k.GlobalMemoryStatusEx(ctypes.byref(status))
    return {"free": status.free, "total": status.total, "terms": out,
            "app": sum(size for pid, size in _tree(k, os.getpid(), children).items() if pid not in inside)}
