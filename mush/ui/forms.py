"""Settings editor: forms."""

from __future__ import annotations

import copy
import json
import tomllib
from pathlib import Path
from typing import Any
from mush.tomledit import HERE

def hook_users(data: dict[str, Any], name: str) -> dict[str, list[str]]:
    """The flows that run a hook: its agent nodes (`after`) and the flow's `on_wait` and `on_end`."""
    from mush.tomledit import _names
    flows = data.get("flows", {}) if isinstance(data.get("flows"), dict) else {}
    out: list[str] = []
    for flow, value in flows.items():
        if not isinstance(value, dict) or "nodes" not in value:
            continue
        for n in (value["nodes"] if isinstance(value.get("nodes"), list) else []):
            if isinstance(n, dict) and name in _names(n.get("after")):
                out.append(f"{flow} (node {n.get('id', '?')})")
        wait = value.get("on_wait")
        if name == (wait.get("hook") if isinstance(wait, dict) else wait):
            out.append(f"{flow} (on_wait)")
        if value.get("on_end") == name:
            out.append(f"{flow} (on_end)")
    return {"flows": out}


def flow_hooks_of(data: dict[str, Any], name: str) -> list[str]:
    """The hooks that run this flow (`flow = "<name>"`)."""
    hooks = data.get("hooks", {}) if isinstance(data.get("hooks"), dict) else {}
    return sorted(h for h, v in hooks.items() if isinstance(v, dict) and v.get("flow") == name)


def used_by(data: dict[str, Any], sec: str, name: str) -> dict[str, list[str]]:
    """The flows with a node that names a model (`model`) or an agent (`agent`); for a hook, see `hook_users`."""
    from mush.tomledit import _names
    if sec == "hooks":
        return hook_users(data, name)
    if sec == "flows":
        return {"hooks": flow_hooks_of(data, name)}
    flows = data.get("flows", {}) if isinstance(data.get("flows"), dict) else {}
    keys = {"models": ("model", "judge_model"), "agents": ("agent", "judge")}.get(sec)
    if keys is None:
        return {}
    out = {'flows': [f for f, v in flows.items() if isinstance(v, dict) and (
        (sec == 'models' and v.get('solo_model') == name) or any(
            isinstance(n, dict) and any(name in _names(n.get(k)) for k in keys)
            for n in (v['nodes'] if isinstance(v.get('nodes'), list) else [])))]}
    if sec == 'models':
        out = {'agents': [a for a, v in data.get('agents', {}).items()
                          if isinstance(v, dict) and name in _names(v.get('model'))], **out}
        sources = [s for s, v in data.get('sources', {}).items() if isinstance(v, dict)
                   and (v.get('via') == name or name in _names(v.get('allow_agents')))]
        if sources:
            out['sources'] = sources
    return out


def clean_entry(raw: Any, top: bool, where: str = "spec", fb: int | None = None) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """A model or a fallback entry as typed in the form: blank values are left out; unknown keys and wrong
    types are errors."""
    from mush.tomledit import ENTRY_KEYS, MODEL_KEYS, _err
    spec: dict[str, Any] = {}
    errors: list[dict[str, Any]] = []
    if not isinstance(raw, dict):
        return spec, [_err(where, "must be an object", None, None, fb)]
    for key, value in raw.items():
        at = f"{where}.{key}"
        if key not in (MODEL_KEYS if top else ENTRY_KEYS):
            errors.append(_err(at, f"unknown key '{key}'", None, key, fb))
        elif key == "fallback":
            if value in (None, []):
                continue
            if not isinstance(value, list):
                errors.append(_err(at, "a list of tables", None, key, fb))
                continue
            items = []
            for i, item in enumerate(value):
                entry, found = clean_entry(item, False, f"{at}[{i}]", i)
                items.append(entry)
                errors += found
            if items:
                spec[key] = items
        elif key == "escalate":
            if value in (None, {}):
                continue
            if not isinstance(value, dict) or not all(v is None or isinstance(v, str) for v in value.values()):
                errors.append(_err(at, "a table of text values", None, key, fb))
                continue
            esc = {k: v.strip() for k, v in value.items() if isinstance(v, str) and v.strip()}
            if esc:
                spec[key] = esc
        elif key == "timeout" and type(value) is int:
            spec[key] = value
        elif key == "off":   # the switch of the model pool (Models tab): only `off = true` is written
            if value is True:
                spec[key] = True
            elif value not in (None, False):
                errors.append(_err(at, "true or false", None, key, fb))
        elif value is None or (isinstance(value, str) and not value.strip()):
            continue
        elif not isinstance(value, str):
            errors.append(_err(at, "must be text", None, key, fb))
        else:
            spec[key] = value.strip()
    return spec, errors


