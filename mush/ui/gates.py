"""Settings editor: gates."""

from __future__ import annotations

import copy
import json
import os
import re
import tomllib
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from mush.tomledit import AGENT_KEYS, FLOW_KEYS, HERE, HOOK_KEYS, MODEL_KEYS, SKILLS_ORDER, STYLE_ORDER
from mush.ui.forms import clean_agent, clean_entry, clean_flow, clean_hook, clean_skills, clean_style

GATE_ENVS = ("none", "mise", "pixi", "nix", "docker")


GATE_TARGETS = ("linux", "windows", "macos")


GATE_KEYS = {"env", "image", "check", "services", "target", "timeout"}


GATE_ORDER = ("env", "target", "image", "services", "timeout", "check")


CLEAN = {"models": lambda raw: clean_entry(raw, True), "agents": clean_agent, "flows": clean_flow, "style": clean_style,
         "skills": clean_skills, "hooks": clean_hook}


ALLOWED = {"models": MODEL_KEYS, "agents": AGENT_KEYS, "flows": set(FLOW_KEYS), "style": set(STYLE_ORDER),
           "skills": set(SKILLS_ORDER), "hooks": HOOK_KEYS}


GATE_HEADER = re.compile(r"^\[(?P<title>[A-Za-z0-9_.-]+)\](?P<tail>[ \t]*(?:#.*)?)$")


@dataclass
class GateBlock:
    group: str  # "" for [gate], else the repo of [gates.<repo>]
    target: str | None  # None for the table itself, else the name of the sub-table
    title: str
    n: int  # the index among all headers
    start: int
    end: int
    tail: str
    comment: str
    eol: str
    ok: bool  # the header is exactly `[title]` with an optional comment


def scan_gates(lines: list[str]) -> list[GateBlock]:
    from mush.tomledit import comment_text, eol_of, headers
    found = headers(lines)
    out: list[GateBlock] = []
    for n, (title, i) in enumerate(found):
        p = title.split(".")
        if p[0] == "gate" and len(p) <= 2:
            group, target = "", (p[1] if len(p) == 2 else None)
        elif p[0] == "gates" and 2 <= len(p) <= 3:
            group, target = p[1], (p[2] if len(p) == 3 else None)
        else:
            continue
        m = GATE_HEADER.match(lines[i].rstrip("\r\n"))
        end = found[n + 1][1] if n + 1 < len(found) else len(lines)
        while end - 1 > i and (not lines[end - 1].strip() or lines[end - 1].lstrip().startswith("#")):
            end -= 1
        tail = m["tail"] if m else ""
        out.append(GateBlock(group, target, title, n, i, end, tail, comment_text(tail.strip().lstrip("#")),
                             eol_of(lines[i]), bool(m and m["title"] == title)))
    return out


def gate_label(group: str) -> str:
    return f"[gates.{group}]" if group else "[gate]"


def gate_data(data: dict[str, Any], group: str) -> Any:
    return data.get("gate") if not group else (data.get("gates") or {}).get(group) if isinstance(data.get("gates"), dict) else None


def gate_layout(parsed: EditParsed, blocks: list[GateBlock]) -> str | None:
    """None when the gates are plain `[gate]`, `[gate.<target>]`, `[gates.<repo>]` and `[gates.<repo>.<target>]`
    tables, each gate in one piece; else the reason this page cannot edit them."""
    from mush.tomledit import EditParsed
    for b in blocks:
        if not b.ok:
            return f"line {b.start + 1}: the header must be `[{b.title}]`; this editor supports only that layout"
    data = parsed.data
    names = {b.group for b in blocks}
    if ("gate" in data) != ("" in names):
        return "[gate] is not a `[gate]` table; this editor supports only that layout"
    gates = data.get("gates")
    if gates is not None and (not isinstance(gates, dict) or set(gates) != names - {""}):
        return "the gates are not all `[gates.<repo>]` tables; this editor supports only that layout"
    if gates is None and names - {""}:
        return "the gates are not all `[gates.<repo>]` tables; this editor supports only that layout"
    for group in sorted(names):
        value = gate_data(data, group)
        mine = [b for b in blocks if b.group == group]
        if not isinstance(value, dict) or any(isinstance(v, dict) and any(isinstance(x, dict) for x in v.values())
                                              for v in value.values()):
            return f"{gate_label(group)} has a shape this page does not edit"
        order = [b.n for b in mine]
        if order != list(range(order[0], order[0] + len(order))) or any(b.target is None for b in mine[1:]):
            return f"the blocks of {gate_label(group)} are not together; this editor supports only that layout"
    return None


