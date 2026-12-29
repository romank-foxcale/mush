"""The dashboard: the home page of `mush ui` (plans/core.md, F), and the actions of the Debts and issues box.

| Request | What it does |
|---|---|
| GET /api/dashboard | what needs the person, open tasks, debts and issues, health per week, how each part performs, calibration |
| POST /api/dashboard/item {id, action, task, reason, fix_when} | close a debt or an issue (fixed, drop), carry an issue as a debt, or with `ids`: fix them now, or make a task (mush.fixnow) |
"""

from __future__ import annotations

from collections import defaultdict
from datetime import date, datetime
from pathlib import Path
from typing import Any

from mush import debts, detect, tasklog, tasks

WEEKS = 8


def _workspace(path: Path):
    from mush.ui.storage_api import _workspace as ws
    return ws(path)


def _err(message: str, where: str = "dashboard") -> dict[str, Any]:
    return {"ok": False, "errors": [{"where": where, "message": message}]}


def week_of(stamp: str) -> str:
    try:
        year, week, _ = datetime.fromisoformat(stamp).isocalendar()
    except (TypeError, ValueError):
        return ""
    return f"{year}-W{week:02d}"


def needs(ws, everything: list | None = None) -> list[dict[str, Any]]:
    """Runs that wait for the person, and what waits for a yes in them. `everything`: the runs, when the caller has them."""
    from mush import names, proposals, recap
    from mush.flows import runs
    out, asked = [], []
    everything = runs.summaries(ws) if everything is None else everything
    linked = recap.links(everything)
    for run in everything[:200]:
        data = run.data
        if data.get("status") == "waiting" and not linked.get(run.id, {}).get("replaced"):   # a later run did the work
            out.append({"kind": "run", "run": run.id, "task": data.get("task_id", ""), "flow": data.get("flow"),
                        "name": names.of_run(run.folder, data), "started": data.get("started", ""),
                        "text": str(data.get("reason") or "waits for you")[:300]})
        asked += [{"kind": kind, "run": run.id, "task": data.get("task_id", ""), "flow": data.get("flow"),
                   "started": data.get("started", ""), "text": text} for kind, text in proposals.of_run(run)]
    return out + asked


def health(logs: dict[str, list[dict]]) -> list[dict[str, Any]]:
    """Per week (newest first): tasks with an ended run, the person's answers per task, first-try gate passes, proof
    fails, review findings per run, tokens per task."""
    weeks: dict[str, dict[str, Any]] = defaultdict(lambda: {"tasks": set(), "runs": 0, "person": 0, "gated": 0,
                                                            "first_pass": 0, "proof_fails": 0, "findings": 0, "tokens": 0})
    for task_id, lines in logs.items():
        for line in lines:
            week = week_of(str(line.get("ended") or line.get("started") or ""))
            if not week:
                continue
            w = weeks[week]
            w["tasks"].add(task_id)
            w["runs"] += 1
            w["person"] += int(line.get("person") or 0)
            if line.get("flow") in ("do", "build", "fix"):
                w["gated"] += 1
                w["first_pass"] += 1 if not line.get("gate_fails") else 0
            w["proof_fails"] += int(line.get("proof_fails") or 0)
            w["findings"] += int(line.get("review_findings") or 0)
            t = line.get("tokens") or {}
            w["tokens"] += int(t.get("input") or 0) + int(t.get("cached") or 0) + int(t.get("output") or 0)
    out = []
    for week in sorted(weeks, reverse=True)[:WEEKS]:
        w = weeks[week]
        n = len(w["tasks"]) or 1
        out.append({"week": week, "tasks": len(w["tasks"]), "runs": w["runs"],
                    "person_per_task": round(w["person"] / n, 2),
                    "first_try_gate": round(w["first_pass"] / w["gated"], 2) if w["gated"] else None,
                    "proof_fails": w["proof_fails"], "findings_per_run": round(w["findings"] / (w["runs"] or 1), 2),
                    "tokens_per_task": int(w["tokens"] / n)})
    return out