def clean_agent(raw: Any) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    from mush.config import AGENT_JOBS_GONE
    from mush.tomledit import AGENT_KEYS, WHOLE, _err
    spec: dict[str, Any] = {}
    errors: list[dict[str, Any]] = []
    if not isinstance(raw, dict):
        return spec, [_err("spec", "must be an object")]
    for key, value in raw.items():
        if key not in AGENT_KEYS:
            errors.append(_err(f"spec.{key}", AGENT_JOBS_GONE if key == "jobs" else f"unknown key '{key}'", None, key))
        elif key == "model":
            if isinstance(value, str) or (isinstance(value, list) and all(isinstance(v, str) for v in value)):
                spec[key] = value
            elif value is not None:
                errors.append(_err(f"spec.{key}", "a name, or a list of names", None, key))
        elif key == "skills":
            if value is None:
                continue
            if not isinstance(value, list) or not all(isinstance(v, str) for v in value):
                errors.append(_err(f"spec.{key}", "a list of names", None, key))
                continue
            names = [v.strip() for v in value if v.strip()]
            if names:
                spec[key] = names
        elif key in ("timeout", "tool_cap"):
            if isinstance(value, str) and WHOLE.fullmatch(value.strip()):
                value = int(value)
            if value is None or value == "":
                continue
            if type(value) is not int or value < 1:
                errors.append(_err(f"spec.{key}", "a positive whole number", None, key))
            else:
                spec[key] = value
        elif value is None or (isinstance(value, str) and not value.strip()):
            continue
        elif not isinstance(value, str):
            errors.append(_err(f"spec.{key}", "must be text", None, key))
        else:
            spec[key] = value.strip()
    return spec, errors


def route_try(path: Path, node: str, files: str) -> dict[str, Any]:
    """The paths of a Route node for a list of changed files, one per line, by the same code that a run uses."""
    from mush.flows import conditions
    from mush.flows.engine import risky
    from mush.flows.graph import node_problems
    from mush.team import Team
    from mush.tomledit import parse_text
    try:
        spec = json.loads(node)
    except ValueError:
        return {"ok": False, "problem": "the node is not JSON"}
    if not isinstance(spec, dict) or "route" not in spec:
        return {"ok": False, "problem": "the node is not a Route node"}
    if problems := node_problems(spec):
        return {"ok": False, "problem": problems[0]}
    names = [f.strip() for f in files.splitlines() if f.strip()]
    data = parse_text(path.read_text(encoding="utf-8")).data
    known = {"risky": "yes" if any(risky(f) for f in names) else "no", "diff_files": len(names)}
    unknown = sorted({p["name"] for p in spec["route"]
                      if (test := p["if"].split()[0]) in conditions.CONDITIONS and test not in known})
    tried = {**spec, "route": [p for p in spec["route"] if p["name"] not in unknown]}
    facts = conditions.route_facts(names, {r: r for r in data.get("repos") or {}}, Team(data))
    return {"ok": True, "paths": conditions.route_paths(tried, facts, lambda: known), "unknown": unknown}


def clean_flow(raw: Any) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    from mush.tomledit import EDGE_ORDER, FLOW_KEYS, NODE_ORDER, _err
    spec: dict[str, Any] = {}
    errors: list[dict[str, Any]] = []
    if not isinstance(raw, dict):
        return spec, [_err("spec", "must be an object")]
    for key in ("nodes", "edges"):
        items = raw.get(key, [])
        if not isinstance(items, list) or not all(isinstance(i, dict) for i in items):
            errors.append(_err(f"spec.{key}", "a list of objects", None, key))
            continue
        order = NODE_ORDER if key == "nodes" else EDGE_ORDER
        spec[key] = []
        for item in items:
            for k in sorted(set(item) - set(order)):
                errors.append(_err(f"spec.{key}", f"unknown key '{k}'", None, key))
            spec[key].append({k: item[k] for k in order if k in item and item[k] is not None
                              and (item[k] != "" or k == "ask") and item[k] is not False
                              and (k != "after" or item[k] != [])})  # x = 0 stays: `0 in (False,)` is true
    for key in ('council', 'solo_model', 'comments'):
        if key in raw and raw[key] is not None and raw[key] != '':
            spec[key] = raw[key]
    flow_hooks(raw, spec, errors)
    for key in sorted(set(raw) - set(FLOW_KEYS)):
        errors.append(_err(f"spec.{key}", f"unknown key '{key}'", None, key))
    return spec, errors


