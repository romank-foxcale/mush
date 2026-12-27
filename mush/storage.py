"""Everything mush keeps: where, in what format, how big, and for how long (the Storage page, `mush storage`).

One registry, `ITEMS`, lists each kind of stored data. A workspace sets the rules per item in `[storage.<id>]`:

- `keep_days`: delete or archive what is older than this.
- `keep_last`: keep at most this many (runs, PR rounds); the oldest go first.
- `archive`: true moves the old data to `.mush/archive/<id>/` as a zip instead of deleting it.
- `summarize`: true adds one line per archived thing to `.mush/archive/index.jsonl` before it moves: what it was,
  when, its status and areas, the first lines of its plan or review, and where the zip is. An agent reads the index
  to find old work without opening the zips.

An item without settings keeps its built-in default (`DEFAULTS`). mush never touches a running or waiting run.
"""

from __future__ import annotations

import json
import shutil
import time
import zipfile
from dataclasses import asdict, dataclass, field
from itertools import islice
from pathlib import Path
from typing import Any

from mush.workspace import STATE, Workspace

HOME = Path.home() / STATE
INDEX = "archive/index.jsonl"
RULE_KEYS = ("keep_days", "keep_last", "archive", "summarize")
ACTIVE = ("running", "waiting")


@dataclass
class Item:
    id: str
    group: str            # memory, runs, repos, cache, config, home
    name: str
    paths: list[str]      # glob patterns: relative to the workspace root, or "~/" for the home folder
    scope: str            # committed, local, home
    format: str
    what: str
    writer: str
    reader: str
    sample: str = ""
    unit: str = ""        # what one thing is for keep_last and archive: "run", "file"
    rules: tuple = ()     # the rule keys this item supports
    defaults: dict = field(default_factory=dict)
    note: str = ""        # a known problem, shown on the page
    planned: bool = False


