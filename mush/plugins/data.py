"""`mush data`: local data sets that git does not hold (vectors, indexes, caches of client documents).

Each set is declared in `[data.<name>]` with a path inside the workspace, usually under `.mush/data/`. mush never
moves or deletes them, and no agent container mounts them (agents see one trail only). This plugin lists the sets
with their size and budget, copies them to a backup folder, and proves the copy:

    [data]
    backup = "~/mush-backups"                 # outside the workspace
    [data.embeddings]
    path = ".mush/data/embeddings"
    budget_gb = 8
    sensitive = true
    rebuild = "about 9 GPU hours: scripts/embed.sh"

`mush data backup` copies new and changed files into `<backup>/<workspace>/<name>/` and writes `manifest.json`
(path, size, sha256 per file). It never deletes in the backup: a file deleted by mistake in the workspace stays
there. `mush data verify` hashes the backup against its manifest and compares it with the workspace.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path

from mush.plugins import Context, Plugin
from mush.workspace import Workspace

MANIFEST = "manifest.json"


@dataclass
class DataSet:
    name: str
    path: Path
    budget_gb: float | None
    sensitive: bool
    rebuild: str


def sets(workspace: Workspace) -> dict[str, DataSet]:
    table = workspace.config.data.get("data", {})
    return {name: DataSet(name, workspace.root / spec["path"], spec.get("budget_gb"), spec.get("sensitive", False),
                          spec.get("rebuild", ""))
            for name, spec in table.items() if name != "backup"}


def backup_root(workspace: Workspace) -> Path | None:
    value = workspace.config.data.get("data", {}).get("backup")
    if not value:
        return None
    return Path(os.path.expandvars(os.path.expanduser(value))).resolve()


def files(folder: Path) -> dict[str, Path]:
    """Relative POSIX path -> file, for every regular file under folder (symlinks are not followed)."""
    if not folder.is_dir():
        return {}
    found = {}
    for path in sorted(folder.rglob("*")):
        if path.is_file() and not path.is_symlink():
            found[path.relative_to(folder).as_posix()] = path
    return found


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as file:
        for block in iter(lambda: file.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def size(folder: Path) -> int:
    return sum(p.stat().st_size for p in files(folder).values())


def ignored(workspace: Workspace, path: Path) -> bool:
    """True when git ignores the path (or the workspace is not a git repo): data must never be committed."""
    result = subprocess.run(["git", "check-ignore", "-q", str(path)], cwd=workspace.root, capture_output=True)
    return result.returncode in (0, 128)


def problems(workspace: Workspace) -> list[str]:
    out = []
    root = workspace.root.resolve()
    backup = backup_root(workspace)
    for item in sets(workspace).values():
        if not item.path.resolve().is_relative_to(root):
            out.append(f"data.{item.name}: {item.path} is outside the workspace")
        elif not ignored(workspace, item.path):
            out.append(f"data.{item.name}: git does not ignore {item.path.relative_to(root).as_posix()}; "
                       "add it to .gitignore (or keep data under .mush/)")
    if backup is not None and backup.is_relative_to(root):
        out.append(f"data.backup: {backup} is inside the workspace; a backup must live elsewhere")
    return out


def target(workspace: Workspace, item: DataSet) -> Path:
    return backup_root(workspace) / workspace.root.name / item.name


def read_manifest(folder: Path) -> dict:
    path = folder / MANIFEST
    return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {"files": {}}


def backup(workspace: Workspace, item: DataSet, say=print) -> dict[str, int]:
    """Copy new and changed files; never delete. Returns counts: copied, same, kept (only in the backup)."""
    dest = target(workspace, item)
    dest.mkdir(parents=True, exist_ok=True)
    manifest = read_manifest(dest)
    known = manifest["files"]
    counts = {"copied": 0, "same": 0, "kept": 0}
    source = files(item.path)
    for rel, path in source.items():
        stat = path.stat()
        entry = known.get(rel)
        if entry and entry["size"] == stat.st_size and entry.get("mtime_ns") == stat.st_mtime_ns \
                and (dest / rel).is_file():
            counts["same"] += 1
            continue
        out = dest / rel
        out.parent.mkdir(parents=True, exist_ok=True)
        tmp = out.with_name(out.name + ".mush-tmp")
        shutil.copy2(path, tmp)
        tmp.replace(out)
        known[rel] = {"size": stat.st_size, "mtime_ns": stat.st_mtime_ns, "sha256": sha256(out)}
        counts["copied"] += 1
    counts["kept"] = len(set(known) - set(source))
    manifest.update({"set": item.name, "workspace": workspace.root.name, "updated": time.strftime(
        "%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "files": dict(sorted(known.items()))})
    (dest / MANIFEST).write_text(json.dumps(manifest, indent=1), encoding="utf-8", newline="\n")
    say(f"{item.name}: {counts['copied']} copied, {counts['same']} unchanged, "
        f"{counts['kept']} kept in the backup only -> {dest}")
    return counts


def verify(workspace: Workspace, item: DataSet) -> list[str]:
    """Differences: a backup file that does not match its manifest, and workspace files the backup lacks."""
    dest = target(workspace, item)
    manifest = read_manifest(dest)
    if not manifest["files"]:
        return [f"{item.name}: no backup in {dest}; run `mush data backup {item.name}`"]
    out = []
    for rel, entry in manifest["files"].items():
        copy = dest / rel
        if not copy.is_file():
            out.append(f"{item.name}: {rel} is in the manifest but not in the backup")
        elif sha256(copy) != entry["sha256"]:
            out.append(f"{item.name}: {rel} in the backup does not match its hash")
    for rel, path in files(item.path).items():
        entry = manifest["files"].get(rel)
        if entry is None:
            out.append(f"{item.name}: {rel} is not backed up")
        elif path.stat().st_size != entry["size"] or sha256(path) != entry["sha256"]:
            out.append(f"{item.name}: {rel} changed since the backup")
    return out


def gb(n: int) -> str:
    return f"{n / 1e9:.2f} GB" if n >= 1e9 else f"{n / 1e6:.1f} MB"


def arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("action", nargs="?", choices=["list", "backup", "verify"], default="list")
    parser.add_argument("names", nargs="*", help="data sets (default: all)")


def run(ctx: Context, args: argparse.Namespace) -> int:
    space = ctx.workspace
    table = sets(space)
    if not table:
        print("no data sets; declare one in mush.toml as [data.<name>] with a path")
        return 0
    unknown = [n for n in args.names if n not in table]
    if unknown:
        print(f"unknown data set(s): {', '.join(unknown)}; known: {', '.join(table)}")
        return 1
    chosen = [table[n] for n in (args.names or table)]
    found = problems(space)
    for problem in found:
        print(f"error: {problem}")
    if args.action == "list":
        for item in chosen:
            used = size(item.path)
            over = item.budget_gb is not None and used > item.budget_gb * 1e9
            budget = f" of {item.budget_gb} GB" if item.budget_gb is not None else ""
            flags = (" sensitive" if item.sensitive else "") + (" OVER BUDGET" if over else "")
            when = read_manifest(target(space, item)).get("updated", "never") if backup_root(space) else "no backup set"
            print(f"{item.name:<16} {gb(used)}{budget}{flags}  {item.path.relative_to(space.root).as_posix()}  "
                  f"backup: {when}")
            if item.rebuild:
                print(f"{'':<16} rebuild: {item.rebuild}")
        return 1 if found else 0
    if found:
        return 1
    if backup_root(space) is None:
        print('set [data] backup = "<folder outside the workspace>" in mush.toml first')
        return 1
    if args.action == "backup":
        if args.dry_run:
            for item in chosen:
                print(f"would copy {item.path} to {target(space, item)}")
            return 0
        for item in chosen:
            backup(space, item)
        return 0
    differences = [line for item in chosen for line in verify(space, item)]
    for line in differences:
        print(line)
    if not differences:
        print(f"{len(chosen)} data set(s): the backup matches its hashes and the workspace")
    return 1 if differences else 0


PLUGIN = Plugin("data", "local data sets: size, budget, backup and verify", arguments, run)