def view_checks(value: Any) -> list[str]:
    return [value] if isinstance(value, str) and value.strip() else \
        [c for c in value if isinstance(c, str)] if isinstance(value, list) else []


def gate_view_targets(group: Any) -> list[dict[str, Any]]:
    """The targets of one gate for the page: the table's own keys first (`main`), then the sub-tables."""
    if not isinstance(group, dict):
        return []
    top = {k: v for k, v in group.items() if not isinstance(v, dict)}
    pairs = ([(top.get("target", "linux"), top, True)] if top else []) + \
        [(k, v, False) for k, v in group.items() if isinstance(v, dict)]
    return [{"target": str(name), "env": raw.get("env", "none") if isinstance(raw.get("env", "none"), str) else "none",
             "image": raw["image"] if isinstance(raw.get("image"), str) else "",
             "services": raw["services"] if isinstance(raw.get("services"), str) else "",
             "timeout": raw.get("timeout"), "check": view_checks(raw.get("check")), "main": main} for name, raw, main in pairs]


def gate_body(t: dict[str, Any], main: bool) -> dict[str, Any]:
    """The keys written for one target. A sub-table has no `target` key; the table itself has one unless it is linux."""
    spec: dict[str, Any] = {"env": t["env"]}
    if main and t["target"] != "linux":
        spec["target"] = t["target"]
    for key in ("image", "services"):
        if t.get(key):
            spec[key] = t[key]
    if t.get("timeout") is not None:
        spec["timeout"] = t["timeout"]
    if t["check"]:
        spec["check"] = t["check"][0] if len(t["check"]) == 1 else list(t["check"])
    return spec


def gate_same(old: dict[str, Any], new: dict[str, Any], main: bool) -> bool:
    """True when the old keys of a target say what the new keys say (the default env is none; a check may be one
    string or a list of one)."""
    def norm(raw: dict[str, Any]) -> dict[str, Any]:
        out = {"env": raw.get("env", "none")}
        if main and raw.get("target", "linux") != "linux":
            out["target"] = raw["target"]
        out.update({k: raw[k] for k in ("image", "services") if raw.get(k)})
        if "timeout" in raw:
            out["timeout"] = raw["timeout"]
        out["check"] = view_checks(raw.get("check")) if isinstance(raw.get("check"), (str, list)) else raw.get("check")
        return out
    return norm(old) == norm(new)


def clean_gate(raw: Any) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """The targets as the dialog sends them: a list of {target, was?, env, image?, services?, check: [..]}."""
    from mush.tomledit import _err
    errors: list[dict[str, Any]] = []
    items = raw.get("targets") if isinstance(raw, dict) else None
    if not isinstance(items, list):
        return [], [_err("spec", "targets: a list of targets")]
    for key in sorted(set(raw) - {"targets"}):
        errors.append(_err(f"spec.{key}", f"unknown key '{key}'"))
    targets: list[dict[str, Any]] = []
    for i, item in enumerate(items):
        if not isinstance(item, dict):
            errors.append(_err(f"spec.targets[{i}]", "must be an object", None, None, i))
            continue
        t: dict[str, Any] = {"was": item.get("was") if isinstance(item.get("was"), str) else None}
        for key in sorted(set(item) - {"target", "was", "main", "env", "image", "services", "timeout", "check"}):
            errors.append(_err(f"spec.targets[{i}].{key}", f"unknown key '{key}'", None, key, i))
        for key, default in (("target", "linux"), ("env", "none"), ("image", ""), ("services", "")):
            value = item.get(key)
            if value is None or (isinstance(value, str) and not value.strip()):
                value = default
            if not isinstance(value, str):
                errors.append(_err(f"spec.targets[{i}].{key}", "must be text", None, key, i))
                value = default
            t[key] = value.strip()
        timeout = item.get("timeout")
        if timeout is not None:
            if type(timeout) is not int or timeout < 1:
                errors.append(_err(f"spec.targets[{i}].timeout", "a positive whole number of seconds", None, "timeout", i))
            else:
                t["timeout"] = timeout
        check = item.get("check")
        if isinstance(check, str):
            check = [check]
        if check is None:
            check = []
        if not isinstance(check, list) or not all(isinstance(c, str) for c in check):
            errors.append(_err(f"spec.targets[{i}].check", "a list of commands", None, "check", i))
            check = []
        t["check"] = [c.strip() for c in check if c.strip()]
        targets.append(t)
    return targets, errors


