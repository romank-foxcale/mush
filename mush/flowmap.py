"""The process of a piece of code: from a start, for example an API route, through the functions it calls.

mush does not run the code. It reads the calls in the text (mush.codemap) and finds the function that each name means:
in the same class or file, then in the files that this file uses, then the class behind an interface. A path in a
string that is an API route of the project goes on in the code that serves it, also in another repo. A call that
cannot be found is named in its box (`outside`), so a gap is seen.

A function has the id `<repo>/<path>#<name>`."""

from __future__ import annotations

import re
import sqlite3
from typing import Any

from mush import codemap, graph
from mush.workspace import Workspace

MOST, DEPTH, WIDE = 36, 9, 9
OWN = ("", "self", "this", "cls", "super", "base")
COMMON = {"get", "set", "add", "put", "map", "filter", "append", "find", "run", "call", "close", "open", "read", "write", "update", "delete", "remove",
          "of", "from", "to", "build", "create", "execute", "apply", "accept", "send", "load", "save", "start", "stop", "log", "info", "test", "next", "push", "pop"}
NOISE = {"print", "len", "str", "int", "float", "bool", "list", "dict", "set", "tuple", "range", "isinstance", "getattr", "setattr", "hasattr", "sorted", "min", "max", "sum",
         "any", "all", "enumerate", "zip", "super", "type", "repr", "format", "join", "split", "strip", "append", "extend", "items", "keys", "values", "get", "map", "filter",
         "forEach", "push", "slice", "includes", "toString", "equals", "hashCode", "isEmpty", "size", "stream", "collect", "toList", "info", "debug", "warn", "warning", "error",
         "exception", "of", "add", "put", "contains", "trim", "length", "replace", "startswith", "endswith", "startsWith", "endsWith", "lower", "upper", "nameof", "require",
         "ref", "computed", "useState", "useMemo", "useCallback", "String", "Number", "Boolean", "Error", "round", "abs", "next", "iter", "orElse", "orElseThrow", "isPresent",
         "ConfigureAwait", "ToString", "ToList", "Select", "Where", "Any", "LogInformation", "LogWarning", "LogError", "LogDebug", "getLogger", "builder", "build", "cast", "Field"}


