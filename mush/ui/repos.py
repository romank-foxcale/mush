"""Settings editor: repos."""

from __future__ import annotations

import copy
import re
import tomllib
from pathlib import Path
from typing import Any
from mush.tomledit import HERE

REPO_KEYS = {"url", "after", "branch", "extra_checks", "protect"}


REPO_ORDER = ("url", "branch", "after", "extra_checks", "protect")


EXTRA_CHECKS = ("ask", "always", "never")


REPO_NAME = re.compile(r"[a-z0-9_-]+")  # a new or renamed repo: simple lowercase names


REPOS_HEADER = re.compile(r"^\[repos\](?P<tail>[ \t]*(?:#.*)?)$")


REPO_LINE = re.compile(r"^(?P<indent>[ \t]*)(?P<name>[A-Za-z0-9_-]+)(?P<gap>[ \t]*)=(?P<gap2>[ \t]*)(?P<body>\{.*\})[ \t]*$")


def repo_users(data: dict[str, Any], name: str) -> dict[str, list[str]]:
    """The blocks that name a repo: its gate, the areas, the `after` of other repos and the flow nodes with `repo`."""
    from mush.flows import graph
    from mush.tomledit import _names
    gates = data.get("gates") if isinstance(data.get("gates"), dict) else {}
    areas = data.get("areas") if isinstance(data.get("areas"), dict) else {}
    repos = data.get("repos") if isinstance(data.get("repos"), dict) else {}
    flows = data.get("flows") if isinstance(data.get("flows"), dict) else {}
    nodes = []
    for flow, value in flows.items():
        for n in (value.get("nodes") if isinstance(value, dict) and isinstance(value.get("nodes"), list) else []):
            if isinstance(n, dict) and (n.get("repo") == name or (str(n.get("id")), "repos", name) in graph.named(value)):
                nodes.append(f"{flow} (node {n.get('id', '?')})")
    hooks = data.get("hooks") if isinstance(data.get("hooks"), dict) else {}
    return {"gates": [name] if name in gates else [],
            "hooks": [h for h, v in hooks.items() if isinstance(v, dict) and v.get("repo") == name],
            "areas": [a for a, v in areas.items() if isinstance(v, dict) and v.get("repo") == name],
            "repos": [r for r, v in repos.items() if r != name and isinstance(v, dict) and name in _names(v.get("after"))],
            "flows": nodes}


def repo_detach(text: str, name: str, users: dict[str, list[str]], base: Path = HERE) -> Result:
    """Before a forced delete: every block that names the repo goes back to its default. A GitHub start node becomes a
    manual start, another node and a hook lose `repo`, the repo leaves the `after` of other repos, its gate goes, and its areas (with the areas inside them) go."""
    from mush.tomledit import HERE, Result, parse_text
    from mush.ui.forms import run_op
    from mush.ui.gates import gate_run

    def step(result: Result) -> Result | None:
        nonlocal text
        if not result.ok or result.text is None:
            return result
        text = result.text
        return None

    data = parse_text(text).data
    flows = {f for f, v in data.get("flows", {}).items() if isinstance(v, dict) and isinstance(v.get("nodes"), list)
             and any(isinstance(n, dict) and n.get("repo") == name for n in v["nodes"])}
    for flow in sorted(flows):
        parsed = parse_text(text)
        spec = copy.deepcopy(parsed.data["flows"][flow])
        spec["nodes"] = [{k: v for k, v in n.items() if k not in ("on", "repo", "event", "label")}  # the default: manual
                         if n.get("repo") == name and n.get("on") == "github"
                         else {k: v for k, v in n.items() if not (k == "repo" and v == name)} for n in spec["nodes"]]
        if (stop := step(run_op(text, "flows", "edit", flow, {"spec": spec, "comment": parsed.blocks["flows"][flow].comment}, base))):
            return stop
    for hook in users["hooks"]:
        parsed = parse_text(text)
        spec = {k: v for k, v in parsed.data["hooks"][hook].items() if k != "repo"}
        if (stop := step(run_op(text, "hooks", "edit", hook, {"spec": spec, "comment": parsed.blocks["hooks"][hook].comment}, base))):
            return stop
    if users["gates"] and (stop := step(gate_run(text, "delete", name, {}, base))):
        return stop
    for other in users["repos"]:
        spec = dict(parse_text(text).data["repos"][other])
        spec["after"] = [a for a in spec.get("after", []) if a != name]
        if (stop := step(repo_run(text, "edit", other, {"spec": spec}, base))):
            return stop
    if users["areas"] and (stop := step(areas_drop(text, users["areas"], base))):
        return stop
    return Result(True, 200, [], text, target=name)


def areas_drop(text: str, names: list[str], base: Path = HERE) -> Result:
    """Remove these areas of `[areas]` and the areas inside them (`in`). Nothing is written here."""
    from mush.tomledit import HERE, _err, parse_text, refuse
    parsed = parse_text(text)
    span, found, problem = inline_table(parsed, "areas", "area")
    if problem:
        return refuse(422, _err("file", f"the areas cannot be removed here: {problem}"))
    lines, data = list(parsed.lines), parsed.data
    areas = data["areas"]
    gone = set(names)
    while True:
        more = {a for a, v in areas.items() if isinstance(v, dict) and v.get("in") in gone} - gone
        if not more:
            break
        gone |= more
    expected = copy.deepcopy(data)
    for i in sorted((found[a] for a in gone), reverse=True):
        del lines[i]
    for a in gone:
        del expected["areas"][a]
    start, end = span
    end -= len(gone)
    if not expected["areas"] and all(not l.strip() for l in lines[start + 1:end]):  # no area, no comment: the table goes
        if end < len(lines) and not lines[end].strip():
            end += 1
        elif end == len(lines) and start > 0 and not lines[start - 1].strip():
            start -= 1
        del lines[start:end]
        del expected["areas"]
    return repo_finish(text, "".join(lines), data, expected, "", base)