def gate_tail(header: str, old: GateBlock | None, want: str, column: int) -> str:
    """The text after `]` on a header line when its comment is now `want` (a kept comment keeps its column)."""
    from mush.tomledit import with_comment
    if not want:
        return ""
    if old is not None and old.comment:
        column = len(f"[{old.title}]") + len(old.tail) - len(old.tail.lstrip())
    return with_comment(header, (column, f"# {want}"))[len(header):]


def gate_run(text: str, op: str, repo: str, payload: dict[str, Any], base: Path = HERE) -> Result:
    """Add (`op` = "add"), edit or delete one gate: the `[gate]` or `[gates.<repo>]` block and its target tables.
    With `payload["drop"]`, a delete removes only that target. Nothing is written here."""
    from mush.tomledit import HERE, NAME, Result, _err, comment_text, eol_of, parse_text, refuse, render_body
    parsed = parse_text(text)
    if parsed.problem:
        return refuse(422, _err("file", parsed.problem))
    lines, data = list(parsed.lines), parsed.data
    allb = scan_gates(lines)
    problem = gate_layout(parsed, allb)
    if problem:
        return refuse(422, _err("file", problem))
    prefix = f"gates.{repo}" if repo else "gate"
    label = gate_label(repo)
    mine = [b for b in allb if b.group == repo]
    old_data = gate_data(data, repo)
    if repo and not NAME.fullmatch(repo):
        return refuse(422, _err(prefix, "a repo name of letters, digits, '-' and '_'", prefix, "name"), target=prefix)
    if op == "add" and mine:
        return refuse(409, _err(prefix, f"{label} exists already", prefix), target=prefix)
    if op in ("edit", "delete") and not mine:
        return refuse(404, _err(prefix, f"no gate {label}", prefix), target=prefix)
    new_repo = payload.get("new_repo")
    if op == "edit" and repo and isinstance(new_repo, str) and new_repo and new_repo != repo:
        # a move to another repo: the headers change, then the edit runs on the moved gate
        repos = data.get("repos") if isinstance(data.get("repos"), dict) else {}
        if new_repo not in repos:
            return refuse(422, _err(prefix, f"unknown repo '{new_repo}'", prefix, "repo"), target=prefix)
        if new_repo in (data.get("gates") or {}):
            return refuse(409, _err(prefix, f"the repo '{new_repo}' has its own gate already", prefix, "repo"), target=prefix)
        for b in mine:
            head = "[" + b.title.replace(f"gates.{repo}", f"gates.{new_repo}", 1) + "]"
            gap = len(b.tail) - len(b.tail.lstrip())  # a comment keeps its column when the header allows it
            pad = " " * max(gap - (len(head) - len(f"[{b.title}]")), 1) if b.comment else ""
            lines[b.start] = head + (pad + b.tail.lstrip() if b.comment else b.tail) + eol_of(lines[b.start])
        return gate_run("".join(lines), "edit", new_repo, {k: v for k, v in payload.items() if k != "new_repo"}, base)
    expected = copy.deepcopy(data)
    comment = comment_text(payload["comment"]) if "comment" in payload else (mine[0].comment if mine else "")

    def drop_group() -> None:
        if repo:
            expected["gates"].pop(repo, None)
            if not expected["gates"]:
                del expected["gates"]
        else:
            del expected["gate"]

    if op == "edit" or op == "delete":
        extra = []
        if isinstance(old_data, dict):
            extra += [k for k, v in old_data.items() if not isinstance(v, dict) and k not in GATE_KEYS]
            extra += [k for k, v in old_data.items() if isinstance(v, dict) and k not in GATE_TARGETS]
            extra += [f"{k}.{x}" for k, v in old_data.items() if isinstance(v, dict)
                      for x in v if x not in GATE_KEYS - {"target"}]
        if extra:
            return refuse(422, _err(prefix, f"has keys this page does not edit ({', '.join(sorted(extra))}); nothing written",
                                    prefix), target=prefix)

    targets: list[dict[str, Any]] = []
    if op == "delete":
        drop = payload.get("drop")
        keep = [t for t in gate_view_targets(old_data) if t["target"] != drop] if drop else []
        if drop and len(keep) == len(gate_view_targets(old_data)):
            return refuse(404, _err(prefix, f"no target '{drop}' in {label}", prefix), target=prefix)
        if not keep:
            start, end = mine[0].start, mine[-1].end
            if end < len(lines) and not lines[end].strip():
                end += 1  # the blank line that followed the gate goes with it
            elif end == len(lines) and start > 0 and not lines[start - 1].strip():
                start -= 1
            del lines[start:end]
            drop_group()
            return gate_finish(text, "".join(lines), data, expected, prefix, [], base)
        targets = [{**t, "was": t["target"]} for t in keep]
        comment = mine[0].comment
    else:
        targets, errors = clean_gate(payload.get("spec"))
        if errors:
            return refuse(422, *[{**e, "item": prefix} for e in errors], target=prefix)
    errors = []
    if not targets:
        errors.append(_err(prefix, "add at least one target", prefix))
    seen: set[str] = set()
    for i, t in enumerate(targets):
        if t["target"] not in GATE_TARGETS:
            errors.append(_err(f"{prefix}.target", f"'{t['target']}' is not one of {sorted(GATE_TARGETS)}", prefix, "target", i))
        elif t["target"] in seen:
            errors.append(_err(prefix, f"target '{t['target']}' is set twice", prefix, "target", i))
        seen.add(t["target"])
    if errors:
        return refuse(422, *errors, target=prefix)

    # which target is the table itself: the old one, or (a new gate) the first
    old_view = gate_view_targets(old_data) if mine else []
    old_by_name = {t["target"]: t for t in old_view}
    mb = next((b for b in mine if b.target is None), None)
    old_main = next((t["target"] for t in old_view if t["main"]), None)
    used: set[str] = set()
    for t in targets:  # a repeated `was` counts as a new target
        if t["was"] in old_by_name and t["was"] not in used:
            used.add(t["was"])
        else:
            t["was"] = None
    main_t = targets[0] if not mine else next((t for t in targets if t["was"] is not None and t["was"] == old_main), None)
    order = ([main_t] if main_t else []) + \
        [t for b in mine if b.target is not None for t in targets if t["was"] == b.target and t is not main_t] + \
        [t for t in targets if t["was"] is None and t is not main_t]
    eol = (mine[0].eol if mine else eol_of(lines[0]) if lines else "") or "\n"
    old_blocks = {b.target: b for b in mine}
    want_first = comment != (mine[0].comment if mine else "")
    column = 0
    for b in sorted(allb, key=lambda b: b.start, reverse=True):
        if b.comment:
            column = len(f"[{b.title}]") + len(b.tail) - len(b.tail.lstrip())
            break
    out_blocks: list[list[str]] = []
    final: dict[str, Any] = {}
    if mb is not None and old_main is None:  # the table has no keys of its own and stays so
        out_blocks.append(lines[mb.start:mb.end])
    for k, t in enumerate(order):
        main = t is main_t
        ob = mb if main else (old_blocks.get(t["was"]) if t["was"] else None)
        spec = gate_body(t, main)
        header = f"[{prefix}]" if main else f"[{prefix}.{t['target']}]"
        raw_old = (old_data if main else old_data.get(t["was"])) if ob is not None and isinstance(old_data, dict) else None
        if main and raw_old is not None:
            raw_old = {k2: v for k2, v in raw_old.items() if not isinstance(v, dict)}
        same = ob is not None and raw_old is not None and gate_same(raw_old, spec, main)
        tail = ob.tail if ob is not None else ""
        if want_first and not out_blocks:
            tail = gate_tail(header, ob, comment, column)
        head = header + tail + (ob.eol if ob is not None else eol)
        if same:
            body = lines[ob.start + 1:ob.end]
            final_raw = raw_old
        else:
            body = render_body(GATE_ORDER, spec, eol, lines[ob.start + 1:ob.end] if ob is not None else None)
            final_raw = spec
        out_blocks.append([head, *body])
        if main:
            final.update(final_raw)
        else:
            final[t["target"]] = final_raw
    new_lines: list[str] = []
    gaps = [lines[mine[j].end:mine[j + 1].start] for j in range(len(mine) - 1)]
    for j, block in enumerate(out_blocks):
        if j:
            new_lines += gaps[j - 1] if j - 1 < len(gaps) else [eol]
        new_lines += block if block[-1].endswith("\n") or j == len(out_blocks) - 1 else [*block[:-1], block[-1] + eol]
    if mine:
        region = (mine[0].start, mine[-1].end)
        at_eof = region[1] == len(lines) and not lines[-1].endswith("\n")
        if at_eof and new_lines:
            new_lines[-1] = new_lines[-1].rstrip("\r\n")
        lines[region[0]:region[1]] = new_lines
    else:
        gate_insert(lines, allb, repo, new_lines, eol)
    if repo:
        expected.setdefault("gates", {})[repo] = final
    else:
        expected["gate"] = final
    return gate_finish(text, "".join(lines), data, expected, prefix, targets, base)