class Code:
    """All repos of a project, ready for lookups. Build it once for each state of the graph."""

    def __init__(self, ws: Workspace, db: sqlite3.Connection):
        files: dict[str, dict] = {}
        for repo, known in graph._code_data(ws, db, {r[0]: {} for r in db.execute("SELECT DISTINCT json_extract(extra,'$.repo') FROM node WHERE kind='code'") if r[0]}).items():
            files.update({f"{repo}/{path}": data for path, data in known.items()})
        self.files = files
        self.uses: dict[str, list[str]] = {}
        self.users: dict[str, list[str]] = {}
        for a, b in db.execute("SELECT src, dst FROM edge WHERE kind='uses'"):
            self.uses.setdefault(a[5:], []).append(b[5:])
            self.users.setdefault(b[5:], []).append(a[5:])
        self.by_name: dict[str, dict[str, list[dict]]] = {
            f: self._group(data["symbols"]) for f, data in files.items() if data["lang"]}
        self.api: dict[str, dict[str, Any]] = {}
        mounts = {(f.split("/", 1)[0], var.lower()): prefix for f, d in files.items() for prefix, var in d["mounts"]}
        for f, d in files.items():
            prefix = mounts.get((f.split("/", 1)[0], re.sub(r"\.\w+$", "", f.rsplit("/", 1)[-1]).lower()), "")
            for s in d["serves"]:
                if s.get("doc"):
                    continue
                key = codemap.endpoint(prefix + s["path"])
                to = self.handler(f, s)
                if key != "/" and to:
                    self.api.setdefault(key, {"methods": {}})["methods"].setdefault(s["method"], to)

    @staticmethod
    def _group(symbols: list[dict]) -> dict[str, list[dict]]:
        out: dict[str, list[dict]] = {}
        for s in symbols:
            if s["kind"] in ("function", "method"):
                out.setdefault(s["name"].rsplit(".", 1)[-1], []).append(s)
        return out

    def handler(self, file: str, route: dict[str, Any]) -> str:
        funcs = [s for s in self.files[file]["symbols"] if s["kind"] in ("function", "method")]
        inside = max((s for s in funcs if s["line"] <= route["line"] <= s["end"]), key=lambda s: s["line"], default=None)
        if "to" in route:   # `get("/x", controller::show)`: the function that is named after the path
            for on, name in re.findall(r"(\w+)\s*(?:::|\.)\s*(\w+)", route["to"].split(";")[0]):
                if found := self.resolve(file, inside or {"name": ""}, name, "this" if on == "this" else on):
                    return found
            if m := re.match(r"\s*,\s*(\w+)\s*\)", route["to"]):
                if found := self.resolve(file, inside or {"name": ""}, m[1], ""):
                    return found
            return f"{file}#{inside['name']}" if inside else ""
        after = min((s for s in funcs if s["line"] >= route["line"] and s["line"] - route["line"] <= 25), key=lambda s: s["line"], default=None)
        found = after or inside
        return f"{file}#{found['name']}" if found else ""

    def symbol(self, id: str) -> dict[str, Any] | None:
        file, _, name = id.partition("#")
        return next((s for s in self.by_name.get(file, {}).get(name.rsplit(".", 1)[-1], []) if s["name"] == name), None)

    def resolve(self, file: str, inside: dict[str, Any], name: str, on: str) -> str:
        """The function that a call means, or ''."""
        own = self.by_name.get(file, {}).get(name, [])
        if on in OWN:
            cls = inside["name"].rpartition(".")[0]
            if same := next((s for s in own if s["name"].rpartition(".")[0] == cls), None) or (own[0] if own and (on == "" or len(own) == 1) else None):
                return f"{file}#{same['name']}"
        near = [(f, s) for f in self.uses.get(file, []) if not codemap.is_test(f) for s in self.by_name.get(f, {}).get(name, [])]
        if on in OWN:
            near = [(f, s) for f, s in near if "." not in s["name"]]   # a bare name is never the method of another class
            best = near[0] if len(near) == 1 or near and name not in COMMON else None
        else:
            want = on.lower().strip("_")
            def fits(f: str, s: dict) -> int:
                names = {s["name"].split(".")[0].lower(), re.sub(r"\.\w+$", "", f.rsplit("/", 1)[-1]).lower().replace("_", "")}
                bare = want.replace("_", "")
                return 3 if bare in names else 2 if any(n in (f"i{bare}", f"{bare}impl") for n in names) else 1 if len(bare) > 3 and any(bare in n or n in bare for n in names if len(n) > 3) else 0
            near.sort(key=lambda x: -fits(*x))
            best = near[0] if near and (fits(*near[0]) or len(near) == 1 and name not in COMMON) else None
            if best is None and own and (own[0]["name"].split(".")[0].lower() == want):
                best = (file, own[0])
        if best is None:
            return ""
        return self.behind(*best, name)

    def behind(self, file: str, s: dict[str, Any], name: str) -> str:
        """An interface has no steps: go to the class that does the work, when there is one."""
        cls = s["name"].split(".")[0]
        if next((x["kind"] for x in self.files[file]["symbols"] if x["name"] == cls), "") == "interface" and not s.get("calls"):
            bare = re.sub(r"^I(?=[A-Z])", "", cls)
            made = [(f, x) for f in self.users.get(file, []) if not codemap.is_test(f) for x in self.by_name.get(f, {}).get(name, []) if bare.lower() in x["name"].split(".")[0].lower()]
            if len({f for f, _ in made}) == 1:
                file, s = made[0]
        return f"{file}#{s['name']}"

    def box(self, id: str) -> dict[str, Any]:
        file, _, name = id.partition("#")
        s, repo = self.symbol(id) or {}, file.split("/", 1)[0]
        return {"id": id, "kind": "code", "name": name, "repo": repo, "file": file, "line": s.get("line", 0), "end": s.get("end", 0), "sig": s.get("sig", ""), "doc": s.get("doc", "")}

    def next(self, id: str) -> tuple[list[tuple[int, str]], list[str]]:
        """([(line, id)] of what a function calls in the project, the names of the other calls)."""
        file = id.partition("#")[0]
        s = self.symbol(id)
        if s is None:
            return [], []
        out: dict[str, int] = {}
        outside: dict[str, None] = {}
        for name, on, line in s.get("calls") or []:
            to = self.resolve(file, s, name, on)
            if to and to != id:
                out.setdefault(to, line)
            elif not to and name not in NOISE and on.lower() not in ("log", "logger", "console", "math", "json", "_logger", "assert"):
                outside.setdefault(f"{on}.{name}" if on and on not in OWN else name)
        routes = {r["line"] for r in self.files[file]["serves"]}
        for text, line in self.files[file].get("asks") or []:
            if line not in routes and s["line"] <= line <= s["end"] and (key := codemap.endpoint(text)) in self.api and id not in self.api[key]["methods"].values():
                out.setdefault(f"api:{key}", line)
        return sorted((line, to) for to, line in out.items()), list(outside)[:12]


    def small(self, id: str) -> bool:
        """A helper that many files use, or a function of three lines that calls nothing of the project: not a step."""
        s = self.symbol(id)
        if s is None:
            return False
        return not self.next(id)[0] and (s["end"] - s["line"] <= 2 or len(self.users.get(id.partition("#")[0], [])) >= 15)


