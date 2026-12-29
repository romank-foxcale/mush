"""The summary of a closed task, written by a small model before Claude Code deletes the chat (after about 30 days).

It reads the words of the person and the agent in the chats of the task (no tool output, secrets masked) and the results
of its runs. The chat text is never stored. One call gives three things:

| Result | Where it goes |
|---|---|
| summary | the task file: `mush.chat` gives it to a new chat, `mush.context` to the agents of related tasks |
| lessons | `proposed_lessons` of the newest run: the person says yes or no (`mush.proposals`) |
| problems that stay open | `proposed_debts` of the newest run: the same yes or no |

`watch` runs while the pages or the app are open. A task that the person closed is due at once; a task that closed by
itself, when its chat was quiet for a day. Tasks that closed before the first start are left to
`mush tasks summarize --all`. A summary that the person wrote or changed is never replaced; one that mush wrote is
written again after the task went on (Continue, or a new run). `[tasks] summaries = false` turns the watch off.
"""

from __future__ import annotations

import hashlib
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from mush import caller, chat, history, inbox, napkin, recap, tasks
from mush.flows import runs
from mush.workspace import Workspace

STATE = "task-summaries.json"
EVERY = 120
QUIET = 86_400          # seconds without a change in the chat of a task that closed by itself
TRIES, AGAIN = 3, 3600  # failed calls for one state of a task, and the seconds between them
HEAD, TAIL = 15_000, 45_000   # characters of a long chat: the task at its start, the decisions at its end
ITEMS = 3
_lock = threading.Lock()


def _digest(text: str) -> str:
    return hashlib.sha256(text.strip().encode()).hexdigest()[:16]


def _change(ws: Workspace, task_id: str, **values: Any) -> None:
    with _lock, inbox._locked(ws.state / f"{STATE}.lock", 5):
        data = history._read(ws.state / STATE)
        entry = data.setdefault("tasks", {}).setdefault(task_id, {})
        entry.update(values)
        history._write(ws.state / STATE, data)


def _since(ws: Workspace) -> float:
    """The first time that the watch ran here: older tasks are not summarized without a question."""
    with _lock, inbox._locked(ws.state / f"{STATE}.lock", 5):
        data = history._read(ws.state / STATE)
        if "since" not in data:
            data["since"] = time.time()
            history._write(ws.state / STATE, data)
        return float(data["since"])


def went_on(ws: Workspace, task_id: str) -> None:
    """The person opened the chat of the task again: a summary by mush can become old."""
    _change(ws, task_id, went_on=time.time())


def by_mush(ws: Workspace, task: tasks.Task) -> bool:
    entry = history._read(ws.state / STATE).get("tasks", {}).get(task.id, {})
    return bool(task.summary.strip()) and entry.get("digest") == _digest(task.summary)


def logs(ws: Workspace, task: tasks.Task) -> dict[Path, float]:
    """Each chat of the task -> the start of its first run there (0: the whole chat is about the task)."""
    out: dict[Path, float] = {}
    for run_id in sorted(task.get("runs")):
        folder = runs.folder(ws) / run_id
        data = runs.read_state(folder) if runs.has_state(folder) else None
        log = caller.log(ws.root, folder, data)[0] if data else None
        if log:
            out.setdefault(log, caller._time(data.get("started")) or 0)
    own = chat._log(chat.own(ws, task.id))
    if own:
        out.setdefault(own, 0)
    return out


def talk(log: Path, started: float) -> str:
    """What the person and the agent said, from the person's last message before the first run of the task."""
    from mush.plugins import sessions
    turns, first = [], 0
    for line in sessions._lines(log):
        turn = sessions._claude_turn(line)
        text = sessions._clean(turn[1]) if turn else ""
        if not text:
            continue
        if turn[0] == "PERSON" and (caller._time(line.get("timestamp")) or 0) <= started:
            first = len(turns)
        turns.append(f"{turn[0]}: {text}")
    return "\n\n".join(turns[first:])


def _newest_run(ws: Workspace, task: tasks.Task) -> runs.Run | None:
    """The run that holds the proposals. Not one that works now: its process writes the state from its own memory."""
    for run_id in sorted(task.get("runs"), reverse=True):
        try:
            run = runs.load(ws, run_id)
        except KeyError:
            continue
        if runs.shown_status(run.folder, run.data)[0] != "running":
            return run
    return None


def _lines(value: Any) -> list[str]:
    found = [" ".join(x.split())[:400] for x in value if isinstance(x, str) and x.strip()] if isinstance(value, list) else []
    return list(dict.fromkeys(found))[:ITEMS]