def gate_insert(lines: list[str], allb: list[GateBlock], repo: str, block_lines: list[str], eol: str) -> None:
    """A new gate goes before the first `[gates.*]` block (the default gate) or after the last gate block (a repo gate);
    when the file has no such block, at the end."""
    gates = [b for b in allb if b.group]
    if not repo and gates:
        at = min(b.start for b in gates)
        while at > 0 and lines[at - 1].lstrip().startswith("#"):
            at -= 1  # a comment right above the header belongs to it
        lines[at:at] = [*block_lines, eol]
        return
    last = max(allb, key=lambda b: b.end, default=None) if repo else None
    if last is not None:
        if not lines[last.end - 1].endswith("\n"):
            lines[last.end - 1] += eol
            block_lines[-1] = block_lines[-1].removesuffix(eol)
        lines[last.end:last.end] = [eol, *block_lines]
        return
    if lines and not lines[-1].endswith("\n"):
        lines[-1] += eol
    lines += ([eol] if lines and lines[-1].strip() else []) + block_lines


def gate_finish(old_text: str, new_text: str, data: dict[str, Any], expected: dict[str, Any], prefix: str,
                targets: list[dict[str, Any]], base: Path = HERE) -> Result:
    """Parse the new text, run the checks (only a new error blocks) and compare with what the edit should give."""
    from mush.tomledit import HERE, Result, _err, refuse
    from mush.ui.common import check, context
    try:
        after = tomllib.loads(new_text)
    except tomllib.TOMLDecodeError as error:
        return refuse(422, _err("file", f"the edit would make the file invalid: {error}"), text=new_text, target=prefix)
    ctx = base
    seen = {(e["where"], e["message"]) for e in check(data, ctx)}
    errors = [e for e in check(after, ctx) if (e["where"], e["message"]) not in seen]
    names = [t["target"] for t in targets]
    for e in errors:  # tell the dialog which target card an error belongs to
        if e["fb"] is None and (e["where"] == prefix or e["where"].startswith(prefix + ".")):
            rest = e["where"][len(prefix):].lstrip(".").split(".")[0]
            name = rest if rest in GATE_TARGETS else None
            if name is None and rest in GATE_KEYS | {""}:
                name = main_name(after, prefix)
            if name in names:
                e["fb"] = names.index(name)
    if errors:
        return refuse(422, *errors, text=new_text, target=prefix)
    if after != expected:
        return refuse(500, _err("file", "internal error: the edit would change more than the one gate; nothing written"),
                      text=new_text, target=prefix)
    return Result(True, 200, [], new_text, target=prefix)


