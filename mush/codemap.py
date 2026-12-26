"""The code map: the files, classes, functions and API endpoints of each repo, and what uses what.

`read(path, text)` reads one file into plain data (`mush.graph` keeps it per git blob, so a file is read again only
when it changed). The languages: Python, Java, C#, TypeScript, JavaScript and Vue (its script), with tree-sitter.
Endpoints also come from an OpenAPI file with `paths:`.

`link(files)` turns the data of all files into edges:

- uses: by the import path (Python, TypeScript, JavaScript, Vue), or by a type name that one or two files of the
  repo define (Java, C#). Close to the truth, not a compiler: a name built at run time is not found.
- serves / calls: a route in the code, and a string in another file that names the same path. This also works from
  one repo to another, so a page shows which backend file answers it.
"""

from __future__ import annotations

import functools
import posixpath
import re
from typing import Any

VERSION = 2   # change it when `read` gives other data: every cached file is read again
LANGS = {".py": "python", ".java": "java", ".cs": "c_sharp", ".ts": "typescript", ".tsx": "tsx", ".js": "javascript",
         ".mjs": "javascript", ".jsx": "javascript", ".vue": "vue"}
MAX_BYTES = 400_000   # a larger file is generated or data
SKIP = re.compile(r"(?:^|/)(?:node_modules|dist|build|out|target|vendor|third_party|\.venv|venv|__pycache__|bin|obj|"
                  r"\.gradle|coverage)/|\.min\.js$|\.d\.ts$|\.g\.cs$|\.designer\.cs$", re.I)
TEST = re.compile(r"(?:^|/)(?:tests?|__tests__|spec|e2e)/|(?:^|/)test_|[._-](?:test|spec)\.|Tests?\.(?:java|cs)$|(?:^|/)[^/]*\.?Tests?/", re.I)
OPENAPI = re.compile(r"(?:^|/)(?:openapi|index|swagger|api)[\w.-]*\.ya?ml$", re.I)

TYPES = {"class_definition": "class", "class_declaration": "class", "interface_declaration": "interface",
         "enum_declaration": "enum", "record_declaration": "class", "struct_declaration": "class",
         "abstract_class_declaration": "class", "type_alias_declaration": "type", "annotation_type_declaration": "interface"}
FUNCS = {"function_definition", "method_declaration", "constructor_declaration", "function_declaration",
         "method_definition", "generator_function_declaration"}
VERBS = "get|post|put|patch|delete"
STRING = re.compile(r"""[`'"](/[A-Za-z_][^`'"\s?]*)""")
ANNOTATION = re.compile(rf"@(?:(\w*)\.)?({VERBS})(?:Mapping)?\s*\(\s*(?:(?:value|path)\s*=\s*)?[\"'](/[^\"']*)", re.I)   # Spring, FastAPI
MAPPED = re.compile(rf"\bMap({VERBS})\(\s*\"(/[^\"]*)\"", re.I)   # ASP.NET
JAVALIN = re.compile(rf"(?:\b|\.)({VERBS})\(\s*\"(/[^\"]*)\"\s*,", re.I)
MOUNT = re.compile(r"\bpath\(\s*\"(/[^\"]*)\"\s*,\s*(\w+)\s*(?:\.|::)\s*\w+", re.I)


def language(path: str) -> str:
    return LANGS.get(posixpath.splitext(path)[1].lower(), "")


def wanted(path: str) -> bool:
    return not SKIP.search(path) and (bool(language(path)) or bool(OPENAPI.search(path)))


def is_test(path: str) -> bool:
    return bool(TEST.search(path))


@functools.cache
def _parser(lang: str):
    import tree_sitter
    if lang in ("typescript", "tsx"):
        import tree_sitter_typescript as module
        raw = module.language_typescript() if lang == "typescript" else module.language_tsx()
    else:
        import importlib
        raw = importlib.import_module(f"tree_sitter_{lang}").language()
    return tree_sitter.Parser(tree_sitter.Language(raw))


def _one(text: str, limit: int) -> str:
    text = " ".join(text.split())
    return text if len(text) <= limit else text[:limit - 1].rstrip() + "…"


