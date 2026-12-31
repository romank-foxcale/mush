"""Settings editor: state."""

from __future__ import annotations

from pathlib import Path
from typing import Any
from mush.ui.common import write_result
from mush.flows import conditions

# what a person reads under the name of a built-in flow on the Flows page
FLOW_TEXT = {
    "do": "The default: a feature, a bug or a small change",
    "plan": "Large or unclear work: makes a plan or tickets; then each ticket runs with do or build",
    "review": "A pull request",
    "build": "On trial: a plan and your yes before the code. The eval must show that it is better than do",
    "fix": "On trial: the cause of a bug and a failing test before the code. The eval must show that it is better than do",
}
WORK_ORDER = ("do", "plan", "review", "build", "fix")


def project(path: Path) -> str:
    """The project name: the hub folder without `_mush` (di_mush/mush.toml -> di), or the file name (mock_mush.toml -> mock)."""
    name = path.parent.name if path.name == "mush.toml" else path.stem
    return name.removesuffix("_mush") or name


def state(path: Path) -> dict[str, Any]:
    from mush.tomledit import EFFORTS, KEY_HINT, ONE, PROVIDERS, SECTIONS, STYLE_ORDER, TOOLS, TRIGGERS, digest, parse_text, read_file, sec_text
    from mush.ui.adapt import ADAPT_WRITER, runnable
    from mush.ui.catalog import model_list, models_for, read_catalog, with_cursor_list, with_codex_list, with_claude_list
    from mush.ui.discovery import cached_claude_models, cached_codex_models, cached_cursor_models, login_status
    from mush.ui.common import check, context, gate_warnings, job_warnings, skills_use
    from mush.ui.forms import hook_users
    from mush.ui.gates import gate_state, gates_text
    from mush.ui.prompts import prompt_list, style_info
    from mush.ui.repos import musher_state, mushers_text, repo_state, repos_text
    from mush.ui.skills import skill_list, skill_users
    raw, _, text = read_file(path)
    parsed = parse_text(text)
    catalog, catalog_problem = read_catalog()
    ctx = context(path.parent)
    out: dict[str, Any] = {"path": str(path), "project": project(path), "base": digest(raw), "problem": parsed.problem,
                           "errors": [] if parsed.problem else check(parsed.data, path.parent),
                           "warnings": [] if parsed.problem else [
                               *gate_warnings(parsed.data), *job_warnings(parsed.data, path.parent)],
                           "gates": gate_state(parsed), "repos": repo_state(parsed), "mushers": musher_state(parsed),
                           "models": [], "agents": [], "flows": [], "hooks": [], "style": {"values": {}, "info": {}, "comment": ""},
                           "saved": {**{s: sec_text(text, s) for s in (*SECTIONS, *ONE)}, "gates": gates_text(text), "repos": repos_text(text),
                                     "mushers": mushers_text(text)},
                           "prompts": ctx["prompts"], "skills": ctx["skills"], "catalog_problem": catalog_problem,
                           "connections": conditions.CONNECTIONS, "conditions": conditions.CONDITIONS,
                           "route_tests": conditions.ROUTE_TESTS, "area_names": sorted(parsed.data.get("areas") or {}) if not parsed.problem else [],
                           "triggers": TRIGGERS, "events": _events(), "gate_where": [] if parsed.problem else gate_where(parsed.data)}
    defaults = parsed.data.get("defaults") if isinstance(parsed.data.get("defaults"), dict) else {}
    out["default_model"] = defaults.get("model") if isinstance(defaults.get("model"), str) else ""
    from mush.apps import AppError
    from mush.config import Config, with_shared
    full = with_shared(parsed.data, path.parent, strict=False) if not parsed.problem else parsed.data   # with the shared models of the person
    own = parsed.data.get("sources") if isinstance(parsed.data.get("sources"), dict) else {}
    try:   # the shared ones of the person too (mush.connections); this page cannot change them
        every, out["connections_problem"] = Config(path, parsed.data).sources, ""
    except AppError as error:
        every, out["connections_problem"] = own, str(error)
    out["sources"] = [{"name": name, "label": spec.get("label", name), "kind": spec.get("kind", name), "via": spec.get("via", "auto"),
                       "shared": name not in own, "account": str(spec.get("account") or ""),
                       "location": ("\n".join(spec.get("channels", {})) if isinstance(spec.get("channels"), (dict, list)) else "")
                       if spec.get("kind", name) == "slack" else spec.get("board", "") if spec.get("kind", name) == "trello"
                       else spec.get("meetings", ""), "me": str(spec.get("me") or ""),
                       "teams": [str(t) for t in spec.get("teams") or []] if isinstance(spec.get("teams", []), list) else [],
                       "labels": [str(x) for x in spec.get("labels") or []] if isinstance(spec.get("labels", []), list) else []}
                      for name, spec in every.items()
                      if isinstance(spec, dict) and spec.get("kind", name) in ("trello", "slack", "notion")]
    out["skill_items"] = skill_list(path.parent)
    use = skills_use(parsed.data)
    out["use"], out["use_block"] = use, isinstance(parsed.data.get("skills"), dict)
    for item in out["skill_items"]:
        item["users"] = [] if item.get("hidden_by") else skill_users(parsed.data, item["ref"])
        item["in_use"] = item["ref"] in use and not item.get("hidden_by")
    out["prompt_items"] = prompt_list(parsed.data, path.parent)
    if not parsed.problem:
        for sec in ("models", "agents"):
            for name, block in parsed.blocks[sec].items():
                out[sec].append({"name": name, "spec": parsed.data[sec][name], "comment": block.comment,
                                 "line": block.start + 1})
        mine = parsed.data.get("models") if isinstance(parsed.data.get("models"), dict) else {}
        out["models"] += [{"name": n, "spec": s, "comment": "", "line": 0, "shared": True} for n, s in (full.get("models") or {}).items() if n not in mine]
        for name, block in parsed.blocks["hooks"].items():
            out["hooks"].append({"name": name, "spec": parsed.data["hooks"][name], "comment": block.comment,
                                 "line": block.start + 1, "users": hook_users(parsed.data, name)})
        from mush.flows.engine import BUILTIN
        for name, block in parsed.blocks["flows"].items():
            flow = parsed.data["flows"][name]
            if isinstance(flow, dict) and "nodes" in flow:   # `customized`: it overrides the built-in flow of this name
                out["flows"].append({"name": name, "spec": flow, "comment": block.comment, "line": block.start + 1,
                                     "customized": (BUILTIN / f"{name}.toml").is_file()})
        import tomllib
        from mush.flows.engine import BUILTIN
        for source in sorted(BUILTIN.glob('*.toml'), key=lambda p: (WORK_ORDER.index(p.stem) if p.stem in WORK_ORDER else 9, p.stem)):
            settings = parsed.data.get('flows', {}).get(source.stem, {})
            if isinstance(settings, dict) and 'nodes' not in settings:
                spec = tomllib.loads(source.read_text(encoding='utf-8')) | settings
                out['flows'].append({'name': source.stem, 'spec': spec, 'builtin': True, 'comment': FLOW_TEXT.get(source.stem, '')})
        values = parsed.data.get("style", {})
        out["style"] = {"values": values, "comment": "",
                        "info": {k: style_info(values.get(k), path.parent) for k in STYLE_ORDER}}
    models = full.get("models") if isinstance(full.get("models"), dict) else {}
    out["adapt"] = {"writer": ADAPT_WRITER,
                    "models": [{"name": n, "model": v.get("model", ""), "provider": v.get("cli", ""),
                                "reason": runnable(v) or ""}
                               for n, v in models.items() if isinstance(v, dict)]}
    out["provider_logins"] = login_status()
    cached = cached_cursor_models(path)
    model_options = with_codex_list(with_cursor_list(model_list(models_for(full, catalog)), cached), cached_codex_models(path))
    model_options = with_claude_list(model_options, cached_claude_models(path))
    from mush.ui.agent_design import provider_model_choices
    out["assistant_models"] = [{k: v for k, v in item.items() if k != "_entry"}
                               for item in provider_model_choices(path, full)]
    out["options"] = {"providers": {k: list(v) for k, v in PROVIDERS.items()},
                      "efforts": {k: list(v) for k, v in EFFORTS.items()},
                      "models": models_for(full, catalog),
                      "model_list": model_options,
                      "key_hint": KEY_HINT, "tools": list(TOOLS)}
    from mush.config import Config
    from mush.flows import prompts
    from mush.migrate import active_runs
    from mush.ui.adapt import container_problem
    out['active_runs'] = [{'id': d.get('id', f.name), 'status': d['status'], 'flow': d.get('flow', '')}
                          for f, d in active_runs(path.parent)]
    out['adapt']['problem'] = container_problem(Config(path, full))
    out['default_agents'] = prompts.defaults(Config(path, full))
    out['types'] = prompts.types()   # the node types: the contracts mush can parse
    out['judges'] = list(prompts.JUDGES)   # what a judge node can judge
    from mush.flows import tasktemplate
    out['task_template'] = [list(f) for f in tasktemplate.FIELDS]   # S10: the 5 parts of a task, with their hints
    from mush.flows.system import SYSTEM
    out['system_types'] = list(SYSTEM)   # note, triage, digest, learn, skill-check: only in their own flows
    out['system_flows'] = list(SYSTEM)   # the flows mush runs itself: not in the Work group of the Flows tab
    out['limits'] = limits()             # the read-only limits of the built-in checks (the Checks group)
    # an old agent's role -> [node type, judges]: Detach turns the agent's contract into the node's type
    out['role_types'] = {**{r: [t, None] for t, r in prompts.TYPES.items() if r},
                         'check': ['review', None], 'review': ['review', None],
                         **{r: ['judge', j] for j, r in reversed([(j, r if isinstance(r, str) else r[0]) for j, r in prompts.JUDGES.items() if j != 'security'])},
                         'review-judge': ['judge', 'findings']}
    # the skills each node type brings (a judge: per what it judges; a review: of a change and of a pull request)
    out['type_skills'] = {**{t: prompts.type_skills(t) for t in prompts.types()},
                          **{f'judge:{j}': prompts.type_skills('judge', j) for j in prompts.JUDGES},
                          **{f'{t}:pr': prompts.type_skills(t, None, True) for t in ('review',)}}
    from mush.config import agent_defaults
    out['builtin_agents'] = agent_defaults({})
    # the skill map (U4, U6): the part 1 check of each skill, and who uses each skill and job
    from mush.guide import hidden_skills
    from mush.ui.skills import check_view, in_chat, skill_dir, skill_usage
    hidden = hidden_skills(path.parent)
    usage = skill_usage(parsed.data, [(f["name"], f["spec"]) for f in out["flows"]], path.parent)
    for item in out["skill_items"]:
        folder = None if item.get("hidden_by") else skill_dir(item["ref"], path.parent)[0]
        view = check_view(folder) if folder is not None else None
        item["check"] = {"state": view["state"], "summary": view["summary"]} if view else None
        used = usage.get(item["ref"], {"users": [], "jobs": {}})
        item["used_by"] = used["users"]
        # `chat`: a Claude Code chat loads this skill by itself; `chat_on`: and it may choose it in this workspace
        item["chat"] = not item.get("hidden_by") and in_chat(item["ref"], path.parent)
        item["chat_on"] = item["chat"] and item["name"] not in hidden
        for job in item["jobs"]:
            job["used_by"] = used["jobs"].get(job["name"], [])
    return out