RUN = ".mush/runs/*"
ITEMS = [
    Item("notes", "memory", "Rules, decisions, facts and problems", ["memory/**/*.md", "notes/**/*.md"], "committed",
         "Markdown with front matter",
         "The team's rules and decisions per area. Agents read the ones of the task's areas.",
         "mush note, mush learn", "agents, AGENTS.md",
         "---\narea: db\nkind: rule\nsummary: Migrations run in the deploy job only.\n---\n\nWhy: ..."),
    Item("napkin", "memory", "Lessons", ["memory/napkin.md", "notes/napkin.md"], "committed",
         "Markdown, one lesson per line",
         "Short lessons mush adds on its own after a run.", "each run", "agents",
         "- 2026-12-02 review: the writer forgot the Windows path case.", note="Capped by [napkin] max_lines."),
    Item("dictionary", "memory", "Your words", ["memory/dictionary.md"], "committed", "Markdown table",
         "The words the person uses and the exact terms agents need. A prompt gets the rows whose word is in its task.",
         "you, mush learn (after your yes)", "agents (a Terms section), memory search",
         "| word | means | area | not |\n|---|---|---|---|\n| zone map | the `zone-map` data set | ai | not the UI map |"),
    Item("memory-files", "memory", "List and log of the knowledge", ["memory/index.md", "memory/log.md", "memory/SCHEMA.md"],
         "committed", "Markdown", "The index of every active fact (generated), the log of when facts were written "
         "(append-only, paths only), and the schema you own.", "mush sync, the system flows, you", "people, the note step",
         "## [2026-12-18] learn | 2 fact(s)\n\n- `memory/close-handles.md`"),
    Item("plans", "memory", "Plans", ["plans/active/*.md", "plans/completed/*.md"], "committed", "Markdown",
         "Plans the leads approved, with their risk register.", "mush plan", "people, agents",
         "# 2026-11-02 db migrations\n\n## Risks\n..."),
    Item("archive-index", "memory", "List of archived runs", [".mush/archive/index.jsonl"], "local", "JSONL, one line per archived thing",
         "What was archived: a short summary and where the zip is, so an agent can still find old work.",
         "mush storage clean", "agents, the Storage page",
         '{"item":"runs","id":"20261201-fix-1a2b","when":"2026-12-01","status":"done","task":"add retry","summary":"...","zip":".mush/archive/runs/20261201-fix-1a2b.zip"}'),
    Item("memory-log", "memory", "Results of earlier work", [".mush/memory/*.jsonl"], "local", "JSONL, one line per kept result",
         "What note, triage, digest and learn kept: a summary line each, so agents can find it later.",
         "the system flows (their save step)", "agents, mush storage find",
         '{"when":"2026-12-17T10:02:00","kind":"learn","summary":"2 rule note(s) from merged PR comments","notes":["notes/db/migrations.md"]}'),
    Item("inbox", "memory", "Inbox", [".mush/inbox/*.json"], "local", "JSON, one file per app",
         "New Slack, Trello and Notion topics as short summaries with a link, and the time each channel, board or page was "
         "read. Never a message, a card or a page text. A handled "
         "topic is deleted after 90 days.", "mush run slack-inbox, trello-inbox or notion-inbox, the Inbox page", "you",
         '{"channels":{"slack/#dev-api":{"id":"C0123456789","read":1796000000}},"items":[{"id":"slack:C0123456789/1795990000.000100",'
         '"title":"Decide the upload limit","who":"me","suggest":"task","status":"new"}]}'),
    Item("skill-tests", "memory", "Skill blind tests", [".mush/skill-tests/*/*.json"], "local", "JSON, one file per test",
         "Each blind test of a skill change: the saved steps it ran on, which label was new, the judge's scores and "
         "text, and the person's decision. Not the outputs.", "mush skills compare, the Compare button",
         "people, the Skills page",
         '{"skill":"project:demo","head":"9f2c...","inputs":[{"id":"20261216-1004-fix-1a2b/7","labels":{"A":"new",'
         '"B":"old"},"scores":{"A":[2,2,1,2,2],"B":[2,1,1,1,2]},"winner":"A"}],"decision":"keep"}',
         unit="file", rules=("keep_days",), defaults={"keep_days": 365}),
    Item("chat", "memory", "Chat", [".mush/runs/*/chat.md"], "local", "Markdown, secrets masked",
         "The chat that led to a run, so no decision is lost between the chat and the flow. Deleted with the run.",
         "mush build/fix/plan --chat <file>", "nodes with memory = [\"chat\"]", "## user\nAdd retry to uploads. Keep the 3 s limit.\n\n## assistant\n..."),
    Item("graph", "memory", "Knowledge graph and code map", [".mush/graph.db*", ".mush/codemap/*.jsonl"], "local", "SQLite",
         "The index over the memory, documents, tasks, runs, inbox topics and the code of every repo, with the links "
         "between them. Only a copy: mush builds it again from the files.",
         "any run, the Knowledge page, mush know", "agents, mush know, the Knowledge page",
         "decision 0012 -- evidence --> code:api/src/upload.py"),
    Item("history", "memory", "History from GitHub and Notion", [".mush/history/*"], "local", "JSON, secrets masked",
         "Pull requests, comments and reviews of the project's repos, and the pages of its Notion sources. If it is "
         "deleted, mush reads all of it again.",
         "the Knowledge page, mush memory update", "the knowledge graph", "api#7 Fix the lost upload: 2 comments"),
    Item("summaries", "memory", "Summaries and explained steps", [".mush/summaries.json", ".mush/steps.json"], "local", "JSON",
         "What a model wrote: the summary of a long text, and the steps of the code in plain words. Deleting it costs new model calls.",
         "the Knowledge page", "the knowledge graph, agents, the code-map", "docs/limit.md: An upload is at most 100 MB, because ..."),

    Item("runs", "runs", "Runs", [RUN], "local", "one folder per run: state.json (state.json.xz once ended), events.jsonl, plan.md, ...",
         "Each run of a flow: its state (to resume), its events and its outputs.", "the engine",
         "mush status, Activity", '{"id": "20261216-1004-fix", "flow": "fix", "status": "done", "nodes": {...}}',
         unit="run", rules=RULE_KEYS, defaults={"keep_days": 90, "archive": True, "summarize": True}),
    Item("steps", "runs", "Activity steps", [".mush/runs/*/steps.jsonl", ".mush/runs/*/blobs"], "local",
         "JSONL + gzip JSON", "Every prompt and reply of a run, for the Sessions page. Large, and holds diffs and PR "
         "text (secrets masked).", "the engine", "Activity",
         '{"n":12,"kind":"reply","node":"judge","title":"VERDICT: PICK B","blob":12}',
         unit="run", rules=("keep_days",), defaults={"keep_days": 30}, note="Also [clean] steps_days."),
    Item("snapshots", "runs", "Run snapshots", [".mush/runs/*/snapshot"], "local", "JSON + Markdown + skill folders",
         "The settings, prompts and skills as they were at the start of a run, so a resume does not change in flight.",
         "the engine", "resume", "snapshot/config.json\nsnapshot/skills/lean-code/SKILL.md",
         unit="run", rules=("keep_days",), defaults={"keep_days": 30}),
    Item("prs", "runs", "PR rounds", [".mush/prs/*"], "local", "JSON + Markdown",
         "Each review round of a PR and the person's decisions.", "mush pr", "mush pr",
         '{"repo":"api","number":49,"status":"open","rounds":[...]}', unit="file",
         rules=("keep_days", "archive", "summarize"), defaults={"keep_days": 180, "archive": True, "summarize": True}),

    Item("clones", "repos", "Hub clones", [".mush/repos/*"], "local", "git clone", "One clone per repo of the hub.",
         "mush init, mush lock", "trails, gates"),
    Item("trails", "repos", "Trails", [".mush/trails/*"], "local", "git worktrees",
         "The worktrees where agents work.", "mush build, mush fix", "agents, gates", note="mush trails remove"),

    Item("gate-cache", "cache", "Gate result cache", [".mush/cache/gates/*.json"], "local", "JSON",
         "A stored pass per tree and gate, so the same tree is not tested twice.", "gates", "gates",
         '{"repo":"api","target":"test","tree":"9f2c...","time":"..."}', unit="file", rules=("keep_days",),
         defaults={"keep_days": 30}),
    Item("stamps", "cache", "Stamps", [".mush/stamps/*.json"], "local", "JSON",
         "Proof that a tree passed its gates; the pre-push hook checks it.", "gates", "pre-push hook",
         '{"tree":"9f2c...","verified":true}', unit="file", rules=("keep_days",), defaults={"keep_days": 90}),
    Item("blocks", "cache", "Push blocks", [".mush/blocks/*"], "local", "text", "Trees that must not be pushed.",
         "gates", "pre-push hook"),
    Item("poll", "cache", "Poll cursors", [".mush/poll/*"], "local", "JSON + lock files",
         "Ids a polling flow has already seen.", "mush poll", "mush poll", '["card-41","card-42"]',
         note="A lock older than a day is left by a crash; clean removes it."),
    Item("ui", "cache", "UI files", [".mush/ui-*.json", "mush.toml.bak"], "local", "JSON, TOML",
         "Added API key names, key checks, and the backup the UI keeps before each save.", "mush ui", "mush ui"),

    Item("config", "config", "Settings", ["mush.toml", "mush.lock"], "committed", "TOML",
         "The workspace settings and the locked commits.", "you, mush ui, mush lock", "everything"),
    Item("skills", "config", "Project skills", ["skills/*"], "committed", "Markdown + JSON",
         "Skills the team wrote.", "the Skills page", "agents"),
    Item("tasks", "config", "Local tasks", [".mush/tasks.toml", ".mush/sessions.json", ".mush/hooks-ok"], "local",
         "TOML, JSON, text", "Tasks not sent to Trello yet, the session cursor and the trusted hooks.",
         "mush next, mush sync, hooks", "the same"),

    Item("health", "home", "Model health", ["~/health.json"], "home", "JSON",
         "Which subscriptions are down and until when.", "each call", "fallbacks"),
    Item("images", "home", "Image use and owner locks", ["~/images.json", "~/cache-pruned", "~/live"], "home",
         "JSON, text", "When each sandbox image was last used.", "the sandbox", "mush clean"),
]
BY_ID = {i.id: i for i in ITEMS}