def _comment(text: str) -> str:
    """The first sentence line of a comment block, without its marks and tags."""
    for line in text.splitlines():
        line = re.sub(r"</?\w[^>]*>", "", line)
        line = re.sub(r"^\s*(?:/\*+|\*+/?|//+|#+)\s*|\s*\*+/\s*$", "", line).strip()
        if line and not line.startswith("@"):
            return _one(line, 160)
    return ""


CALLS = {"call": "function", "call_expression": "function", "invocation_expression": "function", "method_invocation": "name"}
CALLED = re.compile(r"(?:([\w$]+)\s*(?:\(\s*\))?\s*(?:\?\.|::|!?\.|\.)\s*)?([\w$]+)\s*(?:<[^()]*>)?$")


def _calls(node, src: bytes, shift: int) -> list[list[Any]]:
    """[name, what it is called on, line] of each call inside a function, in order."""
    out, todo = [], [node]
    while todo:
        n = todo.pop()
        todo += reversed(n.named_children)
        if n.type not in CALLS:
            continue
        name = n.child_by_field_name(CALLS[n.type])
        if name is None:
            continue
        text = src[name.start_byte:name.end_byte].decode("utf-8", "replace")
        if n.type == "method_invocation" and (on := n.child_by_field_name("object")) is not None:
            text = src[on.start_byte:on.end_byte].decode("utf-8", "replace") + "." + text
        if m := CALLED.search(text[-200:]):
            out.append([m[2], m[1] or "", name.end_point[0] + 1 + shift])
    seen: dict[tuple, list] = {}
    for c in sorted(out, key=lambda c: c[2]):
        seen.setdefault((c[0], c[1]), c)
    return list(seen.values())[:80]


def _symbols(root, src: bytes, lang: str, shift: int) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    text = lambda n: src[n.start_byte:n.end_byte].decode("utf-8", "replace")   # noqa: E731

    def doc_of(node) -> str:
        if lang == "python":
            body = node.child_by_field_name("body")
            first = body.named_children[0] if body and body.named_children else None
            if first is not None and first.type == "expression_statement" and first.named_children:
                first = first.named_children[0]
            return _comment(text(first).lstrip("rRuUbB").strip("\"' \n")) if first is not None and first.type == "string" else ""
        before = (node.parent if node.parent is not None and node.parent.type in ("export_statement",) else node).prev_sibling
        lines = []
        while before is not None and "comment" in before.type:
            lines.insert(0, text(before))
            before = before.prev_sibling
        return _comment("\n".join(lines))

    def walk(node, prefix: str, depth: int) -> None:
        for child in node.named_children:
            kind, name_node, params = "", child.child_by_field_name("name"), child.child_by_field_name("parameters")
            inside = child if child.type in FUNCS else None
            if child.type in TYPES:
                kind = TYPES[child.type]
            elif child.type in FUNCS:
                kind = "method" if prefix else "function"
            elif child.type == "variable_declarator" and depth <= 3 and not prefix:
                value = child.child_by_field_name("value")
                if value is not None and value.type in ("arrow_function", "function_expression", "function"):
                    kind, params, inside = "function", value.child_by_field_name("parameters"), value
                elif node.parent is not None and node.parent.type == "export_statement":
                    kind = "const"
            if kind and name_node is not None:
                name = prefix + text(name_node)
                out.append({"name": name, "kind": kind, "line": child.start_point[0] + 1 + shift,
                            "end": child.end_point[0] + 1 + shift,
                            "sig": _one(text(params), 140) if params is not None else "", "doc": doc_of(child),
                            **({"calls": _calls(inside, src, shift)} if inside is not None else {})})
                if kind in ("class", "interface", "enum"):
                    walk(child, name + ".", depth + 1)
            elif child.type not in FUNCS and depth < 12:   # a function's inside is not on the map
                walk(child, prefix, depth + 1)
    walk(root, "", 0)
    return out


IMPORT_PY = re.compile(r"^\s*(?:from\s+([.\w]+)\s+import\s+\(?([^)#\n]*(?:\n[^)]*?)?)\)?|import\s+([\w., ]+))", re.M)
IMPORT_JS = re.compile(r"""(?:\bfrom\s*|\bimport\s*\(?\s*|\brequire\s*\(\s*)["']([^"']+)["']""")
STRIP = re.compile(r"//[^\n]*|/\*.*?\*/|\"(?:\\.|[^\"\\\n])*\"", re.S)