@write_result
def apply(path: Path, sec: str, op: str, name: str | None, payload: dict[str, Any], dry: bool) -> tuple[int, dict[str, Any]]:
    from mush.tomledit import LOCK, ONE, _err, atomic_write, block_text, changed_lines, digest, file_diff, read_file, save, sec_text
    from mush.ui.forms import run_op
    from mush.ui.prompts import snapshot_prompt
    with LOCK:
        raw, bom, text = read_file(path)
        from mush.tomledit import require_base
        require_base(path, payload)
        base = payload.get("base")
        if base != digest(raw):
            return 409, {"ok": False, "errors": [_err("file", "the file changed on disk; reload the page")]}
        result = run_op(text, sec, op, name, payload, path.parent)
        body: dict[str, Any] = {"ok": result.ok, "errors": result.errors, "dry": dry}
        if result.used_by is not None:
            body["used_by"] = result.used_by
        if result.text is not None:
            if result.target is not None:
                body["preview"] = block_text(result.text, sec, result.target)
                body["changed"] = changed_lines(block_text(text, sec, name) if op == "edit" or sec in ONE else "",
                                                body["preview"])
            else:
                body["preview"], body["changed"] = sec_text(result.text, sec), []
            body["diff"] = file_diff(text, result.text)
        if result.ok and not dry:
            for file_path, content in result.writes:
                snapshot_prompt(path.parent, file_path, content)
                atomic_write(file_path, content.encode("utf-8"))
            save(path, raw, bom, result.text or text)
            body["state"] = state(path)
        return (200 if result.ok else result.status), body