def flow_hooks(raw: dict[str, Any], spec: dict[str, Any], errors: list[dict[str, Any]]) -> None:
    """`on_wait` and `on_end` as typed in the form: no hook = no key; no reminder = just the hook name."""
    from mush.tomledit import ON_WAIT_ORDER, WHOLE, _err
    for key in ("on_wait", "on_end"):
        value = raw.get(key)
        if value is None or value == "":
            continue
        if isinstance(value, dict) and key == "on_wait":
            for k in sorted(set(value) - set(ON_WAIT_ORDER)):
                errors.append(_err(f"spec.{key}", f"unknown key '{k}'", None, key))
            hook, every = value.get("hook"), value.get("remind_every")
            if hook is not None and not isinstance(hook, str):
                errors.append(_err(f"spec.{key}", "hook is the name of a hook", None, key))
            elif not (hook or "").strip():
                continue
            elif every is None or every == "":
                spec[key] = hook.strip()
            elif isinstance(every, str) and WHOLE.fullmatch(every.strip()):
                spec[key] = {"hook": hook.strip(), "remind_every": int(every)}
            elif isinstance(every, bool) or not isinstance(every, int):
                errors.append(_err(f"spec.{key}", "remind_every is a whole number of minutes", None, key))
            else:
                spec[key] = {"hook": hook.strip(), "remind_every": every}
        elif isinstance(value, str):
            if value.strip():
                spec[key] = value.strip()
        else:
            errors.append(_err(f"spec.{key}", "the name of a hook" if key == "on_end" else
                               "a hook name, or an object with hook and remind_every", None, key))


def clean_hook(raw: Any) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """The values of the hook dialog: When (on, match) -> Does (run, or flow), in the order they are written.
    The meaning (run or flow, known events) is checked by config.problems, as for a hand edit."""
    from mush.tomledit import HOOK_KEYS, HOOK_ORDER, WHOLE, _err
    if not isinstance(raw, dict):
        return {}, [_err("spec", "must be an object")]
    errors = [_err(f"spec.{k}", f"unknown key '{k}'", None, k) for k in sorted(set(raw) - HOOK_KEYS)]
    spec: dict[str, Any] = {}
    on = raw.get("on")
    if on not in (None, [], ""):
        if isinstance(on, list) and all(isinstance(e, str) and e for e in on):
            spec["on"] = on
        else:
            errors.append(_err("spec.on", "a list of events", None, "on"))
    match = raw.get("match")
    if isinstance(match, dict):
        kept = {}
        for key, value in match.items():
            if key == "try" and isinstance(value, str) and WHOLE.fullmatch(value.strip()):
                value = int(value)
            if isinstance(value, str):
                value = [v.strip() for v in value.split(",") if v.strip()]
                value = value[0] if len(value) == 1 else value
            if value not in (None, "", []):
                kept[key] = value
        if kept:
            spec["match"] = kept
    elif match not in (None, ""):
        errors.append(_err("spec.match", "a table of tests", None, "match"))
    for key in ("remind_every",):
        value = raw.get(key)
        if isinstance(value, str) and WHOLE.fullmatch(value.strip()):
            value = int(value)
        if value not in (None, ""):
            if isinstance(value, bool) or not isinstance(value, int):
                errors.append(_err(f"spec.{key}", "a whole number of minutes", None, key))
            else:
                spec[key] = value
    if raw.get("off") is True:
        spec["off"] = True
    elif raw.get("off") not in (None, False):
        errors.append(_err("spec.off", "true or false", None, "off"))
    for key in ("run", "flow", "repo"):
        value = raw.get(key)
        value = "" if value is None else value
        if not isinstance(value, str):
            errors.append(_err(f"spec.{key}", "must be text", None, key))
            continue
        value = value.strip()
        if value:
            spec[key] = value
    timeout = raw.get("timeout")
    if isinstance(timeout, str) and WHOLE.fullmatch(timeout.strip()):
        timeout = int(timeout)
    if timeout is not None and timeout != "":
        if isinstance(timeout, (bool, str)) or not isinstance(timeout, int):
            errors.append(_err("spec.timeout", "a whole number of seconds", None, "timeout"))
        else:
            spec["timeout"] = timeout
    return {k: spec[k] for k in HOOK_ORDER if k in spec}, errors