def parts(logs: dict[str, list[dict]]) -> dict[str, list[dict[str, Any]]]:
    """How each skill, hook and model performs, from the task logs."""
    skills: dict[str, dict[str, int]] = defaultdict(lambda: {"runs": 0, "failed": 0})
    hooks: dict[str, dict[str, int]] = defaultdict(lambda: {"runs": 0, "failed": 0})
    models: dict[str, dict[str, float]] = defaultdict(lambda: {"calls": 0, "failed": 0, "seconds": 0.0})
    for lines in logs.values():
        for line in lines:
            used: dict[str, bool] = {}
            for step in (line.get("steps") or {}).values():
                for skill in step.get("skills") or []:
                    used[skill] = used.get(skill, False) or bool(step.get("failed")) or line.get("status") == "failed"
            for skill, failed in used.items():
                skills[skill]["runs"] += 1
                skills[skill]["failed"] += 1 if failed else 0
            for hook in line.get("hooks") or []:
                name = str(hook.get("flow"))
                hooks[name]["runs"] += 1
                hooks[name]["failed"] += 0 if hook.get("status") in ("done", "skipped", "off") else 1
            for name, m in (line.get("models") or {}).items():
                models[name]["calls"] += m.get("calls", 0)
                models[name]["failed"] += m.get("failed", 0)
                models[name]["seconds"] = round(models[name]["seconds"] + float(m.get("seconds") or 0), 1)
    table = lambda d: [{"name": k, **v} for k, v in sorted(d.items(), key=lambda kv: -kv[1].get("runs", kv[1].get("calls", 0)))]  # noqa: E731
    return {"skills": table(skills), "hooks": table(hooks), "models": table(models)}


def items(ws) -> list[dict[str, Any]]:
    out = []
    today = date.today()
    for note in debts.all_items(ws, open_only=True):
        try:
            since = date.fromtimestamp((ws.root / note.path).stat().st_mtime)
        except OSError:
            since = today
        out.append({"id": note.get("id"), "kind": note.get("kind"), "summary": note.get("summary"),
                    "repeats": debts.repeats(str(note.get("summary") or "")), "area": note.area,
                    "task": note.get("from_task"), "fix_when": note.get("fix_when") or "", "source": note.get("source") or "",
                    "files": note.get("files") or [], "days": (today - since).days, "path": note.path})
    return sorted(out, key=lambda x: (x["kind"] != "issue", -x["days"]))


def not_held(asked: list[dict], groups: dict) -> list[dict]:
    """Without the runs of tasks on hold: the person decided to wait. Their lessons, debts and issues still need an answer."""
    return [x for x in asked if x["kind"] != "run" or groups.get(x["task"], {}).get("group") != "hold"]


def by_task(asked: list[dict], found: list[dict], all_tasks: list, groups: dict) -> list[dict[str, Any]]:
    """One row for each task that needs an answer: how many runs wait, lessons and debts to keep, and issues to decide.
    An open debt is decided already (fix it later), so it needs no answer. Work with no task has the id ''."""
    rows: dict[str, dict[str, Any]] = {}
    known = {t.id: t for t in all_tasks}
    keys = {"run": "runs", "lesson": "lessons", "debt": "debts", "issue": "issues"}
    for x in [*asked, *(i for i in found if i["kind"] == "issue")]:
        task = known.get(str(x.get("task") or ""))
        row = rows.setdefault(task.id if task else "", {
            "id": task.id if task else "", "name": task.name if task else "Runs with no task", "run": x.get("run", ""),
            "group": groups.get(task.id, {}).get("group", "open") if task else "open", "runs": 0, "lessons": 0, "debts": 0, "issues": 0})
        row[keys[x["kind"]]] += 1
    order = {"open": 0, "review": 1, "hold": 2, "closed": 3}
    return sorted(rows.values(), key=lambda r: (order[r["group"]], -tasks.number(r["id"])))


def stuck(all_runs: list, all_tasks: list, seen: dict) -> list[dict[str, Any]]:
    """Runs of an open task that ended badly (interrupted, blocked, failed) and that no later run replaced: the person
    continues or closes them. The same rule as the group of the task (recap.group); needs() has the runs that wait."""
    from mush import recap
    from mush.flows import runs
    by_id, out = {r.id: r for r in all_runs}, []
    for task in all_tasks:
        if seen["groups"].get(task.id, {}).get("group") != "open":
            continue
        for run in (by_id[i] for i in task.get("runs") if i in by_id):
            if run.data.get("reason") == recap.CLOSED or seen["links"].get(run.id, {}).get("replaced"):
                continue
            status = runs.shown_status(run.folder, run.data)[0]
            if status in recap.OPEN and status != "waiting":
                out.append({"kind": "run", "run": run.id, "task": task.id})
    return out