def main_name(data: dict[str, Any], prefix: str) -> str | None:
    """The target that the table itself is (its `target` key, default linux), when it has keys."""
    node: Any = data
    for part in prefix.split("."):
        node = node.get(part) if isinstance(node, dict) else None
    top = {k: v for k, v in node.items() if not isinstance(v, dict)} if isinstance(node, dict) else {}
    name = top.get("target", "linux")
    return name if top and isinstance(name, str) else None


def gate_text(text: str, repo: str) -> str:
    """The blocks of one gate as saved ("" when there are none)."""
    from mush.tomledit import parse_text, unix
    parsed = parse_text(text)
    mine = [b for b in scan_gates(parsed.lines) if b.group == repo]
    if parsed.problem or not mine:
        return ""
    return unix("".join(parsed.lines[mine[0].start:mine[-1].end])).rstrip("\n") + "\n"


def gates_text(text: str) -> str:
    """All the gate blocks as saved, one gate after the other."""
    from mush.tomledit import parse_text
    parsed = parse_text(text)
    if parsed.problem:
        return ""
    chunks, seen = [], set()
    for b in scan_gates(parsed.lines):
        if b.group not in seen:
            seen.add(b.group)
            chunks.append(gate_text(text, b.group).rstrip("\n"))
    return "\n\n".join(chunks) + "\n" if chunks else ""


