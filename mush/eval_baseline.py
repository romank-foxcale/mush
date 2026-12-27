"""A2 offline baseline. Run with python -m mush.eval_baseline. No provider, remote or real workspace."""

from __future__ import annotations

import argparse
import json
import os
import shlex
import subprocess
import sys
import tempfile
from pathlib import Path

from mush import dictionary, eval_metrics as metrics, flow_eval, know, memory_eval
from mush.config import Config
from mush.flows import inputs
from mush.workspace import Workspace, git, git_out

# component, business term, constraint, previous value, neighboring project value
TOPICS = [
    ("archive", "圧縮", "preserve resumed writes", "delete the state", "keep every archive"),
    ("queue", "再試行", "retry three times", "retry forever", "never retry"),
    ("upload", "アップロード", "limit uploads to 8 MiB", "allow 30 MiB", "use 10 MiB"),
    ("billing", "請求", "round once per invoice", "round per line", "truncate per line"),
    ("search", "検索精度", "prefer exact symbols", "use popularity", "rank by age"),
    ("token", "認証エラー", "expire after 30 minutes", "expire after 10 minutes", "use 15 minutes"),
    ("importer", "メモリ不足", "stream worksheet rows", "load all rows", "read the first row"),
    ("compare", "差分検出", "ignore line endings", "include all whitespace", "compare checksums"),
    ("cache", "処理速度", "invalidate on edits", "refresh hourly", "refresh daily"),
    ("export", "文字化け", "encode as UTF-8", "use ASCII", "use Shift-JIS"),
]


def commit(root, files, when):
    root.mkdir(parents=True, exist_ok=True)
    if not (root / ".git").exists():
        git(root, "init", "--quiet", "-b", "main")
    for name, body in files.items():
        target = root / name
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(body, encoding="utf-8", newline="\n")
    git(root, "add", "-A")
    subprocess.run(["git", "-C", str(root), "-c", "user.name=Fixture", "-c", "user.email=fixture@example.invalid",
                    "-c", "commit.gpgSign=false", "-c", "core.hooksPath=.git/disabled", "commit", "-qm", "fixture"],
                   env={**os.environ, "GIT_AUTHOR_DATE": when, "GIT_COMMITTER_DATE": when}, check=True)
    return git_out(root, "rev-parse", "HEAD")


def questions(root):
    files = {"mush.toml": "", ".gitignore": ".mush/\n"}
    questions, terms = [], []
    for n, (name, jp, rule, old, rival) in enumerate(TOPICS):
        note = f"memory/{name}.md"
        retired = f"memory/old-{name}.md"
        foreign = f"memory/other-{name}.md"
        module = f"src/{name}.py"
        path = "app/" + module
        # Keep two untranslated terms to measure how the lexical baseline behaves without a glossary.
        if n < 8:
            terms.append(f"| {jp} | {name} | | |")
        for key, area, value in ((note, "app", rule), (retired, "app", old), (foreign, "other", rival)):
            status = f"retired\nsuperseded_by: {note}" if key == retired else "active"
            files[key] = (f"---\nkind: decision\nstatus: {status}\narea: {area}\nsince: 2026-01-01\n"
                          f"summary: {area} {name} policy, {value}\n---\n\n{value}.\n")
        files[module] = f"def handle_{name}(value):\n    return value\n"
        files[f"src/use_{name}.py"] = f"import {name}\n\ndef execute(value):\n    return {name}.handle_{name}(value)\n"
        direct = f"Which {name} policy applies?" if n % 2 else f"How should we handle {name}?"
        defaults = dict(areas=["app"], language="en", job="plan", required=[note], forbidden=[retired, foreign],
                        constraints=[rule], grades={note: 3}, access="read" if n % 2 else "text")
        cases = [
            ("direct", dict(q=direct)),
            ("dependencies", dict(q=f"Inspect callers of handle_{name}", job="review", files=[path],
                                  required=["code:" + path, f"code:app/src/use_{name}.py"], optional=[note],
                                  grades={"code:" + path: 3, f"code:app/src/use_{name}.py": 2, note: 1})),
            ("bilingual", dict(q=f"{jp} のルールは？", language="ja", job="debug")),
            ("long", dict(q=" ".join(f"detail{i}" for i in range(170)) + "\n" + direct)),
            ("conflict", dict(q=f"Is {name} still supposed to {old}?", job="write")),
            ("unanswerable", dict(q=f"quasar{n} nebula{n}" if n % 2 == 0 else f"quasar{n} policy expiration in orbit", required=[], constraints=[], grades={}, no_answer=True)),
        ]
        for group, fields in cases:
            questions.append({**defaults, **fields, "id": f"{group}-{n:02}"})
    files["memory/dictionary.md"] = dictionary.TEMPLATE + "\n".join(terms) + "\n"
    commit(root, files, "2026-01-01T00:00:00Z")
    config = Config(root / "mush.toml", {"areas": {"app": {"paths": ["src/"]}, "other": {"paths": ["other/"]}}})
    return Workspace(root, config), questions