def starts(code: Code) -> list[dict[str, Any]]:
    """Where a process can start: the routes, then the programs (`main`)."""
    out = [{"id": f"api:{key}", "name": key, "kind": "api", "methods": sorted(x["methods"]), "repo": next(iter(x["methods"].values())).split("/", 1)[0]} for key, x in code.api.items()]
    for f, names in code.by_name.items():
        if codemap.is_test(f):
            continue
        for s in names.get("main", []) + names.get("Main", []):
            out.append({"id": f"{f}#{s['name']}", "name": f"{f.split('/', 1)[1]}: {s['name']}", "kind": "main", "methods": [], "repo": f.split("/", 1)[0]})
    return sorted(out, key=lambda x: ("mock" in x["name"].lower(), x["kind"], x["repo"], x["name"]))


def find(code: Code, text: str) -> list[dict[str, Any]]:
    words = [w for w in re.split(r"[^\w]+", text.lower()) if w]
    out = []
    for f, names in code.by_name.items():
        if words and not codemap.is_test(f):
            for s in (s for group in names.values() for s in group):
                low = s["name"].lower()
                if all(w in low or w in f.lower() for w in words) and any(w in low for w in words):
                    out.append((not low.endswith(words[-1]), len(low), f"{f}#{s['name']}"))
    return [code.box(i) for _, _, i in sorted(out)[:25]]


def flow(code: Code, start: str, small: bool = False) -> dict[str, Any]:
    """{nodes, edges, more}: the boxes from the start, breadth first, so the main steps come before the details.
    small: also the helpers; without it a box names them (`helpers`)."""
    if start.startswith("api:") and start[4:] not in code.api or not start.startswith("api:") and code.symbol(start) is None:
        raise KeyError(f"no code found for {start}")
    nodes: dict[str, dict[str, Any]] = {}
    edges: list[dict[str, Any]] = []
    todo, more = [(start, 0)], 0
    queued = {start}
    while todo:
        id, depth = todo.pop(0)
        if id.startswith("api:"):
            entry = code.api[id[4:]]["methods"]
            nodes[id] = {"id": id, "kind": "api", "name": id[4:], "repo": next(iter(entry.values())).split("/", 1)[0], "methods": sorted(entry), "depth": depth, "outside": []}
            after = [(n, to) for n, to in enumerate(dict.fromkeys(entry.values()))]
            labels = {to: "/".join(m for m, t in entry.items() if t == to) for to in entry.values()}
        else:
            after, outside = code.next(id)
            little = [] if small else [to for _, to in after if to not in queued and not to.startswith("api:") and code.small(to)]
            after = [x for x in after if x[1] not in little]
            nodes[id], labels = {**code.box(id), "depth": depth, "outside": outside, "helpers": [x.partition("#")[2] for x in little]}, {}
        for n, (_, to) in enumerate(after):
            if to not in queued:
                if len(queued) >= MOST or depth >= DEPTH or n >= WIDE:
                    more += 1
                    nodes[id]["more"] = nodes[id].get("more", 0) + 1
                    continue
                queued.add(to)
                todo.append((to, depth + 1))
            edges.append({"a": id, "b": to, "n": n + 1, "label": labels.get(to, "")})
    return {"start": start, "nodes": list(nodes.values()), "edges": edges, "more": more}
