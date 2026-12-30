"""Settings editor: server."""

from __future__ import annotations

import json
import os
import shutil
import sys
from contextlib import nullcontext
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, unquote, urlparse
from mush.apps import AppError
from mush.tomledit import HERE, LOCK, ONE, SECTIONS, WriteConflict, _err, atomic_write, digest, parse_text, read_file, require_base, save, verify_write, write_guard
from mush.ui.adapt import AdaptError, adapt_api
from mush.ui.agent_design import REVIEW_FORMAT, REVIEW_SCOPE, compile_agent, diagnostics, guide_text, start as agent_design_start
from mush.ui.assist import assist_start
from mush.ui.common import skills_use
from mush.ui.forms import run_op
from mush.ui.gates import gate_files, gate_suggest
from mush.ui.prompts import prompt_api, prompt_info, style_info
from mush.ui.skills import skill_customize, skill_dir, skill_info, skill_list, skill_new, skill_reply, skill_text_error, skill_users
from mush.ui.state import apply, apply_flow_reset, apply_gate, apply_musher, apply_repo, state

class Handler(BaseHTTPRequestHandler):
    server_version = "agent-ui"

    def log_message(self, fmt: str, *args: Any) -> None:
        sys.stderr.write(f"{self.command} {self.path} -> {fmt % args}\n")

    def reply(self, status: int, body: Any, kind: str = "application/json") -> None:
        data = body if isinstance(body, bytes) else json.dumps(body, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", kind + "; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)

    def allowed(self) -> bool:
        """Only this machine's own page may call the API (no other site, no DNS rebinding)."""
        port = self.server.server_address[1]
        hosts = {f"127.0.0.1:{port}", f"localhost:{port}"}
        origin = self.headers.get("Origin")
        return self.headers.get("Host") in hosts and (origin is None or urlparse(origin).netloc in hosts)

    # Reads that need no lock: they write nothing, and each file they read is replaced as a whole. The state and the
    # provider check are slow (many files, CLI status commands), so they must not hold up the page or the work pages.
    FREE = ("/api/providers", "/api/runs", "/api/version", "/api/dev", "/api/base", "/api/dashboard", "/api/tasks",
            "/api/timeline", "/api/cards", "/api/keys", "/icons/")

    def route(self, method: str) -> None:
        self.__dict__.pop('_payload', None)
        where = urlparse(self.path).path
        with nullcontext() if method == "GET" and (where == "/" or where.startswith(self.FREE)) else LOCK:
            try:
                if not self.allowed():
                    return self.reply(403, {"ok": False, "errors": [_err("request", "forbidden host or origin")]})
                if method != "GET":
                    payload = self.body(method)
                    if payload is None:
                        return
                    query = parse_qs(urlparse(self.path).query)
                    if query.get("base"):
                        payload["base"] = query["base"][0]
                    path = self.server.config_path
                    require_base(path, payload)
                    parsed = parse_text(read_file(path)[2])
                    if parsed.problem:
                        return self.reply(422, {"ok": False, "errors": [_err("file", parsed.problem)]})
                    with write_guard(path, payload):
                        return self.dispatch(method)
                return self.dispatch(method)
            except WriteConflict as error:
                return self.reply(error.status, {"ok": False, "errors": [_err("file", error.message)]})
            except AppError as error:   # for example a broken ~/.mush/connections.toml
                return self.reply(422, {"ok": False, "errors": [_err("connections", str(error))]})
            except (OSError, UnicodeDecodeError) as error:
                return self.reply(500, {"ok": False, "errors": [_err("file", str(error))]})

    def dispatch(self, method: str) -> None:
        if not self.allowed():
            return self.reply(403, {"ok": False, "errors": [_err("request", "forbidden host or origin")]})
        url = urlparse(self.path)
        parts = [unquote(p) for p in url.path.strip("/").split("/")]
        query = parse_qs(url.query)
        dry = query.get("dry", ["0"])[0] not in ("0", "", "false")
        path: Path = self.server.config_path  # type: ignore[attr-defined]
        try:
            if method == "GET" and parts == ["intelligence.js"]:
                return self.reply(200, (HERE / "intelligence.js").read_bytes(), "text/javascript")
            if method == "POST" and parts[:2] == ["api","intelligence"] and len(parts) == 3:
                from mush.ui.intelligence import endpoint
                return self.reply(*endpoint(path, parts[2], self.body(method)))
            if method == "GET" and parts == [""]:
                return self.reply(200, (HERE / "index.html").read_bytes(), "text/html")
            if method == "GET" and len(parts) == 2 and parts[0] == "icons" and parts[1] in ICONS:
                return self.reply(200, (HERE / "icons" / parts[1]).read_bytes(), "image/png")
            if method == "GET" and parts == ["api", "version"]:
                return self.reply(200, {"version": version()})
            if method == "GET" and parts == ["api", "agent-design", "guide"]:
                return self.reply(200, {"ok": True, "guide": guide_text()})
            if method == "GET" and parts == ["api", "state"]:
                return self.reply(200, state(path))
            if method == "GET" and parts == ["api", "base"]:   # the hash of mush.toml only: a cheap "did it change?"
                return self.reply(200, {"ok": True, "base": digest(path.read_bytes())})
            if method == "GET" and parts == ["api", "route-try"]:   # which paths a Route node takes for these files
                from mush.ui.forms import route_try
                return self.reply(200, route_try(path, query.get("node", [""])[0], query.get("files", [""])[0]))
            if parts[:2] == ["api", "dev"]:
                from mush.ui import devmode
                if method == "GET" and parts == ["api", "dev"]:
                    return self.reply(200, devmode.info())
                if method == "GET" and parts == ["api", "dev", "source"]:
                    q = lambda key: query.get(key, [""])[0]  # noqa: E731
                    return self.reply(*devmode.source(q("kind"), q("name"), q("file") or None))
                payload = self.body(method)
                if payload is None:
                    return
                if method == "POST" and parts == ["api", "dev", "mode"]:
                    return self.reply(*devmode.set_mode(payload))
                if method == "PUT" and parts == ["api", "dev", "flow"]:
                    return self.reply(*devmode.save_flow(payload))
                if method == "POST" and parts == ["api", "dev", "new"]:
                    return self.reply(*devmode.create(payload))
                if method == "PUT" and parts == ["api", "dev", "source"]:
                    return self.reply(*devmode.save_source(payload))
                if method == "POST" and parts == ["api", "dev", "change"]:
                    return self.reply(*devmode.submit(payload))
                return self.reply(404, {"ok": False, "errors": [_err("request", "not found")]})
            if parts[:2] == ["api", "runs"]:
                from mush.ui import activity
                if method == "GET" and len(parts) == 2:
                    return self.reply(200, {"ok": True, "runs": activity.list_runs(path.parent)})
                if method == "GET" and len(parts) == 3:
                    since = query.get("since", ["0"])[0]
                    return self.reply(*activity.run_steps(path.parent, parts[2], int(since) if since.isdigit() else 0))
                if method == "GET" and len(parts) == 5 and parts[3] == "blob":
                    return self.reply(*activity.blob(path.parent, parts[2], parts[4]))
                if method == "GET" and len(parts) in (4, 5) and parts[3] == "caller":
                    return self.reply(*activity.caller_steps(path.parent, parts[2], parts[4] if len(parts) == 5 else None))
                if method == "PUT" and len(parts) == 4 and parts[3] == "goals":
                    payload = self.body(method)
                    if payload is None:
                        return
                    return self.reply(*activity.set_goals(path.parent, parts[2], payload.get("text")))
                if method == "POST" and len(parts) == 4 and parts[3] == "mark":
                    payload = self.body(method)
                    if payload is None:
                        return
                    return self.reply(*activity.mark(path.parent, parts[2], payload.get("n"), payload.get("drift")))
                return self.reply(404, {"ok": False, "errors": [_err("request", "not found")]})
            if parts[:2] == ["api", "providers"]:
                from mush.ui import providers as prov
                data = parse_text(read_file(path)[2]).data
                if method == "GET" and len(parts) == 2:
                    return self.reply(200, {"ok": True, **prov.providers(path.parent, data)})
                payload = self.body(method) if method == "POST" else None
                if method == "POST" and payload is not None and parts[2:] in (["login"], ["logout"]):
                    return self.reply(*prov.open_login(str(payload.get("cli", "")), parts[2] == "logout"))
                if method == "POST" and payload is not None and parts[2:] == ["key"]:
                    return self.reply(*prov.open_set_key(path.parent, data, str(payload.get("env", ""))))
                if method == "POST" and payload is not None and parts[2:] == ["save-api"]:
                    return self.reply(*prov.save_api(path.parent, data, payload))
                if method == "POST" and payload is not None and parts[2:] == ["remove-api"]:
                    return self.reply(*prov.remove_api(path.parent, data, str(payload.get("env", ""))))
                if method == "POST" and payload is not None and parts[2:] == ["routine"]:
                    return self.reply(*prov.open_routine(path.parent, data, str(payload.get("name", ""))))
                if method == "POST" and payload is not None and parts[2:] == ["check"]:
                    return self.reply(*prov.check_api(path.parent, data, str(payload.get("api", "")), str(payload.get("env", ""))))
                if payload is None and method == "POST":
                    return
                return self.reply(404, {"ok": False, "errors": [_err("request", "not found")]})
            if method == "POST" and parts == ["api", "sources"]:
                from mush.ui.sources import save_source
                payload = self.body(method)
                return None if payload is None else self.reply(*save_source(path, payload))
            if method == "GET" and parts == ["api", "prompt"]:
                return self.reply(200, prompt_info(query.get("path", [""])[0], path.parent))
            if method == "GET" and parts == ["api", "style"]:
                return self.reply(200, style_info(query.get("value", [""])[0], path.parent))
            if method == "GET" and parts == ["api", "skills"]:
                return self.reply(200, {"skills": skill_list(path.parent)})
            if parts[:2] == ["api", "adapt"] and len(parts) <= 3:
                payload = self.body(method)
                if payload is None:
                    return
                return self.reply(*adapt_api(method, parts[2:], payload, path))
            if parts == ["api", "gate-assist"] and method == "POST":
                payload = self.body(method)
                return None if payload is None else self.reply(*assist_start(path, payload))
            if parts == ["api", "agent-design", "diagnose"] and method == "POST":
                payload = self.body(method)
                if payload is None:
                    return
                try:
                    body = compile_agent(path, payload.get("agent", ""), payload.get("spec"), payload.get("prompt"))
                except (AdaptError, OSError, UnicodeDecodeError, KeyError, ValueError) as error:
                    return self.reply(422, {"ok": False, "errors": [_err("agent", str(error))]})
                return self.reply(200, {"ok": True, "errors": [], "diagnostics": diagnostics(body), "body": body,
                                        "review_contract": REVIEW_SCOPE + "\n\n" + REVIEW_FORMAT})
            if len(parts) == 3 and parts[:2] == ["api", "agent-design"] and method == "POST":
                payload = self.body(method)
                return None if payload is None else self.reply(*agent_design_start(path, parts[2], payload))
            if parts[:2] == ["api", "prompts"]:
                payload = self.body(method)
                if payload is None:
                    return
                return self.reply(*prompt_api(method, parts[2:], payload, path))
            if method == "GET" and parts == ["api", "skill", "workspace-files"]:
                from mush.ui.skillfiles import workspace_files
                return self.reply(200, {"ok": True, "files": workspace_files(path.parent, query.get("q", [""])[0])})
            if parts[:3] == ["api", "skill", "file"] and len(parts) <= 4:
                from mush.ui import skillfiles
                payload = self.body(method)
                if payload is None:
                    return
                q = lambda key: query.get(key, [""])[0]  # noqa: E731
                return self.reply(*skillfiles.route(method, parts[3] if len(parts) == 4 else "", q("ref"), q("file") or "SKILL.md",
                                                    payload, path.parent))
            if parts[:2] == ["api", "knowledge"]:   # the Knowledge page: what mush knows, the graph, the code-map
                from mush.ui import knowledge_api
                q = lambda key: query.get(key, [""])[0]  # noqa: E731
                if method == "GET":
                    answer = {(): lambda: knowledge_api.report(path), ("find",): lambda: knowledge_api.find(path, q("q")),
                              ("item",): lambda: knowledge_api.item(path, q("id")), ("graph",): lambda: knowledge_api.whole(path),
                              ("codemap",): lambda: knowledge_api.codemap(path), ("flow",): lambda: knowledge_api.flow(path, q("start"), q("small") == "1"),
                              ("functions",): lambda: knowledge_api.functions(path, q("q")), ("source",): lambda: knowledge_api.source(path, q("id")),
                              ("talk",): lambda: knowledge_api.talked(q("id")), ("run",): lambda: knowledge_api.run(path, q("id")),
                              ("job",): lambda: (200, {"ok": True, "job": knowledge_api.job(), "history": knowledge_api.past(knowledge_api._workspace(path))})}.get(tuple(parts[2:]))
                    if answer:
                        return self.reply(*answer())
                if method == "POST" and len(parts) == 3:
                    payload = self.body(method)
                    if payload is None:
                        return
                    if dry:
                        return self.reply(200, {"ok": True, "dry": True})
                    answer = {"act": lambda: knowledge_api.act(path, payload), "answer": lambda: knowledge_api.answer(path, payload),
                              "update": lambda: knowledge_api.start(path, "update"), "rebuild": lambda: knowledge_api.start(path, "rebuild"),
                              "history": lambda: knowledge_api.collect(path, payload.get("force") is not False), "stop": lambda: knowledge_api.talked(str(payload.get("id") or ""), True),
                              **{w: lambda w=w: knowledge_api.talk(path, w, payload) for w in ("ask", "summary", "summaries", "explain")}}.get(parts[2])
                    if answer:
                        return self.reply(*answer())
                return self.reply(405, {"ok": False, "errors": [_err("request", "method not allowed")]})
            if parts[:2] == ["api", "memory"]:   # part of the Knowledge page: facts, lessons, dictionary, lint
                from mush.ui import memory_api
                if method == "GET" and len(parts) == 2:
                    return self.reply(*memory_api.report(path))
                if method == "GET" and parts[2:] == ["fact"]:
                    return self.reply(*memory_api.fact(path, query.get("path", [""])[0]))
                if method == "DELETE" and len(parts) == 4 and parts[2] == "lesson":
                    return self.reply(*memory_api.drop_lesson(path, parts[3]))
                if method in ("PUT", "POST") and len(parts) == 3:
                    payload = self.body(method)
                    if payload is None:
                        return
                    if dry:
                        return self.reply(200, {"ok": True, "dry": True})
                    action = {("PUT", "fact"): lambda: memory_api.save_fact(path, payload),
                              ("POST", "retire"): lambda: memory_api.retire(path, payload),
                              ("PUT", "dictionary"): lambda: memory_api.save_dictionary(path, payload),
                              ("POST", "lint"): lambda: memory_api.lint(path, payload, memory_api.real_call),
                              ("POST", "migrate"): lambda: memory_api.migrate(path)}.get((method, parts[2]))
                    if action:
                        return self.reply(*action())
                return self.reply(405, {"ok": False, "errors": [_err("request", "method not allowed")]})
            if parts[:2] == ["api", "calibration"]:   # the Calibration page: proposals, changes, effects
                from mush.ui import calibrate_api
                from mush.tomledit import LOCK
                if method == "GET" and len(parts) == 2:
                    return self.reply(*calibrate_api.report(path))
                if method == "POST" and len(parts) == 3:
                    payload = self.body(method)
                    if payload is None:
                        return
                    if dry:
                        return self.reply(200, {"ok": True, "dry": True})
                    with LOCK:
                        return self.reply(*calibrate_api.act(path, parts[2], payload))
                return self.reply(405, {"ok": False, "errors": [_err("request", "method not allowed")]})
            if parts[:2] == ["api", "dashboard"]:   # the home page: what needs you, tasks, debts, health, parts
                from mush.ui import dashboard_api
                from mush.tomledit import LOCK
                if method == "GET" and len(parts) == 2:
                    return self.reply(*dashboard_api.report(path))
                if method == "POST" and parts[2:] == ["item"]:
                    payload = self.body(method)
                    if payload is None:
                        return
                    if dry:
                        return self.reply(200, {"ok": True, "dry": True})
                    with LOCK:
                        return self.reply(*dashboard_api.act(path, payload))
                return self.reply(405, {"ok": False, "errors": [_err("request", "method not allowed")]})
            if parts[:2] == ["api", "inbox"]:   # the Inbox page: Slack, Trello and Notion topics
                from mush.ui import inbox_api
                from mush.tomledit import LOCK
                if method == "GET" and len(parts) == 2:
                    return self.reply(*inbox_api.report(path))
                if method == "POST" and parts[2:] in (["run"], ["act"], ["learn"], ["fact"], ["add"], ["undo"], ["asked"], ["ask"], ["read"], ["work"], ["note"]):
                    payload = self.body(method)
                    if payload is None:
                        return
                    if dry:
                        return self.reply(200, {"ok": True, "dry": True})
                    if parts[2] == "run":
                        return self.reply(*inbox_api.start(path, payload))
                    if parts[2] == "learn":
                        return self.reply(*inbox_api.learn(path, payload))
                    if parts[2] in ("ask", "read", "work", "note"):   # a model call: no lock
                        return self.reply(*inbox_api.talk(path, parts[2], payload))
                    with LOCK:
                        if parts[2] == "fact":
                            return self.reply(*inbox_api.fact(path, payload))
                        if parts[2] in ("add", "undo", "asked"):
                            return self.reply(*inbox_api.plan(path, parts[2], payload))
                        return self.reply(*inbox_api.act(path, payload))
                return self.reply(405, {"ok": False, "errors": [_err("request", "method not allowed")]})
            if parts[:2] in (["api", "cards"], ["api", "keys"]):   # the cards, and the keys of the Sources page
                from mush.ui import cards_api
                if method == "GET" and len(parts) == 2:
                    return self.reply(*(cards_api.report(path) if parts[1] == "cards" else cards_api.key_report()))
                if method == "POST" and len(parts) == 3:   # without LOCK: a look at Trello and GitHub takes seconds
                    payload = self.body(method)
                    if payload is None:
                        return
                    if dry:
                        return self.reply(200, {"ok": True, "dry": True})
                    if parts[1] == "cards":
                        return self.reply(*cards_api.act(path, parts[2], payload))
                    if parts[2] in ("set", "trello"):
                        return self.reply(*(cards_api.set_key(str(payload.get("name") or "")) if parts[2] == "set" else cards_api.allow_trello()))
                return self.reply(405, {"ok": False, "errors": [_err("request", "method not allowed")]})
            if parts[:2] == ["api", "timeline"]:   # the Timeline: tasks, the person's cards and new topics by day
                from mush.ui import timeline_api
                if method == "GET" and len(parts) == 2:
                    return self.reply(*timeline_api.report(path))
                if method == "POST" and len(parts) == 3:   # without LOCK: Trello takes a second
                    payload = self.body(method)
                    if payload is None:
                        return
                    if dry:
                        return self.reply(200, {"ok": True, "dry": True})
                    return self.reply(*timeline_api.act(path, parts[2], payload))
                return self.reply(405, {"ok": False, "errors": [_err("request", "method not allowed")]})
            if parts[:2] == ["api", "tasks"]:   # the Sessions page: tasks, their runs, the shared/local switch
                from mush.ui import tasks_api
                from mush.tomledit import LOCK
                if method == "GET" and len(parts) == 2:
                    return self.reply(*tasks_api.report(path))
                if method == "GET" and len(parts) == 5 and parts[2] == "context":
                    return self.reply(*tasks_api.pack(path, parts[3], parts[4]))
                if method == "GET" and len(parts) == 4 and parts[2] == "recap":
                    return self.reply(*tasks_api.run_recap(path, parts[3]))
                if method == "GET" and len(parts) == 3:
                    return self.reply(*tasks_api.one(path, parts[2]))
                if method == "POST" and len(parts) == 3:
                    payload = self.body(method)
                    if payload is None:
                        return
                    if dry:
                        return self.reply(200, {"ok": True, "dry": True})
                    with LOCK:
                        return self.reply(*tasks_api.act(path, parts[2], payload))
                return self.reply(405, {"ok": False, "errors": [_err("request", "method not allowed")]})
            if parts[:2] == ["api", "usage"]:   # the Models page: subscription windows, ranking, model numbers
                from mush.ui import usage_api
                if method == "GET" and len(parts) == 2:
                    return self.reply(*usage_api.report(path))
                if method == "PUT" and parts == ["api", "usage", "rank"]:
                    payload = self.body(method)
                    if payload is None:
                        return
                    return self.reply(*usage_api.set_rank(path, payload, dry))
                return self.reply(405, {"ok": False, "errors": [_err("request", "method not allowed")]})
            if parts[:2] == ["api", "storage"]:   # the Storage page: sizes, rules, clean
                from mush.ui import storage_api
                if method == "GET" and len(parts) == 2:
                    return self.reply(*storage_api.report(path))
                if method == "POST" and parts == ["api", "storage", "clean"]:
                    return self.reply(*storage_api.clean(path))
                if method == "PUT" and len(parts) == 3:
                    payload = self.body(method)
                    if payload is None:
                        return
                    return self.reply(*storage_api.set_rules(path, parts[2], payload, dry))
                return self.reply(405, {"ok": False, "errors": [_err("request", "method not allowed")]})
            if parts[:2] == ["api", "skill-compare"] and len(parts) <= 4:   # the blind test (U10)
                from mush.ui.skills import compare_api
                payload = self.body(method)
                if payload is None:
                    return
                return self.reply(*compare_api(method, parts[2:], payload, query.get("ref", [""])[0], path))
            if parts[:2] == ["api", "skill"] and len(parts) <= 3:
                return self.skill_route(method, parts, query, path)
            if method == "GET" and parts in (["api", "gate-suggest"], ["api", "gate-files"]):
                fn = gate_suggest if parts[1] == "gate-suggest" else gate_files
                return self.reply(*fn(path, query.get("repo", [""])[0]))
            if parts[:2] == ["api", "mushers"] and len(parts) <= 3 or parts in (["api", "workspace"], ["api", "workspace", "risk"]):
                payload = self.body(method)
                if payload is None:
                    return
                if query.get("base"):
                    payload["base"] = query["base"][0]
                if query.get("force"):
                    payload["force"] = True
                if parts == ["api", "workspace"] and method == "PUT":
                    return self.reply(*apply_musher(path, payload, dry, "workspace"))
                if parts == ["api", "workspace", "risk"] and method == "PUT":
                    return self.reply(*apply_musher(path, payload, dry, "risk"))
                if parts == ["api", "mushers"] and method == "POST":
                    return self.reply(*apply_musher(path, payload, dry))
                if len(parts) == 3 and method in ("PUT", "DELETE"):
                    return self.reply(*apply_musher(path, payload, dry, "edit" if method == "PUT" else "delete", parts[2]))
                return self.reply(405, {"ok": False, "errors": [_err("request", "method not allowed")]})
            if len(parts) == 4 and parts[:2] == ['api', 'flows'] and parts[3] == 'builtin' and method == 'POST':
                payload = self.body(method)
                if payload is None:
                    return
                if query.get("base"):
                    payload["base"] = query["base"][0]
                return self.reply(*apply_flow_reset(path, parts[2], payload, dry))
            if len(parts) == 4 and parts[:2] == ['api', 'flows'] and parts[3] == 'customize' and method == 'POST':
                import tomllib
                from mush.flows.engine import BUILTIN
                from mush.tomledit import NAME
                name = parts[2]
                source = BUILTIN / f'{name}.toml' if NAME.fullmatch(name) else None
                if source is None or not source.is_file():
                    return self.reply(404, {'ok': False, 'errors': [_err('flow', 'no such built-in flow')]})
                parsed = parse_text(read_file(path)[2])
                settings = parsed.data.get('flows', {}).get(name, {})
                if 'nodes' in settings:
                    return self.reply(409, {'ok': False, 'errors': [_err('flow', 'this flow is customized already')]})
                payload = self.body(method)
                payload['spec'] = tomllib.loads(source.read_text(encoding='utf-8')) | settings
                op = 'edit' if name in parsed.blocks['flows'] else 'add'
                return self.reply(*apply(path, 'flows', op, name, payload, dry))
            if parts[:2] == ["api", "repos"] and len(parts) <= 3:
                payload = self.body(method)
                if payload is None:
                    return
                if query.get("base"):
                    payload["base"] = query["base"][0]
                if query.get("force"):
                    payload["force"] = True
                name = parts[2] if len(parts) == 3 else None
                if method == "POST" and name is None:
                    return self.reply(*apply_repo(path, "add", None, payload, dry))
                if method in ("PUT", "DELETE") and name:
                    return self.reply(*apply_repo(path, "edit" if method == "PUT" else "delete", name, payload, dry))
                return self.reply(405, {"ok": False, "errors": [_err("request", "method not allowed")]})
            if parts[:2] in (["api", "gate"], ["api", "gates"]) and len(parts) == (2 if parts[1] == "gate" else 3):
                payload = self.body(method)
                if payload is None:
                    return
                if query.get("base"):
                    payload["base"] = query["base"][0]
                repo = "" if parts[1] == "gate" else parts[2]
                if method == "DELETE" and query.get("drop"):
                    payload["drop"] = query["drop"][0]
                ops = {"POST": "add", "PUT": "edit", "DELETE": "delete"}
                if method not in ops:
                    return self.reply(405, {"ok": False, "errors": [_err("request", "method not allowed")]})
                return self.reply(*apply_gate(path, ops[method], repo, payload, dry))
            if len(parts) >= 2 and parts[0] == "api" and parts[1] in (*SECTIONS, *ONE) and len(parts) <= 3:
                sec, name = parts[1], parts[2] if len(parts) == 3 else None
                payload = self.body(method)
                if payload is None:
                    return
                if query.get("base"):
                    payload["base"] = query["base"][0]
                if sec in ONE and method == "PUT" and name is None:
                    chat = None
                    if sec == "skills" and "chat" in payload:   # what the Claude Code chats may choose: a personal setting
                        from mush.ui.skills import chat_skills
                        chat = chat_skills(payload.pop("chat"), path.parent)
                        if chat is None:
                            return self.reply(422, {"ok": False, "errors": [_err("chat", "an object of true or false per skill")]})
                    status, body = apply(path, sec, "edit", "", payload, dry)
                    if chat and status == 200 and not dry:
                        from mush import guide
                        body["chat_saved"] = guide.show_skills(path.parent, chat)
                        body["state"] = state(path)
                elif sec not in ONE and method == "POST" and name is None:
                    status, body = apply(path, sec, "add", payload.get("name"), payload, dry)
                elif sec not in ONE and method == "PUT" and name:
                    status, body = apply(path, sec, "edit", name, payload, dry)
                elif sec not in ONE and method == "DELETE" and name:
                    status, body = apply(path, sec, "delete", name, payload, dry)
                else:
                    return self.reply(405, {"ok": False, "errors": [_err("request", "method not allowed")]})
                return self.reply(status, body)
            self.reply(404, {"ok": False, "errors": [_err("request", "not found")]})
        except (OSError, UnicodeDecodeError) as error:
            self.reply(500, {"ok": False, "errors": [_err("file", f"cannot read or write the file: {error}")]})

    def skill_route(self, method: str, parts: list[str], query: dict[str, list[str]], path: Path) -> None:
        base, ref = path.parent, query.get("ref", [""])[0]
        if parts == ["api", "skill", "customize"] and method == "POST":
            payload = self.body(method)
            return None if payload is None else self.reply(*skill_customize(path, payload))
        if parts == ["api", "skill", "new"] and method == "POST":
            payload = self.body(method)
            return None if payload is None else self.reply(*skill_new(path, payload))
        if parts == ["api", "skill", "check"] and method == "POST":   # part 1 on the draft, before Save (U5)
            from mush.ui.skills import skill_check_draft
            payload = self.body(method)
            return None if payload is None else self.reply(*skill_check_draft(ref, base, payload))
        if parts == ["api", "skill", "review"] and method == "POST":   # part 2: the agent review (U4)
            from mush.ui.skills import review_start
            payload = self.body(method)
            return None if payload is None else self.reply(*review_start(path, payload))
        if parts == ["api", "skill", "flow"] and method == "POST":   # Draw flow: the job skill#flow writes a flow file
            from mush.ui.skills import flow_start
            payload = self.body(method)
            return None if payload is None else self.reply(*flow_start(path, payload))
        if parts != ["api", "skill"] or method not in ("GET", "PUT", "DELETE"):
            return self.reply(405, {"ok": False, "errors": [_err("request", "method not allowed")]})
        if method == "GET":
            info = skill_info(ref, base)
            return self.reply(*((200, info) if info else skill_reply(404, f"no skill '{ref}'")))
        if not ref.startswith("project:"):
            return self.reply(*skill_reply(403, "only a skill of this project can be changed"))
        folder, _ = skill_dir(ref, base)
        if folder is None:
            return self.reply(*skill_reply(404, f"no skill '{ref}'"))
        if method == "PUT":
            payload = self.body(method)
            if payload is None:
                return None
            text = payload.get("text")
            text = text.replace("\r\n", "\n") if isinstance(text, str) else text
            problem = skill_text_error(text, check_name=True)
            if problem:
                return self.reply(*skill_reply(422, problem))
            with LOCK:
                if "expected_text" in payload and (folder / "SKILL.md").read_text(encoding="utf-8") != payload["expected_text"]:
                    return self.reply(*skill_reply(409, "The skill changed since the proposal was prepared; review it again."))
                atomic_write(folder / "SKILL.md", text.encode("utf-8"))
            return self.reply(200, {"ok": True, "errors": []})
        with LOCK:
            users = skill_users(parse_text(read_file(path)[2]).data, ref)
            if users:
                return self.reply(*skill_reply(409, "cannot delete: used by agents: " + ", ".join(users), used_by=users))
            raw, bom, text = read_file(path)
            use = skills_use(parse_text(text).data)
            if ref in use:  # a deleted skill leaves `[skills].use` too
                result = run_op(text, "skills", "edit", "", {"spec": {"use": [u for u in use if u != ref]}}, base)
                if not result.ok:
                    return self.reply(result.status, {"ok": False, "errors": result.errors})
                save(path, raw, bom, result.text or text)
            verify_write()
            shutil.rmtree(folder)
        return self.reply(200, {"ok": True, "errors": []})

    def body(self, method: str) -> dict[str, Any] | None:
        if hasattr(self, "_payload"):
            return self._payload
        if method not in ("POST", "PUT") and not self.headers.get("Content-Length"):
            self._payload = {}
            return self._payload
        if self.headers.get("Content-Type", "").split(";")[0].strip() != "application/json":
            self.reply(415, {"ok": False, "errors": [_err("request", "send Content-Type: application/json")]})
            return None
        try:
            length = int(self.headers.get("Content-Length") or 0)
            if not 0 <= length <= 1_000_000:
                raise ValueError("body too large")
            payload = json.loads(self.rfile.read(length) or b"{}")
            if not isinstance(payload, dict):
                raise ValueError("the body must be a JSON object")
            self._payload = payload
            return self._payload
        except ValueError as error:
            self.reply(400, {"ok": False, "errors": [_err("request", f"bad JSON: {error}")]})
            return None

    def do_GET(self) -> None: self.route("GET")
    def do_POST(self) -> None: self.route("POST")
    def do_PUT(self) -> None: self.route("PUT")
    def do_DELETE(self) -> None: self.route("DELETE")




