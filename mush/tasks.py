"""Tasks: one piece of work the person gives, with an id (`T042`), and its runs (plans/core.md, A).

A task is the unit the person thinks in. Runs, debts (`T042-D1`), issues (`T042-I1`), logs and PRs hang on it.

| Setting | Where the task files are |
|---|---|
| `[tasks] share = false` (default) | `.mush/tasks/` (local, git-ignored) |
| `[tasks] share = true` | `memory/tasks/` (committed, the team shares them) |

One file per task, `T042.md`: front matter (`id`, `title`, `status`, `area`, `repos`, `from`, `runs`, `prs`,
`cards` (Trello, mush.cards), `debts`, `issues`, `related`, `start` and `due` (days, set by the person: mush.timeline),
`created`, `closed`, and `prompt` for a task with a given name: the first line of its
work text, used only to match a new run to it) and one paragraph: what was done and what was decided. Never the
chat or message text. `index.md` in the same folder is generated: one line per task, open tasks first.

How a run gets its task (`link_run`): `--task T042`; a resumed run keeps its task; a run on the trail of a task's
earlier run; the task of the chat that starts the run; a task whose title has most of the new task's words; else a new task. System flows and hook runs have no
task. `mush tasks move <run> <task>` moves a run; `mush tasks rename <task or run> <name>` names one (mush.names).
"""

from __future__ import annotations

import json
import re
import shutil
import time
from dataclasses import dataclass, field
from pathlib import Path

from mush import names
from mush.workspace import Workspace

ID = re.compile(r"^T(\d{3,})$")
DAY = re.compile(r"\d{4}-\d\d-\d\d")
STATUSES = ("open", "hold", "done", "dropped")   # hold: the person waits for something; only the person closes a task
LIVE = ("open", "hold")
LISTS = ("repos", "from", "runs", "prs", "cards", "debts", "issues", "related")
KEYS = ("id", "title", "status", "area", "repos", "from", "runs", "prs", "cards", "debts", "issues", "related", "start", "due", "created",
        "closed", "held", "hold", "prompt", "goal")
SETTINGS = {"share", "match", "summaries"}
# flows that are not work: they get no task (as memorylint.NOT_WORK, plus the flows that only read)
NOT_WORK = ("note", "triage", "digest", "learn", "skill-check", "memory-lint", "sessions", "threads", "calibrate", "chat")
MATCH = 0.6   # a task matches when this share of the new task's words is in its title
INDEX = "index.md"


@dataclass
class Task:
    id: str
    title: str
    status: str = "open"
    area: str = ""
    lists: dict[str, list[str]] = field(default_factory=dict)
    created: str = ""
    closed: str = ""
    summary: str = ""
    start: str = ""    # the days that the person set (mush.timeline); of a task with a card, Trello's dates count
    due: str = ""
    prompt: str = ""   # only of a task with a given name: the title it would have without one
    held: str = ""     # on hold since this day
    hold: str = ""     # what it waits for
    goal: str = ""     # what must be there at the end and what is not part of it, as the person agreed (mush.chat)

    def get(self, key: str) -> list[str]:
        return self.lists.setdefault(key, [])

    def add(self, key: str, value: str) -> bool:
        items = self.get(key)
        if value and value not in items:
            items.append(value)
            return True
        return False

    @property
    def number(self) -> int:
        return number(self.id)

    def text(self) -> str:
        lines = ["---", f"id: {self.id}", f"title: {one_line(self.title)}", f"status: {self.status}"]
        if self.area:
            lines.append(f"area: {self.area}")
        for key in LISTS:
            if self.lists.get(key):
                lines.append(f"{key}: [{', '.join(self.lists[key])}]")
        lines += [f"{key}: {value}" for key, value in (("start", self.start), ("due", self.due)) if value]
        lines.append(f"created: {self.created}")
        if self.closed:
            lines.append(f"closed: {self.closed}")
        if self.status == "hold":
            lines += [f"{key}: {value}" for key, value in (("held", self.held), ("hold", one_line(self.hold))) if value]
        if self.prompt:
            lines.append(f"prompt: {one_line(self.prompt)}")
        if self.goal:
            lines.append(f"goal: {one_line(self.goal)}")
        lines.append("---")
        return "\n".join(lines) + "\n" + (self.summary.strip() + "\n" if self.summary.strip() else "")

    @property
    def name(self) -> str:
        """The short name: the given one, else the first sentence of the title."""
        return self.title if self.prompt else names.short(self.title) or self.title

    def as_dict(self) -> dict:
        return {"id": self.id, "title": self.title, "name": self.name, "prompt": self.prompt, "status": self.status, "area": self.area, "start": self.start, "due": self.due, "created": self.created,
                "closed": self.closed, "held": self.held, "hold": self.hold, "goal": self.goal, "summary": self.summary, **{k: list(self.lists.get(k, [])) for k in LISTS}}