def _openapi(text: str) -> list[dict[str, Any]]:
    out, base, inside, path = [], "", False, ""
    for n, line in enumerate(text.splitlines(), 1):
        if line.lstrip().startswith("#"):
            continue
        if (m := re.match(r"\s*-?\s*url:\s*['\"]?https?://[^/\s]+(/[^\s'\"]*)", line)) and not base:
            base = m[1].rstrip("/")
        if re.match(r"\S", line):
            inside = line.startswith("paths:")
        elif inside and (m := re.match(r"  ['\"]?(/[^:'\"]*)['\"]?:", line)):
            path = m[1]
        elif inside and path and (m := re.match(rf"    ({VERBS}):", line)):
            out.append({"method": m[1].upper(), "path": base + path, "line": n, "doc": True})
    return out


def read(path: str, data: bytes) -> dict[str, Any]:
    """{lang, lines, doc, symbols, types, imports, serves, mounts, strings} of one file."""
    lang, text = language(path), data.decode("utf-8", "replace")
    out: dict[str, Any] = {"lang": lang, "lines": text.count("\n") + 1, "doc": "", "symbols": [], "types": [],
                           "imports": [], "serves": [], "mounts": [], "strings": []}
    if not lang:
        out["serves"] = _openapi(text)
        return out
    source, shift = text, 0
    if lang == "vue":
        parts = [(m.start(1), m[1]) for m in re.finditer(r"<script[^>]*>(.*?)</script>", text, re.S)]
        first = re.match(r"\s*<!--(.*?)-->", text, re.S)
        out["doc"] = _comment(first[1]) if first else ""
        source = "\n".join(p for _, p in parts)
        shift = text[:parts[0][0]].count("\n") if parts else 0
    raw = source.encode("utf-8")
    root = _parser("typescript" if lang == "vue" else lang).parse(raw).root_node
    out["symbols"] = _symbols(root, raw, "python" if lang == "python" else lang, shift)
    if not out["doc"]:
        first = root.named_children[0] if root.named_children else None
        if first is not None and (lang == "python" and first.type == "expression_statement" or "comment" in first.type):
            out["doc"] = _comment(raw[first.start_byte:first.end_byte].decode("utf-8", "replace").strip("\"' \n"))
    if lang == "python":
        for m in IMPORT_PY.finditer(source):
            if m[1]:
                out["imports"] += [m[1], *(f"{m[1].rstrip('.') if m[1].strip('.') else m[1]}{'' if not m[1].strip('.') else '.'}{n.split(' as ')[0].strip()}"
                                           for n in m[2].replace("\n", ",").split(",") if n.strip().isidentifier() or " as " in n)]
            else:
                out["imports"] += [x.split(" as ")[0].strip() for x in m[3].split(",")]
    elif lang in ("java", "c_sharp"):
        own = {s["name"] for s in out["symbols"]}
        out["types"] = sorted(set(re.findall(r"\b[A-Z][A-Za-z0-9]{2,}\b", STRIP.sub(" ", source))) - own)
    else:
        out["imports"] = IMPORT_JS.findall(source)
    out["imports"] = sorted(set(out["imports"]))
    if not is_test(path):
        for pattern, lookup in ((ANNOTATION, (2, 3)), (MAPPED, (1, 2)), *([(JAVALIN, (1, 2))] if lang == "java" else [])):
            out["serves"] += [{"method": m[lookup[0]].upper(), "path": m[lookup[1]], "line": source[:m.start()].count("\n") + 1 + shift,
                               **({"to": _one(source[m.end():m.end() + 160], 120)} if pattern is not ANNOTATION else {})}
                              for m in pattern.finditer(source)]
        out["mounts"] = [[m[1], m[2]] for m in MOUNT.finditer(source)] if lang == "java" else []
        plain = re.sub(r"\$\{[^}]*\}", "{}", source)   # keeps the lines
        out["asks"] = [[m[1], plain[:m.start()].count("\n") + 1 + shift] for m in STRING.finditer(plain) if m[1].count("/") > 1][:80]
        out["strings"] = sorted({m[1] for m in STRING.finditer(plain) if m[1].count("/") > 1})[:80]
    return out