@write_result
def apply_gate(path: Path, op: str, repo: str, payload: dict[str, Any], dry: bool) -> tuple[int, dict[str, Any]]:
    """Add, edit or delete the default gate (`repo` is "") or the gate of one repo."""
    from mush.tomledit import LOCK, Result, _err, atomic_write, changed_lines, digest, file_diff, read_file, save
    from mush.ui.gates import gate_file_plan, gate_run, gate_text
    with LOCK:
        raw, bom, text = read_file(path)
        from mush.tomledit import require_base
        require_base(path, payload)
        base = payload.get("base")
        if base != digest(raw):
            return 409, {"ok": False, "errors": [_err("file", "the file changed on disk; reload the page")]}
        plan: list[tuple[Path, str]] = []
        file_errors: list[dict[str, Any]] = []
        if op != "delete" and "files" in payload:
            moved = payload.get("new_repo")
            where = moved if op == "edit" and repo and isinstance(moved, str) and moved else repo
            plan, file_errors = gate_file_plan(path.parent, where, payload["files"])
        result = gate_run(text, op, repo, payload, path.parent)
        if file_errors:   # nothing is written when a file is refused
            result = Result(False, 422, [*file_errors, *result.errors], result.text, target=result.target)
        body: dict[str, Any] = {"ok": result.ok, "errors": result.errors, "dry": dry}
        if result.text is not None:
            moved = payload.get("new_repo")
            body["preview"] = gate_text(result.text, moved if op == "edit" and repo and isinstance(moved, str) and moved else repo)
            body["changed"] = changed_lines(gate_text(text, repo), body["preview"])
            body["diff"] = file_diff(text, result.text)
        if result.ok and not dry:
            for file, content in plan:   # the files first: a gate must not point at a file that is not there
                atomic_write(file, content.encode("utf-8"))
            save(path, raw, bom, result.text or text)
            body["state"] = state(path)
            body["written"] = [str(f.relative_to(path.parent.resolve())).replace("\\", "/") for f, _ in plan]
        return (200 if result.ok else result.status), body