def repo_table(parsed: EditParsed) -> tuple[tuple[int, int] | None, dict[str, int], str | None]:
    """((header line, line after the table), {repo: its line}, None); or a reason the page cannot edit [repos]."""
    from mush.tomledit import EditParsed
    return inline_table(parsed, "repos", "repo")


def inline_table(parsed: EditParsed, sec: str, noun: str) -> tuple[tuple[int, int] | None, dict[str, int], str | None]:
    """The same for a table of one-line inline tables: `[repos]`, `[mushers]` or `[areas]`."""
    from mush.tomledit import EditParsed, headers, split_comment
    lines, data = parsed.lines, parsed.data
    own = [(t, i) for t, i in headers(lines) if t == sec or t.startswith(sec + ".")]
    if any(t != sec for t, _ in own):
        return None, {}, f"the {sec} are not one `[{sec}]` table (a `[{sec}.<name>]` table was found); this editor supports only one `[{sec}]` table with one inline table per line"
    if sec in data and not own:
        return None, {}, f"[{sec}] is not a `[{sec}]` table; this editor supports only that layout"
    if not own:
        return None, {}, None
    if len(own) > 1:
        return None, {}, f"[{sec}] is set twice"
    start = own[0][1]
    if not re.match(rf"^\[{sec}\][ \t]*(?:#.*)?$", lines[start].rstrip("\r\n")):
        return None, {}, f"line {start + 1}: the header must be `[{sec}]`; this editor supports only that layout"
    nxt = [i for _, i in headers(lines) if i > start]
    end = nxt[0] if nxt else len(lines)
    table = data.get(sec)
    if not isinstance(table, dict):
        return None, {}, f"[{sec}] must be a table"
    found: dict[str, int] = {}
    for i in range(start + 1, end):
        code = split_comment(lines[i].rstrip("\r\n"))[0]
        if not code.strip():
            continue
        m = REPO_LINE.match(code)
        try:
            same = bool(m) and tomllib.loads(code) == {m["name"]: table.get(m["name"])}
        except tomllib.TOMLDecodeError:
            same = False
        if not m or not same or m["name"] in found:
            return None, {}, f"line {i + 1}: a {noun} must be one line `<name> = {{ ... }}`; this editor supports only that layout"
        found[m["name"]] = i
    if set(found) != set(table):
        return None, {}, f"the {sec} are not all one-line inline tables; this editor supports only that layout"
    return (start, end), found, None


def repos_text(text: str) -> str:
    """The `[repos]` table as saved ("" when there is none)."""
    from mush.tomledit import parse_text, unix
    parsed = parse_text(text)
    if parsed.problem:
        return ""
    span, _, problem = repo_table(parsed)
    if span is None or problem:
        return ""
    start, end = span
    while end - 1 > start and (not parsed.lines[end - 1].strip() or parsed.lines[end - 1].lstrip().startswith("#")):
        end -= 1
    return unix("".join(parsed.lines[start:end])).rstrip("\n") + "\n"


def repo_view(raw: Any) -> dict[str, Any]:
    raw = raw if isinstance(raw, dict) else {}
    after = raw.get("after") if isinstance(raw.get("after"), list) else []
    return {"url": raw["url"] if isinstance(raw.get("url"), str) else "",
            "branch": raw["branch"] if isinstance(raw.get("branch"), str) else "",
            "after": [a for a in after if isinstance(a, str)],
            "extra_checks": raw["extra_checks"] if isinstance(raw.get("extra_checks"), str) else "",
            "protect": [x for x in raw["protect"] if isinstance(x, str)] if isinstance(raw.get("protect"), list) else []}


def repo_state(parsed: EditParsed) -> dict[str, Any]:
    """The repos for the page, each with its gate and the blocks that name it."""
    from mush.tomledit import EditParsed, comment_text, split_comment
    out: dict[str, Any] = {"items": [], "problem": None}
    if parsed.problem:
        return out
    span, found, problem = repo_table(parsed)
    out["problem"] = problem
    data = parsed.data
    repos = data.get("repos") if isinstance(data.get("repos"), dict) else {}
    gates = data.get("gates") if isinstance(data.get("gates"), dict) else {}
    for name, raw in repos.items():
        users = repo_users(data, name)
        comment = comment_text(split_comment(parsed.lines[found[name]].rstrip("\r\n"))[1].lstrip("#")) if name in found else ""
        out["items"].append({"name": name, "spec": repo_view(raw), "comment": comment, "lead": lead_of(data, name),
                             "line": found[name] + 1 if name in found else 0,
                             "gate": "own" if name in gates else "default" if "gate" in data else "none",
                             "users": users})
    return out


def clean_repo(raw: Any) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    """The values of the dialog: {url, branch?, after?, extra_checks?}, in the order they are written."""
    from mush.tomledit import _err
    if not isinstance(raw, dict):
        return {}, [_err("spec", "must be an object")]
    errors = [_err(f"spec.{k}", f"unknown key '{k}'", None, k) for k in sorted(set(raw) - REPO_KEYS)]
    spec: dict[str, Any] = {}
    for key in ("url", "branch", "extra_checks"):
        value = raw.get(key)
        if value is None:
            value = ""
        if not isinstance(value, str):
            errors.append(_err(f"spec.{key}", "must be text", None, key))
            continue
        value = value.strip()
        if value:
            spec[key] = value
    after = raw.get("after", [])
    if not isinstance(after, list) or not all(isinstance(a, str) for a in after):
        errors.append(_err("spec.after", "a list of repo names", None, "after"))
    elif after:
        spec["after"] = list(dict.fromkeys(after))
    protect = raw.get("protect", [])
    if protect is None:
        protect = []
    if not isinstance(protect, list) or not all(isinstance(x, str) for x in protect):
        errors.append(_err("spec.protect", "a list of paths (text)", None, "protect"))
    else:
        protect = [x.strip() for x in protect if x.strip()]  # an empty row is left out
        if protect:
            spec["protect"] = protect
    return {k: spec[k] for k in REPO_ORDER if k in spec}, errors