def gate_state(parsed: EditParsed) -> dict[str, Any]:
    """The gates for the page: the default gate, the repo gates and the repos that have none yet."""
    from mush.tomledit import NAME, EditParsed
    out: dict[str, Any] = {"default": None, "repos": [], "available": [], "has_repos": False, "problem": None}
    if parsed.problem:
        return out
    blocks = scan_gates(parsed.lines)
    out["problem"] = gate_layout(parsed, blocks)
    data = parsed.data
    repos = data.get("repos") if isinstance(data.get("repos"), dict) else {}
    out["has_repos"] = bool(repos)
    if out["problem"]:
        return out
    for group in dict.fromkeys(b.group for b in blocks):
        mine = [b for b in blocks if b.group == group]
        item = {"repo": group, "targets": gate_view_targets(gate_data(data, group)), "comment": mine[0].comment,
                "line": mine[0].start + 1}
        if group:
            out["repos"].append(item)
        else:
            out["default"] = item
    have = {g["repo"] for g in out["repos"]}
    out["available"] = [r for r in repos if r not in have and NAME.fullmatch(r)]
    if out["default"] is not None:  # the repos that use the default gate: those with no gate of their own
        out["default"]["used_by"] = [r for r in repos if r not in have]
        out["default"]["no_repos"] = not repos
    return out


SUGGEST_READ = 100_000   # bytes read from one file


SKIP_DIRS = {".git", "node_modules", ".venv", ".mush", "__pycache__", "venv", "target", "dist", "build"}


FILE_DEPTH = 3


FILE_CAP = 200


DOCKERFILE = re.compile(r"(?i)^(dockerfile(\..+)?|.+\.dockerfile)$")


COMPOSE = re.compile(r"(?i)^(docker-)?compose.*\.ya?ml$")


MAKE_TARGETS = ("test", "check", "lint")


NODE_LOCKS = (  # lockfile, install, run-a-script prefix (npm test is `npm test`; the others are `<tool> <script>`)
    ("pnpm-lock.yaml", "pnpm install --frozen-lockfile", "pnpm"),
    ("yarn.lock", "yarn install --frozen-lockfile", "yarn"),
    ("package-lock.json", "npm ci --no-audit --no-fund", "npm"),
    ("npm-shrinkwrap.json", "npm ci --no-audit --no-fund", "npm"),
)


SIMPLE_RULES = (
    ("Cargo.toml", [("cargo test", "Cargo.toml: run the Rust tests"),
                    ("cargo clippy -- -D warnings", "Cargo.toml: lint, and fail on a warning")]),
    ("go.mod", [("go test ./...", "go.mod: run the Go tests"), ("go vet ./...", "go.mod: find common Go mistakes")]),
)


DOTNET_GLOBS = ("*.sln", "*.csproj", "*/*.csproj")


def repo_text(folder: Path, name: str) -> str | None:
    """A small file of the repo as text; None when it is missing, too odd or not a plain file."""
    file = folder / name
    try:
        if file.is_symlink() or not file.is_file():
            return None
        with file.open("rb") as handle:
            return handle.read(SUGGEST_READ).decode("utf-8", "replace")
    except OSError:
        return None


def suggest_node(folder: Path) -> list[tuple[str, str]]:
    text = repo_text(folder, "package.json")
    if text is None:
        return []
    try:
        scripts = json.loads(text).get("scripts")
    except (ValueError, AttributeError):
        scripts = None
    scripts = scripts if isinstance(scripts, dict) else {}
    lock, install, tool = next(((f, i, t) for f, i, t in NODE_LOCKS if (folder / f).is_file()),
                               (None, "npm install --no-audit --no-fund", "npm"))
    out = [(install, f"package.json and {lock}: install exactly the locked packages" if lock
            else "package.json (no lockfile): install the packages")]
    for script in ("test", "build", "lint"):
        if script in scripts:
            cmd = f"{tool} test" if script == "test" else f"{tool} run {script}"
            out.append((cmd, f'package.json has a "{script}" script'))
    return out


