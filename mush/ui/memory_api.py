"""The Memory page: every fact, lesson and dictionary word, how often prompts used them, and the memory lint.

| Request                                | What it does                                                          |
|----------------------------------------|-----------------------------------------------------------------------|
| GET /api/memory                        | the facts, lessons, dictionary, use counts and lint state             |
| GET /api/memory/fact?path=<p>          | one fact file, its log entries and the runs that used it              |
| PUT /api/memory/fact {path, text}      | save a fact (new or changed) after the note check                     |
| POST /api/memory/retire {path}         | `status: retired`: agents stop getting it, the file stays             |
| DELETE /api/memory/lesson/<id>         | drop a lesson from the napkin                                         |
| PUT /api/memory/dictionary {entries}   | write the dictionary table                                            |
| POST /api/memory/lint {script}         | run the memory lint (only when more than lint_min runs ended)          |
| POST /api/memory/migrate               | `mush memory migrate`                                                 |
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from mush import dictionary, memory_files, memorylint, napkin, notes, recall


def _workspace(path: Path):
    from mush.ui.storage_api import _workspace as ws
    return ws(path)


def _err(message: str, where: str = "memory") -> dict[str, Any]:
    return {"ok": False, "errors": [{"where": where, "message": message}]}


def report(path: Path) -> tuple[int, dict[str, Any]]:
    ws = _workspace(path)
    root = ws.root
    used = recall.uses(root)
    all_notes = notes.load(ws)
    facts = [{"path": n.path, "kind": n.get("kind"), "area": n.area, "status": n.get("status"),
              "summary": n.get("summary"), "evidence": n.get("evidence") or [], "links": n.links,
              "uses": used.get(n.path, {}).get("count", 0), "last_used": used.get(n.path, {}).get("last", "")}
             for n in all_notes]
    lessons = [{"id": x.id, "text": x.text, "seen": x.seen, "last": x.last, "source": x.source,
                "uses": used.get(f"napkin:{x.id}", {}).get("count", 0),
                "last_used": used.get(f"napkin:{x.id}", {}).get("last", "")} for x in napkin.load(ws)]
    words_path = dictionary.location(root)
    entries, problems = dictionary.parse(words_path.read_text(encoding="utf-8-sig")) if words_path.is_file() else ([], [])
    problems += dictionary.check(entries, set(ws.config.data.get("areas", {}) or {}))
    state, text = memorylint.latest(root)
    can, why = memorylint.can_start(ws)
    every, least = memorylint.settings(ws.config.data)
    mode, budget = recall.settings(ws.config.data)
    folder = notes.folder_name(root)
    return 200, {"ok": True, "folder": folder, "migrated": folder == notes.FOLDER and not (root / notes.OLD_FOLDER).is_dir(),
                 "can_migrate": (root / notes.OLD_FOLDER).is_dir() and not (root / notes.FOLDER).is_dir(),
                 "facts": facts, "lessons": lessons, "areas": sorted(ws.config.data.get("areas", {}) or {}),
                 "dictionary": {"entries": [{"word": e.word, "means": e.means, "area": e.area, "not": e.not_}
                                            for e in entries], "problems": problems, "exists": words_path.is_file()},
                 "problems": notes.validate(ws, all_notes),
                 "recall": {"mode": mode, "budget": budget},
                 "lint": {"state": state, "report": text, "runs_since": memorylint.runs_since(ws), "can": can,
                          "why": why, "every": every, "min": least}}


def _fact_file(ws, rel: str) -> Path | None:
    """The file of a fact path, only inside the memory folder and only a note (not a memory file)."""
    folder = notes.notes_dir(ws)
    if not isinstance(rel, str) or not re.fullmatch(r"[A-Za-z0-9_./-]+\.md", rel) or ".." in rel:
        return None
    target = (ws.root / rel).resolve()
    try:
        target.relative_to(folder.resolve())
    except ValueError:
        return None
    return target if notes.is_note(folder.resolve(), target) else None


def fact(path: Path, rel: str) -> tuple[int, dict[str, Any]]:
    ws = _workspace(path)
    target = _fact_file(ws, rel)
    if target is None or not target.is_file():
        return 404, _err(f"no fact {rel}")
    log = memory_files.folder(ws.root) / memory_files.LOG
    entries = []
    if log.is_file():
        for block in log.read_text(encoding="utf-8").split("\n## ")[1:]:
            if f"`{rel}`" in block:
                entries.append(block.splitlines()[0])
    runs: list[dict[str, str]] = []
    use_log = ws.root / recall.USE_LOG
    if use_log.is_file():
        for raw in use_log.read_text(encoding="utf-8", errors="replace").splitlines():
            try:
                line = json.loads(raw)
            except ValueError:
                continue
            if rel in (line.get("ids") or []):
                runs.append({"run": line.get("run", ""), "node": line.get("node", ""), "when": line.get("when", "")})
    return 200, {"ok": True, "path": rel, "text": target.read_text(encoding="utf-8-sig"), "log": entries[-10:],
                 "runs": runs[-10:][::-1]}


def save_fact(path: Path, payload: dict[str, Any]) -> tuple[int, dict[str, Any]]:
    ws = _workspace(path)
    rel, text = payload.get("path"), payload.get("text")
    if not isinstance(text, str) or not text.strip():
        return 422, _err("a fact needs its text")
    rel = notes.note_path(ws.root, rel) if isinstance(rel, str) else rel
    target = _fact_file(ws, rel)
    if target is None:
        return 422, _err(f"a fact is {notes.folder_name(ws.root)}/<kebab-name>.md", "path")
    text = text.replace("\r\n", "\n")
    others = [n for n in notes.load(ws) if n.path != rel]
    errors = [e for e in notes.validate(ws, [*others, notes.parse(rel, text)]) if e.startswith(f"{rel}:")]
    if errors:
        return 422, {"ok": False, "errors": [{"where": rel, "message": e} for e in errors]}
    new = not target.exists()
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(text if text.endswith("\n") else text + "\n", encoding="utf-8", newline="\n")
    if new:
        memory_files.log(ws.root, "ui", [rel])
    memory_files.write_index(ws)
    return report(path)


def retire(path: Path, payload: dict[str, Any]) -> tuple[int, dict[str, Any]]:
    ws = _workspace(path)
    rel = payload.get("path")
    target = _fact_file(ws, rel) if isinstance(rel, str) else None
    if target is None or not target.is_file():
        return 404, _err(f"no fact {rel}")
    lines = target.read_text(encoding="utf-8-sig").replace("\r\n", "\n").split("\n")
    if not lines or lines[0] != "---" or "---" not in lines[1:]:
        return 422, _err(f"{rel} has no front matter")
    end = lines.index("---", 1)
    head = [line for line in lines[1:end] if line.partition(":")[0].strip() != "status"]
    target.write_text("\n".join(["---", *head, "status: retired", *lines[end:]]), encoding="utf-8", newline="\n")
    memory_files.write_index(ws)
    return report(path)


def drop_lesson(path: Path, lesson_id: str) -> tuple[int, dict[str, Any]]:
    ws = _workspace(path)
    if not re.fullmatch(r"[0-9a-f]{6}", lesson_id or "") or not napkin.drop(ws, lesson_id):
        return 404, _err(f"no lesson [{lesson_id}]")
    return report(path)


def save_dictionary(path: Path, payload: dict[str, Any]) -> tuple[int, dict[str, Any]]:
    ws = _workspace(path)
    raw = payload.get("entries")
    if not isinstance(raw, list):
        return 422, _err("entries: a list of {word, means, area, not}")
    rows = []
    for n, e in enumerate(raw, 1):
        if not isinstance(e, dict):
            return 422, _err(f"row {n}: not an object")
        cells = [str(e.get(k) or "").replace("\n", " ").replace("|", "\\|").strip() for k in ("word", "means", "area", "not")]
        if not any(cells):
            continue
        if not cells[0] or not cells[1]:
            return 422, _err(f"row {n}: a row needs a word and its meaning")
        rows.append(cells)
    entries = [dictionary.Entry(c[0].replace("\\|", "|"), c[1].replace("\\|", "|"), c[2], c[3]) for c in rows]
    problems = dictionary.check(entries, set(ws.config.data.get("areas", {}) or {}))
    if problems:
        return 422, {"ok": False, "errors": [{"where": "dictionary", "message": p} for p in problems]}
    target = dictionary.location(ws.root)
    head = dictionary.TEMPLATE
    if target.is_file():   # keep the person's text above the table
        text = target.read_text(encoding="utf-8-sig")
        at = next((i for i, line in enumerate(text.splitlines()) if line.strip().startswith("|")), None)
        if at is not None:
            head = "\n".join(text.splitlines()[:at]) + "\n| word | means | area | not |\n|---|---|---|---|\n"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(head + "".join(f"| {' | '.join(c)} |\n" for c in rows), encoding="utf-8", newline="\n")
    return report(path)


def lint(path: Path, payload: dict[str, Any], call_for=None) -> tuple[int, dict[str, Any]]:
    """Run the lint now, when the rule allows it. `call_for(ws)` gives the model call (None: the script only)."""
    ws = _workspace(path)
    ok, why = memorylint.can_start(ws)
    if not ok:
        return 409, _err(f"not now: {why}", "lint")
    call = None if payload.get("script") or call_for is None else call_for(ws)
    memorylint.run(ws, call)
    return report(path)


def real_call(ws):
    """The model call of the lint's agent step, as `mush memory lint` makes it; None when no model is set."""
    from mush.agents import Access, Request
    from mush.flows import real_runtime, system
    agent = system.model(ws.config, "memory-lint", "helper", "judge")
    if agent is None:
        return None
    runtime = real_runtime(ws, say=lambda s: None)

    def call(prompt: str) -> str:
        reply = runtime.call(agent, Request(prompt, None, Access.TEXT, timeout=ws.config.limits("memory-lint")[0],
                                            style=system.style(ws.config, "memory-lint")))
        if not reply.ok:
            raise ValueError(reply.error[:300])
        return reply.text
    return call


def migrate(path: Path) -> tuple[int, dict[str, Any]]:
    ws = _workspace(path)
    result = memory_files.migrate(ws)
    if result.errors or result.lost:
        return 409, {"ok": False, "errors": [{"where": "migrate", "message": m} for m in result.errors + result.lost]}
    status, body = report(path)
    return status, {**body, "done": result.done}
