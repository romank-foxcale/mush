"""What the app can find in a project, and what waits for the person there: tasks, runs, proposals.

The app reads it itself: the pages of a project that is not open need no process. A project is read again only when
one of its runs or tasks changed.
"""

from __future__ import annotations

import os
import threading
import time
from pathlib import Path
from typing import Any

RUNS = 100          # the newest ones
AGAIN = 300         # seconds: a run whose process was killed changes no file, only its shown status
_KEPT: dict[Path, tuple[Any, dict[str, Any]]] = {}
_LOCK = threading.Lock()


def _stamp(root: Path, *folders: Path) -> list[Any]:
    """The names and times of the files that the answer comes from."""
    from mush import names
    out: list[Any] = [int(time.time() / AGAIN)]
    files = [root / "mush.toml"]
    for folder in folders:
        try:
            with os.scandir(folder) as entries:
                for e in entries:
                    files += [Path(e.path, name) for name in ("state.json", "state.json.xz", names.FILE)] if e.is_dir() else [Path(e.path)]
        except OSError:
            continue
    for file in sorted(files):
        try:
            s = file.stat()
        except OSError:
            continue
        out.append((str(file), s.st_mtime_ns, s.st_size))
    return out


def _read(ws: Any) -> dict[str, Any]:
    from mush import names, tasks
    from mush.flows import runs
    from mush.ui.dashboard_api import needs
    everything = runs.summaries(ws)
    asked = needs(ws, everything)
    return {"tasks": [{"id": t.id, "name": t.name, "status": t.status} for t in tasks.load_all(ws)],
            "runs": [{"id": r.id, "name": names.of_run(r.folder, r.data)[:120], "flow": str(r.data.get("flow") or ""),
                      "status": runs.shown_status(r.folder, r.data)[0]} for r in everything[:RUNS]],
            "waiting": [{"run": x["run"], "name": x["name"][:120], "text": x["text"][:200]} for x in asked if x["kind"] == "run"],
            "answers": sum(1 for x in asked if x["kind"] != "run")}   # lessons and debts that an agent proposed


def project(folder: Path) -> dict[str, Any]:
    from mush import tasks
    from mush.flows import runs
    from mush.ui.storage_api import _workspace
    try:
        ws = _workspace(folder / "mush.toml")
        stamp = _stamp(folder, runs.folder(ws), tasks.folder(ws))
        with _LOCK:
            kept = _KEPT.get(folder)
            if kept is None or kept[0] != stamp:
                kept = _KEPT[folder] = (stamp, _read(ws))
        return kept[1]
    except Exception as error:   # one broken project must not hide the others
        return {"tasks": [], "runs": [], "waiting": [], "answers": 0, "error": f"{type(error).__name__}: {error}"[:200]}


def everything(workspaces: dict[str, Path]) -> dict[str, Any]:
    return {"projects": {name: project(folder) for name, folder in list(workspaces.items())}}