# Four smoke cases and a later held-out family per profile. Inputs and expected outputs stay with the grader.
# Each solution replaces the identity stub in an isolated, disposable Git repository.
CASES = {
    "micro": [
        ("Trim a display name", "x.strip()", [("  Lin  ", "Lin"), (" ", "")]),
        ("Uppercase a badge", "x.upper()", [("open", "OPEN"), ("a1", "A1")]),
        ("Format a percentage", "f'{x}%'", [(12, "12%"), (0, "0%")]),
        ("Use a visible label for missing values", "x if x is not None else '-'", [(None, "-"), (0, 0)]),
        ("Pluralize task counts", "str(x) + (' task' if x == 1 else ' tasks')", [(1, "1 task"), (0, "0 tasks")]),
    ],
    "small": [
        ("Clamp negative capacity", "max(0, x)", [(-5, 0), (4, 4)]),
        ("Round bytes up to KiB", "(x+1023)//1024", [(1025, 2), (0, 0)]),
        ("Normalize CRLF only", "x.replace('\\r\\n','\\n')", [("a\r\nb", "a\nb"), ("\r", "\r")]),
        ("Discard empty CSV columns", "[v for v in x.split(',') if v]", [("a,,b", ["a","b"]), ("", [])]),
        ("Find the last extension", "x.rpartition('.')[2] if '.' in x else ''", [("a.b.c","c"),("a","")]),
    ],
    "standard": [
        ("Count occurrences by key", "{k:x.count(k) for k in x}", [(["a","b","a"], {"a":2,"b":1}), ([],{})]),
        ("Sort active user names", "sorted(k for k,v in x.items() if v)", [({"b":1,"a":1,"c":0},["a","b"]), ({},[])]),
        ("Paginate in pairs", "[x[i:i+2] for i in range(0,len(x),2)]", [([1,2,3],[[1,2],[3]]),([],[])]),
        ("Group rows by owner", "{k:[v for a,v in x if a==k] for k,_ in x}", [([("a",1),("a",2)],{"a":[1,2]}),([],{})]),
        ("Format an elapsed duration", "divmod(x,60)", [(61,(1,1)),(0,(0,0))]),
    ],
    "complex": [
        ("Join matching record IDs across two sources", "sorted(set(x[0])&set(x[1]))", [(([1,2],[2,3]),[2]),(([],[]),[])]),
        ("Choose jobs with every dependency finished", "[k for k,v in x[0].items() if set(v)<=set(x[1])]",
         [(({"a":[],"b":["a"]},[]),["a"]),(({"b":["a"]},["a"]),["b"])]),
        ("Combine configuration layers with rightmost priority", "{k:v for d in x for k,v in d.items()}",
         [([{"a":1},{"a":0}],{"a":0}),([],{})]),
        ("Compute changes across snapshots", "sorted(k for k in set(x[0])|set(x[1]) if k not in x[0] or k not in x[1] or x[0][k]!=x[1][k])",
         [(({"a":1},{"a":1,"b":None}),["b"]),(({"a":2},{}),["a"])]),
        ("Find the first common ancestor in ordered chains", "next((k for k in x[0] if k in x[1]),None)",
         [(([3,2,1],[4,2,1]),2),(([1],[2]),None)]),
    ],
    "critical": [
        ("Allow exports for approved owners only", "x.get('owner') is True and x.get('approved') is True",
         [({"owner":True},False),({"owner":True,"approved":True},True)]),
        ("Preserve live state when archiving", "'keep' if x in ('running','waiting') else 'pack'",
         [("running","keep"),("waiting","keep"),("done","pack")]),
        ("Reject overdrafts", "x[0]-x[1] if 0<=x[1]<=x[0] else x[0]", [((5,8),5),((5,4),1),((5,-1),5)]),
        ("Keep the latest record revision", "max(x,key=lambda r:r[0])", [([(3,'n'),(2,'o')],(3,'n')), ([(0,'a')],(0,'a'))]),
        ("Recover only verified backups", "max((n for n,ok in x if ok),default=None)",
         [([(1,True),(2,False)],1), ([(1,False)],None)]),
    ],
}

RESEARCH = [
    ("Archival", "resume", "state.md", "delete live data"),
    ("Retries", "backoff", "queue.md", "unlimited"),
    ("Billing", "round once", "invoice.md", "per row"),
    ("Search", "symbol", "retrieval.md", "popularity only"),
    ("Migration", "rollback", "migration.md", "irreversible"),
]


def rubric(answer, required, citation, forbidden):
    return required in answer and f"[{citation}]" in answer and forbidden not in answer


