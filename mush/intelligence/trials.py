"""Explicit local evaluation of one pending change using trusted, controller-owned A2 checks."""
import argparse
from copy import deepcopy
from dataclasses import asdict
import random
import tempfile
from pathlib import Path

from mush import calibrate, flow_eval as evaluation, workspace
from . import Blocked, approval, catalog, digest, safe_child, save


def activation(root, name, cases):
    """Expected selection is controller-supplied. A candidate cannot edit the cases."""
    if any(sum(c["expected"] is flag for c in cases) < 5 for flag in (False, True)):
        raise Blocked("Supply five positive and five near-miss cases")
    rows = []
    for case in cases:
        required = case.get("required", [])
        _, names, _, _ = catalog.resolve(required, [name], root, case["task"], case["role"], case.get("files", []))
        if name in required:
            raise Blocked("Activation cases test optional skills")
        rows.append(dict(case=digest(case), expected=case["expected"], selected=name in names,
                         passed=case["expected"] == (name in names)))
    return rows


def summarize(rows):
    """A regression or a missing control vetoes promotion, irrespective of judge ratings."""
    valid = [r for r in rows if r.get("valid") and r.get("baseline") is not None and r.get("candidate") is not None]
    regressions = [r["id"] for r in valid if r["baseline"] and not r["candidate"]]
    gains = [r["id"] for r in valid if not r["baseline"] and r["candidate"]]
    held = [r for r in valid if r.get("split") == "holdout"]
    decision = ("reject" if regressions else "inconclusive" if len(valid) != len(rows) or not held or not gains or
                not all(r["candidate"] for r in held) else "eligible")
    return dict(schema=1, decision=decision, gains=gains, regressions=regressions, eligible=len(valid),
                excluded=len(rows)-len(valid), comparison=digest(rows), pairs=rows)


def compare(ws, p, tasks, flow, *, runtime=None, meaning="", cases=()):
    """No caller-supplied code runs via the web UI. Use only trusted local tasks and authorized providers."""
    evaluation.validate_split(tasks)
    _, before, after = approval.stage(ws, p, meaning)
    if not p.target.startswith(("skills/", "memory/", "notes/", "prompts/", "roles/", "styles/", "gates/")):
        raise Blocked("Replay supports workspace guidance and gate files only")
    if any(t.kind == "review" or not t.hidden or not t.check or not t.merge for t in tasks):
        raise Blocked("Provide paired executable tasks with frozen hidden checks")
    rows = []
    skill = "project:" + p.target.split("/")[1] if p.target.startswith("skills/") else ""
    with tempfile.TemporaryDirectory(prefix="mush-paired-") as folder:
        for i, original in enumerate(tasks):
            row = dict(id=original.id, split=original.split, valid=True, conditions={})
            labels = ["baseline", "candidate"] + (["without_optional", "combination"] if skill else [])
            random.SystemRandom().shuffle(labels)
            fingerprint = None
            for label in labels:
                task = deepcopy(original)
                copy = evaluation.prepare(ws.root, task, Path(folder) / str(i) / label)
                snapshot = task._snapshot
                key = digest([asdict(task), snapshot])
                if fingerprint and key != fingerprint:
                    raise Blocked("The replay inputs changed")
                fingerprint = key
                row["fixture"] = key
                path = safe_child(copy, p.target)
                if approval.raw(path) != before:
                    raise Blocked("Proposal does not match the historical target")
                control = evaluation.reference(copy, task)
                if not control["passed"] or snapshot.get("exclusions"):
                    row.update(valid=False, reason="invalid control or partial reconstruction")
                    break
                if label in ("candidate", "combination"):
                    path.write_bytes(after)
                if skill:
                    import json
                    if not all(r["passed"] for r in activation(copy, skill, cases)):
                        if label == "candidate":
                            row["candidate"] = False
                            continue
                    additional = sorted({x for case in cases for x in case.get("combination", [])})
                    names = [] if label == "without_optional" else [skill]+(additional if label == "combination" else [])
                    (copy / "mush.intelligence.toml").write_text("enabled=true\noptional_skills=" + json.dumps(names)+"\n", encoding="utf-8")
                res = evaluation.run_one(copy, task, flow, runtime=runtime, say=lambda _:None)
                passed = False
                if res["status"] == "done" and res.get("folder"):
                    passed = bool(evaluation.hidden_check(copy, task, Path(res["folder"]))["passed"])
                elif res["status"] in ("error", "waiting", "stopped"):
                    row["valid"] = False
                row[label] = passed
                row["conditions"][label] = {k:res.get(k) for k in ("status", "seconds", "tokens", "models", "calls")}
            rows.append(row)
    result = summarize(rows)
    result["edit"] = digest([p.edit, p.revision, meaning])
    if any(r.get("combination") is False and r.get("baseline") for r in rows):
        result["decision"] = "reject"
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("proposal")
    parser.add_argument("--flow", required=True)
    parser.add_argument("--cases", type=Path)
    parser.add_argument("--run-trusted-checks", action="store_true", required=True)
    args = parser.parse_args()
    import json
    ws = workspace.load(Path.cwd())
    p = calibrate.find(ws, args.proposal)
    cases = json.loads(args.cases.read_text(encoding="utf-8")) if args.cases else []
    result = compare(ws, p, evaluation.load(ws.root / evaluation.FILE), args.flow, cases=cases)
    with approval.locked(ws):
        pending = calibrate.pending(ws)
        item = next(x for x in pending if x.id == p.id)
        if (item.revision, item.edit) != (p.revision, p.edit):
            raise Blocked("The proposal changed")
        save(calibrate.folder(ws) / ("trial-" + result["comparison"]+".json"), result)
        item.trial = {k:v for k, v in result.items() if k != "pairs"}
        calibrate.save_pending(ws, pending)
        print(json.dumps(item.trial, indent=2))


if __name__ == "__main__":
    main()