def suggest_python(folder: Path) -> list[tuple[str, str]]:
    names = [n for n in ("pyproject.toml", "setup.cfg", "pytest.ini", "tox.ini") if (folder / n).is_file()]
    reqs = sorted(p.name for p in folder.glob("requirements*.txt") if p.is_file())
    if not names and not reqs:
        return []
    texts = {n: repo_text(folder, n) or "" for n in [*names, *reqs]}
    all_text = "\n".join(texts.values()).lower()
    out: list[tuple[str, str]] = []
    if "requirements.txt" in reqs:
        out.append(("python -m pip install -r requirements.txt", "requirements.txt: install the packages"))
    if "pyproject.toml" in names:
        out.append(("python -m pip install -e .", "pyproject.toml: install the project"))
    if (folder / "tests").is_dir() or (folder / "test").is_dir() or "pytest" in all_text:
        why = "a tests/ folder" if (folder / "tests").is_dir() else "pytest is mentioned in the project files"
        out.append(("python -m pytest -q", why + ": run the tests"))
    if "ruff" in all_text or (folder / "ruff.toml").is_file() or (folder / ".ruff.toml").is_file():
        out.append(("ruff check .", "ruff is set up: lint"))
    return out


def suggest_make(folder: Path) -> list[tuple[str, str]]:
    text = repo_text(folder, "Makefile")
    if text is None:
        return []
    return [(f"make {t}", f"Makefile has a {t} target") for t in MAKE_TARGETS
            if re.search(rf"^{t}\s*:(?!=)", text, re.M)]


def suggest_dotnet(folder: Path) -> list[tuple[str, str]]:
    found = [p for g in DOTNET_GLOBS for p in folder.glob(g) if p.is_file()]
    return [("dotnet test", f"{found[0].name}: run the .NET tests")] if found else []


def suggest_for_dir(folder: Path) -> list[tuple[str, str]]:
    out = [*suggest_node(folder), *suggest_python(folder)]
    for marker, rules in SIMPLE_RULES:
        if (folder / marker).is_file():
            out += rules
    return out + suggest_make(folder) + suggest_dotnet(folder)


def gate_repo_dirs(path: Path, repo: str) -> tuple[list[tuple[str, Path | None, str]], dict[str, Any] | None]:
    """The local copies to scan: [(repo label, folder or None, shown path)]; or an error body.
    Without [repos] the workspace is the repo. `repo` empty: the default gate, so every clone of a hub."""
    from mush.tomledit import NAME, _err, parse_text, read_file
    from mush.ui.common import inside
    ws = path.parent
    data = parse_text(read_file(path)[2]).data
    repos = data.get("repos") if isinstance(data.get("repos"), dict) else {}
    if not repos:
        if repo:
            return [], {"ok": False, "errors": [_err("repo", "this file has no [repos]; use the default gate")]}
        return [("", ws, ".")], None
    if repo and (repo not in repos or not NAME.fullmatch(repo)):
        return [], {"ok": False, "errors": [_err("repo", f"unknown repo '{repo}'")]}
    out = []
    for name in ([repo] if repo else [r for r in repos if NAME.fullmatch(r)]):
        shown = f".mush/repos/{name}"
        folder = inside(ws, shown)
        out.append((name, folder if folder and folder.is_dir() else None, shown))
    return out, None


def gate_suggest(path: Path, repo: str) -> tuple[int, dict[str, Any]]:
    dirs, error = gate_repo_dirs(path, repo)
    if error:
        return 422, error
    many = bool(not repo and dirs and dirs[0][0])   # the default gate of a hub: label each repo
    suggestions: list[dict[str, str]] = []
    missing = []
    for name, folder, shown in dirs:
        if folder is None:
            missing.append((name, shown))
            continue
        seen = set()
        for command, reason in suggest_for_dir(folder):
            if command not in seen:
                seen.add(command)
                suggestions.append({"command": command, "reason": reason, **({"repo": name} if many else {})})
    message = ""
    if missing:
        message = " ".join(f"No local copy of {n} at {p}. Run mush once to clone it, or type the checks." for n, p in missing)
    elif not suggestions:
        message = "No known project files found (package.json, pyproject.toml, Cargo.toml, go.mod, Makefile, .sln). Type the checks."
    return 200, {"ok": True, "suggestions": suggestions, "message": message}