def write(ws: Workspace, task_id: str, call: Callable[..., Any]) -> dict[str, Any]:
    """Summarize one task now. Returns {summary, lessons, problems}. ValueError: nothing to read, or no answer."""
    from mush import redact
    from mush.flows import prompts
    task, at = tasks.get(ws, task_id), time.time()
    if task.summary.strip() and not by_mush(ws, task):
        raise ValueError(f"{task_id} has a summary that a person wrote; mush does not replace it")
    texts = [t for log, started in logs(ws, task).items() if (t := talk(log, started))]
    if not texts and not task.get("runs"):
        raise ValueError(f"{task_id} has no chat and no run to summarize")
    said = "\n\n".join(texts)
    if len(said) > HEAD + TAIL:
        said = f"{said[:HEAD]}\n\n[... cut ...]\n\n{said[-TAIL:]}"
    known = "\n".join(f"- {x.text}" for x in napkin.load(ws)) or "None"
    prompt = prompts.build("task-summary", [("Task", prompts.block("TASK", "", chat.brief(ws, task))),
                                            ("Known lessons", prompts.block("LESSONS", "", known)),
                                            ("Chat", prompts.block("CHAT", "", said or "The chat is gone."))], heading="#", config=ws.config)
    body = redact.deep(inbox.ask(ws, "task-summary", "light", call, prompt))
    text = str(body.get("summary") or "").strip()[:2000] if isinstance(body, dict) else ""
    if not text:
        raise ValueError(f"the model gave no summary of {task_id}")
    now = tasks.get(ws, task_id)   # the person can write one during the call
    if now.summary.strip() != task.summary.strip():
        raise ValueError(f"the summary of {task_id} changed during the call; mush keeps that one")
    now.summary = text
    tasks.save(ws, now)
    _change(ws, task_id, digest=_digest(tasks.get(ws, task_id).summary), at=at, tries=0)
    lessons, problems, run = _lines(body.get("lessons")), _lines(body.get("problems")), _newest_run(ws, now)
    if run and (lessons or problems):
        seen = {str(x.get("text")) for x in run.data.get("answered", [])}
        for key, items in (("proposed_lessons", lessons), ("proposed_debts", problems)):
            old = run.data.get(key) or []
            run.data[key] = [*old, *(x for x in items if x not in old and x not in seen)]
        run.save(touch=False)
    return {"summary": text, "lessons": lessons if run else [], "problems": problems if run else []}


def without(ws: Workspace) -> list[str]:
    """The closed or finished tasks with no summary that have a chat on this computer or a run, the oldest first: their chats go first."""
    groups = recap.overview(ws)["groups"]
    return [t.id for t in reversed(tasks.load_all(ws)) if (groups[t.id]["group"] == "closed" or groups[t.id]["ended"]) and not t.summary.strip()
            and (t.get("runs") or logs(ws, t))]


def due(ws: Workspace, now: float | None = None) -> list[str]:
    now, since = time.time() if now is None else now, _since(ws)
    known = history._read(ws.state / STATE).get("tasks", {})
    found, groups, out = tasks.load_all(ws), recap.overview(ws)["groups"], []
    for task in found:
        entry = known.get(task.id, {})
        if groups[task.id]["group"] != "closed" and not groups[task.id]["ended"] or task.summary.strip() and entry.get("digest") != _digest(task.summary):
            continue
        started = max((caller._time((runs.summary(runs.folder(ws) / r) or {}).get("started")) or 0 for r in task.get("runs")), default=0)
        if entry.get("at") and max(started, entry.get("went_on", 0)) <= entry["at"]:
            continue   # nothing went on since the summary
        chats = logs(ws, task)
        try:
            last = max([started, *(p.stat().st_mtime for p in chats)])
        except OSError:
            continue
        by_hand = task.status not in tasks.LIVE and task.closed >= time.strftime("%Y-%m-%d", time.localtime(since))
        if not last or last <= entry.get("at", 0) or last <= since and not by_hand:
            continue
        if now - last < QUIET and (entry.get("at") or not by_hand):
            continue
        if entry.get("tries", 0) >= TRIES and last <= entry.get("failed", 0) or now - entry.get("failed", 0) < AGAIN:
            continue
        out.append(task.id)
    return out


def look(ws: Workspace, call: Callable[..., Any] | None = None) -> list[str]:
    """Summarize what is due. Returns the task ids that got a summary."""
    if not tasks.settings(ws)["summaries"] or call is None and not ws.config.data.get("models"):
        return []
    made: list[str] = []
    try:
        with inbox._locked(ws.state / f"{STATE}.run.lock", 0):   # the app and `mush ui` can both be open
            for task_id in due(ws):
                if call is None:
                    from mush.flows import real_runtime
                    call = real_runtime(ws, say=lambda text: None).call
                try:
                    write(ws, task_id, call)
                    made.append(task_id)
                except Exception as error:  # noqa: BLE001 - one task must not stop the others
                    entry = history._read(ws.state / STATE).get("tasks", {}).get(task_id, {})
                    _change(ws, task_id, failed=time.time(), tries=entry.get("tries", 0) % TRIES + 1, error=str(error)[:300])
    except inbox.InboxError:
        pass   # another process does it now
    return made


def watch(path: Path) -> None:
    def work() -> None:
        from mush.ui.storage_api import _workspace
        while True:
            try:
                look(_workspace(path))
            except Exception:  # noqa: BLE001 - for example the file is being edited: the next look tries again
                pass
            time.sleep(EVERY)
    threading.Thread(target=work, daemon=True).start()