ICONS = ("claude.png", "cursor.png", "openai.png")  # the provider icons of the flow nodes; only these files are served




def version() -> str:
    """Changes when packaged code or the page changes."""
    files = [*Path(__file__).parent.glob("*.py"), HERE / "index.html", HERE / "intelligence.js"]
    return ":".join(str(p.stat().st_mtime_ns) for p in sorted(files))


def make_server(path: Path, port: int) -> ThreadingHTTPServer:
    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    server.config_path = path  # type: ignore[attr-defined]
    return server


def offer_backup_ignore(root: Path) -> None:
    """Offer the backup ignore rule only when a person can answer."""
    from mush.flows import terminal_confirm

    target = root / ".gitignore"
    old = target.read_text(encoding="utf-8") if target.exists() else ""
    if "*.bak" not in old.splitlines() and terminal_confirm("add *.bak to .gitignore for UI backups?"):
        atomic_write(target, (old + ("\n" if old and not old.endswith("\n") else "") + "*.bak\n").encode("utf-8"))


def run(path: Path, port: int = 8790, dev: bool = False, *, dry_run: bool = False, ask: bool = True) -> int:
    """`ask=False`: the child of the dev supervisor; it has no terminal, and the supervisor asked already."""
    from mush import caller
    os.environ.pop(caller.VARIABLE, None)   # a run the person starts in the page is not started by the agent session
    if not 1 <= port <= 65535:
        print('port must be between 1 and 65535', file=sys.stderr)
        return 2
    parsed = parse_text(read_file(path)[2])
    if parsed.problem:
        print(parsed.problem, file=sys.stderr)
        return 1
    if dry_run:
        print(f"would edit {path} at http://127.0.0.1:{port}/")
        return 0
    if ask:
        offer_backup_ignore(path.parent)
    if dev:
        from mush.ui.dev import supervise
        return supervise(path, port)
    try:
        server = make_server(path.resolve(), port)
    except OSError as error:
        print(error, file=sys.stderr)
        return 1
    from mush.ui import cards_api
    cards_api.watch(path.resolve())   # moves Trello cards after a merge, only when the person turned it on
    from mush import tasksummary
    tasksummary.watch(path.resolve())   # writes the summary of a closed task before its chat is deleted
    print(f"Editing {path}\nOpen http://127.0.0.1:{server.server_address[1]}/  (Ctrl+C to stop)", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0

