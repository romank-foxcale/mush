"""Company knowledge: what the person's routines bring in from Notion, GitHub, Slack and other places
(plans/core.md, step 8). This module is only the contract the routines write to; the routines are the person's.

A company fact is a note in `memory/company/<name>.md`:

```
---
kind: company
area: db                         # optional
status: active
summary: The customer wants CSV exports with a BOM (meeting 2026-12-18).
source: https://www.notion.so/...   # a link or an id: where it came from
since: 2026-12-18                # when it became true
evidence: []
---
One short paragraph in our own words. Never the message, the page or the transcript.
```

- The memory search (`mush.recall`) finds company facts like decisions, so the steps of a task get the ones that
  match it, within the budget.
- A fact that changes is not overwritten: `save` with `replaces` marks the old one `superseded`.
- `save` refuses a body longer than `[notes] max_body_bytes` (default 2048): a summary, not a copy.
"""

from __future__ import annotations

import re
import time

from mush import notes
from mush.workspace import Workspace

FOLDER = "company"


class CompanyError(ValueError):
    pass


def slug(text: str) -> str:
    words = re.findall(r"[a-z0-9]+", text.lower())[:8]
    return "-".join(words) or "fact"


def save(workspace: Workspace, summary: str, source: str, since: str = "", area: str = "", body: str = "",
         replaces: str = "") -> str:
    """Write one company fact; return its path. The note check runs before the file is kept."""
    from mush import memory_files
    since = since or time.strftime("%Y-%m-%d")
    if len(body.encode("utf-8")) > notes.limits(workspace)["max_body_bytes"]:
        raise CompanyError("the body is too long: write a summary in your own words, not the source text")
    base = notes.notes_dir(workspace) / FOLDER
    base.mkdir(parents=True, exist_ok=True)
    name = slug(summary)
    path = base / f"{name}.md"
    n = 2
    while path.exists():
        path = base / f"{name}-{n}.md"
        n += 1
    lines = ["---", "kind: company"] + ([f"area: {area}"] if area else []) + [
        "status: active", f"summary: {' '.join(summary.split())}", f"source: {source.strip()}", f"since: {since}",
        "evidence: []", "---", "", (body.strip() or "From the source above."), ""]
    rel = path.relative_to(workspace.root).as_posix()
    note = notes.parse(rel, "\n".join(lines))
    others = notes.load(workspace)
    problems = [e for e in notes.validate(workspace, [*others, note]) if e.startswith(rel)]
    if problems:
        raise CompanyError("; ".join(problems))
    path.write_text("\n".join(lines), encoding="utf-8", newline="\n")
    if replaces:
        old = workspace.root / replaces
        if old.is_file():
            text = old.read_text(encoding="utf-8").replace("status: active", f"status: superseded\nsuperseded_by: {rel}", 1)
            old.write_text(text, encoding="utf-8", newline="\n")
    memory_files.write_index(workspace)
    memory_files.log(workspace.root, "company", [rel])
    return rel
