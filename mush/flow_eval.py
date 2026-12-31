"""The flow eval (plans/flows.md): real tasks from a hub's history, replayed to compare flows.

Each task is a merged PR of a hub repo. The agent gets the task text at the PR's base commit; afterwards the
hidden checks (the tests the real PR added or changed) run on its result. The agent never sees them.

The set lives in the hub (`.mush/eval/flows/tasks.toml`), never in the mush repo. Each task runs in a copy of the
hub: the task's repo only, cloned from a local bare copy at the base commit, so a push can never reach the real
remote. Workspace inputs are frozen before task start. Hidden checks are materialized only by the grader.
"""

from __future__ import annotations

import json
import os
import re
import shutil
import tempfile
import subprocess
import time
import tomllib
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path

from mush import config as cfg
from mush import eval_metrics as metrics, eval_replay as replay
from mush.workspace import git

FOLDER = Path(".mush/eval/flows")
FILE = FOLDER / "tasks.toml"
KINDS = ("feature", "bug", "review", "unclear")
BRANCH = "eval-base"
NO_MORE = "I have nothing to add. Use your best judgment and say what you assumed."
PLAIN = "plain"  # one agent with only the task text: no rules, no gate, no review. A flow must beat it to be worth its cost
PLAIN_END = ("\n\nWork in the current directory and finish the task. You may edit files and run commands. The network is closed. "
             "If you cannot go on without an answer, ask your questions and change nothing.")
REFERENCE = "reference"  # no model: the hidden checks on the real PR's result, to prove each check can pass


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
    started: str = ""
    family: str = ""
    profile: str = ""
    split: str = "smoke"


def load(path: Path) -> list[Task]:
    data = tomllib.loads(path.read_text(encoding="utf-8"))
    tasks, seen = [], set()
    for raw in data.get("task") or []:
        try:
            task = Task(**{k: v for k, v in raw.items() if k in Task.__dataclass_fields__})
        except TypeError as error:
            raise ValueError("missing required task fields") from error
        problems = check_task(task)
        if task.id in seen:
            problems.append("the id is used twice")
        if problems:
            raise ValueError(f"{path}: task {task.id or '?'}: " + "; ".join(problems))
        seen.add(task.id)
        tasks.append(task)
    validate_split(tasks)
    return tasks


def validate_split(tasks):
    seen = {}
    for task in tasks:
        for key in (("family", task.family), ("solution", task.repo, task.head or task.merge),
                    ("text", " ".join(task.text.casefold().split()))):
            if key[-1] and seen.setdefault(key, task.split) != task.split:
                raise ValueError("related tasks must stay in one split")
    train = [replay.parse_time(t.started) for t in tasks if t.started and t.split == "smoke"]
    holdout = [t for t in tasks if t.split == "holdout"]
    if holdout and any(not t.started or not t.family for t in tasks):
        raise ValueError("time and family are required for a holdout split")
    if train and holdout and max(train) >= min(replay.parse_time(t.started) for t in holdout):
        raise ValueError("holdout must be later than the smoke set")


def check_task(task: Task) -> list[str]:
    problems = []
    if not all(isinstance(x, str) for x in (task.id, task.repo, task.base, task.merge, task.head, task.text, task.family)):
        raise ValueError("task identifiers and revisions must be strings")
    if not isinstance(task.hidden, list) or not all(isinstance(path, str) for path in task.hidden):
        raise ValueError("hidden must be a list of relative files")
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
    if task.profile and task.profile not in metrics.PROFILES:
        problems.append("unknown profile")
    if task.split not in ("smoke", "holdout"):
        problems.append("invalid split")
    if task.started:
        replay.parse_time(task.started)
    if task.kind == "review" and not all(isinstance(f, dict) and f.get("file") for f in task.findings):
        problems.append("each review finding needs a file")
    if not all(re.fullmatch(r"[a-zA-Z0-9_][a-zA-Z0-9_.-]*", x) for x in (task.id, task.repo)):
        problems.append("invalid task or repository name")
    if any(not replay.safe_file(name) for name in task.hidden):
        problems.append("hidden files must be relative paths")
    return problems