class TaskError(ValueError):
    pass


def one_line(text: str) -> str:
    return " ".join(str(text).split())[:200]


def number(task_id: str) -> int:
    match = ID.match(task_id or "")
    return int(match.group(1)) if match else -1


def make_id(n: int) -> str:
    return f"T{n:03d}"


def is_id(text: str) -> bool:
    return bool(ID.match(text or ""))


def today() -> str:
    return time.strftime("%Y-%m-%d")


# --- settings and folder
def settings(workspace: Workspace) -> dict:
    table = workspace.config.data.get("tasks", {}) if workspace.config else {}
    table = table if isinstance(table, dict) else {}
    return {"share": table.get("share") is True, "match": table.get("match", True) is not False,
            "summaries": table.get("summaries", True) is not False}   # mush.tasksummary


def problems(data: dict) -> list[str]:
    table = data.get("tasks")
    if table is None:
        return []
    if not isinstance(table, dict):
        return ["[tasks] must be a table"]
    out = [f"[tasks] unknown key '{k}'; keys: {', '.join(sorted(SETTINGS))}" for k in sorted(set(table) - SETTINGS)]
    out += [f"[tasks] {k} must be true or false" for k in SETTINGS if k in table and not isinstance(table[k], bool)]
    return out


def shared_folder(workspace: Workspace) -> Path:
    from mush import notes
    return notes.notes_dir(workspace) / "tasks"


def local_folder(workspace: Workspace) -> Path:
    return workspace.state / "tasks"


def folder(workspace: Workspace) -> Path:
    return shared_folder(workspace) if settings(workspace)["share"] else local_folder(workspace)


# --- files
def parse(text: str) -> Task | None:
    text = text.lstrip("\ufeff").replace("\r\n", "\n")
    lines = text.split("\n")
    if not lines or lines[0].strip() != "---" or "---" not in [l.strip() for l in lines[1:]]:
        return None
    end = 1 + [l.strip() for l in lines[1:]].index("---")
    fields: dict[str, object] = {}
    for line in lines[1:end]:
        key, sep, raw = line.partition(":")
        if not sep:
            continue
        key, raw = key.strip(), raw.strip()
        if key in LISTS:
            fields[key] = [v.strip() for v in raw.strip("[]").split(",") if v.strip()] if raw else []
        else:
            fields[key] = raw
    if not is_id(str(fields.get("id", ""))):
        return None
    status = str(fields.get("status", "open"))
    return Task(str(fields["id"]), str(fields.get("title", "")), status if status in STATUSES else "open",
                str(fields.get("area", "")), {k: list(fields.get(k, [])) for k in LISTS if fields.get(k)},
                str(fields.get("created", "")), str(fields.get("closed", "")), "\n".join(lines[end + 1:]).strip(),
                prompt=str(fields.get("prompt", "")), goal=str(fields.get("goal", "")), held=str(fields.get("held", "")), hold=str(fields.get("hold", "")), **{k: v if DAY.fullmatch(v := str(fields.get(k, ""))) else "" for k in ("start", "due")})


def load_all(workspace: Workspace) -> list[Task]:
    """Newest first."""
    base = folder(workspace)
    if not base.is_dir():
        return []
    found = []
    for path in base.glob("T*.md"):
        try:
            task = parse(path.read_text(encoding="utf-8"))
        except OSError:
            continue
        if task and path.stem == task.id:
            found.append(task)
    return sorted(found, key=lambda t: t.number, reverse=True)


def get(workspace: Workspace, task_id: str) -> Task:
    path = folder(workspace) / f"{task_id}.md"
    task = parse(path.read_text(encoding="utf-8")) if path.is_file() else None
    if task is None:
        raise TaskError(f"no task {task_id}" if is_id(task_id) else f"'{task_id}' is not a task id (T042)")
    return task