def repo_gap(parsed_lines: list[str], found: dict[str, int], name: str) -> tuple[str, str]:
    """(indent, the text between the name and `=`) for a new repo line: the `=` of the lines is kept in line
    when they are aligned."""
    from mush.tomledit import split_comment
    ms = [REPO_LINE.match(split_comment(parsed_lines[i].rstrip("\r\n"))[0]) for i in found.values()]
    ms = [m for m in ms if m]
    if not ms:
        return "", " "
    last = ms[-1]
    cols = {len(m["indent"]) + len(m["name"]) + len(m["gap"]) for m in ms}
    aligned = len(ms) > 1 and len(cols) == 1 and any(m["gap"] != " " for m in ms)
    col = len(last["indent"]) + len(last["name"]) + len(last["gap"])
    return last["indent"], " " * max(1, col - len(last["indent"]) - len(name)) if aligned else last["gap"] or " "


def repo_run(text: str, op: str, name: str | None, payload: dict[str, Any], base: Path = HERE) -> Result:
    """Add, edit (also a rename: `new_name`) or delete one repo line of `[repos]`. Nothing is written here."""
    from mush.tomledit import HERE, NAME, Result, _err, eol_of, headers, parse_text, refuse, render_inline, split_comment, with_comment
    parsed = parse_text(text)
    if parsed.problem:
        return refuse(422, _err("file", parsed.problem))
    span, found, problem = repo_table(parsed)
    if problem:
        return refuse(422, _err("file", problem))
    lines, data = list(parsed.lines), parsed.data
    repos = data.get("repos") if isinstance(data.get("repos"), dict) else {}
    expected = copy.deepcopy(data)
    eol = (eol_of(lines[found[name]]) if name in found else eol_of(lines[span[0]]) if span else eol_of(lines[0]) if lines else "") or "\n"

    if op in ("edit", "delete") and name not in repos:
        return refuse(404, _err(f"repos.{name}", f"no repo '{name}'", name))
    if op == "delete":
        users = repo_users(data, name)
        if any(users.values()):
            if not payload.get("force"):
                return refuse(409, _err(f"repos.{name}", "cannot delete: " + describe_users(users), name), users=users, target=name)
            detached = repo_detach(text, name, users, base)
            if not detached.ok or detached.text is None:
                return detached
            return repo_run(detached.text, op, name, {**payload, "force": False}, base)
        i = found[name]
        del lines[i]
        del expected["repos"][name]
        start, end = span
        end -= 1
        if len(found) == 1 and all(not l.strip() for l in lines[start + 1:end]):  # no repo, no comment: the table goes
            if end == len(lines) and start > 0 and not lines[start - 1].strip():
                start -= 1
            del lines[start:end]
            del expected["repos"]
        return repo_finish(text, "".join(lines), data, expected, name, base)

    spec, errors = clean_repo(payload.get("spec"))
    lead, lead_errors = clean_lead(payload.get("lead"))
    errors += lead_errors
    target = name if op == "edit" and not payload.get("new_name") else payload.get("name") if op == "add" else payload.get("new_name")
    target = target.strip() if isinstance(target, str) else ""
    if not NAME.fullmatch(target):
        errors.append(_err("name", "a name of letters, digits, '-' and '_'", target, "name"))
    elif (op == "add" or target != name) and not REPO_NAME.fullmatch(target):
        errors.append(_err("name", "use lowercase letters, digits, '-' and '_'", target, "name"))
    elif target in repos and (op == "add" or target != name):
        errors.append(_err("name", f"repo '{target}' exists already", target, "name"))
    if errors:
        return refuse(422, *errors, target=target)
    if op == "edit":
        old = repos[name]
        extra = sorted(set(old) - REPO_KEYS) if isinstance(old, dict) else []
        if extra:
            return refuse(422, _err(f"repos.{name}", f"has keys this page does not edit ({', '.join(extra)}); nothing written", name),
                          target=name)
        if target != name:
            users = repo_users(data, name)
            if any(users.values()):
                return refuse(409, _err(f"repos.{name}", f"cannot rename: '{name}' is named by " + describe_users(users), name, "name"),
                              users=users, target=target)
        i = found[name]
        code, comment = split_comment(lines[i].rstrip("\r\n"))
        m = REPO_LINE.match(code)
        gap = m["gap"]
        if target != name:  # keep the `=` in its column when the names are aligned
            col = len(m["indent"]) + len(name) + len(gap)
            gap = gap if gap == " " else " " * max(1, col - len(m["indent"]) - len(target))
        body = m["body"] if old == spec else render_inline(spec, REPO_ORDER)
        new_code = f"{m['indent']}{target}{gap}={m['gap2']}{body}"
        trail = code[len(code.rstrip()):]
        lines[i] = (with_comment(new_code, (len(code), comment)) if comment else new_code + trail) + eol_of(lines[i])
        del expected["repos"][name]
        expected["repos"][target] = spec
        return repo_lead_finish(text, "".join(lines), data, expected, target, lead, base)

    # add
    if span is not None:
        indent, gap = repo_gap(lines, found, target)
        new_line = f"{indent}{target}{gap}= {render_inline(spec, REPO_ORDER)}"
        at = max(found.values()) + 1 if found else span[0] + 1
        if at > len(lines) or (at == len(lines) and lines and not lines[-1].endswith("\n")):
            lines[-1] += eol
            lines.append(new_line)
        else:
            lines.insert(at, new_line + eol)
    else:
        block = ["[repos]" + eol, f"{target} = {render_inline(spec, REPO_ORDER)}" + eol]
        ws = next((i for t, i in headers(lines) if t == "workspace"), None)
        if ws is not None:
            while ws > 0 and lines[ws - 1].lstrip().startswith("#"):
                ws -= 1  # a comment right above the header belongs to it
            lead = [eol] if ws > 0 and lines[ws - 1].strip() else []
            lines[ws:ws] = [*lead, *block, eol]
        else:
            if lines and not lines[-1].endswith("\n"):
                lines[-1] += eol
            lines += ([eol] if lines and lines[-1].strip() else []) + block
    expected.setdefault("repos", {})[target] = spec
    return repo_lead_finish(text, "".join(lines), data, expected, target, lead, base)