# --- the copy of the hub -------------------------------------------------------------------------------------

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
    """The controller keeps the source path. No remote or alternate points the sandbox back to it."""
    from mush import workspace as ws
    problems = check_task(task)
    if problems:
        raise ValueError("; ".join(problems))
    task._source = hub / ".mush" / "repos" / task.repo
    snapshot = replay.cutoff(hub, task)
    out = replay.trial_folder(out)
    origin = out / "origin.git"
    replay.isolated_origin(task._source, origin, snapshot["base"], BRANCH)
    copy = out / "hub"
    copy.mkdir()
    replay.frozen_hub(hub, snapshot, copy)
    gate = copy / "gates" / task.repo / "src.tar"
    if gate.parent.exists() or (not task.started and (hub / "gates" / task.repo / "src.tar").is_file()):
        gate.parent.mkdir(parents=True, exist_ok=True)
        git(origin, "-c", "core.autocrlf=false", "archive", "-o", str(gate), snapshot["base"])
    text = config_text((copy / cfg.FILE).read_text(encoding="utf-8-sig"), task.repo, origin)
    (copy / cfg.FILE).write_text(text, encoding="utf-8", newline="\n")
    git(copy, "init", "--quiet")
    space = replay.workspace(copy)
    if space.repos() != {task.repo: copy / ".mush/repos" / task.repo} or space.config.data["repos"][task.repo]["url"] != origin.as_posix():
        raise ValueError("unisolated replay configuration")
    ws.clone_missing(space, [])
    if task.merge and not git(origin, "cat-file", "-e", task.merge + "^{commit}", check=False).returncode:
        raise ValueError("solution reachable from replay origin")
    if (copy / "mush.lock").is_file():
        from mush.gates import lock
        pinned = lock.load(space).get("repos", {}).get(task.repo, {}).get("commit")
        if pinned != snapshot["base"]:
            snapshot["exclusions"].append("unverified_dependency_lock")
    task._snapshot = snapshot
    return copy


# --- one run -------------------------------------------------------------------------------------------------

class Person:
    """The person in an eval: yes to each confirm, the task's answers in order to each question."""

    def __init__(self, answers: list[str]):
        self.answers, self.asked, self.confirms = list(answers), [], 0

    def confirm(self, question: str) -> bool:
        self.confirms += 1
        return True

    def ask(self, question: str) -> str:
        if question.startswith("Is this the goal?"):   # the answers of the task are for the questions of the agent
            self.confirms += 1
            return "yes"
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


def plain_writer(config: cfg.Config) -> str:
    """The model that `do` would take: the writer's own, else the first of the ranking that can write."""
    from mush import pick
    able = [n for n in dict.fromkeys([*pick.order(config, "write"), *config.data.get("models", {})])
            if config.models.get(n, {}).get("cli") in cfg.WRITING_CLIS]
    if not able:
        raise ValueError("no model can write: add a claude or codex model")
    setting = config.model_of("writer")
    if isinstance(setting, str) and setting in able:
        return setting
    return next((n for n in able if pick.blocked(config, n, "write") is None), able[0])


def run_plain(copy: Path, task: Task, say=print, runtime=None) -> dict:
    """The task with one plain agent, in the same container as the writer of a flow (with the tools of the gate)."""
    from mush import agents, flows, trails
    space = replay.workspace(copy)
    rt = runtime(space) if runtime else flows.real_runtime(space, say=say)
    started = time.monotonic()
    folder = Path(trails.open_trail(space, f"plain-{task.id.lower()}")[task.repo])
    writer = plain_writer(space.config)
    tools = rt.tools(folder, [task.repo]) if rt.tools else None
    seconds, cap = cfg.LIMITS["write"]
    prompt, tokens, asked = task.text + PLAIN_END, {}, []
    for answer in [*task.answers[:2], None]:   # a person would answer a question: the next answer, then the work
        reply = rt.call(writer, agents.Request(prompt, folder, agents.Access.WRITE, timeout=seconds, idle=cfg.IDLE, tool_cap=cap,
                                               agent_limits=True, image=tools[1] if tools else None, bare=True))
        for key, value in (asdict(reply.tokens) if reply.tokens else {}).items():
            tokens[key] = tokens.get(key, 0) + int(value or 0)
        if not reply.ok or answer is None or agents.diff(folder).strip():
            break
        asked.append(reply.text)
        prompt = f"{task.text}\n\nYou asked:\n\n{reply.text}\n\nThe answer: {answer}{PLAIN_END}"
    return {"task": task.id, "kind": task.kind, "flow": PLAIN, "status": "done" if reply.ok else "failed", "reason": reply.error[:300],
            "seconds": round(time.monotonic() - started, 1), "calls": len(asked) + 1,
            "models": [metrics.digest(space.config.models.get(writer, {}))], "tokens": tokens, "gate_fails": 0,
            "asks": len(asked), "questions": asked, "confirms": 0, "folder": str(folder)}