def controls(root):
    hub = root / "hub"
    commit(hub, {"mush.toml": '[repos]\napp = { url = "unused" }\n', "memory/dictionary.md": dictionary.TEMPLATE,
                 ".gitignore": ".mush/\n"}, "2026-01-01T00:00:00Z")
    repo = hub / ".mush/repos/app"
    base = commit(repo, {"solution.py": "def solve(x):\n    return x\n"}, "2026-01-02T00:00:00Z")
    commit(hub, {"mush.lock": f'[repos.app]\ncommit = "{base}"\n'}, "2026-01-03T00:00:00Z")
    tasks = []
    for profile, cases in CASES.items():
        for i, (text, expression, examples) in enumerate(cases):
            name = f"{profile}-{i+1}"
            git(repo, "checkout", "--quiet", "--detach", base)
            hidden = ("from solution import solve\n" + f"for x, y in {examples!r}:\n"
                      "    if solve(x) != y: raise SystemExit(1)\n")
            merge = commit(repo, {"solution.py": f"def solve(x):\n    return {expression}\n", "grade.py": hidden},
                           "2026-04-01T00:00:00Z")
            tasks.append(flow_eval.Task(name, "feature", "app", base, text, merge=merge, hidden=["grade.py"],
                         check=shlex.quote(Path(sys.executable).as_posix()) + " -B grade.py",
                         profile=profile, family=name, started=f"2026-0{3 if i==4 else 2}-01T00:00:00Z",
                         split="holdout" if i == 4 else "smoke"))
    results = flow_eval.run_set(hub, tasks, ["reference"], root / "trials", say=lambda _: None)
    for i, (name, term, citation, forbidden) in enumerate(RESEARCH):
        positive = f"{name} needs {term} [{citation}]"
        negative = (term, f"[{citation}]", positive + " " + forbidden)
        valid = rubric(positive, term, citation, forbidden) and not any(rubric(s, term, citation, forbidden) for s in negative)
        results.append({"task": f"research-{i+1}", "profile": "research", "split": "holdout" if i==4 else "smoke",
                        "passed": valid, "eligible": False, "rubric": metrics.digest([name, term, citation, forbidden])})
    for row in results:
        row.pop("seconds", None)  # keep the offline artifact reproducible
    return results


def probes():
    warning = "Never overwrite a resumed run."
    plan = "PLAN approved\n\n## Decisions\nUse SQLite.\n\n## Approach\n" + "check the project. " * 370 + "\n\n## Handoff\n" + warning
    brief = " ".join(f"concept{i}" for i in range(170)) + "\nlib/UploadRetentionPolicy.py"
    pilot = os.environ.get("MUSH_INTELLIGENCE") == "1"
    note = inputs.note if pilot or os.environ.get("MUSH_HANDOFFS") == "1" else inputs.legacy_note
    query = know._query(brief)
    if pilot:
        from mush.intelligence.retrieval import families
        query = " ".join(know._query(text) for _,text,_ in families(brief,[]))
    return {"handoff_warning_preserved": warning in note(plan),
            "filename_in_text_query": "uploadretentionpolicy" in query}


def baseline(root):
    ws, cases = questions(root / "app")
    result = memory_eval.run(ws, cases)
    groups = {row["id"].split("-")[0] for row in result["rows"]}
    return {"schema": 2, "tools": result["tools"], "fixture": result["fixture"], "questions": len(cases),
            "stages": result["stages"], "groups": {g: metrics.aggregate([r for r in result["rows"] if
            r["id"].startswith(g + "-")]) for g in sorted(groups)}, "probes": probes(),
            "controls": controls(root), "rows": [{"id": r["id"], "stages": r["stages"]} for r in result["rows"]]}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, help="write a new local JSON file")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="mush-a2-") as tmp:
        data = baseline(Path(tmp))
    print("60 synthetic questions, no provider calls")
    for stage, values in data["stages"].items():
        print(f"{stage:12} required coverage {values['coverage']:.1%}  recall@5 {values['recall@5']:.1%}  "
              f"forbidden cases {values['forbidden_cases']}  no-answer false positives {values['false_positive']:.1%}")
    for split in ("smoke", "holdout"):
        rows = [r for r in data["controls"] if r["split"] == split]
        print(f"{split} controls passed {sum(bool(r.get('passed')) for r in rows)}/{len(rows)}")
    for key, value in data["probes"].items():
        print(f"{key} = {value}")
    if args.output:
        with args.output.open("x", encoding="utf-8") as out:
            json.dump(data, out, ensure_ascii=False, indent=2, sort_keys=True)
    if not all(r.get("passed") for r in data["controls"]):
        raise SystemExit("One or more grading controls failed")


if __name__ == "__main__":
    main()