def clean_style(raw: Any) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    from mush.tomledit import STYLE_ORDER, _err
    spec: dict[str, Any] = {}
    errors: list[dict[str, Any]] = []
    if not isinstance(raw, dict):
        return spec, [_err("spec", "must be an object")]
    for key, value in raw.items():
        if key not in STYLE_ORDER:
            errors.append(_err(f"spec.{key}", f"unknown key '{key}'", "", key))
        elif isinstance(value, str) and value.strip():
            spec[key] = value.strip()
        elif value not in (None, ""):
            errors.append(_err(f"spec.{key}", "must be text", "", key))
    return spec, errors


def clean_skills(raw: Any) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """`[skills]` as the page sends it: `use` is a list of references (blank and repeated ones are left out)."""
    from mush.tomledit import SKILLS_ORDER, _err
    spec: dict[str, Any] = {}
    errors: list[dict[str, Any]] = []
    if not isinstance(raw, dict):
        return spec, [_err("spec", "must be an object")]
    for key, value in raw.items():
        if key not in SKILLS_ORDER:
            errors.append(_err(f"spec.{key}", f"unknown key '{key}'", "", key))
        elif value is None:
            continue
        elif not isinstance(value, list) or not all(isinstance(v, str) for v in value):
            errors.append(_err(f"spec.{key}", "a list of skill references", "", key))
        else:
            spec[key] = list(dict.fromkeys(v.strip() for v in value if v.strip()))
    return spec, errors


def stable_use(old: Any, new: list[str]) -> list[str]:
    """The order rule of `[skills].use`: the references that were there keep their place; new ones go to the end."""
    old = [u for u in old if isinstance(u, str)] if isinstance(old, list) else []
    return [*[u for u in old if u in new], *[u for u in new if u not in old]]


def plan_files(sec: str, spec: dict[str, Any], payload: dict[str, Any], base: Path) -> tuple[list[tuple[Path, str]], list[dict[str, Any]]]:
    """The prompt file of an agent, or the style files, that the save also writes. Only inside the toml folder."""
    from mush.tomledit import ROLES_DIR, STYLE_ORDER, _err
    from mush.ui.common import inside
    files = payload.get("files") or {}
    own = {spec.get("prompt")} if sec == "agents" else {spec.get(k) for k in STYLE_ORDER} if sec == "style" else set()
    writes: list[tuple[Path, str]] = []
    errors: list[dict[str, Any]] = []
    for rel, content in (files.items() if isinstance(files, dict) else []):
        path = inside(base, rel)
        if rel not in own or not isinstance(content, str):
            errors.append(_err(f"files.{rel}", "not a file of this item"))
        elif path is None or path.is_relative_to(ROLES_DIR):
            errors.append(_err(f"files.{rel}", "a file inside the folder of the toml file only (no '..', no absolute path)"))
        else:
            writes.append((path, content.replace("\r\n", "\n")))
    return writes, errors


