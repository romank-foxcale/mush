"""The feature map of a repo: what the app does, and how to check each part (SPEC: Feature map).

`mush` has a map of the code (`mush.codemap`), but an agent that does not know what the app must do cannot check its own
work. The map is one file per repo in the workspace, `features/<repo>.toml`, written by the person or by an agent for them:

    [[feature]]
    id    = "search"
    what  = "A keyword finds the documents that have it, the best one first."
    files = ["search.py", "modules/reranking.py"]          # the code of it; paths in the repo
    how   = "python app.py, then type a keyword"           # how a user reaches it
    check = "python -m pytest -q tests/test_search.py"     # optional: one command that uses it, where the gate runs

The writer of a run gets the map. At the end, mush runs the check of each feature that the change touches, where the gate
runs, and the goal judge gets those features. A repo with no map works as before.
"""

from __future__ import annotations

import fnmatch
import re
import tomllib
from pathlib import Path
from typing import Any

FOLDER = "features"
KEYS = {"id", "what", "files", "how", "check"}
ID = re.compile(r"[a-z0-9][a-z0-9-]*")
MOST = 40        # features of one repo in a prompt
CHECKS = 6       # checks of one round: a change that touches more is checked by the gate and the judge


class FeatureError(ValueError):
    pass


def path(root: Path, repo: str) -> Path:
    return root / FOLDER / f"{repo}.toml"


def problems(data: Any) -> list[str]:
    items = data.get("feature") if isinstance(data, dict) else None
    if not isinstance(items, list) or not items or not all(isinstance(f, dict) for f in items):
        return ["at least one [[feature]] with id, what and files"]
    out = [f"unknown key '{k}'; the file has only [[feature]]" for k in sorted(set(data) - {"feature"})]
    seen: set[str] = set()
    for n, f in enumerate(items, 1):
        where = f"feature {f.get('id') or n}"
        out += [f"{where}: unknown key '{k}'" for k in sorted(set(f) - KEYS)]
        if not (isinstance(f.get("id"), str) and ID.fullmatch(f["id"])):
            out.append(f"{where}: id is small letters, digits and '-'")
        elif f["id"] in seen:
            out.append(f"{where}: the id is used twice")
        else:
            seen.add(f["id"])
        if not (isinstance(f.get("what"), str) and f["what"].strip()):
            out.append(f"{where}: what says what the app does for its user")
        if not (isinstance(f.get("files"), list) and f["files"] and all(isinstance(x, str) and x for x in f["files"])):
            out.append(f"{where}: files is a list of paths in the repo; * is allowed")
        out += [f"{where}: {k} is text" for k in ("how", "check") if k in f and not (isinstance(f[k], str) and f[k].strip())]
    return out


def load(root: Path, repo: str) -> list[dict[str, Any]]:
    """The features of a repo, [] when it has no map. FeatureError: the file is wrong."""
    file = path(root, repo)
    if not file.is_file():
        return []
    try:
        data = tomllib.loads(file.read_text(encoding="utf-8-sig"))
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError) as error:
        raise FeatureError(f"{FOLDER}/{file.name}: {error}") from None
    if found := problems(data):
        raise FeatureError(f"{FOLDER}/{file.name}: " + "; ".join(found))
    return data["feature"]


def touched(items: list[dict], files: list[str]) -> list[dict]:
    """The features whose code is in these files (paths in the repo)."""
    return [f for f in items if any(fnmatch.fnmatchcase(name, pattern) for name in files for pattern in f["files"])]


def text(repo: str, items: list[dict]) -> str:
    lines = [f"{repo}:"]
    for f in items[:MOST]:
        lines.append(f"- {f['id']}: {f['what'].strip()} (code: {', '.join(f['files'])})"
                     + (f"\n  A user reaches it so: {f['how'].strip()}" if f.get("how") else "")
                     + (f"\n  mush checks it with: `{f['check'].strip()}`" if f.get("check") else ""))
    if len(items) > MOST:
        lines.append(f"- {len(items) - MOST} more in {FOLDER}/{repo}.toml")
    return "\n".join(lines)
