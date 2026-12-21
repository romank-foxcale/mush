"""The flow eval (plans/flows.md): real tasks from a hub's history, replayed to compare flows.

Each task is a merged PR of a hub repo. The agent gets the task text at the PR's base commit; afterwards the
hidden checks (the tests the real PR added or changed) run on its result. The agent never sees them.

The set lives in the hub (`.mush/eval/flows/tasks.toml`), never in the mush repo. Each task runs in a copy of the
hub: the task's repo only, cloned from a local bare copy at the base commit, so a push can never reach the real
remote. The memory is the hub's memory as it was at the PR's merge date, so the agent cannot read the answer.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import time
import tomllib
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

from mush import config as cfg
from mush.workspace import git, git_out

FOLDER = Path(".mush/eval/flows")
FILE = FOLDER / "tasks.toml"
KINDS = ("feature", "bug", "review", "unclear")
BRANCH = "eval-base"
NO_MORE = "I have nothing to add. Use your best judgment and say what you assumed."
REFERENCE = "reference"  # no model: the hidden checks on the real PR's result, to prove each check can pass
COPY = ("AGENTS.md", "CLAUDE.md", "gates", "docs")


@dataclass
class Task:
    id: str
    kind: str
    repo: str
    base: str
    text: str
    merge: str = ""
    head: str = ""  # review: the PR head before the fix (the state the reviewers saw)
    hidden: list[str] = field(default_factory=list)
    check: str = ""
    setup: str = ""
    answers: list[str] = field(default_factory=list)  # unclear: what the person answers, in order
    findings: list[dict] = field(default_factory=list)  # review: {file, line, what} the real reviewers found
    title: str = ""
    body: str = ""


def load(path: Path) -> list[Task]:
    data = tomllib.loads(path.read_text(encoding="utf-8"))
    tasks, seen = [], set()
    for raw in data.get("task") or []:
        task = Task(**{k: v for k, v in raw.items() if k in Task.__dataclass_fields__})
        problems = check_task(task)
        if task.id in seen:
            problems.append("the id is used twice")
        if problems:
            raise ValueError(f"{path}: task {task.id or '?'}: " + "; ".join(problems))
        seen.add(task.id)
        tasks.append(task)
    return tasks


def check_task(task: Task) -> list[str]:
    problems = []
    if not task.id:
        problems.append("no id")
    if task.kind not in KINDS:
        problems.append(f"kind must be one of {', '.join(KINDS)}")
    if not task.repo or not task.base:
        problems.append("repo and base are needed")
    if task.kind == "review":
        if not task.head or not task.findings:
            problems.append("a review task needs head and findings")
    elif not task.hidden or not task.check or not task.merge:
        problems.append("a task needs merge, hidden and check")
    return problems


# --- the copy of the hub -------------------------------------------------------------------------------------

def memory_at(hub: Path, when: str, target: Path) -> bool:
    """The hub's memory/ folder as it was at `when` (git history of the hub). False: no history to use."""
    commit = git(hub, "rev-list", "-1", f"--before={when}", "HEAD", check=False).stdout.strip()
    if not commit:
        return False
    tracked = git(hub, "ls-tree", "-d", "--name-only", commit, "memory", check=False).stdout.strip()
    if not tracked:
        return False
    archive = subprocess.run(["git", "-C", str(hub), "archive", commit, "memory"], capture_output=True, check=True)
    subprocess.run(["tar", "-x", "-C", str(target)], input=archive.stdout, check=True)
    return True


def repos_block(name: str, origin: Path) -> str:
    return f"[repos]\n{name} = {{ url = {json.dumps(origin.as_posix())}, branch = \"{BRANCH}\" }}\n"


def config_text(hub_text: str, name: str, origin: Path) -> str:
    """The hub's mush.toml with only the task's repo, cloned from the local origin. Areas of other repos go."""
    data = tomllib.loads(hub_text)
    others = set(data.get("repos") or {}) - {name}
    areas = data.get("areas") or {}

    def gone(area: str, seen: frozenset = frozenset()) -> bool:
        """An area of another repo, or inside one (`in`), goes with that repo."""
        spec = areas.get(area) or {}
        if spec.get("repo") in others:
            return True
        parent = spec.get("in")
        return bool(parent) and parent not in seen and gone(parent, seen | {area})
    lines, out, skip, section = hub_text.splitlines(keepends=True), [], False, ""
    for line in lines:
        header = re.match(r"\s*\[\[?\s*([^\]]+?)\s*\]\]?", line)
        if header:
            section = header.group(1).strip()
            first, _, rest = section.partition(".")
            skip = first == "repos" or (first == "gates" and rest.split(".")[0].strip('"') in others)
            if first == "areas" and rest:
                skip = gone(rest.split(".")[0].strip('"'))
        elif section == "areas" and (key := re.match(r"\s*\"?([\w-]+)\"?\s*=", line)):
            if gone(key.group(1)):
                continue
        if not skip:
            out.append(line)
    return "".join(out).rstrip() + "\n\n" + repos_block(name, origin)