def repo_lead_finish(old_text: str, new_text: str, data: dict[str, Any], expected: dict[str, Any], target: str,
                     lead: str | None, base: Path = HERE) -> Result:
    """The repo lines are done. A lead that was sent is written to `[areas]` in the same text: one save, one check."""
    from mush.tomledit import HERE, Result, refuse
    if lead is not None:
        new_text, errors = area_apply(new_text, target, lead, expected)
        if errors:
            return refuse(422, *errors, target=target)
    return repo_finish(old_text, new_text, data, expected, target, base)


def repo_finish(old_text: str, new_text: str, data: dict[str, Any], expected: dict[str, Any], target: str,
                base: Path = HERE) -> Result:
    """Parse the new text, run the checks (only a new error blocks) and compare with what the edit should give."""
    from mush.tomledit import HERE, Result, _err, refuse
    from mush.ui.common import check, context
    try:
        after = tomllib.loads(new_text)
    except tomllib.TOMLDecodeError as error:
        return refuse(422, _err("file", f"the edit would make the file invalid: {error}"), text=new_text, target=target)
    ctx = base
    seen = {(e["where"], e["message"]) for e in check(data, ctx)}
    errors = [e for e in check(after, ctx) if (e["where"], e["message"]) not in seen]
    if errors:
        return refuse(422, *errors, text=new_text, target=target)
    if after != expected:
        return refuse(500, _err("file", "internal error: the edit would change more than the one repo; nothing written"),
                      text=new_text, target=target)
    return Result(True, 200, [], new_text, target=target)


MUSHER_KEYS = {"github"}


AREA_KEYS = {"repo", "in", "paths", "lead"}


AREA_ORDER = ("repo", "in", "paths", "lead", "risky")


MUSHER_ID = re.compile(r"[a-z0-9_-]+")


GH_LOGIN = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,38})")


def whole_repo_areas(data: dict[str, Any], repo: str) -> list[str]:
    """The areas that cover the whole repo: `repo = "<repo>"`, no `in`, no `paths`."""
    areas = data.get("areas") if isinstance(data.get("areas"), dict) else {}
    return [n for n, v in areas.items() if isinstance(v, dict) and v.get("repo") == repo and "in" not in v and "paths" not in v]


def workspace_lead(data: dict[str, Any]) -> str:
    """`[workspace].lead`, else the only musher, else ""."""
    mushers = data.get("mushers") if isinstance(data.get("mushers"), dict) else {}
    ws = data.get("workspace") if isinstance(data.get("workspace"), dict) else {}
    if isinstance(ws.get("lead"), str):
        return ws["lead"]
    return next(iter(mushers)) if len(mushers) == 1 else ""


def lead_of(data: dict[str, Any], repo: str) -> dict[str, Any]:
    """The lead of a repo for the page: {area, lead, many}. `lead` is "" when the repo has no whole-repo area."""
    areas = data.get("areas") if isinstance(data.get("areas"), dict) else {}
    found = whole_repo_areas(data, repo)
    if not found:
        return {"area": "", "lead": "", "many": []}
    lead = areas[found[0]].get("lead")
    return {"area": found[0], "lead": lead if isinstance(lead, str) else "", "many": found[1:]}


def musher_users(data: dict[str, Any], name: str) -> dict[str, list[str]]:
    """What names a musher: the areas they lead, `[workspace] lead` and the reviewers of `[flows.pr]`."""
    areas = data.get("areas") if isinstance(data.get("areas"), dict) else {}
    ws = data.get("workspace") if isinstance(data.get("workspace"), dict) else {}
    flows = data.get("flows") if isinstance(data.get("flows"), dict) else {}
    pr = flows.get("pr") if isinstance(flows.get("pr"), dict) else {}
    reviewers = pr.get("reviewers") if isinstance(pr.get("reviewers"), list) else []
    return {"areas": [a for a, v in areas.items() if isinstance(v, dict) and v.get("lead") == name],
            "workspace": ["lead"] if ws.get("lead") == name else [],
            "flows": ["pr (reviewers)"] if name in reviewers else []}


