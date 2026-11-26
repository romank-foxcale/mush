"""Stamps: a record that a tree passed every gate target of its repo. The pre-push hook (WP7) reads them.

A stamp names the git tree, not the commit: a gate run on uncommitted files also covers the commit made from
them. A block (written by a flow that has not finished, e.g. a security review still running) prevents the stamp
of its tree (M07).
"""

from __future__ import annotations

import json
import time
from pathlib import Path

from mush.workspace import Workspace


def folder(workspace: Workspace, kind: str) -> Path:
    return workspace.state / kind


def record(workspace: Workspace, tree: str, repo: str, results: dict[str, str]) -> Path:
    """results: target -> 'passed', 'cached' or 'skipped: <reason>'. Skipped targets make the stamp unverified."""
    target = folder(workspace, "stamps") / f"{tree}.json"
    target.parent.mkdir(parents=True, exist_ok=True)
    skipped = {t: r for t, r in results.items() if r.startswith("skipped")}
    data = {"tree": tree, "repo": repo, "targets": results, "verified": not skipped,
            "time": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}
    target.write_text(json.dumps(data, indent=2), encoding="utf-8", newline="\n")
    return target


def lookup(workspace: Workspace, tree: str) -> dict | None:
    target = folder(workspace, "stamps") / f"{tree}.json"
    return json.loads(target.read_text(encoding="utf-8")) if target.is_file() else None


def block(workspace: Workspace, tree: str, reason: str) -> None:
    target = folder(workspace, "blocks") / tree
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(reason, encoding="utf-8")


def unblock(workspace: Workspace, tree: str) -> None:
    (folder(workspace, "blocks") / tree).unlink(missing_ok=True)


def blocked(workspace: Workspace, tree: str) -> str | None:
    target = folder(workspace, "blocks") / tree
    if not target.is_file():
        return None
    return target.read_text(encoding="utf-8").strip() or "blocked"