def save(workspace: Workspace, task: Task, index: bool = True) -> Path:
    base = folder(workspace)
    base.mkdir(parents=True, exist_ok=True)
    path = base / f"{task.id}.md"
    path.write_text(task.text(), encoding="utf-8", newline="\n")
    if index:
        write_index(workspace)
    return path


def next_id(workspace: Workspace) -> str:
    """One more than the highest id in either folder, so a switch of `share` never gives an id twice."""
    high = 0
    for base in (local_folder(workspace), shared_folder(workspace)):
        if base.is_dir():
            high = max([high, *(number(p.stem) for p in base.glob("T*.md"))])
    return make_id(high + 1)


def new(workspace: Workspace, title: str, source: str = "", area: str = "", repos: list[str] | None = None) -> Task:
    task = Task(next_id(workspace), one_line(title) or "(no title)", "open", area, {}, today())
    if source:
        task.add("from", source)
    for repo in repos or []:
        task.add("repos", repo)
    save(workspace, task)
    return task


def index_text(tasks: list[Task]) -> str:
    lines = ["# Tasks", "", "Generated by mush; edit the task files, not this one.", ""]
    for status in STATUSES:
        group = [t for t in tasks if t.status == status]
        if group:
            lines += [f"## {status} ({len(group)})", ""]
            lines += [f"- {t.id} {t.title}" + (f" [{t.area}]" if t.area else "")
                      + (f" ({len(t.get('runs'))} runs)" if t.get("runs") else "") for t in group]
            lines.append("")
    return "\n".join(lines)


def write_index(workspace: Workspace) -> Path:
    base = folder(workspace)
    base.mkdir(parents=True, exist_ok=True)
    path = base / INDEX
    path.write_text(index_text(load_all(workspace)), encoding="utf-8", newline="\n")
    return path


def set_status(workspace: Workspace, task_id: str, status: str, summary: str | None = None, why: str = "", day: str = "") -> Task:
    """`why`: what a task on hold waits for. `day`: when a closed task was closed, if not today."""
    if status not in STATUSES:
        raise TaskError(f"status must be one of {', '.join(STATUSES)}")
    task = get(workspace, task_id)
    task.status = status
    task.closed = "" if status in LIVE else day or today()
    task.held, task.hold = (task.held or today(), one_line(why) or task.hold) if status == "hold" else ("", "")
    if summary is not None:
        task.summary = summary
    save(workspace, task)
    return task


def set_goal(workspace: Workspace, task_id: str, goal: str) -> Task:
    """The goal that the person agreed to. It stays when the task closes or opens again."""
    task = get(workspace, task_id)
    task.goal = one_line(goal)
    save(workspace, task)
    return task


def set_share(workspace: Workspace, share: bool) -> tuple[int, Path]:
    """Move every task file to the folder of `share` (once) and write the setting into mush.toml."""
    src, dst = (local_folder(workspace), shared_folder(workspace)) if share else \
        (shared_folder(workspace), local_folder(workspace))
    moved = 0
    if src.is_dir():
        dst.mkdir(parents=True, exist_ok=True)
        for path in sorted(src.glob("T*.md")):
            if not (dst / path.name).exists():
                shutil.move(str(path), str(dst / path.name))
                moved += 1
        (src / INDEX).unlink(missing_ok=True)
        try:
            src.rmdir()
        except OSError:
            pass
    write_setting(workspace.config.path, "share", share)
    workspace.config.data.setdefault("tasks", {})["share"] = share
    write_index(workspace)
    return moved, dst


def write_setting(path: Path, key: str, value: object) -> None:
    """Set one key of [tasks] in mush.toml; the rest of the file (and its comments) stays."""
    from mush.tomledit import new_block, parse, parse_text, read_file, save, spaced
    raw, bom, text = read_file(path)
    parsed = parse_text(text)
    if parsed.problem:
        raise TaskError(f"{path}: {parsed.problem}")
    table = {**(parsed.data.get("tasks") or {}), key: value}
    doc = parse(text)
    doc.blocks = spaced([b for b in doc.blocks if b.path != ("tasks",)] + [new_block(("tasks",), list(table.items()))])
    save(path, raw, bom, doc.render())


# --- runs
CJK = re.compile(r"[\u3040-\u30ff\u3400-\u9fff\uac00-\ud7af]+")