def musher_state(parsed: EditParsed) -> dict[str, Any]:
    """The mushers for the page (each with what they lead), the workspace lead and a reason the page cannot edit `[mushers]`."""
    from mush.tomledit import EditParsed, comment_text, split_comment
    out: dict[str, Any] = {"items": [], "workspace_lead": "", "workspace_set": False, "problem": None, "areas_problem": None}
    if parsed.problem:
        return out
    data = parsed.data
    mushers = data.get("mushers") if isinstance(data.get("mushers"), dict) else {}
    areas = data.get("areas") if isinstance(data.get("areas"), dict) else {}
    span, found, problem = inline_table(parsed, "mushers", "musher")
    for name, raw in mushers.items():
        github = raw.get("github") if isinstance(raw, dict) else None
        comment = comment_text(split_comment(parsed.lines[found[name]].rstrip("\r\n"))[1].lstrip("#")) if name in found else ""
        leads = []
        for a, v in areas.items():
            if isinstance(v, dict) and v.get("lead") == name:
                where = v.get("repo") or ("in " + str(v["in"]) if v.get("in") else "paths")
                leads.append({"area": a, "repo": v.get("repo") if isinstance(v.get("repo"), str) else "", "where": where})
        out["items"].append({"id": name, "github": github if isinstance(github, str) else "", "comment": comment,
                             "leads": leads, "workspace_lead": workspace_lead(data) == name,
                             "users": musher_users(data, name)})
    out["workspace_lead"] = workspace_lead(data)
    ws = data.get("workspace") if isinstance(data.get("workspace"), dict) else {}
    out["workspace_set"] = isinstance(ws.get("lead"), str)
    out["problem"] = problem
    out["areas_problem"] = inline_table(parsed, "areas", "area")[2]
    # the risk settings of the Team tab: each area's `risky` globs and `[review] second`
    out["areas"] = [{"name": a, "where": v.get("repo") or ("in " + str(v["in"]) if v.get("in") else "paths"),
                     "risky": [g for g in v.get("risky", []) if isinstance(g, str)] if isinstance(v.get("risky"), list) else []}
                    for a, v in areas.items() if isinstance(v, dict)]
    review = data.get("review") if isinstance(data.get("review"), dict) else {}
    out["review_second"] = review.get("second", "risky") if review.get("second") in ("risky", "always") else "risky"
    return out


def clean_lead(raw: Any) -> tuple[str | None, list[dict[str, Any]]]:
    """The `lead` of the dialog: None when it was not sent (leave the areas alone), "" for none, else a musher id."""
    from mush.tomledit import _err
    if raw is None:
        return None, []
    if not isinstance(raw, str):
        return None, [_err("lead", "must be text", None, "lead")]
    return raw.strip(), []


def insert_line(lines: list[str], span: tuple[int, int] | None, found: dict[str, int], new_line: str, eol: str) -> None:
    """Put one new line after the last table line (or right after the header)."""
    at = max(found.values()) + 1 if found else span[0] + 1
    if at > len(lines) or (at == len(lines) and lines and not lines[-1].endswith("\n")):
        lines[-1] += eol
        lines.append(new_line)
    else:
        lines.insert(at, new_line + eol)


def block_end(lines: list[str], span: tuple[int, int]) -> int:
    """The line after the last line of a table that has code or a comment (the blank lines at its end are left out)."""
    end = span[1]
    while end - 1 > span[0] and not lines[end - 1].strip():
        end -= 1
    return end


def put_after(lines: list[str], span: tuple[int, int], block: list[str], eol: str) -> None:
    """Put a new table after the table `span`, with one blank line before and one after."""
    at = block_end(lines, span)
    if at == len(lines) and lines and not lines[-1].endswith("\n"):
        lines[-1] += eol
    lines[at:at] = [eol, *block]
    nxt = at + 1 + len(block)
    if nxt < len(lines) and lines[nxt].strip():
        lines.insert(nxt, eol)


def table_gap(lines: list[str], found: dict[str, int], name: str) -> tuple[str, str]:
    return repo_gap(lines, found, name)


def area_apply(text: str, repo: str, lead: str, expected: dict[str, Any]) -> tuple[str, list[dict[str, Any]]]:
    """Change the lead of a repo in `[areas]`: one line is changed, added or removed. `expected` follows the edit."""
    from mush.tomledit import _err, eol_of, parse_text, render_inline, section, split_comment, with_comment
    parsed = parse_text(text)
    if parsed.problem:
        return text, [_err("file", parsed.problem)]
    data = parsed.data
    mushers = data.get("mushers") if isinstance(data.get("mushers"), dict) else {}
    areas = data.get("areas") if isinstance(data.get("areas"), dict) else {}
    now = lead_of(data, repo)
    if lead == now["lead"]:
        return text, []
    if lead and lead not in mushers:
        return text, [_err("lead", f"unknown musher '{lead}'", None, "lead")]
    span, found, problem = inline_table(parsed, "areas", "area")
    if problem:
        return text, [_err("lead", f"the lead cannot be changed here: {problem}", None, "lead")]
    lines = list(parsed.lines)
    eol = (eol_of(lines[span[0]]) if span else eol_of(lines[0]) if lines else "") or "\n"
    if now["area"]:  # change or remove the line of the area
        name = now["area"]
        i = found[name]
        code, comment = split_comment(lines[i].rstrip("\r\n"))
        m = REPO_LINE.match(code)
        old = areas[name]
        if lead:
            new = {**old, "lead": lead}
            body = render_inline(new, AREA_ORDER)
            new_code = f"{m['indent']}{name}{m['gap']}={m['gap2']}{body}"
            trail = code[len(code.rstrip()):]
            lines[i] = (with_comment(new_code, (len(code), comment)) if comment else new_code + trail) + eol_of(lines[i])
            expected["areas"][name] = new
        else:  # a whole-repo area has only `repo` and `lead`, and `lead` is required: the line goes
            del lines[i]
            del expected["areas"][name]
            start, end = span
            end -= 1
            if len(found) == 1 and all(not l.strip() for l in lines[start + 1:end]):  # no area, no comment: the table goes
                if end == len(lines) and start > 0 and not lines[start - 1].strip():
                    start -= 1
                del lines[start:end]
                del expected["areas"]
        return "".join(lines), []
    if not lead:
        return text, []
    if repo in areas:
        return text, [_err("lead", f"the area name '{repo}' is used by another area; nothing written", None, "lead")]
    new = {"repo": repo, "lead": lead}
    if span is not None:
        indent, gap = table_gap(lines, found, repo)
        insert_line(lines, span, found, f"{indent}{repo}{gap}= {render_inline(new, AREA_ORDER)}", eol)
    else:  # a new table after [mushers] (a lead is a musher, so [mushers] is there), else at the end
        block = ["[areas]" + eol, f"{repo} = {render_inline(new, AREA_ORDER)}" + eol]
        ms = section(lines, "mushers")
        if ms is not None:
            put_after(lines, ms, block, eol)
        else:
            if lines and not lines[-1].endswith("\n"):
                lines[-1] += eol
            lines += ([eol] if lines and lines[-1].strip() else []) + block
    expected.setdefault("areas", {})[repo] = new
    return "".join(lines), []