def find_gate_files(root: Path, prefix: str, base: Path, label: str = "") -> list[dict[str, str]]:
    """Dockerfiles and compose files under `root`, at most FILE_DEPTH folders deep; `prefix` goes before the path."""
    out: list[dict[str, str]] = []
    root = root.resolve()
    for folder, dirs, files in os.walk(root):
        rel_parts = Path(folder).relative_to(root).parts
        dirs[:] = sorted(d for d in dirs if d not in SKIP_DIRS and len(rel_parts) < FILE_DEPTH
                         and not (Path(folder) / d).is_symlink())
        for name in sorted(files):
            full = Path(folder) / name
            if full.is_symlink() or not full.resolve().is_relative_to(base.resolve()):
                continue
            kind = "image" if DOCKERFILE.match(name) else "services" if COMPOSE.match(name) else None
            if kind:
                out.append({"kind": kind, "value": prefix + "/".join((*rel_parts, name)), "label": label})
        if len(out) >= FILE_CAP:
            break
    return out[:FILE_CAP]


def gate_files(path: Path, repo: str) -> tuple[int, dict[str, Any]]:
    from mush.ui.common import inside
    dirs, error = gate_repo_dirs(path, repo)
    if error:
        return 422, error
    ws = path.parent
    many = bool(not repo and dirs and dirs[0][0])
    items: list[dict[str, str]] = []
    missing = []
    for name, folder, shown in dirs:
        if folder is None:
            missing.append((name, shown))
        else:
            items += find_gate_files(folder, "", folder, name if many else "")
    hub = inside(ws, "gates")
    if hub and hub.is_dir():
        found = find_gate_files(hub, "hub:gates/", ws)
        mine = f"hub:gates/{repo}/" if repo else ""
        items += sorted(found, key=lambda i: not (mine and i["value"].startswith(mine)))
    message = " ".join(f"No local copy of {n} at {p}. Run mush once to clone it, or type the path." for n, p in missing)
    return 200, {"ok": True, "image": [i for i in items if i["kind"] == "image"],
                 "services": [i for i in items if i["kind"] == "services"], "message": message}


def gate_file_plan(ws: Path, repo: str, raw: Any) -> tuple[list[tuple[Path, str]], list[dict[str, Any]]]:
    """Check the `files` of a gate save: [{path, text, overwrite}]. Only gates/<repo or default>/Dockerfile or compose.yml,
    inside the workspace gates folder; an existing file needs overwrite. Returns ([(path, text)], errors); writes nothing."""
    from mush.tomledit import _err
    from mush.ui.assist import ASSIST_FILE_TEXT
    from mush.ui.common import inside
    if raw in (None, []):
        return [], []
    if not isinstance(raw, list) or len(raw) > 2:
        return [], [_err("files", "files: a list of at most 2 files")]
    allowed = {f"gates/{repo or 'default'}/{n}" for n in ("Dockerfile", "compose.yml")}
    gates = (ws / "gates").resolve()
    plan: list[tuple[Path, str]] = []
    errors: list[dict[str, Any]] = []
    for item in raw:
        rel = item.get("path") if isinstance(item, dict) else None
        text = item.get("text") if isinstance(item, dict) else None
        full = inside(ws, rel)
        if full is None or not full.is_relative_to(gates) or rel not in allowed:
            errors.append(_err("files", f"file '{rel}': only {', '.join(sorted(allowed))} can be written"))
        elif not isinstance(text, str) or not text.strip() or len(text.encode("utf-8")) > ASSIST_FILE_TEXT:
            errors.append(_err("files", f"file '{rel}': text of at most {ASSIST_FILE_TEXT // 1024} KB"))
        elif full.exists() and not full.is_file():
            errors.append(_err("files", f"file '{rel}': is not a plain file"))
        elif full.exists() and item.get("overwrite") is not True:
            errors.append(_err("files", f"file '{rel}' exists already; tick \"Overwrite the existing file\" to replace it"))
        elif any(full == p for p, _ in plan):
            errors.append(_err("files", f"file '{rel}' is listed twice"))
        else:
            plan.append((full, text.replace("\r\n", "\n").rstrip("\n") + "\n"))
    return plan, errors