def words(text: str) -> set[str]:
    """Latin words (3+ letters, no stop words) and, for Japanese, Chinese and Korean text, each pair of characters."""
    from mush.recall import STOP
    out = {w.lower() for w in re.findall(r"[A-Za-z][A-Za-z0-9_-]{2,}", text or "")} - STOP
    for run in CJK.findall(text or ""):
        out |= {run[i:i + 2] for i in range(len(run) - 1)} if len(run) > 1 else {run}
    return out


def match(tasks: list[Task], text: str) -> Task | None:
    """The open task whose title holds most of the words of `text` (at least MATCH of them), or None."""
    want = words(text.splitlines()[0] if text else "")
    if len(want) < 2:
        return None
    best, score = None, 0.0
    for task in tasks:
        if task.status not in LIVE:
            continue
        have = words(f"{task.title} {task.prompt}")
        share = len(want & have) / len(want)
        if share >= MATCH and share > score:
            best, score = task, share
    return best


REVIEW = re.compile(r"^Review PR #(\d+) of ([\w.-]+)")


def pr_ref_of(data: dict) -> str:
    """`<repo>#<n>` of a review run (the run's `pr_ref`, or its task text for older runs); '' for other runs."""
    if data.get("pr_ref"):
        return str(data["pr_ref"])
    match = REVIEW.match(str(data.get("task") or "")) if data.get("flow") == "review" else None
    return f"{match.group(2)}#{match.group(1)}" if match else ""


def is_work(data: dict) -> bool:
    from mush.flows.system import SYSTEM
    return data.get("flow") not in (*NOT_WORK, *SYSTEM) and not data.get("trigger_of") and not data.get("trigger")


def title_of(task_text: str) -> str:
    return one_line(names.first_line(task_text))[:120]


def rename(workspace: Workspace, item: str, name: str) -> str:
    """Name a task (T042) or a run. An empty name brings the automatic one back. Returns the name it has now."""
    if is_id(item):
        task = get(workspace, item)
        if names.clean(name):
            task.prompt = task.prompt or task.title
            task.title = names.clean(name)
        elif task.prompt:
            task.title, task.prompt = task.prompt, ""
        save(workspace, task)
        return task.name
    from mush.flows import runs
    run = runs.load(workspace, item)   # KeyError: no such run
    names.rename_run(run.folder, name)
    return names.of_run(run.folder, run.data)


def link_run(workspace: Workspace, run_data: dict, wanted: str | None = None) -> tuple[Task | None, str]:
    """Find or make the task of a new run. Returns the task and how it was found (for the run's message)."""
    if not is_work(run_data):
        return None, ""
    tasks = load_all(workspace)
    task, how = None, ""
    if wanted:
        task, how = get(workspace, wanted), "given"
    pr = pr_ref_of(run_data)
    if task is None and pr:
        task = next((t for t in tasks if pr in t.get("prs")), None)
        how = "same PR" if task else ""
    trail = run_data.get("trail")
    if task is None and trail:
        task = next((t for t in tasks if t.status in LIVE and trail in trails_of(workspace, t)), None)
        how = "same trail" if task else ""
    chat = _of_chat(workspace, run_data, tasks)
    if task is None and chat:
        task, how = chat, "same chat"
        if _only_chat(workspace, chat) and not chat.prompt:   # its title is only the first message: the run says it better
            title, given = title_of(run_data.get("task", "")), names.clean(run_data.get("name", ""))
            task.title, task.prompt = given or title or task.title, title if given else ""
    elif task and chat and task.id != chat.id and _only_chat(workspace, chat):   # the work has a task already: the chat belongs to it
        for run_id in list(chat.get("runs")):
            move_run(workspace, run_id, task.id)
        set_status(workspace, chat.id, "dropped", f"This work goes on as {task.id}.")
        task = get(workspace, task.id)
    if task is None and settings(workspace)["match"]:
        task = match(tasks, run_data.get("task", "")) or match(tasks, run_data.get("name", ""))
        how = "title match" if task else ""
    if task is None:
        title, given = title_of(run_data.get("task", "")), names.clean(run_data.get("name", ""))
        task = new(workspace, given or title, "chat" if run_data.get("chat") else "",
                   (run_data.get("areas") or [""])[0])
        if given:
            task.prompt = title
        how = "new"
    task.add("runs", run_data["id"])
    if pr:
        task.add("prs", pr)
    for repo in run_data.get("repos") or {}:
        task.add("repos", repo)
    if task.status == "hold" or task.status != "open" and how != "given":   # new work on it: it does not wait any more
        task.status, task.held, task.hold = "open", "", ""
    save(workspace, task)
    return task, how