def run_one(copy: Path, task: Task, flow: str, say=print, runtime=None) -> dict:
    """Run the flow on the task in the hub copy. Returns the run's numbers and where its result is."""
    from mush import flows

    if flow == PLAIN:
        return run_plain(copy, task, say, runtime)
    space = replay.workspace(copy)
    rt = runtime(space) if runtime else flows.real_runtime(space, say=say)
    person = Person(task.answers)
    seat(rt, person)
    started = time.monotonic()
    if task.kind == "review":
        run = start_review(rt, space, task)
    else:
        run = flows.start(rt, flow, task.text, flows.Options(yes=flow != "do", areas=[]))
    from mush import tasklog

    numbers = tasklog.summarize(run.data, run.folder)
    folder = str((run.data.get("repos") or {}).get(task.repo) or run.data.get("folder") or "")
    return {"task": task.id, "kind": task.kind, "flow": "review" if task.kind == "review" else flow,
            "run": run.id, "status": run.data.get("status"), "reason": str(run.data.get("reason") or "")[:300],
            "seconds": round(time.monotonic() - started, 1), "calls": numbers["calls"],
            "models": sorted({metrics.digest(space.config.models.get(c.get("agent"), {})) for c in run.data["calls"]}),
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
        git(clone, "worktree", "add", "--quiet", "--detach", str(target), task.base)
    diff = replay.apply_review(task, target)
    text = f"Title: {task.title or task.text}\nBase: {BRANCH}\n\n{task.body or task.text}"
    return engine.start(rt, "review", f"Review PR {task.id} of {task.repo}: {task.title or task.text}",
                        engine.Options(yes=True),
                        {"folder": str(target), "repos": {task.repo: str(target)}, "pr": text, "diff": diff,
                         "pr_head": task.head, "repo": task.repo, "pr_ref": f"{task.repo}#{task.id}",
                         "comments": "English"})


# --- the hidden checks ----------------------------------------------------------------------------------------

def hidden_check(copy: Path, task: Task, folder: Path, timeout: int = 1800) -> dict:
    """Run the trusted host check on a disposable copy. Never change the agent workspace."""
    if folder == Path(".") or not folder.is_dir():
        return {"passed": False, "output": f"no result folder {folder}"}
    with tempfile.TemporaryDirectory(prefix="mush-grade-") as temp:
        scratch = Path(temp) / "candidate"
        shutil.copytree(folder, scratch, ignore=shutil.ignore_patterns(".git", ".mush", ".mush-context"), symlinks=True)
        return _grade(task, scratch, timeout)


def _grade(task, folder, timeout):
    origin = task._source
    for name in task.hidden:
        target = folder / name
        if not replay.safe_file(name) or not target.resolve().is_relative_to(folder.resolve()) or target.is_symlink():
            raise ValueError("invalid hidden file destination")
        target.parent.mkdir(parents=True, exist_ok=True)
        blob = subprocess.run(["git", "-C", str(origin), "show", f"{task.merge}:{name}"], capture_output=True)
        if blob.returncode != 0:
            return {"passed": False, "output": f"the hidden file {name} is not in {task.merge[:12]}"}
        target.write_bytes(blob.stdout)
    # Distinguish a broken setup from a genuine failing assertion. Keep shell variables in scope.
    script = (f"{{ {task.setup}\n}} || exit 125\n" if task.setup else "") + task.check
    try:
        done = subprocess.run([bash(), "-c", script], cwd=folder, capture_output=True, text=True,
                              encoding="utf-8", errors="replace", timeout=timeout)
    except subprocess.TimeoutExpired:
        return {"passed": False, "output": f"timed out after {timeout} s"}
    output = (done.stdout + done.stderr)[-3000:]
    return {"passed": done.returncode == 0, "output": output, "exit": done.returncode}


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
    started = time.monotonic()
    with tempfile.TemporaryDirectory(prefix="mush-reference-") as temp:
        folder = Path(temp)
        replay.archive(task._source, replay.resolve(task._source, task.merge), folder)
        result = _grade(task, folder, 1800)
    base = hidden_check(copy, task, copy / ".mush/repos" / task.repo)
    valid = result["passed"] and base.get("exit") == 1
    return {"task": task.id, "kind": task.kind, "flow": REFERENCE, "status": "done",
            "seconds": round(time.monotonic() - started, 1), "base_failed": base.get("exit") == 1,
            "reference_passed": result["passed"], "passed": valid}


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
        pattern = r"(?<![\w.-])" + re.escape(file) + r"(?![\w./-])"
        for match in re.finditer(pattern + r"[^\n:]{0,40}?:(\d+)", text):
            if not line or abs(int(match.group(1)) - line) <= near:
                hit = True
                break
        if not hit and file and not line:
            hit = bool(re.search(pattern, text))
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


def trials(tasks, flows, repeats=1):
    """Adjacent pairs, with execution order reversed on successive tasks and repetitions."""
    if repeats < 1 or not flows:
        raise ValueError("at least one flow and one trial are required")
    for index, task in enumerate(tasks):
        choices = list(dict.fromkeys(flows))
        if task.kind == "review":
            choices = ["review"] if any(f not in (REFERENCE, PLAIN) for f in flows) else []
        for trial in range(1, repeats + 1):
            order = choices[::-1] if (index + trial - 1) % 2 else choices
            for place, flow in enumerate(order, 1):
                yield task, flow, trial, place


def _record(result):
    """The persistent score contains neither the conversation nor raw tool output or host paths."""
    allowed = ("schema", "task", "kind", "flow", "trial", "order", "pair", "profile", "split", "tools",
               "base", "hub_revision", "cutoff", "model_settings", "models", "status", "passed", "caught",
               "of", "drafted", "calls", "tokens", "gate_fails", "asks", "confirms", "seconds", "base_failed",
               "reference_passed", "partial", "exclusions", "eligible", "error_type", "estimate_usd")
    return {key: result[key] for key in allowed if key in result}


def run_set(hub: Path, tasks: list[Task], flows: list[str], out: Path, say=print, runtime=None,
            sink: Path | None = None, repeats: int = 1, estimate_usd: float | None = None) -> list[dict]:
    """Pair only identical frozen inputs. A stale partial file cannot complete a different experiment."""
    validate_split(tasks)
    earlier = {(r.get("pair"), r.get("flow")): r for r in load_partial(sink) if r.get("status") != "error"} if sink else {}
    results = []
    versions = metrics.tools()
    for task, flow, trial, order in trials(tasks, flows, repeats):
        result = {"schema": 2, "task": task.id, "kind": task.kind, "flow": flow, "profile": task.profile,
                  "trial": trial, "order": order, "split": task.split, "tools": versions,
                  "estimate_usd": 0 if flow == REFERENCE else estimate_usd}
        try:
            if check_task(task) or not re.fullmatch(r"[\w.-]+", flow):
                raise ValueError("invalid task or flow")
            snapshot = replay.cutoff(hub, task)
            pair = metrics.digest([asdict(task), snapshot, trial, flows, versions])
            if (pair, flow) in earlier:
                say(f"{task.id} with {flow}: already done in {sink.name}")
                results.append(earlier[pair, flow])
                continue
            result.update(pair=pair, **snapshot)
            say(f"{task.id} ({task.kind}) with {flow}, trial {trial}: preparing")
            copy = prepare(hub, task, out / f"{task.id}-{flow}-{trial}")
            if snapshot["hub_revision"] != task._snapshot["hub_revision"]:
                raise ValueError("hub snapshot changed during preparation")
            result.update(task._snapshot)
            models = replay.workspace(copy).config.models
            result["model_settings"] = metrics.digest(models)
            exclusions = result["exclusions"]
            if task.kind != "review":
                control = reference(copy, task)
                result.update(base_failed=control["base_failed"], reference_passed=control["reference_passed"])
                if not control["passed"]:
                    exclusions.append("invalid_hidden_control")
                if flow == REFERENCE:
                    result.update(control)
                elif not control["passed"]:
                    result.update(status="invalid", passed=False)
            if "status" not in result:
                result.update(run_one(copy, task, flow, say=say, runtime=runtime))
                if task.kind == "review":
                    result.update(review_score(task, Path(result["run_folder"])))
                elif result.get("folder") and result["status"] == "done":
                    result.update(hidden_check(copy, task, Path(result["folder"])))
                else:
                    result["passed"] = False
        except Exception as error:
            result.update(status="error", error_type=type(error).__name__, exclusions=["reconstruction_or_run_error"])
            say(f"{task.id}: {type(error).__name__}: {str(error)[:200]}")
        result["partial"] = bool(result["exclusions"])
        result["eligible"] = False  # a journal entry alone cannot prove that a pair completed
        if task.kind == "review" and result.get("status") == "done":
            result["passed"] = result["caught"] == result["of"]
        say(f"{task.id} with {flow}: {line(result)}")
        result = _record(result)
        results.append(result)
        if sink:
            sink.parent.mkdir(parents=True, exist_ok=True)
            with sink.open("a", encoding="utf-8", newline="\n") as file:
                file.write(json.dumps(result, ensure_ascii=False) + "\n")
    _verify_pairs(results, flows)
    return results


def _verify_pairs(results, flows):
    """A stopped or mismatched comparison cannot contribute a winning arm by itself."""
    expected = set(flows) - {REFERENCE}
    groups = {}
    for row in results:
        if row["flow"] != REFERENCE and row["kind"] != "review":
            groups.setdefault((row["task"], row["trial"]), []).append(row)
    for rows in groups.values():
        if len(expected) < 2:
            continue
        fingerprints = {(r.get("pair"), r.get("model_settings"), tuple(r.get("models", ()))) for r in rows}
        reason = None
        if {r["flow"] for r in rows} != expected or any(r["partial"] or r["status"] != "done" for r in rows):
            reason = "incomplete_pair"
        elif len(fingerprints) != 1:
            reason = "different_inputs_or_models"
        for row in rows:
            if reason:
                row["partial"] = True
                row["exclusions"].append(reason)
            row["eligible"] = not row["partial"] and row["split"] == "holdout"


def line(result: dict) -> str:
    tokens = result.get("tokens") or {}
    total = sum(int(v or 0) for v in tokens.values())
    if result.get("kind") == "review":
        check = f"caught {result.get('caught', 0)}/{result.get('of', 0)}"
    else:
        check = "hidden pass" if result.get("passed") else "hidden FAIL"
    return (f"{result.get('status')}, {check}, {result.get('seconds', 0)} s, {result.get('calls', 0)} calls, "
            f"{total:,} tokens, {result.get('asks', 0)} asks" +
            (" [partial: " + ", ".join(result["exclusions"]) + "]" if result.get("partial") else ""))


def save(hub: Path, results: list[dict], label: str = "") -> Path:
    folder = hub / FOLDER / "results"
    folder.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    path = folder / f"{stamp}{'-' + label if label else ''}.jsonl"
    with path.open("w", encoding="utf-8", newline="\n") as file:
        for result in results:
            file.write(json.dumps(_record(result), ensure_ascii=False) + "\n")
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
    if results and results[0].get("schema") == 2:
        rows.append(f"Partial trials excluded from promotion: {sum(r['partial'] for r in results)}. "
                    f"Eligible holdout trials: {sum(r['eligible'] for r in results)}.")
    return rows