def musher_run(text: str, payload: dict[str, Any], base: Path = HERE) -> Result:
    """Add one musher line to `[mushers]`. Nothing is written here."""
    from mush.tomledit import HERE, Result, _err, eol_of, headers, parse_text, refuse, render_inline, section
    parsed = parse_text(text)
    if parsed.problem:
        return refuse(422, _err("file", parsed.problem))
    span, found, problem = inline_table(parsed, "mushers", "musher")
    if problem:
        return refuse(422, _err("file", problem))
    lines, data = list(parsed.lines), parsed.data
    mushers = data.get("mushers") if isinstance(data.get("mushers"), dict) else {}
    ident = payload.get("id")
    ident = ident.strip() if isinstance(ident, str) else ""
    github = payload.get("github")
    github = github.strip() if isinstance(github, str) else ""
    errors = []
    if not MUSHER_ID.fullmatch(ident):
        errors.append(_err("id", "use lowercase letters, digits, '-' and '_'", ident, "id"))
    elif ident in mushers:
        errors.append(_err("id", f"musher '{ident}' exists already", ident, "id"))
    if github and not GH_LOGIN.fullmatch(github):
        errors.append(_err("github", "a GitHub login: letters, digits and '-'", ident, "github"))
    if errors:
        return refuse(422, *errors, target=ident)
    spec = {"github": github} if github else {}
    expected = copy.deepcopy(data)
    expected.setdefault("mushers", {})[ident] = spec
    eol = (eol_of(lines[span[0]]) if span else eol_of(lines[0]) if lines else "") or "\n"
    if span is not None:
        indent, gap = table_gap(lines, found, ident)
        insert_line(lines, span, found, f"{indent}{ident}{gap}= {render_inline(spec, ('github',))}", eol)
    else:
        block = ["[mushers]" + eol, f"{ident} = {render_inline(spec, ('github',))}" + eol]
        anchor = next((i for t, i in headers(lines) if t == "areas"), None)
        if anchor is not None:
            while anchor > 0 and lines[anchor - 1].lstrip().startswith("#"):
                anchor -= 1  # a comment right above the header belongs to it
            lead = [eol] if anchor > 0 and lines[anchor - 1].strip() else []
            lines[anchor:anchor] = [*lead, *block, eol]
        else:
            ws = section(lines, "workspace")
            if ws is not None:
                put_after(lines, ws, block, eol)
            else:
                if lines and not lines[-1].endswith("\n"):
                    lines[-1] += eol
                lines += ([eol] if lines and lines[-1].strip() else []) + block
    return repo_finish(text, "".join(lines), data, expected, ident, base)


def musher_change(text: str, op: str, name: str, payload: dict[str, Any], base: Path = HERE) -> Result:
    """Edit (also a rename: `new_id`) or delete one musher line of `[mushers]`. Nothing is written here."""
    from mush.tomledit import HERE, Result, _err, eol_of, parse_text, refuse, render_inline, split_comment, with_comment
    parsed = parse_text(text)
    if parsed.problem:
        return refuse(422, _err("file", parsed.problem))
    span, found, problem = inline_table(parsed, "mushers", "musher")
    if problem:
        return refuse(422, _err("file", problem))
    lines, data = list(parsed.lines), parsed.data
    mushers = data.get("mushers") if isinstance(data.get("mushers"), dict) else {}
    if name not in mushers:
        return refuse(404, _err(f"mushers.{name}", f"no musher '{name}'", name))
    users = musher_users(data, name)
    expected = copy.deepcopy(data)
    i = found[name]
    if op == "delete":
        # the leads they hold fall back to the default: an area takes its parent's lead, the workspace its default
        if any(users.values()) and not payload.get("force"):
            return refuse(409, _err(f"mushers.{name}", "cannot delete: " + describe_users(users), name), users=users, target=name)
        if users["flows"]:  # `reviewers` is a list this page does not edit: the user removes the id by hand
            return refuse(409, _err(f"mushers.{name}", f"cannot delete: remove '{name}' from [flows.pr] reviewers in mush.toml first", name),
                          users=users, target=name)
        if users["areas"]:
            cleared = areas_drop_lead(text, users["areas"], base)
            if not cleared.ok or cleared.text is None:
                return cleared
            return musher_change(cleared.text, op, name, payload, base)
        if users["workspace"]:
            cleared = workspace_change(text, {"lead": ""}, base)
            if not cleared.ok or cleared.text is None:
                return cleared
            return musher_change(cleared.text, op, name, payload, base)
        del lines[i]
        del expected["mushers"][name]
        start, end = span
        end -= 1
        if len(found) == 1 and all(not l.strip() for l in lines[start + 1:end]):  # no musher, no comment: the table goes
            if end == len(lines) and start > 0 and not lines[start - 1].strip():
                start -= 1
            del lines[start:end]
            del expected["mushers"]
        return repo_finish(text, "".join(lines), data, expected, name, base)
    old = mushers[name]
    extra = sorted(set(old) - MUSHER_KEYS) if isinstance(old, dict) else []
    if extra:
        return refuse(422, _err(f"mushers.{name}", f"has keys this page does not edit ({', '.join(extra)}); nothing written", name), target=name)
    new_id = payload.get("new_id")
    target = new_id.strip() if isinstance(new_id, str) and new_id.strip() else name
    github = payload.get("github")
    github = github.strip() if isinstance(github, str) else ""
    errors = []
    if target != name:
        if not MUSHER_ID.fullmatch(target):
            errors.append(_err("id", "use lowercase letters, digits, '-' and '_'", target, "id"))
        elif target in mushers:
            errors.append(_err("id", f"musher '{target}' exists already", target, "id"))
    if github and not GH_LOGIN.fullmatch(github):
        errors.append(_err("github", "a GitHub login: letters, digits and '-'", target, "github"))
    if errors:
        return refuse(422, *errors, target=target)
    if target != name and any(users.values()):
        return refuse(409, _err(f"mushers.{name}", f"cannot rename: '{name}' is named by " + describe_users(users), name, "id"),
                      users=users, target=target)
    spec = {"github": github} if github else {}
    code, comment = split_comment(lines[i].rstrip("\r\n"))
    m = REPO_LINE.match(code)
    gap = m["gap"]
    if target != name:  # keep the `=` in its column when the ids are aligned
        col = len(m["indent"]) + len(name) + len(gap)
        gap = gap if gap == " " else " " * max(1, col - len(m["indent"]) - len(target))
    body = m["body"] if old == spec else render_inline(spec, ("github",))
    new_code = f"{m['indent']}{target}{gap}={m['gap2']}{body}"
    trail = code[len(code.rstrip()):]
    lines[i] = (with_comment(new_code, (len(code), comment)) if comment else new_code + trail) + eol_of(lines[i])
    del expected["mushers"][name]
    expected["mushers"][target] = spec
    return repo_finish(text, "".join(lines), data, expected, target, base)