def leaves(workspace: Workspace, wanted: str | None, caller: dict | None) -> tuple[Task, Task] | None:
    """(the task of the chat, the task it goes to) when a chat starts a run for another task than its own, else None.
    Not when the chat worked on that task before, or when its own task is only the chat."""
    from mush.flows import runs
    session = (caller or {}).get("session")
    if not wanted or not session:
        return None
    target, chat = get(workspace, wanted), _of_chat(workspace, {"caller": caller}, load_all(workspace))
    if chat is None or chat.id == target.id or _only_chat(workspace, chat):
        return None
    if any(((runs.read_state(runs.folder(workspace) / r) or {}).get("caller") or {}).get("session") == session for r in target.get("runs")):
        return None
    return chat, target


def _of_chat(workspace: Workspace, run_data: dict, tasks: list[Task]) -> Task | None:
    """The live task of the chat that starts this run, when mush knows the chat (mush.chat)."""
    from mush.flows import runs
    session = (run_data.get("caller") or {}).get("session")
    if not session:
        return None
    for path in sorted(runs.folder(workspace).glob(f"*-{runs.CHAT}-*"), reverse=True):   # the newest part of the chat
        data = runs.summary(path)
        if data and (data.get("caller") or {}).get("session") == session:
            return next((t for t in tasks if path.name in t.get("runs") and t.status in LIVE), None)
    return None


def _only_chat(workspace: Workspace, task: Task) -> bool:
    """Whether a chat in a terminal made this task and nothing else is in it."""
    from mush.flows import runs
    data = [runs.read_state(runs.folder(workspace) / r) or {} for r in task.get("runs")]   # a summary leaves these keys out
    return bool(data) and all(d.get("opened") == "terminal" and not d.get("continues") for d in data) and not (task.summary or task.start or task.due) \
        and not any(task.get(k) for k in ("prs", "cards", "debts", "issues"))


def trails_of(workspace: Workspace, task: Task) -> set[str]:
    from mush.flows import runs
    out = set()
    for run_id in task.get("runs"):
        path = runs.folder(workspace) / run_id
        data = runs.read_state(path) if runs.has_state(path) else None
        if data and data.get("trail"):
            out.add(data["trail"])
    return out


def task_of_run(workspace: Workspace, run_id: str) -> Task | None:
    return next((t for t in load_all(workspace) if run_id in t.get("runs")), None)


def move_run(workspace: Workspace, run_id: str, task_id: str) -> Task:
    from mush.flows import runs
    target = get(workspace, task_id)
    for task in load_all(workspace):
        if run_id in task.get("runs") and task.id != task_id:
            task.lists["runs"] = [r for r in task.get("runs") if r != run_id]
            save(workspace, task, index=False)
    run = runs.load(workspace, run_id)
    run.data["task_id"] = task_id
    run.save(touch=False)
    target.add("runs", run_id)
    save(workspace, target)
    return target


def add_pr(workspace: Workspace, run_id: str, pr: str) -> Task | None:
    task = task_of_run(workspace, run_id)
    if task and task.add("prs", pr):
        save(workspace, task)
    return task


def add_pr_for_trail(workspace: Workspace, trail: str, pr: str) -> Task | None:
    """Add a PR to the task of the newest work run on this trail."""
    from mush.flows import runs
    for run in runs.all_runs(workspace):
        if run.data.get("trail") == trail and is_work(run.data):
            task = task_of_run(workspace, run.id)
            if task and task.add("prs", pr):
                save(workspace, task)
            return task
    return None


def left_for_later(workspace: Workspace, trail: str) -> tuple[Task | None, list[dict]]:
    """The task of the trail, and the parts its runs left for later that are not a debt yet (by summary)."""
    from mush import debts
    from mush.flows import runs
    owner = next((r for r in runs.all_runs(workspace) if r.data.get("trail") == trail and is_work(r.data)), None)
    task = task_of_run(workspace, owner.id) if owner else None
    if task is None:
        return None, []
    have = {str(n.get("summary")) for n in debts.all_items(workspace, "debt") if n.get("from_task") == task.id}
    out, seen = [], set()
    for run_id in task.get("runs"):
        path = runs.folder(workspace) / run_id
        data = runs.read_state(path) if runs.has_state(path) else None
        for item in (data or {}).get("left") or []:
            if item.get("summary") and item["summary"] not in have and item["summary"] not in seen:
                seen.add(item["summary"])
                out.append(item)
    return task, out