def run_op(text: str, sec: str, op: str, name: str | None, payload: dict[str, Any], base: Path = HERE) -> Result:
    """Apply add / edit / delete to the text. Nothing is written here; the result holds the new text."""
    from mush.tomledit import HERE, NAME, ONE, ORDER, Result, SINGLE, _err, comment_text, get_items, head_of, parse_text, put_new, refuse, rename_everywhere, render_body, with_comment
    from mush.ui.common import check, context, skills_use
    from mush.ui.gates import ALLOWED, CLEAN
    from mush.ui.repos import describe_users
    from mush.ui.skills import skill_users
    parsed = parse_text(text)
    if parsed.problem:
        return refuse(422, _err("file", parsed.problem))
    data, blocks, lines = parsed.data, parsed.blocks[sec], list(parsed.lines)
    items = get_items(data, sec)
    if sec in ONE:
        op, name = ("edit" if "" in blocks else "add"), ""
    if op in ("edit", "delete") and name not in blocks:
        return refuse(404, _err(sec, f"no {SINGLE[sec]} '{name}'"))
    if sec == 'flows' and op in ('edit', 'delete') and 'nodes' not in items.get(name, {}):
        from mush.config import builtin_flows
        if name not in builtin_flows():
            return refuse(404, _err(sec, f"no flow '{name}'"))
    expected = copy.deepcopy(data)
    target: str | None = None
    writes: list[tuple[Path, str]] = []

    if op == "delete":
        users = used_by(data, sec, name)
        if any(users.values()):
            return refuse(409, _err(f"{sec}.{name}", "cannot delete: " + describe_users(users), name), users=users)
        block = blocks[name]
        start, end = block.start, block.end
        if end < len(lines) and not lines[end].strip():
            end += 1  # the blank line that followed the block goes with it
        elif end == len(lines) and start > 0 and not lines[start - 1].strip():
            start -= 1  # the last block of the file: the blank line before it goes with it
        del lines[start:end]
        del expected[sec][name]
        if not expected[sec]:  # the last block of a section: the section is gone too
            del expected[sec]
    else:
        spec, errors = CLEAN[sec](payload.get("spec"))
        comment = comment_text(payload.get("comment"))
        if sec == "skills" and "use" in spec:
            old_use = skills_use(data)
            spec["use"] = stable_use(old_use, spec["use"])
            for ref in old_use:  # an uncheck is refused while an agent uses the skill
                users = skill_users(data, ref)
                if ref not in spec["use"] and users:
                    return refuse(409, _err("skills.use", f"cannot uncheck '{ref}': used by agents: {', '.join(users)}",
                                            "", "use"), users={"agents": users}, target="")
        if sec in ONE:
            target = ""
        else:
            target = name if op == "add" else (payload.get("new_name") or name)
            target = target.strip() if isinstance(target, str) else ""
            if not NAME.fullmatch(target):
                errors.append(_err("name", "a name of letters, digits, '-' and '_'", target, "name"))
            elif target in items and (op == "add" or target != name):
                errors.append(_err(f"{sec}.{target}", f"a {SINGLE[sec]} named '{target}' exists", target, "name"))
        if op == "edit" and set(items[name]) - ALLOWED[sec]:
            extra = sorted(set(items[name]) - ALLOWED[sec])
            errors.append(_err(head_of(sec, name), f"has keys this page does not edit ({', '.join(extra)}); "
                                                   "nothing written", target))
        writes, file_errors = plan_files(sec, spec, payload, base)
        errors += file_errors
        for e in errors:
            e["item"] = e["item"] if e["item"] is not None else target
        if errors:
            return refuse(422, *errors, target=target)
        if sec == "hooks" and op == "edit" and target != name:
            users = hook_users(data, name)
            if any(users.values()):
                return refuse(409, _err(f"hooks.{name}", f"cannot rename: '{name}' is used by " + describe_users(users), name, "name"),
                              users=users, target=target)
        if op == "add":
            put_new(lines, parsed, sec, target, spec, comment)
            expected.setdefault(sec, {})
            if sec in ONE:
                expected[sec] = spec
            else:
                expected[sec][target] = spec
        else:
            old = blocks[name]
            if sec in ONE:
                comment = old.comment
            header = head_of(sec, target)
            if comment == old.comment and target == name:
                tail = old.tail
            else:  # keep the comment's old column when there is one
                column = len(head_of(sec, name)) + len(old.tail) - len(old.tail.lstrip()) if old.comment else len(header) + 1
                tail = with_comment(header, (column, f"# {comment}"))[len(header):] if comment else ""
            old_body = lines[old.start + 1:old.keys_end]
            body = old_body if spec == items[name] else render_body(ORDER[sec], spec, old.eol, old_body)
            block_lines = [f"{header}{tail}{old.eol}", *body]
            if old.end == len(lines) and not lines[-1].endswith("\n"):
                block_lines[-1] = block_lines[-1].rstrip("\r\n")
            if sec in ONE:
                expected[sec] = spec
            else:
                expected[sec] = {(target if k == name else k): (spec if k == name else v) for k, v in expected[sec].items()}
            if target != name:
                rename_everywhere(lines, parsed, expected, sec, name, target)
            lines[old.start:old.end] = block_lines

    new_text = "".join(lines)
    try:
        after = tomllib.loads(new_text)
    except tomllib.TOMLDecodeError as error:
        return refuse(422, _err("file", f"the edit would make the file invalid: {error}"), text=new_text, target=target)
    ctx = base
    seen = {(e["where"], e["message"]) for e in check(data, ctx)}
    errors = [e for e in check(after, ctx, writes) if (e["where"], e["message"]) not in seen]
    if errors:
        return refuse(422, *errors, text=new_text, target=target)
    if after != expected:  # a text edit that changed more than it should: never write it
        return refuse(500, _err("file", "internal error: the edit would change more than the one item; nothing written"),
                      text=new_text, target=target)
    return Result(True, 200, [], new_text, target=target, writes=writes)