def prepare(hub: Path, task: Task, out: Path) -> Path:
    """A copy of the hub in out/hub with the task's repo at its base commit. Returns the hub copy."""
    clone = hub / ".mush" / "repos" / task.repo
    if not (clone / ".git").exists():
        raise ValueError(f"no clone of {task.repo} in {hub}")
    out.mkdir(parents=True, exist_ok=True)
    origin = out / "origin.git"
    if not origin.exists():
        git(out, "clone", "--quiet", "--bare", "--shared", str(clone), str(origin))
    for commit in {task.base, task.merge, task.head} - {""}:
        git(origin, "cat-file", "-e", f"{commit}^{{commit}}")
    git(origin, "branch", "--force", BRANCH, task.base)
    copy = out / "hub"
    if copy.exists():
        unlink_env(copy)
        try:
            shutil.rmtree(copy, onerror=_writable)
        except OSError:   # Windows still holds a file of a stopped run: leave it, use a new folder
            copy = out / f"hub-{time.strftime('%H%M%S')}"
    copy.mkdir()
    for name in COPY:
        source = hub / name
        if source.is_dir():
            shutil.copytree(source, copy / name)
        elif source.is_file():
            shutil.copy2(source, copy / name)
    when = git_out(origin, "show", "-s", "--format=%cI", task.merge or task.head)
    if not memory_at(hub, when, copy) and (hub / "memory").is_dir():
        (copy / "memory").mkdir()
    snapshot = copy / "gates" / task.repo / "src.tar"
    if snapshot.is_file():  # a gate image warmed from a repo snapshot: warm it from the base, not from today's code
        git(origin, "-c", "core.autocrlf=false", "archive", "-o", str(snapshot), task.base)
    link_env(hub, copy)
    text = config_text((hub / cfg.FILE).read_text(encoding="utf-8"), task.repo, origin)
    (copy / cfg.FILE).write_text(text, encoding="utf-8", newline="\n")
    git(copy, "init", "--quiet")
    from mush import workspace as ws

    actions: list[str] = []
    ws.clone_missing(ws.load(copy), actions)
    return copy


def link_env(hub: Path, copy: Path) -> None:
    """The hub's host environments (`.mush/env`, e.g. the Windows venv of a host gate), linked, not copied."""
    source = hub / ".mush" / "env"
    if not source.is_dir():
        return
    target = copy / ".mush" / "env"
    target.parent.mkdir(parents=True, exist_ok=True)
    if os.name == "nt":
        subprocess.run(["cmd", "/c", "mklink", "/J", str(target), str(source)], capture_output=True, check=True)
    else:
        target.symlink_to(source, target_is_directory=True)


def unlink_env(copy: Path) -> None:
    """Remove the link first, so that deleting the copy never deletes the hub's environments."""
    target = copy / ".mush" / "env"
    if target.is_symlink() or (os.name == "nt" and target.is_junction()):
        os.unlink(target) if target.is_symlink() else os.rmdir(target)


def _writable(func, path, _info) -> None:
    os.chmod(path, 0o700)
    func(path)


# --- one run -------------------------------------------------------------------------------------------------

class Person:
    """The person in an eval: yes to each confirm, the task's answers in order to each question."""

    def __init__(self, answers: list[str]):
        self.answers, self.asked, self.confirms = list(answers), [], 0

    def confirm(self, question: str) -> bool:
        self.confirms += 1
        return True

    def ask(self, question: str) -> str:
        self.asked.append(question)
        return self.answers[len(self.asked) - 1] if len(self.asked) <= len(self.answers) else NO_MORE


def seat(rt, person: Person) -> None:
    """Put the simulated person in the runtime, and in every runtime that mush builds from it (`rebind` builds a new
    one for the frozen workspace at the start of a run)."""
    rt.confirm, rt.ask, rt.terminal = person.confirm, person.ask, False
    if rt.rebind:
        inner = rt.rebind

        def rebind(frozen):
            new = inner(frozen)
            seat(new, person)
            return new
        rt.rebind = rebind