@write_result
def apply_repo(path: Path, op: str, name: str | None, payload: dict[str, Any], dry: bool) -> tuple[int, dict[str, Any]]:
    """Add, edit (or rename) or delete one repo line of `[repos]`."""
    from mush.tomledit import LOCK, _err, changed_lines, digest, file_diff, read_file, save
    from mush.ui.repos import repo_run, repos_text
    with LOCK:
        raw, bom, text = read_file(path)
        from mush.tomledit import require_base
        require_base(path, payload)
        base = payload.get("base")
        if base != digest(raw):
            return 409, {"ok": False, "errors": [_err("file", "the file changed on disk; reload the page")]}
        result = repo_run(text, op, name, payload, path.parent)
        body: dict[str, Any] = {"ok": result.ok, "errors": result.errors, "dry": dry}
        if result.used_by is not None:
            body["used_by"] = result.used_by
        if result.text is not None:
            body["preview"] = repos_text(result.text)
            body["changed"] = changed_lines(repos_text(text), body["preview"])
            body["diff"] = file_diff(text, result.text)
        if result.ok and not dry:
            save(path, raw, bom, result.text or text)
            body["state"] = state(path)
        return (200 if result.ok else result.status), body


@write_result
def apply_musher(path: Path, payload: dict[str, Any], dry: bool, op: str = "add", name: str | None = None) -> tuple[int, dict[str, Any]]:
    """Add, edit (or rename) or delete one musher line of `[mushers]`; op `workspace` sets `[workspace] lead`; op
    `risk` sets the `risky` globs of the areas and `[review] second` (the Team tab)."""
    from mush.tomledit import LOCK, _err, changed_lines, digest, file_diff, read_file, save
    from mush.ui.repos import musher_change, musher_run, mushers_text, risk_change, workspace_change
    with LOCK:
        raw, bom, text = read_file(path)
        from mush.tomledit import require_base
        require_base(path, payload)
        base = payload.get("base")
        if base != digest(raw):
            return 409, {"ok": False, "errors": [_err("file", "the file changed on disk; reload the page")]}
        if op == "add":
            result = musher_run(text, payload, path.parent)
        elif op == "workspace":
            result = workspace_change(text, payload, path.parent)
        elif op == "risk":
            result = risk_change(text, payload, path.parent)
        else:
            result = musher_change(text, op, name or "", payload, path.parent)
        body: dict[str, Any] = {"ok": result.ok, "errors": result.errors, "dry": dry}
        if result.used_by is not None:
            body["used_by"] = result.used_by
        if result.text is not None:
            body["preview"] = mushers_text(result.text)
            body["changed"] = changed_lines(mushers_text(text), body["preview"])
            body["diff"] = file_diff(text, result.text)
        if result.ok and not dry:
            save(path, raw, bom, result.text or text)
            body["state"] = state(path)
        return (200 if result.ok else result.status), body