def endpoint(path: str) -> str:
    """One form for a path: `/api/docs/{id}/`, `/api/docs/${id}` and `/api/docs/:id` are the same endpoint."""
    path = re.sub(r"\$?\{[^}]*\}|:[A-Za-z_]\w*|<[^>]+>", "{}", path.split("?")[0])
    return re.sub(r"/{2,}", "/", path).rstrip("/") or "/"


def _module(files: dict[str, dict[str, dict]], repo: str) -> dict[str, str]:
    """Python: dotted module -> file, for every tail of its path (`src/a/b.py`: `src.a.b`, `a.b`)."""
    out: dict[str, str] = {}
    for path, data in files[repo].items():
        if data["lang"] == "python":
            parts = re.sub(r"(/__init__)?\.py$", "", path).split("/")
            for n in range(len(parts)):
                out.setdefault(".".join(parts[n:]), path)
    return out


def _script(path: str, target: str, known: dict[str, dict]) -> str:
    if target.startswith("."):
        base = posixpath.normpath(posixpath.join(posixpath.dirname(path), target))
    elif target[:2] in ("@/", "~/"):
        at = path.find("src/")
        base = (path[:at] if at >= 0 else "") + "src/" + target[2:]
    else:
        return ""
    for name in (base, *(base + e for e in (".ts", ".tsx", ".vue", ".js", ".mjs", ".jsx", "/index.ts", "/index.js")),
                 re.sub(r"\.js$", ".ts", base)):
        if name in known:
            return name
    return ""


def link(files: dict[str, dict[str, dict]]) -> tuple[list[tuple[str, str, str]], dict[str, dict[str, Any]]]:
    """files: repo -> path -> data. Returns ([(from, kind, to)], {endpoint: {method set, files}}); a file is
    `<repo>/<path>`, an endpoint is `api:<path>`."""
    edges: set[tuple[str, str, str]] = set()
    served: dict[str, dict[str, Any]] = {}
    for repo, known in files.items():
        modules = _module(files, repo)
        defs: dict[str, list[str]] = {}
        for path, data in known.items():
            if data["lang"] in ("java", "c_sharp"):
                for s in data["symbols"]:
                    if s["kind"] in ("class", "interface", "enum") and "." not in s["name"]:
                        defs.setdefault(s["name"], []).append(path)
        mounts = {var.lower(): prefix for data in known.values() for prefix, var in data["mounts"]}
        for path, data in known.items():
            targets: set[str] = set()
            for name in data["types"]:
                found = defs.get(name, [])
                if 0 < len(found) <= 2:
                    targets.update(found)
            for name in data["imports"]:
                if data["lang"] == "python":
                    if name.startswith("."):
                        up = len(name) - len(name.lstrip("."))
                        base = path.split("/")[:-up]
                        name = ".".join([*base, *[x for x in name.lstrip(".").split(".") if x]])
                    targets.add(modules.get(name, ""))
                elif found_file := _script(path, name, known):
                    targets.add(found_file)
            edges.update((f"{repo}/{path}", "uses", f"{repo}/{t}") for t in targets if t and t != path)
            prefix = mounts.get(posixpath.splitext(posixpath.basename(path))[0].lower(), "")
            for s in data["serves"]:
                key = endpoint(prefix + s["path"])
                if key != "/":
                    entry = served.setdefault(key, {"methods": set(), "files": {}})
                    entry["methods"].add(s["method"])
                    entry["files"].setdefault(f"{repo}/{path}", s["line"])
                    edges.add((f"{repo}/{path}", "describes" if s.get("doc") else "serves", f"api:{key}"))
    owners = {(f, k[4:]) for f, kind, k in edges if kind in ("serves", "describes")}
    for repo, known in files.items():
        for path, data in known.items():
            mounted = {m[0] for m in data["mounts"]}
            for text in data["strings"]:
                if text in mounted:
                    continue
                key = endpoint(text)
                if key in served and (f"{repo}/{path}", key) not in owners:
                    edges.add((f"{repo}/{path}", "calls", f"api:{key}"))
    return sorted(edges), served
