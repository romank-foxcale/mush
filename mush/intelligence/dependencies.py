"""An opt-in additive check for recurring, named Python dependency violations."""
from collections import defaultdict
import json
import re

from . import Blocked, digest, safe_child

FILE = "mush.dependencies.json"
FAIL = re.compile(r"(?:FAIL\s+)?forbidden dependency:\s*([a-zA-Z][a-zA-Z_.-]{0,78}[a-zA-Z])", re.I)


def normalize(value):
    return re.sub(r"[-_.]+", "-", value.casefold())


def read(root):
    path = safe_child(root, FILE)
    if not path.exists():
        return []
    data = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(data, dict) or data.get("schema") != 1 or not isinstance(data.get("denied"), list):
        raise Blocked("Invalid dependency policy")
    if any(not isinstance(n, str) or not re.fullmatch(r"[a-z][-a-z0-9]*", n) for n in data["denied"]):
        raise Blocked("Invalid Python package name")
    return data["denied"]


def check(diff, denied):
    from mush.flows import scan
    for item in scan.changes(diff):
        if item.path.split("/")[-1].casefold() != "requirements.txt":
            continue
        for _, line in item.added:
            match = re.match(r"\s*([a-zA-Z0-9_.-]+)(?=\s|\[|[<=>!~@;]|$)", line)
            if match and normalize(match[1]) in denied:
                return "FAIL forbidden dependency: " + normalize(match[1])
    return ""


def controls(name):
    cases = [(name + "==1.0", True), (name.upper()+"[all]>=2", True), (name + "-ext", False),
             ("# " + name, False), ("another-" + name, False)]
    for line, expected in cases:
        diff = "diff --git a/requirements.txt b/requirements.txt\n--- a/requirements.txt\n+++ b/requirements.txt\n@@ -0,0 +1 @@\n+" + line + "\n"
        if bool(check(diff, [name])) != expected or check(diff, []) or check(diff.replace("requirements.txt", "example.md"), [name]):
            return False
    return True


def proposals(ws, logs):
    from mush.calibrate import Proposal
    from . import approval
    found = defaultdict(dict)
    for task, rows in logs.items():
        for row in rows:
            for message in row.get("gate_signatures") or []:
                match = FAIL.fullmatch(message)
                if match and row.get("run"):
                    found[normalize(match[1])][task] = row["run"]
    for name, evidence in sorted(found.items()):
        if len(evidence) < 2 or len(set(evidence.values())) < 2 or name in read(ws.root) or not controls(name):
            continue
        key = digest(["dependency", name])[:8]
        p = Proposal(key, key, "Check new requirements.txt declarations of " + name, part="gate",
                     change="Add an extra project check for this exact package in pilot flows. It may block intentional upgrades.",
                     edit="dependency " + name, number="gate fails", why="Repeated in distinct tasks. Five local cases and negative controls passed.",
                     evidence=["run:" + r for r in sorted(evidence.values())])
        approval.bind(ws, p)
        p.trial = dict(schema=1, decision="eligible", method="deterministic manifest controls",
                       comparison=digest([name, sorted(evidence)]), edit=digest([p.edit, p.revision, ""]))
        yield p


def apply(ws, proposal):
    name = proposal.edit.removeprefix("dependency ")
    if not re.fullmatch(r"[a-z][-a-z.]{0,78}[a-z]", name) or not proposal.trial or not controls(name):
        raise Blocked("Dependency proposal needs a successful control run")
    data = {"schema":1, "denied":sorted(set(read(ws.root)) | {name})}
    safe_child(ws.root, FILE).write_text(json.dumps(data, indent=2)+"\n", encoding="utf-8")