def files(item: Item, root: Path) -> list[Path]:
    out: list[Path] = []
    for pattern in item.paths:
        base, rest = (HOME, pattern[2:]) if pattern.startswith("~/") else (root, pattern)
        out += [p for p in base.glob(rest) if p.exists()]
    return out


def size(path: Path) -> int:
    if path.is_file():
        return path.stat().st_size
    total = 0
    for p in path.rglob("*"):
        try:
            if p.is_file() and not p.is_symlink():
                total += p.stat().st_size
        except OSError:
            continue
    return total


def rules(item: Item, config_data: dict[str, Any]) -> dict[str, Any]:
    """The item's rules: its defaults, then `[storage.<id>]` (and `[clean] steps_days` for the step logs)."""
    table = config_data.get("storage", {}) if isinstance(config_data.get("storage"), dict) else {}
    own = table.get(item.id, {}) if isinstance(table.get(item.id), dict) else {}
    out = dict(item.defaults)
    if item.id == "steps":
        clean = config_data.get("clean", {}) if isinstance(config_data.get("clean"), dict) else {}
        if isinstance(clean.get("steps_days"), int):
            out["keep_days"] = clean["steps_days"]
    out.update({k: v for k, v in own.items() if k in item.rules})
    return out


def problems(data: dict[str, Any]) -> list[tuple[str, str]]:
    """(where, message) for each bad `[storage]` value."""
    table = data.get("storage")
    if table is None:
        return []
    if not isinstance(table, dict):
        return [("storage", "a table of items: [storage.<item>]")]
    out = []
    for key, value in table.items():
        item = BY_ID.get(key)
        where = f"storage.{key}"
        if item is None:
            out.append((where, f"unknown item; one of {', '.join(i.id for i in ITEMS if i.rules)}"))
            continue
        if not isinstance(value, dict):
            out.append((where, "a table: keep_days, keep_last, archive, summarize"))
            continue
        for k, v in value.items():
            if k not in item.rules:
                out.append((f"{where}.{k}", f"not a rule of this item; its rules: {', '.join(item.rules) or 'none'}"))
            elif k in ("keep_days", "keep_last") and (not isinstance(v, int) or isinstance(v, bool) or v < 1):
                out.append((f"{where}.{k}", "a whole number, 1 or more"))
            elif k in ("archive", "summarize") and not isinstance(v, bool):
                out.append((f"{where}.{k}", "true or false"))
    return out