def run_one(copy: Path, task: Task, flow: str, say=print, runtime=None) -> dict:
    """Run the flow on the task in the hub copy. Returns the run's numbers and where its result is."""
    from mush import flows, workspace as ws

    space = ws.load(copy)
    rt = runtime(space) if runtime else flows.real_runtime(space, say=say)
    person = Person(task.answers)
    seat(rt, person)
    started = time.monotonic()
    if task.kind == "review":
        run = start_review(rt, space, task)
    else:
        run = flows.start(rt, flow, task.text, flows.Options(yes=True, areas=[]))
    from mush import tasklog

    numbers = tasklog.summarize(run.data, run.folder)
    folder = str((run.data.get("repos") or {}).get(task.repo) or run.data.get("folder") or "")
    return {"task": task.id, "kind": task.kind, "flow": "review" if task.kind == "review" else flow,
            "run": run.id, "status": run.data.get("status"), "reason": str(run.data.get("reason") or "")[:300],
            "seconds": round(time.monotonic() - started, 1), "calls": numbers["calls"],
            "tokens": numbers["tokens"], "gate_fails": numbers["gate_fails"],
            "asks": len(person.asked), "questions": person.asked, "confirms": person.confirms,
            "folder": folder, "run_folder": str(run.folder)}


def start_review(rt, space, task: Task):
    """The review flow on the PR as it was before the fix commit, from the local clone (no GitHub call)."""
    from mush import trails
    from mush.flows import engine

    clone = space.repos()[task.repo]
    target = trails.path(space, f"review-{task.id.lower()}", task.repo)
    if not (target / ".git").exists():
        target.parent.mkdir(parents=True, exist_ok=True)
        git(clone, "fetch", "--quiet", "origin", task.head)
        git(clone, "worktree", "add", "--quiet", "--detach", str(target), task.head)
    diff = git_out(clone, "diff", f"{task.base}...{task.head}")
    text = f"Title: {task.title or task.text}\nBase: {BRANCH}\n\n{task.body or task.text}"
    return engine.start(rt, "review", f"Review PR {task.id} of {task.repo}: {task.title or task.text}",
                        engine.Options(yes=True),
                        {"folder": str(target), "repos": {task.repo: str(target)}, "pr": text, "diff": diff,
                         "pr_head": task.head, "repo": task.repo, "pr_ref": f"{task.repo}#{task.id}",
                         "comments": "English"})


# --- the hidden checks ----------------------------------------------------------------------------------------

def hidden_check(copy: Path, task: Task, folder: Path, timeout: int = 1800) -> dict:
    """Put the hidden test files of the real PR into the result, then run the setup and the check on the host."""
    if not folder.is_dir():
        return {"passed": False, "output": f"no result folder {folder}"}
    origin = copy.parent / "origin.git"
    for name in task.hidden:
        target = folder / name
        target.parent.mkdir(parents=True, exist_ok=True)
        blob = subprocess.run(["git", "-C", str(origin), "show", f"{task.merge}:{name}"], capture_output=True)
        if blob.returncode != 0:
            return {"passed": False, "output": f"the hidden file {name} is not in {task.merge[:12]}"}
        target.write_bytes(blob.stdout)
    script = " && ".join(c for c in (task.setup, task.check) if c)
    try:
        done = subprocess.run([bash(), "-c", script], cwd=folder, capture_output=True, text=True,
                              encoding="utf-8", errors="replace", timeout=timeout)
    except subprocess.TimeoutExpired:
        return {"passed": False, "output": f"timed out after {timeout} s"}
    output = (done.stdout + done.stderr)[-3000:]
    return {"passed": done.returncode == 0, "output": output}


def bash() -> str:
    """Git's bash on Windows (the `bash` on PATH there may be the WSL launcher), else the one on PATH."""
    if os.name == "nt" and (found := shutil.which("git")):
        for parent in Path(found).resolve().parents[:3]:
            candidate = parent / "bin" / "bash.exe"
            if candidate.is_file():
                return str(candidate)
    return shutil.which("bash") or "bash"


def reference(copy: Path, task: Task) -> dict:
    """The hidden checks on the merge commit itself. Each must pass, or the task's check is broken."""
    folder = copy.parent / "reference"
    if not folder.exists():
        git(copy.parent / "origin.git", "worktree", "add", "--quiet", "--detach", str(folder), task.merge)
    started = time.monotonic()
    result = hidden_check(copy, task, folder)
    return {"task": task.id, "kind": task.kind, "flow": REFERENCE, "status": "done",
            "seconds": round(time.monotonic() - started, 1), **result}


def review_score(task: Task, run_folder: Path, near: int = 15) -> dict:
    """How many of the real findings the review drafted: the same file, a line within `near`. Model-free, so a
    finding put in other words still counts; a person reads review.md for the false findings."""
    text = ""
    for name in ("review.md", "comments.md"):
        path = run_folder / name
        if path.is_file():
            text += path.read_text(encoding="utf-8") + "\n"
    caught = []
    for finding in task.findings:
        file = str(finding.get("file", ""))
        line = int(finding.get("line", 0) or 0)
        hit = False
        for match in re.finditer(re.escape(Path(file).name) + r"[^\n]{0,40}?:(\d+)", text):
            if not line or abs(int(match.group(1)) - line) <= near:
                hit = True
                break
        if not hit and file and not line:
            hit = Path(file).name in text
        caught.append(hit)
    return {"caught": sum(caught), "of": len(caught), "drafted": len(re.findall(r"(?m)^#{2,4} |^- \*\*", text))}