def done_by_pr(workspace: Workspace, task: Task, left: list[dict], pr: str) -> list[str]:
    """A pull request means the task is done: the parts left become debts of the task (with their reason), and the
    task is closed. Returns the new debt ids."""
    from mush import debts
    made = []
    for item in left:
        made.append(debts.add(workspace, "debt", debts.Item(item["summary"], list(item.get("files") or []),
                                                            item.get("fix_when", "")), task.id, "pr", "",
                              f"Left for later when {pr} was opened. Why: {item.get('why', '')}"
                              + (f"\nFix when: {item['fix_when']}" if item.get("fix_when") else "")))
    task = get(workspace, task.id)
    task.add("prs", pr)
    task.status, task.closed, task.held, task.hold = "done", today(), "", ""
    save(workspace, task)
    return made


def migrate(workspace: Workspace, dry_run: bool = False) -> list[tuple[str, str, list[str]]]:
    """Make tasks from the runs that have none: one task per trail, one per run with no trail. Oldest first.
    Returns (task id, title, run ids)."""
    from mush.flows import runs
    linked = {r for t in load_all(workspace) for r in t.get("runs")}
    groups: dict[str, list[dict]] = {}
    for run in reversed(runs.all_runs(workspace)):
        data = run.data
        if data["id"] in linked or not is_work(data):
            continue
        pr = pr_ref_of(data)
        key = f"trail:{data['trail']}" if data.get("trail") else f"pr:{pr}" if pr else f"run:{data['id']}"
        groups.setdefault(key, []).append(data)
    out = []
    n = number(next_id(workspace))
    for key, group in groups.items():
        first = group[0]
        title = title_of(first.get("task", ""))
        task_id = make_id(n)
        n += 1
        ids = [d["id"] for d in group]
        out.append((task_id, title, ids))
        if dry_run:
            continue
        task = Task(task_id, title or "(no title)", "open" if any(d.get("status") in ("running", "waiting", "blocked")
                                                                  for d in group) else "done",
                    (first.get("areas") or [""])[0], {}, str(first.get("started", ""))[:10] or today())
        task.add("from", "migrate")
        for data in group:
            task.add("runs", data["id"])
            for repo in data.get("repos") or {}:
                task.add("repos", repo)
            for pr in data.get("prs") or []:
                task.add("prs", str(pr))
            if pr_ref_of(data):
                task.add("prs", pr_ref_of(data))
        if task.status == "done":
            task.closed = str(group[-1].get("updated", ""))[:10] or today()
        save(workspace, task, index=False)
        for data in group:
            try:
                run = runs.load(workspace, data["id"])
                run.data["task_id"] = task_id
                run.save(touch=False)
            except (KeyError, OSError):
                pass
    if not dry_run:
        write_index(workspace)
    return out


def lines(tasks: list[Task], all_: bool = False) -> list[str]:
    shown = [t for t in tasks if all_ or t.status in LIVE]
    if not shown:
        return ["no open tasks" if not all_ else "no tasks yet"]
    return [f"{t.id}  {t.status:<7} {t.name[:70]}" + (f"  [{t.area}]" if t.area else "")
            + f"  runs {len(t.get('runs'))}" + (f"  prs {', '.join(t.get('prs'))}" if t.get("prs") else "")
            for t in shown]


def show(task: Task) -> list[str]:
    out = [f"{task.id}: {task.title}", f"status: {task.status}" + (f" (closed {task.closed})" if task.closed else "") + (f" since {task.held}: {task.hold or 'no reason given'}" if task.status == "hold" else ""),
           f"created: {task.created}"]
    if task.goal:
        out.append(f"goal: {task.goal}")
    if task.area:
        out.append(f"area: {task.area}")
    for key in LISTS:
        if task.get(key):
            out.append(f"{key}: {', '.join(task.get(key))}")
    if task.summary:
        out += ["", task.summary]
    return out


def as_json(tasks: list[Task]) -> str:
    return json.dumps([t.as_dict() for t in tasks], indent=2, ensure_ascii=False)