def report(workspace: Workspace) -> dict[str, Any]:
    """Each item with its real size and count, and its rules: the data of the Storage page."""
    data = workspace.config.data
    out = []
    for item in ITEMS:
        found = files(item, workspace.root)
        out.append({**asdict(item), "bytes": sum(size(p) for p in found), "count": len(found),
                    "rules_now": rules(item, data), "exists": bool(found)})
    return {"items": out, "root": str(workspace.root), "home": str(HOME),
            "total": sum(i["bytes"] for i in out if i["scope"] != "home")}


# ------------------------------------------------------------------ cleaning

@dataclass
class Action:
    item: str
    what: str     # delete, archive
    path: str
    bytes: int
    reason: str


def _run_data(path: Path) -> dict[str, Any]:
    from mush.flows import runs
    return runs.read_state(path) or {}


def _age_days(path: Path) -> float:
    try:
        stamp = max([path.stat().st_mtime, *(p.stat().st_mtime for p in path.rglob("*") if p.is_file())]
                    if path.is_dir() else [path.stat().st_mtime])
    except (OSError, ValueError):
        return 0
    return (time.time() - stamp) / 86400


def plan(workspace: Workspace) -> list[Action]:
    """What a clean would do now, by the rules. Nothing changes."""
    data, root, out = workspace.config.data, workspace.root, []
    runs = sorted((p for p in (root / ".mush" / "runs").glob("*") if p.is_dir()), key=lambda p: p.name)
    idle = [p for p in runs if (status := _run_data(p).get("status")) and status not in ACTIVE]

    r = rules(BY_ID["runs"], data)
    gone = set()
    for n, p in enumerate(reversed(idle)):   # newest first: keep_last counts from the newest
        why = ("older than %d days" % r["keep_days"] if r.get("keep_days") and _age_days(p) > r["keep_days"] else
               "more than the last %d runs" % r["keep_last"] if r.get("keep_last") and n >= r["keep_last"] else "")
        if why:
            gone.add(p)
            out.append(Action("runs", "archive" if r.get("archive") else "delete", str(p.relative_to(root)),
                              size(p), why))
    for item_id, parts in (("steps", ("steps.jsonl", "blobs")), ("snapshots", ("snapshot",))):
        days = rules(BY_ID[item_id], data).get("keep_days")
        for p in idle:
            if p in gone or not days:
                continue
            for part in parts:
                f = p / part
                if f.exists() and _age_days(f) > days:
                    out.append(Action(item_id, "delete", str(f.relative_to(root)), size(f), f"older than {days} days"))
    for item_id in ("prs", "gate-cache", "stamps", "skill-tests"):
        item = BY_ID[item_id]
        r = rules(item, data)
        if not r.get("keep_days"):
            continue
        for f in files(item, root):
            if f.is_file() and _age_days(f) > r["keep_days"]:
                out.append(Action(item_id, "archive" if r.get("archive") else "delete", str(f.relative_to(root)),
                                  size(f), f"older than {r['keep_days']} days"))
    for lock in (root / ".mush" / "poll").glob("*.lock"):   # left by a crash: polling refuses until it goes
        if _age_days(lock) > 1:
            out.append(Action("poll", "delete", str(lock.relative_to(root)), size(lock), "a stale lock (older than a day)"))
    return out