# --- the whole set ---------------------------------------------------------------------------------------------

def partial(hub: Path, label: str) -> Path:
    """The results of a set as they come, one line each: a stopped set goes on from here (`--label` again)."""
    return hub / FOLDER / "results" / f"{label or 'run'}.partial.jsonl"


def load_partial(path: Path) -> list[dict]:
    if not path.is_file():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def run_set(hub: Path, tasks: list[Task], flows: list[str], out: Path, say=print, runtime=None,
            sink: Path | None = None) -> list[dict]:
    """Each task with each flow. With `sink`, each result is saved when it ends, and a task already in it is skipped
    (an error is run again)."""
    earlier = [r for r in load_partial(sink) if r.get("status") != "error"] if sink else []
    done = {(r.get("task"), r.get("flow")) for r in earlier}
    results = list(earlier)
    for flow in flows:
        for task in tasks:
            if task.kind == "review" and (flow != flows[0] or flow == REFERENCE):
                continue  # a review task runs the review flow once, whatever the work flows are
            if (task.id, "review" if task.kind == "review" else flow) in done:
                say(f"{task.id} with {flow}: already done in {sink.name}")
                continue
            place = out / f"{task.id}-{flow}"
            say(f"{task.id} ({task.kind}) with {flow}: preparing")
            try:
                copy = prepare(hub, task, place)
                if flow == REFERENCE:
                    result = reference(copy, task)
                else:
                    result = run_one(copy, task, flow, say=say, runtime=runtime)
                    if task.kind == "review":
                        result.update(review_score(task, Path(result["run_folder"])))
                    else:
                        result.update(hidden_check(copy, task, Path(result["folder"])))
            except Exception as error:  # one broken task must not stop the set
                result = {"task": task.id, "kind": task.kind, "flow": flow, "status": "error",
                          "reason": f"{type(error).__name__}: {error}"[:300]}
            say(f"{task.id} with {flow}: {line(result)}")
            results.append(result)
            if sink:
                sink.parent.mkdir(parents=True, exist_ok=True)
                with sink.open("a", encoding="utf-8", newline="\n") as file:
                    file.write(json.dumps({k: v for k, v in result.items() if k != "output"}, ensure_ascii=False) + "\n")
    return results


def line(result: dict) -> str:
    tokens = result.get("tokens") or {}
    total = sum(int(v or 0) for v in tokens.values())
    if result.get("kind") == "review":
        check = f"caught {result.get('caught', 0)}/{result.get('of', 0)}"
    else:
        check = "hidden pass" if result.get("passed") else "hidden FAIL"
    return (f"{result.get('status')}, {check}, {result.get('seconds', 0)} s, {result.get('calls', 0)} calls, "
            f"{total:,} tokens, {result.get('asks', 0)} asks")


def save(hub: Path, results: list[dict], label: str = "") -> Path:
    folder = hub / FOLDER / "results"
    folder.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    path = folder / f"{stamp}{'-' + label if label else ''}.jsonl"
    with path.open("w", encoding="utf-8", newline="\n") as file:
        for result in results:
            file.write(json.dumps({k: v for k, v in result.items() if k != "output"}, ensure_ascii=False) + "\n")
    return path


def table(results: list[dict]) -> list[str]:
    """One row per flow: done, hidden checks passed, review findings caught, average time, tokens and asks."""
    rows = ["| Flow | Done | Hidden pass | Review caught | Avg s | Avg calls | Avg tokens | Asks |",
            "|---|---|---|---|---|---|---|---|"]
    for flow in dict.fromkeys(r.get("flow") for r in results):
        group = [r for r in results if r.get("flow") == flow]
        work = [r for r in group if r.get("kind") != "review"]
        reviews = [r for r in group if r.get("kind") == "review"]
        n = len(group) or 1
        tokens = sum(sum(int(v or 0) for v in (r.get("tokens") or {}).values()) for r in group)
        rows.append(f"| {flow} | {sum(r.get('status') == 'done' for r in group)}/{len(group)} "
                    f"| {sum(bool(r.get('passed')) for r in work)}/{len(work)} "
                    f"| {sum(r.get('caught', 0) for r in reviews)}/{sum(r.get('of', 0) for r in reviews)} "
                    f"| {sum(r.get('seconds', 0) for r in group) / n:.0f} "
                    f"| {sum(r.get('calls', 0) for r in group) / n:.1f} | {tokens / n:,.0f} "
                    f"| {sum(r.get('asks', 0) for r in group)} |")
    return rows