def areas_drop_lead(text: str, names: list[str], base: Path = HERE) -> Result:
    """Remove `lead` from these areas of `[areas]` (one line each). Nothing is written here."""
    from mush.tomledit import HERE, Result, _err, eol_of, parse_text, refuse, render_inline, split_comment, with_comment
    parsed = parse_text(text)
    if parsed.problem:
        return refuse(422, _err("file", parsed.problem))
    span, found, problem = inline_table(parsed, "areas", "area")
    if problem:
        return refuse(422, _err("file", f"the area leads cannot be removed here: {problem}"))
    lines, data = list(parsed.lines), parsed.data
    expected = copy.deepcopy(data)
    for area in names:
        i = found[area]
        code, comment = split_comment(lines[i].rstrip("\r\n"))
        m = REPO_LINE.match(code)
        new = {k: v for k, v in data["areas"][area].items() if k != "lead"}
        new_code = f"{m['indent']}{area}{m['gap']}={m['gap2']}{render_inline(new, AREA_ORDER)}"
        trail = code[len(code.rstrip()):]
        lines[i] = (with_comment(new_code, (len(code), comment)) if comment else new_code + trail) + eol_of(lines[i])
        expected["areas"][area] = new
    return repo_finish(text, "".join(lines), data, expected, "", base)


LEAD_LINE = re.compile(r'^(?P<pre>[ \t]*lead[ \t]*=[ \t]*)(?P<val>"(?:[^"\\]|\\.)*")(?P<tail>[ \t]*)$')


def workspace_change(text: str, payload: dict[str, Any], base: Path = HERE) -> Result:
    """Set or clear `lead` in `[workspace]` (one line). Nothing is written here."""
    from mush.tomledit import HERE, Result, _err, eol_of, headers, parse_text, refuse, section, split_comment, value_text, with_comment
    parsed = parse_text(text)
    if parsed.problem:
        return refuse(422, _err("file", parsed.problem))
    lead = payload.get("lead")
    if not isinstance(lead, str):
        return refuse(422, _err("lead", "must be text", None, "lead"))
    lead = lead.strip()
    lines, data = list(parsed.lines), parsed.data
    mushers = data.get("mushers") if isinstance(data.get("mushers"), dict) else {}
    if lead and lead not in mushers:
        return refuse(422, _err("lead", f"unknown musher '{lead}'", None, "lead"))
    ws = data.get("workspace")
    if ws is not None and not isinstance(ws, dict):
        return refuse(422, _err("file", "[workspace] must be a table"))
    span = section(lines, "workspace")
    if (ws is not None) != (span is not None) or any(t.startswith("workspace.") for t, _ in headers(lines)):
        return refuse(422, _err("file", "[workspace] is not one `[workspace]` table; this editor supports only that layout"))
    expected = copy.deepcopy(data)
    eol = (eol_of(lines[span[0]]) if span else eol_of(lines[0]) if lines else "") or "\n"
    now = ws.get("lead") if isinstance(ws, dict) else None
    if span is not None:
        at = None
        for i in range(span[0] + 1, span[1]):
            code = split_comment(lines[i].rstrip("\r\n"))[0]
            if re.match(r"^[ \t]*lead[ \t]*=", code):
                at = i
        if at is not None:
            code, comment = split_comment(lines[at].rstrip("\r\n"))
            m = LEAD_LINE.match(code)
            if not m or now is None:
                return refuse(422, _err("file", f"line {at + 1}: `lead` must be one line `lead = \"<musher>\"`; this editor supports only that layout"))
            if lead == now:
                return Result(True, 200, [], text, target="")
            if lead:
                new_code = m["pre"] + value_text(lead) + m["tail"]
                lines[at] = (with_comment(new_code, (len(code), comment)) if comment else new_code) + eol_of(lines[at])
                expected["workspace"]["lead"] = lead
            else:
                del lines[at]
                del expected["workspace"]["lead"]
                rest = [l for l in lines[span[0] + 1:span[1] - 1] if l.strip()]
                if not rest:  # an empty table goes
                    start, end = span[0], span[1] - 1
                    if end < len(lines) and not lines[end].strip():
                        end += 1
                    elif end == len(lines) and start > 0 and not lines[start - 1].strip():
                        start -= 1
                    del lines[start:end]
                    del expected["workspace"]
        elif lead:
            expected["workspace"]["lead"] = lead
            at = span[0] + 1
            if at >= len(lines):
                lines[-1] += "" if lines[-1].endswith("\n") else eol
                lines.append(f"lead = {value_text(lead)}{eol}")
            else:
                lines.insert(at, f"lead = {value_text(lead)}{eol}")
        else:
            return Result(True, 200, [], text, target="")
    else:
        if not lead:
            return Result(True, 200, [], text, target="")
        block = ["[workspace]" + eol, f"lead = {value_text(lead)}" + eol]
        ms = section(lines, "mushers")
        if ms is not None:
            put_after(lines, ms, block, eol)
        else:
            if lines and not lines[-1].endswith("\n"):
                lines[-1] += eol
            lines += ([eol] if lines and lines[-1].strip() else []) + block
        expected["workspace"] = {"lead": lead}
    return repo_finish(text, "".join(lines), data, expected, "", base)


