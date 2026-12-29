"""Keep the knowledge current: what happened since the last look is compared with what mush knows.

What happened: the work runs that ended done, and the commits that reached `origin/<branch>` of each repo (merged PRs).
The topics of the inbox have the same step in mush/knowledge.py; their proposals stay in the topic. For each change the
knowledge graph gives the facts, decisions and documents that are linked to it or that match it, and one text call says
what is new, changed, no longer true, or still true although its evidence changed.

- `auto_save` does what the proposals say, without a question. Only a proposal with a reason in `ask` (a contradiction or
  a high risk: the model says so, or knowledge.doubt) waits in `.mush/knowledge.json` for the person. `undo` takes back
  what mush did, and the model does not propose it again.
- Only `decide` writes: a new fact is a note in `memory/company/`; a changed one replaces the old one, which stays as history.
- A document in `docs/`, `plans/` or `research/` is never edited: `marks` in the same file say that it was checked, or
  what replaced it, and the graph reads them.
- `[memory] update`: `auto` (default) looks after a run that ended and after an inbox check, in the background, at most
  once in 30 minutes; `ask` only when the person clicks; `off` never.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import sys
import threading
import time
from collections.abc import Callable
from contextlib import closing
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from mush import company, graph, history, know, notes
from mush.agents import Reply, Request
from mush.workspace import Workspace

FILE = "knowledge.json"
ROLE = "knowledge-update"
KINDS = ("new", "changed", "gone", "true")
FIRST_DAYS = 14     # the first look goes back this far
GROUP = 8           # changes in one call
MOST = 24           # changes in one look, the newest first
PAUSE = 30 * 60
KEEP_DAYS = 60
REJECTED = 40       # proposals that the person did not want, in the prompt
_lock = threading.RLock()


class KeepError(ValueError):
    pass


def path(ws: Workspace) -> Path:
    return ws.state / FILE


def load(ws: Workspace) -> dict[str, Any]:
    data: Any = {}
    try:
        data = json.loads(path(ws).read_text(encoding="utf-8"))
    except FileNotFoundError:
        pass
    except (OSError, ValueError) as error:
        raise KeepError(f"cannot read {path(ws)}: {error}") from None
    data = data if isinstance(data, dict) else {}
    return {"proposals": data.get("proposals") or [], "marks": data.get("marks") or {}, "seen": data.get("seen") or {}, "last": data.get("last") or {}}


class change:
    """Read, change and write the file; one process at a time (a lock file, stale after a minute)."""

    def __init__(self, ws: Workspace):
        self.ws, self.lock = ws, path(ws).with_suffix(".lock")

    def __enter__(self) -> dict[str, Any]:
        _lock.acquire()
        try:
            self.lock.parent.mkdir(parents=True, exist_ok=True)
            for _ in range(200):
                try:
                    os.close(os.open(self.lock, os.O_CREAT | os.O_EXCL))
                    break
                except (FileExistsError, PermissionError):
                    try:
                        if time.time() - self.lock.stat().st_mtime > 60:
                            self.lock.unlink(missing_ok=True)
                    except OSError:
                        pass
                    time.sleep(.05)
            else:
                raise KeepError("another mush process writes the knowledge file; try again")
            self.data = load(self.ws)
            return self.data
        except BaseException:
            _lock.release()
            raise

    def __exit__(self, kind: Any, *_: Any) -> None:
        try:
            if kind is None:
                target = path(self.ws)
                temp = target.with_suffix(".tmp")
                temp.write_text(json.dumps(self.data, ensure_ascii=False, indent=1), encoding="utf-8", newline="\n")
                for n in range(20):
                    try:
                        os.replace(temp, target)
                        break
                    except PermissionError:   # Windows: a virus scanner or a reader has the file open for a moment
                        if n == 19:
                            raise
                        time.sleep(.05)
        finally:
            self.lock.unlink(missing_ok=True)
            _lock.release()


def mode(data: dict[str, Any]) -> str:
    table = data.get("memory") if isinstance(data.get("memory"), dict) else {}
    return table.get("update") if table.get("update") in ("auto", "ask", "off") else "auto"


# ------------------------------------------------------------------ what happened

def fetch(ws: Workspace, say: Callable[[str], None] = lambda text: None) -> None:
    """The newest commits of each clone of a hub. A repo that cannot be reached is skipped: the look uses what is here."""
    env = {**os.environ, "GIT_TERMINAL_PROMPT": "0", "GCM_INTERACTIVE": "never"}
    for name, repo in ws.repos().items() if ws.hub else []:
        if repo.is_dir():
            try:
                done = subprocess.run(["git", "fetch", "--quiet", "origin"], cwd=repo, env=env, capture_output=True, timeout=90, stdin=subprocess.DEVNULL)
                if done.returncode:
                    say(f"{name}: not fetched, the code that is on this PC is used")
            except (OSError, subprocess.TimeoutExpired):
                say(f"{name}: not fetched, the code that is on this PC is used")


def _iso(days: float) -> str:
    return (datetime.now(timezone.utc) - timedelta(days=days)).strftime("%Y-%m-%dT%H:%M:%SZ")


def _runs(ws: Workspace, since: str) -> list[dict[str, Any]]:
    from mush.flows import prompts, runs
    from mush.tasks import NOT_WORK, title_of
    out = []
    for folder in graph._run_files(ws):
        data = runs.read_state(folder) or {}
        when = str(data.get("updated") or data.get("started") or "")
        if data.get("status") != "done" or data.get("flow") in (*NOT_WORK, "review") or data.get("trigger_of") or when <= since:
            continue
        texts = []
        if (folder / "brief.md").is_file():
            brief = (folder / "brief.md").read_text(encoding="utf-8", errors="replace")
            texts += [f"{t}: {body}" for t in ("Decisions", "Constraints", "Rejected ideas") if (body := prompts.section(brief, t)) and body != "None"]
        if (folder / "plan.md").is_file():
            texts.append("Plan: " + (folder / "plan.md").read_text(encoding="utf-8", errors="replace")[:3000])
        files = re.findall(r"^diff --git a/(\S+)", str(data.get("diff") or ""), re.M)
        out.append({"id": f"run:{folder.name}", "when": when, "title": title_of(str(data.get("task") or folder.name)), "link": f"run:{folder.name}",
                    "text": "\n".join([str(data.get("task") or "")[:1500], *texts]), "files": files[:40]})
    return out


def _commits(ws: Workspace, seen: dict[str, str]) -> tuple[list[dict[str, Any]], dict[str, str]]:
    out, heads = [], {}
    urls = {name: url for url, name in graph._repo_urls(ws).items()}
    for name, repo in ws.repos().items():
        ref, head = graph.ref_of(ws, name, repo) if repo.is_dir() else ("", "")
        if not head:
            continue
        heads[name] = head
        old = seen.get(name, "")
        if old == head:
            continue
        span = [f"--since={FIRST_DAYS} days ago", ref] if not old else [f"{old}..{ref}"]
        args = ["log", "--first-parent", "-m", "-n", str(MOST), "--name-only", "--format=%x01%H%x00%cI%x00%s%x00%b%x02", *span]
        try:
            raw = graph._git(repo, *args).decode("utf-8", "replace")
        except graph.GraphError:   # the old commit is gone (a rewritten branch): start again from the last days
            raw = graph._git(repo, *args[:-1], f"--since={FIRST_DAYS} days ago", ref).decode("utf-8", "replace")
        for entry in raw.split("\x01")[1:]:
            head_text, _, names = entry.partition("\x02")
            sha, when, subject, body = (head_text.split("\x00") + ["", "", ""])[:4]
            number = re.search(r"(?:#|pull request #)(\d+)", subject)
            link = f"https://github.com/{urls[name]}/" + (f"pull/{number[1]}" if number else f"commit/{sha}") if name in urls else f"commit:{name}/{sha[:12]}"
            body = "\n".join(x for x in body.splitlines() if not re.match(r"(?:co-authored-by|signed-off-by):", x, re.I)).strip()
            title = body.splitlines()[0] if subject.lower().startswith("merge pull request") and body else subject
            out.append({"id": f"commit:{name}/{sha[:12]}", "when": when, "title": f"{name}: {title[:200]}", "text": body[:1500], "link": link,
                        "files": [f"{name}/{f}" for f in names.split("\n") if f.strip()][:40]})
    return out, heads


def happened(ws: Workspace) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """(the changes since the last look, newest first; what to remember when they were looked at)."""
    seen = load(ws)["seen"]
    now = _iso(0)
    commits, heads = _commits(ws, seen.get("repos") or {})
    found = _runs(ws, seen.get("runs") or _iso(FIRST_DAYS)) + commits
    found.sort(key=lambda x: x["when"], reverse=True)
    return found[:MOST], {"runs": now, "repos": {**(seen.get("repos") or {}), **heads}}


# ------------------------------------------------------------------ the look

def _known(db: Any, group: list[dict[str, Any]]) -> dict[str, know.Hit]:
    """The knowledge that these changes can touch: everything linked to their files, and the best matches."""
    out: dict[str, know.Hit] = {}
    for item in group:
        n = 0
        for h in know.find(db, f"{item['title']}\n{item['text'][:1500]}", job="review", files=item["files"], top=40):
            if h.kind in ("rule", "decision", "fact", "doc") and not h.id.startswith("code:") and h.state != "replaced":
                out.setdefault(h.id, h)
                n += 1
                if n >= 6:
                    break
    return out


def look(ws: Workspace, call: Callable[[str, Request], Reply], say: Callable[[str], None] = lambda text: None,
         online: bool = True) -> dict[str, int]:
    """One look. Returns {changes, proposals, saved, failed}; saved: what mush did by itself."""
    from mush import inbox
    from mush.flows import prompts
    from mush.team import Team
    if online:
        say("getting the newest code")
        fetch(ws, say)
        try:
            history.update(ws, say)
        except Exception as error:  # noqa: BLE001 - the look goes on with the history that is here
            say(f"the history was not read: {str(error)[:200]}")
    say("reading what changed")
    changes, seen = happened(ws)
    areas, made, failed = sorted(Team(ws.config.data).areas), 0, []
    with closing(graph.refresh(ws, say)) as db:
        for n in range(0, len(changes), GROUP):
            group = changes[n:n + GROUP]
            say(f"comparing {min(n + GROUP, len(changes))} of {len(changes)} changes with what mush knows")
            known = _known(db, group)
            data = load(ws)
            waiting = [p for p in data["proposals"] if p["state"] == "open"]
            facts = [f"- {h.id} ({h.kind}{', ' + h.date if h.date else ''}): {h.title}" + (f" — {know._clean(h.text)[:300]}" if h.text else "")
                     + (f" [its evidence changed: {h.why_state}]" if h.state == "check" else "") for h in known.values()]
            facts += [f"- proposed: {p['summary'] or p['why']}" for p in waiting]
            facts += [f"- rejected by the person: {p['kind']} {p['old']} {p['summary']}".rstrip() for p in reversed(data["proposals"]) if p["state"] in ("skipped", "wrong")][:REJECTED]
            text = "\n\n".join("\n".join([f"### {c['id']}", f"Title: {c['title']}", f"Date: {c['when'][:10]}", *([c["text"]] if c["text"] else []),
                                         *([f"Changed files: {', '.join(c['files'][:25])}"] if c["files"] else [])]) for c in group)
            prompt = prompts.build(ROLE, [("Changes", prompts.block("CHANGES", "", text)), ("Known facts", "\n".join(facts) or "none"),
                                          ("Areas", ", ".join(areas) or "none")], heading="#", config=ws.config)
            try:
                body = inbox.ask(ws, ROLE, "light", call, prompt, say=say)
            except ValueError as error:
                failed.append(str(error)[:200])
                continue
            made += _keep(ws, body, {c["id"]: c for c in group}, known, set(areas))
    if failed and len(failed) == len(range(0, len(changes), GROUP)):
        with change(ws) as data:
            data["last"] = {"when": _iso(0), "error": failed[0], "changes": len(changes), "proposals": 0}
        raise KeepError(failed[0])
    with change(ws) as data:   # a failed group is not asked again and again: the next look goes on from here
        data["seen"] = seen
        data["last"] = {"when": _iso(0), "error": failed[0] if failed else "", "changes": len(changes), "proposals": made}
        old = _iso(KEEP_DAYS)
        data["proposals"] = [p for p in data["proposals"] if p["state"] == "open" or p["when"] > old]
    saved = auto_save(ws) if mode(ws.config.data) == "auto" else 0
    return {"changes": len(changes), "proposals": made, "saved": saved, "failed": len(failed)}


def _keep(ws: Workspace, body: dict[str, Any], changes: dict[str, dict], known: dict[str, know.Hit], areas: set[str]) -> int:
    from mush import inbox, knowledge
    clean, made, by_path = inbox._clean, 0, {n.path: n for n in notes.load(ws)}
    with change(ws) as data:
        have = {(p["kind"], p["old"], p["summary"].lower()) for p in data["proposals"]}
        for raw in body.get("proposals") if isinstance(body.get("proposals"), list) else []:
            if not isinstance(raw, dict) or raw.get("change") not in changes or raw.get("kind") not in KINDS:
                continue
            kind, old = raw["kind"], known.get(str(raw.get("fact") or ""))
            summary, why = clean(raw.get("summary"), 300), clean(raw.get("why"), 300)
            if kind in ("new", "changed") and not summary or kind in ("changed", "gone", "true") and old is None or kind in ("gone", "true") and not why:
                continue
            key = (kind, old.id if old else "", summary.lower())
            if key in have:
                continue
            have.add(key)
            source = changes[raw["change"]]
            since = str(raw.get("since") or "")
            since = since if re.fullmatch(r"\d{4}-\d{2}-\d{2}", since) else source["when"][:10]
            ask = (knowledge.doubt(by_path.get(old.id), since) if old and kind != "true" else "") or clean(raw.get("ask"), 200)
            data["proposals"].append({
                "id": hashlib.sha256(json.dumps([raw["change"], *key]).encode()).hexdigest()[:10], "kind": kind, "summary": summary if kind in ("new", "changed") else "",
                "body": clean(raw.get("body"), 1000) if kind in ("new", "changed") else "", "area": raw.get("area") if raw.get("area") in areas else "",
                "since": since, "why": why, **({"ask": ask} if ask or "ask" in raw else {}), "old": old.id if old else "",
                "old_text": old.title if old else "", "from": {"id": source["id"], "title": source["title"], "link": source["link"]},
                "files": [f for f in source["files"] if f in clean(raw.get("files"), 2000)][:5] if raw.get("files") else [], "state": "open", "when": _iso(0)})
            made += 1
    return made


# ------------------------------------------------------------------ the person's answers

def open_proposals(ws: Workspace) -> list[dict[str, Any]]:
    return [p for p in load(ws)["proposals"] if p["state"] == "open"]


def ready(p: dict[str, Any]) -> bool:
    """mush does this by itself. Without an answer on the risk (`ask`), only a new fact, which replaces nothing."""
    return p["state"] == "open" and ("ask" in p or p["kind"] == "new") and not p.get("ask") and not p.get("problem")


def auto_save(ws: Workspace, force: bool = False) -> int:
    """Do what the proposals say that need no answer, the oldest first. Not while a run works or waits: a changed memory
    stops it from continuing (knowledge.held). What cannot be done keeps its `problem` and waits for the person."""
    from mush import knowledge
    todo = sorted(reversed([p for p in open_proposals(ws) if ready(p)]), key=lambda p: p["since"])
    if not todo or not force and knowledge.held(ws):
        return 0
    saved = 0
    for p in todo:
        try:
            if p["old"] and not _in_use(ws, p["old"]):
                raise KeepError("another change replaced the known fact first")
            decide(ws, p["id"], "accept", auto=True)
            saved += 1
        except (KeyError, ValueError, OSError) as error:
            with change(ws) as data:
                for x in data["proposals"]:
                    if x["id"] == p["id"] and x["state"] == "open":
                        x["problem"] = str(error.args[0] if error.args else error)[:200]
    return saved


def _in_use(ws: Workspace, id: str) -> bool:
    with closing(graph.refresh(ws)) as db:
        row = db.execute("SELECT state FROM node WHERE id=?", (id,)).fetchone()
    return row is not None and row["state"] != "replaced"


def undo(ws: Workspace, id: str) -> None:
    """Take back what mush did by itself: a saved fact is retired, and what it replaced or retired counts again."""
    from mush import knowledge
    p = next((p for p in load(ws)["proposals"] if p["id"] == id and p["state"] == "accepted" and p.get("auto")), None)
    if p is None:
        raise KeyError("this change is not there any more; load the page again")
    if p["made"]:
        if not _in_use(ws, p["made"]):
            raise KeepError(f"{p['made']} was replaced or retired after that; open it to see what is used now")
        retire(ws, p["made"])
    if p["old"]:
        if not _is_note(ws, p["old"]):   # the mark goes: "replaced" or "checked"
            restore(ws, p["old"])
        elif p["kind"] == "true":
            _set_field(ws, p["old"], "checked", "")
        else:
            knowledge._status(ws, p["old"], "active")
    with change(ws) as data:
        for x in data["proposals"]:
            if x["id"] == id:
                x.update(state="wrong", answered=_iso(0))


def _is_note(ws: Workspace, id: str) -> bool:
    return any(n.path == id for n in notes.load(ws))


def _set_field(ws: Workspace, rel: str, key: str, value: str) -> None:
    file = ws.root / rel
    lines = file.read_text(encoding="utf-8-sig").replace("\r\n", "\n").split("\n")
    end = lines.index("---", 1)
    head = [x for x in lines[1:end] if x.partition(":")[0].strip() != key]
    file.write_text("\n".join(["---", *head, *([f"{key}: {value}"] if value else []), *lines[end:]]), encoding="utf-8", newline="\n")


def _known_id(ws: Workspace, id: str) -> None:
    with closing(graph.refresh(ws)) as db:
        if db.execute("SELECT 1 FROM node WHERE id=? AND kind IN ('rule','decision','fact','doc','plan','debt','issue')", (id,)).fetchone() is None:
            raise KeyError(f"mush does not know {id}; load the page again")


def confirm(ws: Workspace, id: str) -> None:
    """Still true: the "to check" mark ends, until the evidence changes again."""
    from mush.tasks import today
    _known_id(ws, id)
    if _is_note(ws, id):
        _set_field(ws, id, "checked", today())
    else:
        with change(ws) as data:
            data["marks"][id] = {"checked": today()}


def retire(ws: Workspace, id: str, why: str = "", by: str = "") -> None:
    """No longer true: agents stop getting it; the text stays as history."""
    from mush import memory_files
    _known_id(ws, id)
    if _is_note(ws, id):
        _set_field(ws, id, "status", "retired")
        memory_files.write_index(ws)
    else:
        with change(ws) as data:
            data["marks"][id] = {"replaced": " ".join(why.split())[:300] or "the person said that it is no longer true", "by": by}


def restore(ws: Workspace, id: str) -> None:
    """Undo `retire`."""
    from mush import memory_files
    if _is_note(ws, id):
        _set_field(ws, id, "status", "active")
        memory_files.write_index(ws)
    else:
        with change(ws) as data:
            data["marks"].pop(id, None)


def write(ws: Workspace, summary: str, body: str = "", area: str = "", source: str = "", since: str = "", replaces: str = "",
          evidence: list[str] | None = None) -> str:
    """Save one sentence that agents must know. A replaced note is superseded; a replaced document gets a mark."""
    note = replaces if replaces and _is_note(ws, replaces) else ""
    if replaces and not note:
        _known_id(ws, replaces)
    text = body.strip()
    if replaces and not note:
        text += f"\n\nReplaces what `{replaces}` said."
    made = company.save(ws, summary, source or "the person", since, area, text, note)
    if evidence:
        _set_field(ws, made, "evidence", f"[{', '.join(evidence)}]")
    if replaces and not note:
        retire(ws, replaces, f"replaced by {made}", made)
    return made


def decide(ws: Workspace, id: str, action: str, summary: str = "", body: str = "", auto: bool = False) -> str:
    """`accept` does what the proposal says and returns the path of a new fact, `skip` only closes it. auto: mush does it."""
    if action not in ("accept", "skip"):
        raise KeepError("choose accept or skip")
    found = next((p for p in load(ws)["proposals"] if p["id"] == id and p["state"] == "open"), None)
    if found is None:
        raise KeyError("this proposal is not open any more; load the page again")
    made = ""
    if action == "accept":
        if found["kind"] in ("new", "changed"):
            made = write(ws, " ".join((summary or found["summary"]).split()), (body or found["body"]) + f"\n\nSources:\n- {found['from']['title']}: {found['from']['link']}",
                         found["area"], found["from"]["link"], found["since"], found["old"], found.get("files"))
        elif found["kind"] == "gone":
            retire(ws, found["old"], found["why"])
        else:
            confirm(ws, found["old"])
    with change(ws) as data:
        for p in data["proposals"]:
            if p["id"] == id:
                p.update(state="accepted" if action == "accept" else "skipped", made=made, answered=_iso(0), **({"auto": True} if auto else {}))
    return made


def accept_all(ws: Workspace, ids: list[str]) -> tuple[int, list[str]]:
    done, problems = 0, []
    for id in ids:
        try:
            decide(ws, id, "accept")
            done += 1
        except (KeyError, ValueError, OSError) as error:
            problems.append(str(error.args[0] if error.args else error)[:200])
    return done, problems


# ------------------------------------------------------------------ on its own

def after_inbox(ws: Workspace, kind: str, before: dict[str, str], call: Callable[[str, Request], Reply], say: Callable[[str], None]) -> int:
    """After a check of Slack, Trello or Notion: find facts in the topics that are new or changed (and judge old open facts again), and save the
    decided ones (knowledge.auto_save). before: id ->
    time of the topics before the check. A failure is said, it never fails the check."""
    from mush import inbox, knowledge
    if mode(ws.config.data) != "auto":
        return 0
    ids = [x["id"] for x in inbox.load(ws, kind)["items"] if x["status"] == "new" and before.get(x["id"]) != x["latest"]
           or any(knowledge.unjudged(f) for f in x.get("facts") or [])]
    if not ids:
        knowledge.auto_save(ws)
        return 0
    try:
        found = knowledge.propose(ws, kind, ids, call, say)["facts"]
        knowledge.auto_save(ws)   # also those that waited for a run to end
        return found
    except Exception as error:  # noqa: BLE001
        say(f"no knowledge proposed: {str(error)[:200]}")
        return 0


def due(ws: Workspace, now: float | None = None) -> bool:
    if mode(ws.config.data) != "auto" or not ws.config.data.get("models"):
        return False
    started = str(load(ws)["last"].get("started") or load(ws)["last"].get("when") or "")
    if started and (now or time.time()) - datetime.fromisoformat(started.replace("Z", "+00:00")).timestamp() < PAUSE:
        return False
    return bool(happened(ws)[0])


def _spawn(ws: Workspace) -> None:
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
    subprocess.Popen([sys.executable, "-m", "mush", "memory", "update", "--auto"], cwd=ws.root, stdin=subprocess.DEVNULL,
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=flags, start_new_session=not flags)


def start_auto(ws: Workspace) -> bool:
    """`mush memory update --auto` in the background, when it is due. Never raises: a run must not fail on it."""
    if os.environ.get("MUSH_NO_BACKGROUND"):
        return False
    try:
        if mode(ws.config.data) == "auto":
            auto_save(ws)   # what waited for a run to end
        if not due(ws):
            return False
        with change(ws) as data:
            data["last"]["started"] = _iso(0)
        _spawn(ws)
        return True
    except (OSError, ValueError, KeyError):
        return False