def summary(item: str, path: Path) -> dict[str, Any]:
    """The index line of an archived thing: no model call, only what the files say."""
    line: dict[str, Any] = {"item": item, "id": path.name,
                            "when": time.strftime("%Y-%m-%d", time.localtime(path.stat().st_mtime))}
    if item == "runs":
        d = _run_data(path)
        line.update({k: d[k] for k in ("flow", "task", "status", "reason", "areas") if d.get(k)})
        for name in ("plan.md", "review.md", "register.md"):
            f = path / name
            if f.is_file():
                with f.open(encoding="utf-8", errors="replace") as lines:
                    line["summary"] = " ".join(islice((ln.strip() for ln in lines if ln.strip()), 6))[:600]
                break
    elif path.suffix == ".json":
        try:
            d = json.loads(path.read_text(encoding="utf-8"))
            line.update({k: d[k] for k in ("repo", "number", "status", "url") if isinstance(d, dict) and d.get(k)})
        except (OSError, ValueError):
            pass
    return line


def apply(workspace: Workspace, actions: list[Action]) -> dict[str, Any]:
    """Do the actions: archive (zip, then index line when summarize is on) or delete. Returns what was done."""
    root, data = workspace.root, workspace.config.data
    archive = root / ".mush" / "archive"
    done, freed = [], 0
    for a in actions:
        path = root / a.path
        if not path.exists():
            continue
        if a.item in ("runs", "steps", "snapshots"):
            # An approval or resume can happen after the cleanup preview.
            folder = path if a.item == "runs" else path.parent
            status = _run_data(folder).get("status")
            if not status or status in ACTIVE:
                continue
        if a.what == "archive":
            target = archive / a.item / (path.name + ".zip")
            target.parent.mkdir(parents=True, exist_ok=True)
            with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as z:
                for f in ([path] if path.is_file() else sorted(p for p in path.rglob("*") if p.is_file())):
                    z.write(f, f.relative_to(path.parent))
            if rules(BY_ID[a.item], data).get("summarize"):
                entry = {**summary(a.item, path), "zip": str(target.relative_to(root)).replace("\\", "/")}
                with (archive / "index.jsonl").open("a", encoding="utf-8", newline="\n") as out:
                    out.write(json.dumps(entry, ensure_ascii=False) + "\n")
        shutil.rmtree(path, ignore_errors=True) if path.is_dir() else path.unlink(missing_ok=True)
        done.append(asdict(a))
        freed += a.bytes
    return {"done": done, "freed": freed}


def search(workspace: Workspace, words: str) -> list[dict[str, Any]]:
    """The lines of the archive index and the memory log that hold every word (any case): how an agent finds old work."""
    want = [w.lower() for w in words.split() if w]
    out = []
    logs = [workspace.root / ".mush" / INDEX, *sorted((workspace.root / ".mush" / "memory").glob("*.jsonl"))]
    for file in logs:
        if not file.is_file():
            continue
        with file.open(encoding="utf-8", errors="replace") as lines:
            for line in lines:
                lower = line.lower()
                if line.strip() and all(w in lower for w in want):
                    try:
                        entry = json.loads(line)
                    except ValueError:
                        continue
                    if isinstance(entry, dict):
                        out.append(entry)
    return out