def report(path: Path) -> tuple[int, dict[str, Any]]:
    ws = _workspace(path)
    logs = detect.all_logs(ws)
    from mush import recap
    from mush.flows import runs
    all_runs = runs.summaries(ws)   # read once: an old run is packed, and to unpack it is most of the work here
    open_tasks, everything, found = [], tasks.load_all(ws), items(ws)
    seen = recap.overview(ws, all_runs, task_list=everything)
    groups, review = seen["groups"], 0
    for task in everything:
        where = groups.get(task.id, {}).get("group", task.status)
        review += where == "review"
        if where != "open":
            continue
        t = tasklog.total(logs.get(task.id, []))
        open_tasks.append({"id": task.id, "title": task.title, "name": task.name, "area": task.area, "prs": task.get("prs"),
                           "debts": [x["id"] for x in found if x["kind"] == "debt" and x["task"] == task.id], "runs": len(task.get("runs")),
                           "person": t["person"], "minutes": round(t["seconds"] / 60), "tokens": t["input"] + t["cached"] + t["output"]})
    try:
        from mush import calibrate
        cal = calibrate.state(ws, save=False)   # this read holds no lock; the Calibration page saves
    except Exception:   # calibration is optional for the page
        cal = {"pending": [], "changes": []}
    asked = not_held(needs(ws, all_runs), groups)
    from mush import inbox
    try:
        slack = inbox.counts(ws)
    except inbox.InboxError:   # the Inbox page shows the problem
        slack = {}
    from mush.ui import knowledge_api
    try:
        proposed = len(knowledge_api.waiting(ws))
    except ValueError:   # the Knowledge page shows the problem
        proposed = 0
    return 200, {"ok": True, "inbox": slack, "knowledge": proposed, "needs": asked, "by_task": by_task([*asked, *stuck(all_runs, everything, seen)], found, everything, groups), "tasks": open_tasks[:50], "open_tasks": len(open_tasks), "review_tasks": review,
                 "items": found, "health": health(logs), "parts": parts(logs), "calibration": cal,
                 "counts": {"debts": sum(1 for x in found if x["kind"] == "debt"),
                            "issues": sum(1 for x in found if x["kind"] == "issue")}}


def act(path: Path, payload: dict[str, Any]) -> tuple[int, dict[str, Any]]:
    ws = _workspace(path)
    item_id, action = str(payload.get("id") or ""), str(payload.get("action") or "")
    reason = str(payload.get("reason") or "")
    try:
        if action in ("keep", "refuse"):   # a lesson or a debt that an agent proposed (mush.proposals)
            from mush import proposals
            kind = str(payload.get("kind") or "")
            if kind not in proposals.KEYS:
                return 422, _err("kind must be lesson or debt")
            proposals.answer(ws, str(payload.get("run") or ""), kind, str(payload.get("text") or ""), action == "keep",
                             str(payload.get("fix_when") or ""))
        elif action == "fixed":
            task = str(payload.get("task") or "")
            debts.close(ws, item_id, "fixed", task if tasks.is_id(task) else "", reason)
        elif action == "drop":
            debts.close(ws, item_id, "dropped", "", reason)
        elif action == "debt":
            debts.to_debt(ws, item_id, str(payload.get("fix_when") or ""), reason)
        elif action in ("fix", "task"):
            from mush import fixnow
            ids = payload.get("ids") if isinstance(payload.get("ids"), list) else [item_id]
            found = fixnow.load(ws, [str(i) for i in ids])
            if action == "task":
                return 200, {**report(path)[1], "made": fixnow.make_task(ws, found, str(payload.get("title") or "").strip())}
            ids = [str(n.get("id")) for n in found]
            if any(fixnow.outside(ws, n) for n in found):   # no trail has these files: the chat of the task does it
                if not all(fixnow.outside(ws, n) for n in found):
                    return 422, _err("some of these are about files outside the repos; fix them separately")
                owners = {str(n.get("from_task")) for n in found}
                owner = next(iter(owners)) if len(owners) == 1 and found[0].get("kind") == "issue" else "T000"
                return 200, {"ok": True, "chat": owner if owner != "T000" else fixnow.make_task(ws, found), "ids": ids}
            from mush.ui.tasks_api import terminal
            command = f"mush {found[0].get('kind')} fix {' '.join(ids)}"
            if refused := terminal(ws, command):
                return 422, _err(refused)
            return 200, {"ok": True, "command": command}
        else:
            return 404, _err(f"no action '{action}'")
    except (debts.DebtError, tasks.TaskError) as error:
        return 422, _err(str(error))
    except KeyError as error:
        return 404, _err(str(error).strip("'\""))
    return report(path)