def mushers_text(text: str) -> str:
    """`[workspace]` and `[mushers]` as saved ("" when there is none)."""
    from mush.tomledit import parse_text, section, unix
    parsed = parse_text(text)
    if parsed.problem:
        return ""
    out = []
    for name in ("workspace", "mushers"):
        span = section(parsed.lines, name)
        if span is None:
            continue
        start, end = span
        while end - 1 > start and (not parsed.lines[end - 1].strip() or parsed.lines[end - 1].lstrip().startswith("#")):
            end -= 1
        out.append(unix("".join(parsed.lines[start:end])).rstrip("\n") + "\n")
    return "\n".join(out)


def describe_users(users: dict[str, list[str]]) -> str:
    return "; ".join(f"{k}: {', '.join(v)}" for k, v in users.items() if v)



def _set_key(block, key: str, value: Any, newline: str) -> None:
    """Set (or with None remove) one `key = value` line of a block; a new key goes after the last key."""
    from mush.tomledit import Line, key_text, value_text
    line = block.get(key)
    if value is None:
        if line is not None:
            block.lines.remove(line)
        return
    eol = (line.text[len(line.text.rstrip("\r\n")):] if line is not None else "") or newline
    text = f"{key_text(key)} = {value_text(value)}" + (f"   {line.comment}" if line is not None and line.comment else "") + eol
    if line is not None:
        line.text = text
        return
    at = max((i for i, ln in enumerate(block.lines) if ln.kind in ("kv", "header")), default=-1) + 1
    if at and not block.lines[at - 1].text.endswith("\n"):
        block.lines[at - 1].text += newline
    block.lines.insert(at, Line("kv", text, key=key))


def risk_change(text: str, payload: dict[str, Any], base: Path = HERE) -> Result:
    """The risk settings of the Team tab: `risky` globs per area (`areas` {name: [glob]}) and `[review] second`
    ("risky", the default, or "always"). Nothing is written here."""
    from mush.tomledit import HERE, Result, _err, key_text, parse, parse_text, refuse, render_inline, new_block, spaced
    parsed = parse_text(text)
    if parsed.problem:
        return refuse(422, _err("file", parsed.problem))
    data = parsed.data
    areas = data.get("areas") if isinstance(data.get("areas"), dict) else {}
    want, second = payload.get("areas") or {}, payload.get("second")
    if not isinstance(want, dict) or not all(isinstance(v, list) and all(isinstance(g, str) for g in v) for v in want.values()):
        return refuse(422, _err("areas", "a table of area name -> list of globs", None, "areas"))
    unknown = [a for a in want if not isinstance(areas.get(a), dict)]
    if unknown:
        return refuse(422, _err("areas", f"unknown area '{unknown[0]}'", None, "areas"))
    if second not in (None, "risky", "always"):
        return refuse(422, _err("second", 'must be "risky" or "always"', None, "second"))
    expected = copy.deepcopy(data)
    doc = parse(text)
    for name, globs in want.items():
        globs = [g.strip() for g in globs if g.strip()]
        area = dict(areas[name])
        if globs:
            area["risky"] = globs
        else:
            area.pop("risky", None)
        if area == areas[name]:
            continue
        expected["areas"][name] = area
        own = doc.find("areas", name)
        if own is not None:
            _set_key(own, "risky", globs or None, doc.newline)
            continue
        table = doc.find("areas")
        line = table.get(name) if table is not None else None
        if line is None or "\n" in line.text.rstrip("\r\n"):
            return refuse(422, _err("areas", f"the area '{name}' is not one line in [areas]; this page cannot change it", None, "areas"))
        eol = line.text[len(line.text.rstrip("\r\n")):] or doc.newline
        indent = line.text[:len(line.text) - len(line.text.lstrip(" \t"))]
        line.text = f"{indent}{key_text(name)} = {render_inline(area, AREA_ORDER)}" + (f"   {line.comment}" if line.comment else "") + eol
    review = data.get("review") if isinstance(data.get("review"), dict) else None
    if second is not None and (review or {}).get("second", "risky") != second:
        block = doc.find("review")
        value = None if second == "risky" else second
        if block is None:
            doc.blocks = spaced([*doc.blocks, new_block(("review",), [("second", second)], doc.newline)], doc.newline)
            expected["review"] = {"second": second}
        else:
            _set_key(block, "second", value, doc.newline)
            if value is None:
                del expected["review"]["second"]
                if not expected["review"] and not any(ln.kind in ("kv", "comment") for ln in block.lines):
                    doc.blocks.remove(block)
                    del expected["review"]
            else:
                expected["review"]["second"] = value
    return repo_finish(text, doc.render(), data, expected, "", base)