@write_result
def apply_flow_reset(path: Path, name: str, payload: dict[str, Any], dry: bool) -> tuple[int, dict[str, Any]]:
    """"Back to built-in": remove the `[flows.<name>]` block of a customized built-in flow."""
    from mush.migrate import active_runs
    from mush.tomledit import LOCK, NAME, _err, digest, file_diff, parse_text, read_file, require_base, save
    from mush.ui.forms import run_op
    with LOCK:
        raw, bom, text = read_file(path)
        require_base(path, payload)
        if payload.get("base") != digest(raw):
            return 409, {"ok": False, "errors": [_err("file", "the file changed on disk; reload the page")]}
        from mush.flows.engine import BUILTIN
        if not NAME.fullmatch(name) or not (BUILTIN / f"{name}.toml").is_file():
            return 404, {"ok": False, "errors": [_err("flow", f"'{name}' is not a built-in flow, so there is nothing to go back to")]}
        parsed = parse_text(text)
        flow = parsed.data.get("flows", {}).get(name) if not parsed.problem else None
        if not isinstance(flow, dict) or "nodes" not in flow:
            return 409, {"ok": False, "errors": [_err("flow", f"the flow '{name}' is not customized")]}
        running = [d.get("id", f.name) for f, d in active_runs(path.parent) if d.get("flow") == name]
        if running:
            return 409, {"ok": False, "used_by": {"runs": running},
                         "errors": [_err("flow", f"cannot go back to built-in: a run of '{name}' is waiting or running ({', '.join(running)}); "
                                                  "finish or stop it first")]}
        result = run_op(text, "flows", "delete", name, {}, path.parent)
        body: dict[str, Any] = {"ok": result.ok, "errors": result.errors, "dry": dry}
        if result.used_by is not None:
            body["used_by"] = result.used_by
        if result.text is not None:
            body["diff"] = file_diff(text, result.text)
        if result.ok and not dry:
            save(path, raw, bom, result.text or text)
            body["state"] = state(path)
        return (200 if result.ok else result.status), body


def gate_where(data: dict) -> list[dict]:
    """Where each repo's gate runs, for the Docker / Host badge of a Check node: [{repo, target, env, where}]."""
    from mush.gates import _targets
    repos = data.get("repos") if isinstance(data.get("repos"), dict) else {}
    gates = data.get("gates") if isinstance(data.get("gates"), dict) else {}
    out = []
    for repo in list(repos) or ["workspace"]:
        gate = gates.get(repo) or data.get("gate")
        try:
            found = _targets(repo, gate) if isinstance(gate, dict) else []
        except (KeyError, TypeError):
            found = []
        out += [{"repo": repo, "target": t.name, "env": t.env, "where": "docker" if t.env == "docker" else "host"} for t in found]
    return out


def limits() -> dict:
    """The limits of the built-in checks, for the Checks group of the Flows tab: the repair ladder (`loop` tries on
    the same model, `loop` on a stronger one, one premise check, then the person) and the stuck limits."""
    import tomllib
    from mush.config import IDLE, LIMITS
    from mush.flows.engine import ASK_MAX, BUILTIN, NO_PROGRESS, PING_PONG
    try:
        nodes = tomllib.loads((BUILTIN / "do.toml").read_text(encoding="utf-8")).get("nodes", [])
        loop = next(n["loop"] for n in nodes if isinstance(n, dict) and isinstance(n.get("loop"), int))
    except (OSError, tomllib.TOMLDecodeError, StopIteration):
        loop = 2
    return {"loop": loop, "premise": 1, "no_progress": NO_PROGRESS, "ping_pong": PING_PONG, "ask_max": ASK_MAX, "idle": IDLE, "most": LIMITS["write"][0]}


def _events() -> dict:
    """The events a hook can listen to, the match tests, and the built-in hooks (mush.triggers)."""
    from mush import triggers
    return {"events": triggers.EVENTS, "match": list(triggers.MATCH_KEYS),
            "builtin": [{"name": n, "event": e, "text": t, "always_on": n in triggers.ALWAYS_ON}
                        for n, (e, t) in triggers.BUILTIN_HOOKS.items()]}
