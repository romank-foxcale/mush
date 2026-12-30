"""Graph scheduling and the shared flow handlers: plan, build, fix and review."""

from __future__ import annotations

import copy
import fnmatch
import hashlib
import random
import re
import secrets
import threading
import time
import uuid
import tomllib
from collections.abc import Callable
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from dataclasses import asdict, dataclass, field, replace
from pathlib import Path

from mush import agents, features, health, hooks, names, napkin, notes, observe, trails
from mush.agents import Access, Reply, Request
from mush.agents import skills as skill_files
from mush.config import IDLE, WINNER, WRITING_CLIS, role_agent
from mush.flows import graph, handoffs, inputs, prompts, runs, scan, snapshots, tasktemplate
from mush.gates import source, stamps
from mush.gates.check import RepoOutcome
from mush.team import Team
from mush.workspace import Workspace, git_out

BUILTIN = Path(__file__).parent / "builtin"
FLOWS = ("plan", "build", "fix", "review")
WRITE_ROLES = {"write", "test-first", "free", "goals"}


def partial(paths: list[str]) -> str:
    """The prompt part for a writer that goes on from the kept edits of a stuck writer."""
    listed = "\n".join(f"- {p}" for p in paths[:50]) + (f"\n- ... and {len(paths) - 50} more" if len(paths) > 50 else "")
    return ("\n\n## Partial work in the trail\n\nAn earlier writer of this step ran out of time or tool calls. Its "
            f"edits stay in the trail. It changed these files:\n\n{listed}\n\nRead them first and continue that work. "
            "Do not start again, and do not read files you do not need.\n")
LABEL = {"propose": "Proposal", "investigate": "Proposal", "assess": "Assessment", "review": "Review",
         "security": "Review", "critique": "Critique", "check": "Check"}
SEVERITY = ["none", "low", "medium", "high"]
GROUPS = ("NC", "C")  # NC: no critic, one reviewer; C: one critic, two reviewers
# the jobs (`skill#job`, SPEC: Skills) the built-in steps use when the step names none
CRITIC_JOB = "plan#critique"  # one critic: does the plan meet the task, and how does it fail?
CHECK_JOBS = ("review#break", "review#task")
TASK_JOB, RECHECK_JOB = CHECK_JOBS[1], "review#recheck"
# plans/flows.md: every change gets one fresh reviewer against the task and its "Done when"; a risky change (C) also
# gets the break job, from a reviewer of the other model family than the writer
GROUP_JOBS = {"NC": (TASK_JOB,), "C": (TASK_JOB, CHECK_JOBS[0])}
# a diff on a risky path, or a large diff, is reviewed as C whatever the planner said. A path is risky when one of
# its words (split at punctuation and camelCase) is in RISKY_WORDS. A substring match made `tokenizer.py`,
# `composer.json` and `author.md` risky.
RISKY_WORDS = frozenset({
    "auth", "oauth", "authn", "authz", "authentication", "authorization", "authorize", "login", "logout",
    "password", "passwords", "passwd", "secret", "secrets", "credential", "credentials", "permission", "permissions",
    "crypto", "encrypt", "decrypt", "encryption", "migration", "migrations", "migrate", "payment", "payments",
    "billing", "deploy", "deployment", "dockerfile"})
RISKY_PATHS = re.compile(r"(^|/)\.github/workflows/|(^|/)(docker-)?compose\.ya?ml$", re.I)
LARGE = (25, 800)  # files, changed lines
# a change of a check is risky: the writer could make its work pass by weakening the check (plans/flows.md)
CHECK_FILES = re.compile(r"(^|/)(\.eslintrc[^/]*|eslint\.config\.[cm]?[jt]s|ruff\.toml|\.flake8|tox\.ini|pytest\.ini|"
                         r"\.pre-commit-config\.ya?ml|\.gitlab-ci\.yml|Jenkinsfile|mush\.toml|azure-pipelines\.yml)$|"
                         r"(^|/)gates/", re.I)
# manifest file name -> the command that updates its lockfile; `[sandbox] install` adds or replaces entries (D19)
INSTALL_COMMANDS = {"pyproject.toml": "uv lock",
                    "package.json": "npm install --package-lock-only --ignore-scripts --no-audit --no-fund"}
# the names in a switch line: `3. REVIEW (review#break): Cursor: grok-4.7 -> Codex: gpt-6.1-sol high. REASON: ...`
SHOWN = {"claude": "Claude", "codex": "Codex", "cursor": "Cursor", "anthropic": "Anthropic API", "openai": "OpenAI API"}
TASKS = {"draft": "PLAN", "planner": "PLAN", "check": "REVIEW", "check-judge": "REVIEW JUDGE", "plan-judge": "PLAN JUDGE",
         "test-first": "TEST FIRST"}
RESUMABLE = ("waiting", "running", "blocked")
NO_PROGRESS = 3  # free mode: turns with no change in the trail before the agent counts as stuck
PREMISE = ("Your fixes failed on two models. Before you change code again, write a section `## Premise`: the "
           "assumption your fixes rely on (what the failing check really tests, where the cause is), and test it with a "
           "command or a read of the code. If the premise is false, fix from the real cause; if it is true and you still "
           "cannot fix it, end the turn with `STUCK:` and the evidence.")
LADDER = ("same model", "stronger model", "premise check")  # each rung gets `loop` tries (the premise check one); then the person
PING_PONG = 6    # free mode: turns that only switch the trail between two states (A, B, A, B, ...) count as stuck
ASK_MAX = 3      # intake: the most questions in one ASK; more go back to the agent, not to the person
ANSWER_HEAD = "The person's answer to your question"
INTAKE = ("Before you change code, decide if the task is clear. If an answer you cannot find in the repo or the "
          "memory would change what you build, end this turn with `ASK:` and at most 3 numbered questions, each with "
          "your recommended answer. Do not ask what the code can tell you. Ask when the task is itself a question "
          "(\"How should ...?\"), leaves a choice open (which values, which screen, which behavior), or needs a fact "
          "that is not in the repo (a list from another team, a decision). Do not guess such an answer and record it "
          "as a debt or an issue: ask it now. If the task is large and unclear (several areas, a design decision), "
          "say so in the ASK and recommend `mush plan`.")
GOAL_TURN = ("Before you change any file, agree on the goal with the person. Read the task, the memory and the code that you "
             "need. Then end this turn with the first line `GOAL` and these sections:\n\n"
             "## Goal\n\nWhat must be there at the end, in one or two sentences.\n\n"
             "## Not part of it\n\nWhat a reader could expect here and you will not do, or `None`.\n\n"
             "## Done when\n\n- one check per line that can pass or fail (a test, a command, an observable result)\n\n"
             "Take the goal from the person's words; do not make it larger. When an answer that is not in the repo or the memory "
             "would change the goal, use `ASK:` first: at most 3 numbered questions, each with your recommended answer.")
HAS_GOAL = ("The person agreed on the goal in your prompt. Do not ask about it again. Do nothing that it says is not part of it. When the "
            "work needs a step outside the goal, end the turn with `ASK:` and say why.")
AGREED = re.compile(r"(?:y|yes|yep|ok|okay|right|correct|agreed?|approved?|go|はい|да)(?:[ ,]+(?:please|go on|go ahead|that is right|it is))?[.! ]*", re.I)
NO_DONE_WHEN = ("The task has no \"Done when\". In your first reply, add a section `## Done when` with one check that "
                "can pass or fail (a test, a command, an observable result). mush gives it to the reviewer.")  # running: the process ended without a status
TAIL = 6000



class FlowError(Exception):
    """A flow that cannot start or resume."""


class Stop(Exception):
    def __init__(self, status: str, reason: str):
        super().__init__(reason)
        self.status, self.reason = status, reason


@dataclass
class GateRun:
    ok: bool
    output: str
    outcomes: list[RepoOutcome] = field(default_factory=list)


@dataclass
class Runtime:
    workspace: Workspace
    call: Callable[[str, Request], Reply]
    gate: Callable[[Workspace, str], GateRun]
    confirm: Callable[[str], bool | None]  # None: nobody can answer (not a terminal)
    say: Callable[[str], None] = print
    # (trail folder, manifest dir relative to it, command) -> (ok, output); None: nothing is installed
    install: Callable[[Path, str, str], tuple[bool, str]] | None = None
    rebind: Callable | None = field(default=None, kw_only=True)
    # (workspace, trail, repo, command) -> (exit code or None, output): one goal check where the gate runs
    prove: Callable[[Workspace, str, str, str], tuple[int | None, str]] | None = field(default=None, kw_only=True)
    # (trail folder, repos) -> (repo, writer image with the tools of its gate); None: the agent image
    tools: Callable[[Path, list[str]], tuple[str, str] | None] | None = field(default=None, kw_only=True)
    ask: Callable[[str], str | None] | None = None  # a free-text answer from the person; None: nobody to ask
    terminal: bool = field(default=True, kw_only=True)
    lint: bool = field(default=False, kw_only=True)   # start the due memory lint in the background (real runs only)


@dataclass
class Options:
    council: bool | None = None
    model: str | None = None  # the model of a solo run (--model)
    yes: bool = False
    areas: list[str] = field(default_factory=list)
    trail: str | None = None
    group: str | None = None  # NC or C: the person's choice wins over the planner's
    from_node: str | None = None
    answer: list[str] = field(default_factory=list)
    new: bool = False
    chat: str | None = None  # the chat that led to the run (--chat): kept in the run folder, read by `memory = ["chat"]`
    goals: str | None = None  # a goals.toml the person gives (--goals): fixed before the first step (plans/proof.md)
    task: str | None = None  # the task id (--task T042); else mush finds or makes the task (mush.tasks)
    leave: bool = False  # --leave-task: the person agreed that the chat leaves its own task (task-on-run)
    name: str | None = None  # a short name for the person (--name); no agent sees it (mush.names)


def debts_message(missing: list[str]) -> str:
    return ("mush checks that you answer each open debt and issue in your prompt. These are not named: "
            + ", ".join(missing) + ". For each one: if your change fixes it, put its id in `## Fixes`; if not, write a "
            "line with its id and why you leave it (under `## Not done`, or `## Debt` to carry it as a debt). Then end "
            "the turn the same way again.")


def link_task(rt, ws: Workspace, run, wanted: str | None) -> None:
    """The run's task (plans/core.md, A): given, the same trail, a title match or a new one."""
    from mush import tasks
    try:
        task, how = tasks.link_run(ws, run.data, wanted)
    except tasks.TaskError as error:
        raise FlowError(str(error)) from None
    except OSError as error:   # a task file that cannot be written does not stop the work
        rt.say(f"warning: no task for this run: {error}")
        return
    if task is None:
        return
    run.data["task_id"] = task.id
    run.save()
    rt.say(f"task {task.id}: {task.title}" + {"new": " (new)", "same trail": " (same trail)", "same PR": " (same PR)", "same chat": " (the task of this chat)",
                                               "title match": " (its title matches; mush tasks move to change)"}.get(how, ""))
    if task.get("cards"):
        from mush import cards
        cards.nudge(ws, rt.say)   # its Trello card moves to In progress, when automatic moves are on


def task_goal(ws: Workspace, run) -> str:
    from mush import tasks
    try:
        return tasks.get(ws, run.data["task_id"]).goal if run.data.get("task_id") else ""
    except (tasks.TaskError, OSError):
        return ""


def ask_to_leave(rt, ws: Workspace, opts: Options) -> None:
    """The built-in task-on-run: a chat that starts a run for another task asks the person first. `--yes` does not answer
    it: that flag is given before anybody saw this question."""
    from mush import caller, tasks, triggers
    if opts.leave or not opts.task or "task-on-run" in triggers.turned_off(ws.config.data):
        return
    try:
        found = tasks.leaves(ws, opts.task, caller.here())
    except tasks.TaskError as error:
        raise FlowError(str(error)) from None
    if not found:
        return
    here, there = found
    question = f"This leaves {here.id} ({here.title}) and starts {there.id} ({there.title}). Continue?"
    if not rt.confirm(question):
        raise FlowError(question + " Nothing was started. Ask the person. After their yes, run the same command with --leave-task"
                        + (f". The goal of {here.id}: {here.goal}" if here.goal else ""))


def diff_group(diff: str) -> str:
    """C for a large diff or one on a risky path, else NC: the diff can only raise the planner's group."""
    return risk(diff)[0]


def risk(diff: str, globs: list[str] | None = None, debt_files: list[str] | None = None,
         outside: list[str] | None = None) -> tuple[str, list[str]]:
    """The group of a change and why, from the diff alone (plans/flows.md: code decides, never the writer). C when
    any signal fires: size, a risky path, a weakened test, a changed check (gate, CI, lint), files outside the named
    areas, a file an open debt or issue names, or the person's `risky` globs."""
    files = scan.files(diff)
    changed = sum(1 for line in diff.splitlines() if line[:1] in "+-" and not line.startswith(("+++", "---")))
    why = []
    if len(files) > LARGE[0] or changed > LARGE[1]:
        why.append(f"large: {len(files)} file(s), {changed} changed line(s)")
    if hits := [f for f in files if risky(f)]:
        why.append("risky path: " + ", ".join(hits[:5]))
    if flags := scan.weakened(diff):
        why.append("a test removed or weakened: " + "; ".join(flags[:3]))
    if hits := [f for f in files if CHECK_FILES.search(f)]:
        why.append("a check changed: " + ", ".join(hits[:5]))
    if outside:
        why.append("outside the named areas: " + ", ".join(outside[:3]))
    if debt_files and (hits := [f for f in files if any(fnmatch.fnmatch(f, g) for g in debt_files)]):
        why.append("an open debt or issue names: " + ", ".join(hits[:5]))
    if globs and (hits := [f for f in files if any(fnmatch.fnmatch(f, g) for g in globs)]):
        why.append("the person's risky paths: " + ", ".join(hits[:5]))
    return ("C" if why else "NC"), why


def risky(path: str) -> bool:
    words = {w.lower() for w in re.findall(r"[A-Z]+(?![a-z])|[A-Z]?[a-z]+", path)}
    return bool(words & RISKY_WORDS) or bool(RISKY_PATHS.search(path.replace("\\", "/")))


def finding_title(text: str) -> str:
    """The title of a finding block, without its id, tag and place: `### F1 [BREAK] a.py:3 · the bug` -> `the bug`."""
    first = next((line for line in text.splitlines() if line.strip()), "")
    first = re.sub(r"^#+\s*", "", first)
    if "·" in first:
        first = first.split("·", 1)[1]
    first = re.sub(r"^(F\d+\s*)?(\[[A-Z-]+\]\s*)?", "", first.strip())
    return " ".join(first.lower().split())[:120]


def blocks(text: str, title: str = "Findings") -> list[str]:
    """The `### ` blocks of a section; 'None' is no block."""
    found: list[list[str]] = []
    for line in prompts.section(text, title).splitlines():
        if line.startswith("### "):
            found.append([])
        if found:
            found[-1].append(line)
    return ["\n".join(b).strip() for b in found if "\n".join(b).strip()]


def block_id(block: str) -> str | None:
    match = re.match(r"### (F\d+)\b", block)
    return match.group(1) if match else None


def load_graph(workspace: Workspace, flow: str) -> dict:
    configured = workspace.config.data.get('flows', {}).get(flow, {})
    if 'nodes' in configured:
        value = copy.deepcopy(configured)
    else:
        path = BUILTIN / f'{flow}.toml'
        if not path.is_file():
            from mush.config import builtin_flows
            raise FlowError(f"no flow '{flow}'; flows are {', '.join(builtin_flows())}")
        value = tomllib.loads(path.read_text(encoding='utf-8-sig')) | configured
    errors = graph.flow_problems(value, prompts.defaults(workspace.config), workspace.config.models,
                                 workspace.config.data.get('hooks', {}), WRITING_CLIS, workspace.config.root)
    if errors:
        raise FlowError(f"flow '{flow}': " + '; '.join(message for message, _ in errors))
    return value


def warning_lines(data: dict) -> str:
    """The run's warnings as a quote at the top of a report: a degraded council must not read like a full one."""
    return "".join(f"> **Warning:** {w}\n" for w in data.get("warnings", [])) + ("\n" if data.get("warnings") else "")



def slug(text: str) -> str:
    return "-".join(re.findall(r"[a-z0-9]+", text.lower()))[:30].strip("-") or "task"


def first_line(text: str) -> str:
    return next((ln.strip("# ").strip() for ln in (text or "").splitlines() if ln.strip()), "")[:200]


def ledger_reason(gate: str) -> str:
    """One line on why an attempt failed: the first line of its gate output that names a failure."""
    lines = [ln.strip() for ln in (gate or "").splitlines() if ln.strip() and ln.strip() != "..."]
    hit = next((ln for ln in lines if re.search(r"FAIL|Error|error|failed|assert", ln)), lines[-1] if lines else "no output")
    return hit[:200]


def tail(text: str) -> str:
    return text if len(text) <= TAIL else "...\n" + text[-TAIL:]


RECOMMENDED = "\nRecommended: "


def interview_questions(text: str) -> list[str]:
    """The questions of a `QUESTIONS: n` reply: each `Q<k>:` line with its `R<k>:` recommended answer, if any."""
    asked, recommended = {}, {}
    for line in text.splitlines()[1:]:
        match = re.match(r"\s*([QR])(\d+):\s*(.*)", line)
        if match and match.group(3).strip():
            (asked if match.group(1) == "Q" else recommended)[match.group(2)] = match.group(3).strip()
    return [q + (RECOMMENDED + recommended[k] if k in recommended else "") for k, q in asked.items()]


def file_hash(path: Path) -> str | None:
    return hashlib.sha256(path.read_bytes()).hexdigest() if path.is_file() else None


def counted(run: runs.Run, kind: str, fn: Callable | None, observer=None) -> Callable | None:
    """Count each time the run asks the person and gets an answer (plans/core.md, C: talks per task)."""
    if fn is None:
        return None

    def wrapped(question: str):
        if observer:
            started = time.perf_counter()
            try:
                answer = fn(question)
            finally:
                observer.waited(kind, time.perf_counter() - started)
        else:
            answer = fn(question)
        if answer is not None:
            run.data["person"] = run.data.get("person", 0) + 1
            run.data.setdefault("person_asks", []).append({"kind": kind, "question": " ".join(str(question).split())[:120],
                                                           "time": runs.now()})
        return answer
    return wrapped


def ask_text(head: str, text: str) -> str:
    """The question of an `ASK:` reply: the header line and the lines under it, up to the first `## ` section. A
    question often ends with "I need:" and a list; the person must see the list too."""
    first = head.split(":", 1)[1].strip() if ":" in head else ""
    lines = text.splitlines()
    rest = []
    for line in lines[1:]:
        if line.startswith("## "):
            break
        rest.append(line)
    return "\n".join([first, *rest]).strip()


def goal_question(parts: dict[str, str]) -> str:
    return "\n\n".join(["Is this the goal?", parts["Goal"], *(f"{t}:\n{parts[t]}" for t in ("Not part of it", "Done when") if parts[t]),
                        "Answer yes, or say what to change."])


def question_count(question: str) -> int:
    """How many questions an ASK holds: its top-level numbered items, else its top-level list items, else its question
    marks. An indented list under a question is part of that question, not a new one (the flows eval, U1: 3 numbered
    questions with a bulleted recommendation counted as 7, so the agent was told to ask less and guessed)."""
    numbered = len(re.findall(r"(?m)^\d+[.)]\s+\S", question))
    if numbered:
        return numbered
    items = len(re.findall(r"(?m)^[-*]\s+\S", question))
    if items:
        return items
    return max(question.count("?") + question.count("\uff1f"), 1)


def rung(attempt: int, loop: int) -> str:
    """The rung of the repair ladder for the attempt (0-based): `loop` tries on the same model, `loop` on a stronger
    model, one premise check, then the person."""
    if attempt < loop:
        return LADDER[0]
    if attempt < 2 * loop:
        return LADDER[1]
    return LADDER[2] if attempt == 2 * loop else "person"


def ping_pong(states: list[str], turns: int = PING_PONG) -> bool:
    """The last `turns` trail states switch between exactly two (A, B, A, B, ...)."""
    last = states[-turns:]
    return len(last) == turns and len(set(last)) == 2 and all(last[k] == last[k % 2] for k in range(turns))


class Flow:
    def __init__(self, rt: Runtime, run: runs.Run, definition: dict, opts: Options):
        self.observer = (observe.Recorder(run.folder / "context" / "calls", run.id, run.data.get("flow", ""))
                         if observe.enabled() else None)
        rt = replace(rt, confirm=counted(run, "confirm", rt.confirm, self.observer),
                     ask=counted(run, "ask", rt.ask, self.observer))
        self.rt, self.run, self.opts = rt, run, opts
        self.graph = graph.Graph(definition)
        self.v1 = run.data.get("handoff_version") == handoffs.VERSION
        self.sources = {}
        self.policy = run.data.get("intelligence", {})
        self.slots = {}
        if self.policy:
            from mush.intelligence.reuse import Cache
            self.reads, self.renderings = Cache(8), Cache(8)
        if self.v1:
            run.data["handoff_sources"] = sorted({name for node in self.graph.nodes.values()
                for source in inputs.mapping(node).values() for name in (source if isinstance(source, list) else [source])
                if name not in inputs.SOURCES})
        self.node = {}
        self.ws = rt.workspace
        self.config = self.ws.config
        self.team = Team(self.config.data)
        self.notes = notes.load(self.ws)
        self.lock = run.lock
        self.question_lock = threading.Lock()
        # Workers are shallow copies. Share work within this run, never across unrelated projects.
        self.knowledge_lock = threading.Lock()
        self.knowledge_cache = {}
        self.source_versions = {}
        self.knowledge_logged: set[tuple] = set()
        self.down: dict[str, str] = {}  # agent -> why it failed in this run: later calls go to its fallback

    # ------------------------------------------------------------ helpers

    @property
    def data(self) -> dict:
        return self.run.data

    @property
    def council(self) -> bool:
        return self.data["council"]

    @property
    def folder(self) -> Path:
        return Path(self.data["folder"])

    def event(self, step: str, text: str) -> None:
        with self.lock:
            self.run.event(step, text, self.rt.say)

    def signal(self, name: str, data: dict | None = None) -> list[dict]:
        """Raise an event (mush.triggers): record it and run the trigger flows that match. Never breaks the run."""
        from mush import triggers
        try:
            return triggers.fire(self, name, data)
        except Stop:
            raise
        except Exception as error:
            self.event("event", f"{name}: the triggers could not run: {type(error).__name__}: {error}")
            return []

    def lifecycle(self, name, reminder=False):
        value = self.graph.flow.get(name)
        hook = value.get('hook') if isinstance(value, dict) else value
        if hook:
            try:
                hooks.run(self, [hook], allow_prompt=not reminder)
            except Exception as error:
                self.event('hook', f'{name} hook failed: {type(error).__name__}: {error}')

    def reminder(self):
        """(minutes, repeat) for a terminal prompt: a run.wait command hook with remind_every that matches this run,
        else the old flow key `on_wait = { hook, remind_every }`."""
        from mush import triggers
        context = {"flow": self.data.get("flow"), "areas": self.data.get("areas") or []}
        for name, hook in triggers.hooks_for(self.config, "run.wait"):
            if hook.get("run") and hook.get("remind_every") and triggers.matches(hook.get("match") or {}, context)[0]:
                return hook["remind_every"], lambda name=name: hooks.run(self, [name], allow_prompt=False)
        setting = self.graph.flow.get('on_wait', {})
        minutes = setting.get('remind_every') if isinstance(setting, dict) else None
        return minutes, lambda: self.lifecycle('on_wait', reminder=True)

    def prompt(self, callback, question):
        """Reminders exist only for the lifetime of a terminal prompt."""
        minutes, repeat = self.reminder()
        stop = threading.Event()

        def remind():
            while not stop.wait(minutes * 60):
                try:
                    repeat()
                except Exception as error:
                    self.event('hook', f'reminder failed: {type(error).__name__}: {error}')

        thread = None
        if minutes and self.rt.terminal:
            thread = threading.Thread(target=remind, daemon=True)
            thread.start()
        try:
            return callback(question)
        finally:
            stop.set()
            if thread:
                thread.join()

    def protected(self, paths):
        hits = []
        for path in paths:
            repo, relative = self.split(path)
            patterns = self.config.data.get('repos', {}).get(repo, {}).get('protect', [])
            if not self.ws.hub:
                patterns = [*patterns, 'mush.toml']
            if any(fnmatch.fnmatchcase(relative, p) or relative.startswith(p.rstrip('/') + '/') for p in patterns):
                hits.append(path)
        return hits

    def build(self, role: str, sections: list[tuple[str, str]], judged: tuple[str, list[dict]] | None = None,
              **kw) -> str:
        """A prompt for a call of this node: the role's text and sections, then the node's own parts (the agent's
        role line, the node's task and its inputs). A call for another role (a judge of the node) gets none of them.
        A node that names its jobs gets those, each call one (`nodes.requests`), not the role's own.
        judged: the section title and the replies a judge reads in full; an input that is these replies names it."""
        if self.own_role(role) and self.node.get('jobs'):
            kw.setdefault('jobs', ())
        sections = [*sections, *self.pack_sections(role)]
        own = self.node_sections(role, judged)
        preview = sections
        if self.v1 and own:
            # Built-in write and task review already carry the same plan in a separate section.
            # Keep the named input as the single source so the model receives each warning once.
            for token, name in self.sources.items():
                title = next((t for t, b in own if token in b), None)
                if title:
                    source = inputs.result_text(self.data["nodes"].get(name, {}).get("result"))
                    for i, (key, body) in enumerate(sections):
                        duplicate = ((key == "Plan" and body == prompts.block("PLAN", "", source))
                                     or (key == "Instructions for the writer" and body == source))
                        if source and duplicate:
                            sections[i] = (key, f"See {title} below.")
            preview = [*sections, *((title, self.render_inputs(body, Access.READ, role)[0])
                                    for title, body in own if title.startswith("Input:"))]
        try:   # what this step knew, for the person (plans/core.md, D)
            from mush import context
            if self.slots:
                preview = [(t, self.show_sources(b)) for t, b in preview]
            context.save(self.run.folder, str((getattr(self, 'node', None) or {}).get('id') or role), role, preview)
        except OSError:
            pass
        return prompts.build(role, [*sections, *own], config=self.config,
                             observer=self.observer, **kw)

    def show_sources(self, body):
        for token, group in self.slots.items():
            body = body.replace(token, "\n".join(c.text for c in group))
        return body

    def pack_items(self, diff: str | None = None) -> list:
        """The open debts and issues of this task (mush.context), per diff."""
        from mush import context
        memo = self.__dict__.setdefault("_pack", {})
        if diff not in memo:
            areas = list(self.data.get("areas") or [])
            parents = [a for x in areas for a in self.team.chain(x) if a] if areas else []
            files = [f for f in scan.files(diff)] if diff else []
            try:
                memo[diff] = context.open_items(self.ws, self.data.get("task_id") or "", areas, files,
                                                self.query_text(diff), parents)
            except (OSError, ValueError):
                memo[diff] = []
        return memo[diff]

    def pack_sections(self, role: str) -> list[tuple[str, str]]:
        """The open debts and issues, and the related tasks, that this role gets (mush.context)."""
        from mush import context
        want_debts, n_related = context.profile(self.config.data, role)
        out = []
        diff = self.data.get("diff") if role in context.REVIEW else None
        items, found = [], []
        if want_debts:
            items = self.pack_items(diff)
            if items:
                out.append((context.DEBT_TITLE, context.render_items(items)))
                if self.observer:
                    self.observer.sources(out[-1][1], "debt", [item.path for item in items])
        if n_related:
            try:
                found = context.related(self.ws, self.data.get("task_id") or "", self.data["task"], n_related)
            except (OSError, ValueError):
                found = []
            if found:
                out.append((context.RELATED_TITLE, context.render_related(found)))
                if self.observer:
                    self.observer.sources(out[-1][1], "related", ["task:" + t.id for t in found])
        if self.policy.get("sharing") and self.policy.get("context"):
            from mush.intelligence.planner import Candidate
            from mush.intelligence.sharing import visible
            token = "[[shared-" + secrets.token_hex(16) + "]]"
            approved = [item for item in visible(self.ws.root, self.data.get("areas", []))
                        if item["kind"] != "dependency"]
            if approved:
                self.slots[token] = [Candidate("shared:"+x["id"], f"- {x['name']}: {x['body']}",
                                     x["kind"], .01, x["scope"], authority="shared guidance",
                                     trace=(x["owner"],x["origin"],x["version"])) for x in approved]
                out.append(("Shared guidance (local rules take precedence)",token))
        known = self.graph_pack(role, {n.path for n in items} | {f"task:{t.id}" for t in found})
        if known:
            out.append((context.KNOWN_TITLE, known))
        return out

    def graph_pack(self, role: str, skip: set[str]) -> str:
        """What the knowledge graph has for this job (mush.know), without what the prompt has already."""
        from contextlib import closing
        from mush import graph, know, recall
        settings, job = know.settings(self.config.data), know.job_of(role, self.data.get("flow") or "")
        if not job or not settings["on"]:
            return ""
        try:
            diff = (self.latest("diff") or self.data.get("diff")) if job == "review" else None
            chosen, lessons = self.recalled(diff)
            skip.update(n.path for n in chosen)
            skip.update(f"napkin:{x.id}" for x in lessons)
            skip.update((f"run:{self.run.id}", f"task:{self.data.get('task_id') or ''}", f"pr:{self.data.get('pr_ref')}"))
            files = ["/".join(x for x in self.split(f) if x) for f in scan.files(diff)] if diff else []
            if not self.ws.hub:
                files = [f"{self.ws.root.name}/{f}" for f in files]
            query = self.query_text(diff) + "\n" + str(self.data.get("pr") or "")[:2000]
            areas = set(self.data.get("areas") or [])
            budget = settings["budgets"][job]
            node = str(self.node.get("id") or role)
            key = (job, budget, hashlib.sha256(query.encode()).digest(), tuple(files), frozenset(areas), frozenset(skip))
            with self.knowledge_lock:
                if self.policy or key not in self.knowledge_cache:
                    with closing(graph.refresh(self.ws, **({"pilot":True} if self.policy.get("retrieval") else {}))) as db:
                        if self.policy:
                            stamps = tuple((n,v[0]) for n,v in graph._parts(self.ws, self.run.id).items())
                            states = ()
                            if db.execute("SELECT 1 FROM sqlite_temp_master WHERE name='dispositions'").fetchone():
                                states = tuple(tuple(row) for row in db.execute("SELECT * FROM dispositions ORDER BY id"))
                            key += (stamps,states)
                        if key not in self.knowledge_cache:
                            text, hits = know.pack(db, query, job=job, budget=budget, areas=areas, files=files, skip=skip,
                                                  **({"pilot": self.policy} if self.policy.get("retrieval") else {}))
                            if self.policy.get("retrieval"):
                                from mush.intelligence import ledger
                                for hit in hits:
                                    hit.guard = ledger.guard(db, hit.id)
                            if len(self.knowledge_cache) >= 16:
                                self.knowledge_cache.pop(next(iter(self.knowledge_cache)))
                            self.knowledge_cache[key] = text, hits
                text, hits = self.knowledge_cache[key]
                ids = [h.id for h in hits]
                if self.observer:
                    self.observer.sources(text, "graph", ids)
                if self.policy.get("context") and ids:
                    from mush.intelligence.planner import evidence
                    token = "[[evidence-" + secrets.token_hex(16) + "]]"
                    self.slots[token] = evidence(text, hits)
                    return token
                if ids and not self.data.get("preview") and (node, key) not in self.knowledge_logged:
                    recall.record(self.ws.root, self.run.id, node, ids)
                    self.knowledge_logged.add((node, key))
                return text
        except Exception as error:  # noqa: BLE001 - knowledge helps a run, it must never stop one
            self.event("knowledge", f"not read: {type(error).__name__}: {str(error)[:200]}")
            return ""

    def find_job(self, ref: str, prompt: str) -> str:
        """The full reference of a job the node names, among the skills of the prompt (its skills marker)."""
        try:
            return skill_files.find_job(ref, skill_files.refs(prompt), self.config.root)
        except ValueError as error:
            raise FlowError(f"node {self.node.get('id')}: {error}") from None

    def job_text(self, full: str) -> str:
        """The text under `## Your job`: the job file, inline for every kind of call."""
        return skill_files.job_text(full, self.config.root)

    def own_role(self, role: str) -> bool:
        """True for a call of the node's own agent (not of a judge of the node)."""
        node = getattr(self, 'node', None) or {}
        return bool(node.get('agent')) and role in (getattr(self, 'role', None), getattr(self, 'agent_name', None))

    def node_sections(self, role: str, judged: tuple[str, list[dict]] | None = None) -> list[tuple[str, str]]:
        if not self.own_role(role):
            return []
        own = getattr(self, 'agent_name', None)
        out = []
        line = self.config.agents.get(own, {}).get('role') if own else None
        if line:
            out.append(("Your role", line.strip()))

        def shown(source) -> str | None:
            result = self.data.get('nodes', {}).get(self.ran(source), {}).get('result') if judged else None
            return judged[0] if isinstance(result, dict) and result.get('replies') == judged[1] else None
        return out + inputs.sections(self.node, self.source, shown)

    def ran(self, name) -> str | None:
        """The source of an input; of a list, the first that ran (a node that was skipped or did not run is passed
        over), or None."""
        if not isinstance(name, list):
            return name
        nodes = self.data.get('nodes', {})
        return next((s for s in name if s in inputs.SOURCES or nodes.get(s, {}).get('status') == 'done'
                     and not (nodes[s].get('result') or {}).get('skipped')), None)  # solo = skip also counts as not run

    def source(self, name) -> str:
        """The text of an input source: the person's task, the diff, the PR, or an earlier node's output."""
        name = self.ran(name)
        if name is None:
            return ''
        if name == 'user':
            return self.data.get('task', '')
        if name == 'diff':
            return self.latest('diff') or self.data.get('diff') or ''
        if name == 'pr':
            return self.data.get('pr', '')
        if self.v1:
            state = self.data.get("nodes", {}).get(name, {})
            if state.get("status") == "skipped" or (isinstance(state.get("result"), dict)
                                                   and state["result"].get("skipped")):
                return ""
            # A random placeholder cannot be introduced by the input text. Only declared sources enter this map.
            token = f"[[handoff-{secrets.token_hex(16)}]]"
            self.sources[token] = name
            return token
        text = inputs.result_text(self.data.get('nodes', {}).get(name, {}).get('result'))
        return self.note_and_file(name, text)

    def note_and_file(self, name: str, text: str) -> str:
        """C16: a short output goes inline; a long one becomes its first line and its handoff section, and the full
        text goes to a file in the trail (`.mush-context/<node>.md`, ignored by git) that the agent reads when needed."""
        if len(text) <= inputs.INLINE_MAX:
            return text
        folder = getattr(self, 'folder', None)
        if not folder or not Path(folder).is_dir():
            return text
        target = Path(folder) / ".mush-context" / f"{name}.md"
        try:
            target.parent.mkdir(exist_ok=True)
            target.write_text(text, encoding="utf-8", newline="\n")
            inputs.ignore(Path(folder))
        except OSError:
            return text
        return inputs.legacy_note(text) + (f"\n\nThe full text ({len(text)} characters) is in the file "
                                    f"`.mush-context/{name}.md` at the root of your working folder. Read it when you need more.")

    def render_inputs(self, prompt, access, role, sizes=None):
        try:
            return handoffs.render(self.run, self.sources, prompt, access in (Access.READ, Access.WRITE), sizes=sizes,
                                   proof=role.endswith("judge") or role in ("goals", "test-first", "proof"))
        except handoffs.Invalid as error:
            raise Stop("waiting", f"Handoff for {self.node['id']}: {error}. Restore the source or rerun its producer.") from error

    def attempt_access(self, agent, requested):
        # Allow a read-only step to lose file access. Never give a text call tools or downgrade a writer.
        if getattr(self, "v1", False) and requested is Access.READ and "api" in self.config.models.get(agent, {}):
            return Access.TEXT
        return requested

    def latest(self, key: str, default=None):
        if key in getattr(self, '_local_result', {}):
            return self._local_result[key]
        return self.run.latest(key, default)

    def reply_body(self, role: str, text: str) -> str | None:
        if role in prompts.HEADERS:
            return prompts.from_header(role, text)
        prefix = self.config.agents[self.agent_name].get('output', '')
        lines = prompts.clean(text).splitlines()
        if not prefix:
            return prompts.clean(text) or None
        at = next((n for n, line in enumerate(lines) if line.startswith(prefix)), None)
        return '\n'.join(lines[at:]) if at is not None else None

    def reply_header(self, role: str, text: str) -> str | None:
        if role in prompts.HEADERS:
            return prompts.header(role, text)
        body = self.reply_body(role, text)
        return body.splitlines()[0] if body else None

    def label(self, nid: str) -> str:
        from mush.flows.nodes import exclusive_reviews, visible

        ids = [n['id'] for n in visible(self.graph.flow)]
        # Mutually exclusive check nodes share the same displayed review step.
        if nid not in ids and self.graph.nodes.get(nid, {}).get('agent') == 'check':
            nid = next((n for n in ids if exclusive_reviews(self.graph, self.graph.nodes[n], self.graph.nodes[nid])), nid)
        return str(ids.index(nid) + 1) if nid in ids else nid

    def agents_for(self, role: str) -> list[str]:
        if not self.council:
            return [self.data['agent']]
        value = self.config.model_of(role_agent(self.config.agents, role), *(['judge'] if role.endswith('judge') else []), role=role)
        if value is None:
            value = [name for name, spec in self.config.data.get('models', {}).items() if 'cli' in spec]
            if role == 'critique':
                value = [name for name in value if not self.same(name, self.planner())] or value
        names = [value] if isinstance(value, str) else list(value)
        if names and self.auto(role):   # an auto council: the writer does not review, the planner does not critique
            own = (self.latest("writer") or self.data.get("session_writer")) if role in ("check", "review", "security") \
                else self.planner() if role == "critique" else None
            names = [n for n in names if not self.same(n, own)] or names
        if not names:
            raise Stop('failed', f'no model for {role}')
        return names

    def access(self, agent: str) -> Access:
        return Access.TEXT if "api" in self.config.models[agent] else Access.READ

    def same(self, one: str | None, other: str | None) -> bool:
        """The two names are the same model: a fallback entry that is the writer's own model is the writer."""
        if one is None or other is None:
            return False
        models = self.config.models

        def key(name: str) -> object:
            spec = models.get(name)
            return name if spec is None else sorted((k, str(v)) for k, v in spec.items() if k not in ("fallback", "escalate"))

        return one == other or key(one) == key(other)

    def call(self, role: str, agent: str, prompt: str, access: Access, job: str | None = None,
             session: dict | None = None) -> tuple[str, Reply]:
        """One call, with the model's fallbacks (`fallback` in [models.<name>]): a failed call goes to the next agent of the
        chain, and the person sees one switch line for it. A subscription that is down (`mush.health`: a usage
        limit or a broken login, in any hub) is skipped; a transient error gets one more try first. An agent that
        failed once in this run is not asked again while it has a fallback. A failed writer's edits are undone
        before its fallback writes. The last agent of the chain is always asked."""
        from mush import pick
        cls = pick.class_of(role, access is Access.WRITE)
        chain = [agent, *self.fallbacks(role, agent, access)]
        base = prompt
        start = agents.snapshot(self.folder) if access is Access.WRITE else None  # kept edits are listed against it
        invocation, attempt = None, 0
        for n, candidate in enumerate(chain):
            last = n == len(chain) - 1
            key = health.subscription(self.config.models[candidate])
            with self.lock:
                why = self.down.get(candidate)
            mark = None if why or last else health.down(key)
            if not last and (why or mark):
                self.switch(role, job, candidate, chain[n + 1],
                            f"failed earlier in this run ({why})" if why else health.describe(mark))
                continue
            limit = None if last else pick.blocked(self.config, candidate, cls)
            if limit:  # a limit rule of the subscription (reserve, pace, paid extra): the next model does it
                self.switch(role, job, candidate, chain[n + 1], limit)
                continue
            before = agents.snapshot(self.folder) if access is Access.WRITE else None
            attempt += 1
            invocation, reply = self.call_once(role, candidate, prompt, access, job, agent, session, attempt, invocation)
            kind = health.classify(reply.error) if not reply.ok else ""
            if kind == "transient":
                self.event("retry", f"{candidate}: {' '.join(reply.error.split())[:160]}; one more try in "
                                    f"{health.TRANSIENT_WAIT:.0f} s")
                if before is not None:
                    agents.restore(self.folder, before)
                time.sleep(health.TRANSIENT_WAIT)
                attempt += 1
                invocation, reply = self.call_once(role, candidate, prompt, access, job, agent, session, attempt, invocation)
                kind = health.classify(reply.error) if not reply.ok else ""
            if reply.ok:
                health.ok(key)
                return invocation, reply
            reason = " ".join(reply.error.split())[:160] or "no reason given"
            if kind in ("quota", "login"):
                reason = health.describe(health.mark(key, kind, reply.error))
                self.event("health", f"{key} is down: {reason}")
            stronger = self.stronger(role, candidate, access) if kind == "stuck" else None
            # More reasoning effort cannot give the same model more time. Try the
            # next model instead of repeating a timed-out call at higher effort.
            if stronger and reason.startswith("timed out after "):
                old, new = self.config.models[candidate], self.config.models[stronger]
                if (old.get("cli"), old.get("api"), old.get("model")) == (new.get("cli"), new.get("api"), new.get("model")):
                    stronger = None
            if stronger and stronger not in chain[:n + 1]:
                self.signal("agent.stuck", {"text": reason, "model": candidate})
                chain.insert(n + 1, stronger)  # a stuck agent needs a stronger one, not only another one
                last = False
                reason = f"stuck: {reason}"
            if last:
                return invocation, reply
            with self.lock:
                self.down[candidate] = reason
            own = agents.changed_paths(self.folder, before) if before is not None and kind == "stuck" else []
            kept = agents.changed_paths(self.folder, start) if own else []
            if kept:
                # A writer that ran out of time or tool calls did real work: keep it, and the next writer goes on
                # from it instead of reading everything again from the start.
                self.event("keep", f"{candidate} stopped with edits in {len(kept)} file(s); {chain[n + 1]} continues them")
                prompt = base + partial(kept)
            elif before is not None:
                agents.restore(self.folder, before)
            self.switch(role, job, candidate, chain[n + 1], reason)
        raise AssertionError("unreachable: the last agent of the chain always returns")

    def fallbacks(self, role: str, agent: str, access: Access) -> list[str]:
        """The agents to try after `agent`, in order: its fallback list, then theirs, each once. Only agents that
        may do the call's access, and never one that breaks a rule of the flow: the writer does not review its own
        change, the planner does not critique its own plan, and the planner writes only when no other agent can."""
        from mush import pick
        order = self.config.fallbacks(agent)
        explicit = bool(order)
        if not order and self.auto(role):  # mush picked the model: the next models of the job class (mush.pick)
            order = pick.chain(self.config, pick.class_of(role, access is Access.WRITE), agent)
        banned = ({self.latest("writer")} if role == "check" else
                  {self.latest("planner") or self.planner()} if role == "critique" else set())
        allowed = []
        for name in order:
            try:
                agents.check_access(self.config, name, self.attempt_access(name, access) if explicit else access)
            except agents.AgentError:
                continue
            if not any(self.same(name, b) for b in banned):
                allowed.append(name)
        if role in WRITE_ROLES:
            planner = self.latest("planner")
            allowed.sort(key=lambda name: self.same(name, planner))
        return allowed

    def auto(self, role: str) -> bool:
        """The step's model is `"auto"`: mush picked it, so mush also builds its fallback and escalation."""
        node = getattr(self, "node", None) or {}
        holder = self.config.agents.get(role_agent(self.config.agents, role), {})
        return node.get("model") == "auto" or (isinstance(holder, dict) and holder.get("model") == "auto")

    def stronger(self, role: str, agent: str, access: Access) -> str | None:
        """The agent's `escalate` agent, when it may do this call and keeps the flow rules (as `fallbacks`)."""
        from mush import pick
        name = self.config.escalation(agent)
        explicit = bool(name)
        if not name and self.auto(role):  # mush picked the model: a higher effort, else a stronger model (mush.pick)
            name = pick.stronger(self.config, agent)
        if not name:
            return None
        try:
            agents.check_access(self.config, name, self.attempt_access(name, access) if explicit else access)
        except agents.AgentError:
            return None
        banned = ({self.latest("writer")} if role == "check" else
                  {self.latest("planner") or self.planner()} if role in ("critique", *WRITE_ROLES) else set())
        return None if any(self.same(name, b) for b in banned) else name

    def shown(self, agent: str) -> str:
        spec = self.config.models[agent]
        who = SHOWN.get(spec.get("cli") or spec.get("api"), agent)
        return f"{who}: {spec['model']}" + (f" {spec['effort']}" if spec.get("effort") else "")

    def switch(self, role: str, job: str | None, old: str, new: str, reason: str) -> None:
        task = TASKS.get(role, role.upper()) + (f" ({job})" if job else "")
        line = f"{self.label(self.node['id'])}. {task}: {self.shown(old)} -> {self.shown(new)}. REASON: {reason}"
        with self.lock:
            self.data.setdefault("switches", []).append(line)
        self.event("switch", line)

    def plan_request(self, role, agent, prompt, access, session=None, staged=None, job=None, **kw):
        from mush.intelligence import planner
        request = Request(prompt, None if access is Access.TEXT else self.folder, access, session=session,
                          handoffs=staged or {}, style=self.config.style_slot(role_agent(self.config.agents, role)))
        diff = self.latest("diff") or self.data.get("diff") or ""
        from mush.intelligence.advice import profile
        files = list(scan.files(diff))
        advice = profile(self.data["task"], files, self.risk_reasons(diff), self.data.get("areas",[]))
        kw["cache"] = getattr(self,"renderings",None)
        from mush.intelligence import overrides
        kw.update(overrides.resolve(self.data.get("context_preferences"),agent, role, self.slots, prompt, self.node.get("id"), job))
        if self.policy.get("sharing"):
            from mush.intelligence.sharing import visible
            valid = {"shared:"+x["id"] for x in visible(self.ws.root,self.data.get("areas",[]))}
            kw["exclude"] = set(kw.get("exclude",[])) | {x.id for group in self.slots.values() for x in group
                                if x.id.startswith("shared:") and x.id not in valid}
        planned, final, report = planner.prepare(self.config, agent, request, role, self.data["task"], files,
                                                self.policy, self.slots, risk=advice["profile"], **kw)
        report["advice"] = advice
        from mush.intelligence import digest
        report["task_digest"] = digest(self.data["task"].strip())
        report["rule_stamp"] = getattr(self, "base_stamp", "")
        return planned, final, report

    def call_once(self, role: str, agent: str, prompt: str, access: Access, job: str | None,
                  asked: str, session: dict | None = None, attempt: int = 1, previous: str | None = None) -> tuple[str, Reply]:
        invocation = f"{role}-{agent}-{secrets.token_hex(3)}"  # unique even for the same agent twice (M15)
        access = self.attempt_access(agent, access)
        original = prompt
        if self.policy.get("stalls") and self.data.get("uncertain_actions"):
            raise Stop("waiting","An earlier external action has an unknown outcome. Reconcile it before resuming.")
        staged, sizes = {}, {}
        if self.v1:
            prompt, staged = self.render_inputs(prompt, access, role, sizes)
            if access is Access.TEXT:
                prompt += ("\n## Actual access\n\nText only. You cannot open files or run commands. "
                           "Use the supplied evidence and mark anything else as unverified.\n")
        report = {}
        if self.policy.get("context"):
            from mush.intelligence import planner, digest, save
            try:
                planned, _, report = self.plan_request(role, agent, prompt, access, session, staged, job)
                prompt = planned.prompt
                report.update(workspace=digest(str(self.ws.root.resolve())),run=self.run.id,parent=previous,
                              flow_revision=digest(self.graph.nodes),attempt=attempt, requested=asked, node=self.node["id"], call=invocation,
                              handoffs=sizes, status="pending")
                manifest = self.run.folder / "context" / "plans" / (digest(invocation) + ".json")
                from mush import redact
                save(manifest, redact.deep(report))
                from mush import recall
                recall.record(self.ws.root, self.run.id, self.node["id"],
                              [x["id"] for x in report["sources"] if x["selected"]])
            except (ValueError, OSError, agents.AgentError) as error:
                raise Stop("waiting", f"Context planning: {error}") from error
        observation = self.observer.start(invocation, self.node["id"], role, asked, attempt, previous, original) if self.observer else None
        if observation and sizes:
            observation.handoffs(sizes)
        trail = None if access is Access.TEXT else self.folder
        try:
            node = f"{self.label(self.node['id'])} {role}"  # the same name as the node's mush events
            model = self.config.models.get(agent, {}).get("model", "")

            base = {"node": node, "node_id": self.node.get("id", ""), "role": role, "agent": agent, "model": model,
                    "call": invocation, **({"job": job} if job else {})}

            def on_step(step: dict, base=base) -> None:
                if self.policy.get("stalls") and step.get("outside"):
                    with self.lock:
                        self.data.setdefault("uncertain_actions",{})[invocation] = {"node":self.node["id"],"role":role}
                        self.run.save()
                if report and step.get("kind")=="tool":
                    for name in report["skills"]:
                        if "/mush/skills/"+skill_files.slug(name)+"/" in str(step.get("input","")):
                            report["reads"] = sorted(set(report.get("reads") or []) | {name})
                self.run.step({**base, **step})

            self.run.step({**base, "kind": "prompt", "title": f"Prompt to {agent}" + (f" ({job})" if job else ""), "output": prompt})
            seconds, cap = self.config.limits(role)
            gate = self.gate_files()[0] if access is Access.WRITE else None
            tools = self.gate_tools() if access is Access.WRITE else None
            request = Request(prompt, trail, access, timeout=seconds, idle=IDLE, tool_cap=cap, agent_limits=True,
                                                image=tools[1] if tools else None,
                                                on_step=on_step, session=session, gate=gate, observation=observation, handoffs=staged,
                                                planned_digest=report.get("prompt", ""),planned_skills=report.get("skills",{}),
                                                style=self.config.style_slot(role_agent(self.config.agents, role)))
            if self.policy:
                from mush.intelligence import resources
                try:
                    with resources.reserve(self.ws.root, self.policy["resources"]) as delay:
                        if report:
                            report["queue_seconds"] = delay
                        if self.policy.get("sharing"):
                            from mush.intelligence.sharing import visible
                            valid = {"shared:"+x["id"] for x in visible(self.ws.root,self.data["areas"])}
                            if any(x["selected"] and x["id"].startswith("shared:") and x["id"] not in valid
                                   for x in report.get("sources",[])):
                                raise Stop("waiting","Shared guidance was revoked. Refresh context before continuing.")
                        if report and self.policy.get("retrieval"):
                            from mush.intelligence.ledger import allowed
                            with self.knowledge_lock:
                                current = allowed(self.ws, report["sources"], report.get("rule_stamp"))
                            if not current:
                                raise Stop("waiting","Evidence changed during admission. Refresh the step before dispatch.")
                        from mush.intelligence import reuse
                        reply = reuse.dispatch(self,agent,request,report,invocation)
                except resources.Blocked as error:
                    raise Stop("waiting", str(error)) from error
            else:
                reply = self.rt.call(agent, request)
        except Stop:
            raise
        except Exception as error:  # one failed call must not stop the others
            reply = Reply(agent, "", "", None, 0, 0.0, [], f"{type(error).__name__}: {error}")
        if observation:
            observation.finish(reply)  # also record a runtime that failed before dispatch
        if report:
            if observation and observation.usage:
                report["provider_usage"] = observation.usage
                report["usage_incomplete"] = bool(observation.data.get("usage_incomplete"))
            planner.complete(manifest, redact.deep(report), reply)
        try:
            self.run.step({**base, "kind": "reply", "title": (f"Failed: {reply.error[:160]}" if reply.error else f"Reply from {agent}"),
                           "output": reply.text or reply.error, **({"failed": True} if reply.error else {}),
                           "tokens": asdict(reply.tokens) if reply.tokens else None, "seconds": reply.seconds})
        except NameError:  # the call failed before `base` was made
            pass
        with self.lock:
            self.data["calls"].append({"id": invocation, "role": role, "agent": agent, "ok": reply.ok,
                                       **({"observation": observe.identifier(invocation)} if self.observer else {}),
                                       **({"access": access.value, "handoff_files": len(staged),
                                           "handoff_inputs": [v for k, v in self.sources.items() if k in original]}
                                          if self.v1 else {}),
                                       "node": self.node["id"],
                                       "as": (self.agent_name if role == getattr(self, 'role', None) or role == self.agent_name
                                              else getattr(self, 'judge_name', role_agent(self.config.agents, role))),
                                       "error": reply.error[:500], "seconds": reply.seconds,
                                       "tool_calls": reply.tool_calls,
                                       "tokens": asdict(reply.tokens) if reply.tokens else None,
                                       **({"job": job} if job else {}),
                                       **({"instead_of": asked} if asked != agent else {})})
            self.run.save()
        if self.policy.get("stalls") and invocation in self.data.get("uncertain_actions",{}):
            if not reply.ok:
                raise Stop("waiting","External action outcome unknown. Check its destination before any retry.")
            with self.lock:
                self.data["uncertain_actions"].pop(invocation,None)
                self.run.save()
        return invocation, reply

    def split(self, path: str) -> tuple[str | None, str]:
        """(repo, path) of a diff path. A run on one repo of a hub (a review) has repo-relative paths."""
        if self.data.get("repo"):
            return self.data["repo"], path
        if self.ws.hub:
            repo, _, rest = path.partition("/")
            return repo, rest
        return None, path

    def query_text(self, diff: str | None = None) -> str:
        """What the memory search looks for: the task, the chat brief, the changed files, and the meanings of the
        dictionary words in them."""
        from mush import dictionary
        brief = self.run.folder / "brief.md"
        text = self.data["task"] + ("\n" + brief.read_text(encoding="utf-8", errors="replace") if brief.is_file() else "")
        if diff:
            text += "\n" + "\n".join(scan.files(diff))
        return dictionary.expand(dictionary.load(self.ws.root), text, set(self.data["areas"]) or None)

    def recalled(self, diff: str | None = None) -> tuple[list, list]:
        """(notes, lessons) for this prompt ([memory] recall): every rule of the areas and every lesson learned in this
        run, and the decisions, debts and lessons that match the task, within the budget; with recall = "all", all. Kept per node and diff,
        and logged once in the use log."""
        from mush import recall
        learned = set(self.data.get("learned") or [])
        key = (id(getattr(self, "node", None)), (getattr(self, "node", None) or {}).get("id"), diff, len(learned))
        memo = self.__dict__.setdefault("_recalled", {})
        if self.policy.get("retrieval"):
            from mush import graph as knowledge
            from contextlib import closing
            with self.knowledge_lock, closing(knowledge.refresh(self.ws, pilot=True)) as db:
                states = dict(db.execute("SELECT * FROM dispositions"))
                from mush.intelligence import ledger, digest
                self.source_versions = {}
                self.rule_stamp = ledger.rule_stamp(db)
                key += (ledger.memory_stamp(db), digest(states))
                self.needs_check = {r[0] for r in db.execute("SELECT id FROM node WHERE state='check'")}
                self.needs_check.update(k for k,state in states.items() if state=="check")
                key += (frozenset(self.needs_check),)
                if key not in memo:
                    if len(memo) >= 8:
                        memo.clear()
                    self.notes = [n for n in notes.load(self.ws) if states.get(n.path, "active") in ("active", "check")
                                  or n.get("kind") == "rule"]
                    memo[key] = self._pick_memory(diff, learned, states)
                picked, lessons = memo[key]
                keys = [n.path for n in picked] + ["napkin:"+x.id for x in lessons]
                self.source_versions = {k:ledger.guard(db, k) for k in keys}
                return memo[key]
        if key not in memo:
            chosen, picked = memo[key] = self._pick_memory(diff, learned, {})
            if not (self.data.get("preview") or self.policy.get("context") or recall.settings(self.config.data)[0] == "all"):
                recall.record(self.ws.root, self.run.id, str(key[1] or ""),
                              [n.path for n in chosen] + [f"napkin:{x.id}" for x in picked])
        return memo[key]

    def _pick_memory(self, diff, learned, states):
        from mush import recall
        if diff:
            scoped = notes.rules_for_files(self.team, self.notes, [self.split(f) for f in scan.files(diff)],
                                           notes.PROMPT_KINDS)
        else:
            scoped = notes.rules_for(self.team, self.notes, set(self.data["areas"]) or {None}, notes.PROMPT_KINDS)
        lessons = napkin.load(self.ws)
        mode, budget = recall.settings(self.config.data)
        if self.policy.get("retrieval"):
            lessons = [x for x in lessons if states.get("napkin:"+x.id, "active") in ("active", "check")]
        if mode == "all":
            return scoped, lessons
        query = self.query_text(diff)
        rules, others = recall.split(scoped if self.policy.get("retrieval") else self.notes, scoped)
        if self.policy.get("retrieval"):
            from mush.intelligence.retrieval import filter_memory
            others, lessons = filter_memory(query, others, lessons, learned)
        chosen, picked = recall.pick(rules, others, [x for x in lessons if x.id not in learned], query, budget)
        picked = [x for x in lessons if x.id in learned or x in picked]
        return chosen, picked

    def rules(self, diff: str | None = None) -> str:
        """The recalled notes, without the debts and issues that have an id: the pack lists those (mush.context)."""
        chosen = [n for n in self.recalled(diff)[0] if not (n.get("kind") in ("debt", "issue") and n.get("id"))]
        body = notes.render(chosen, self.team)
        if self.observer:
            self.observer.sources(body, "rules", [n.path for n in chosen])
        return body

    def areas_text(self) -> str:
        named = self.data["areas"]
        if not named:
            return f"The whole workspace (lead: {self.team.workspace_lead() or 'unknown'})."
        return "\n".join(f"- {a} (lead: {self.team.lead(a) or 'unknown'})" for a in named)

    def terms(self) -> str:
        """The dictionary rows whose word is in the task or the chat brief (memory/dictionary.md)."""
        from mush import dictionary
        entries = dictionary.load(self.ws.root)
        if not entries:
            return ""
        brief = self.run.folder / "brief.md"
        text = self.data["task"] + ("\n" + brief.read_text(encoding="utf-8", errors="replace") if brief.is_file() else "")
        return dictionary.render(dictionary.matches(entries, text, set(self.data["areas"]) or None))

    def lessons(self, diff: str | None = None) -> str:
        lessons = self.recalled(diff)[1]
        body = napkin.render(lessons) or "None that match this task."
        if self.observer:
            ordered = sorted(lessons, key=lambda x: (x.seen, x.last), reverse=True)
            self.observer.sources(body, "lessons", [f"napkin:{x.id}" for x in ordered])
        return body

    def base_sections(self, diff: str | None = None) -> list[tuple[str, str]]:
        """The task and the areas, and the memory the node reads (its `memory`; rules and lessons by default)."""
        from mush import memory
        node = getattr(self, 'node', None) or {}
        chosen = memory.chosen(node) if node.get('agent') else memory.DEFAULT
        out = []
        if self.policy.get("context") and ("rules" in chosen or "lessons" in chosen):
            from mush.intelligence.planner import Candidate
            picked, learned = self.recalled(diff)
            self.base_stamp = getattr(self, "rule_stamp", "") if "rules" in chosen else ""
            if "rules" in chosen:
                rules = [n for n in picked if not (n.get("kind") in ("debt", "issue") and n.get("id"))]
                token = "[[rules-" + secrets.token_hex(16) + "]]"
                from mush.intelligence.planner import note_candidates
                self.slots[token] = note_candidates(rules,self.team,self.source_versions,getattr(self,"needs_check",set()))
                out.append(("Rules", token if rules else "No active rules."))
            if "lessons" in chosen:
                token = "[[lessons-" + secrets.token_hex(16) + "]]"
                self.slots[token] = [Candidate("napkin:"+x.id,napkin.render([x]),"lesson",.015,
                                     required=x.id in self.data.get("learned",[]),
                                     guard=self.source_versions.get("napkin:"+x.id,""),
                                     revision=self.source_versions.get("napkin:"+x.id,"")) for x in learned]
                out.append(("Lessons (the napkin)", token if learned else "None that match this task."))
        else:
            if "rules" in chosen:
                out.append(("Rules", self.rules(diff)))
            if "lessons" in chosen:
                out.append(("Lessons (the napkin)", self.lessons(diff)))
        out += [("Task", self.data["task"])]
        if self.data.get("goal"):
            out.append(("Goal (the person agreed on it: stay inside it)", self.data["goal"]))
        out += [("Areas", self.areas_text())]
        if node.get("tools") == "write" and (gate := self.gate_text()):
            out.append(("Gate (what mush runs on your change)", gate))
        if known := self.features(diff):
            out.append(("Features (what the app does, and how to check it)" if diff is None else "Features that the change touches",
                        "\n\n".join(features.text(repo, items) for repo, items in known.items())))
        from mush import goals as goal_files
        fixed = goal_files.load(self.run) if (self.run.folder / goal_files.FILE).is_file() else None
        if fixed:
            out.append(("Test goals (fixed: only the person can change them; the result must meet each one)",
                        goal_files.text(fixed)))
        terms = self.terms()
        if terms:
            out.append(("Terms (the person's words in this task, and what they mean here)", terms))
        if "history" in chosen:
            out.append(("History (past plans and kept results)", memory.history(self.ws.root, set(self.data["areas"]))))
        if "codemap" in chosen:
            paths = [p for a in self.data["areas"] for p in self.config.data.get("areas", {}).get(a, {}).get("paths", [])]
            out.append(("Code map (existing functions and classes: reuse them)",
                        prompts.block("CODEMAP", "", memory.codemap(self.ws, paths or None))))
        if "chat" in chosen:
            out.append(("Chat (what was decided before the run)", prompts.block("CHAT", "", memory.chat(self.run.folder))))
        return out

    def gate_files(self) -> tuple[Path | None, dict[str, list[str]]]:
        """The gate files of the run's repos, staged once in the run folder (mounted read-only for a writer)."""
        from mush.gates import files as gate_files
        folder = self.run.folder / "gate-files"
        repos = list(self.data.get("repos") or {})
        with self.lock:
            if not folder.is_dir():
                gate_files.stage(self.ws, repos, folder)
                folder.mkdir(parents=True, exist_ok=True)
        copied = {r: sorted(p.relative_to(folder / r).as_posix() for p in (folder / r).rglob("*") if p.is_file())
                  for r in repos if (folder / r).is_dir()}
        return (folder if copied else None), copied

    def features(self, diff: str | None = None) -> dict[str, list[dict]]:
        """{repo: its features} from the feature maps (mush.features); with a diff, only the features it touches."""
        out = {}
        for repo in self.data.get("repos") or {}:
            try:
                items = features.load(self.ws.root, repo)
            except features.FeatureError as error:
                if str(error) not in self.data.setdefault("warnings", []):
                    self.data["warnings"].append(str(error))
                continue
            if diff is not None:
                items = features.touched(items, [name for where, name in map(self.split, scan.files(diff)) if where in (None, repo)])
            if items:
                out[repo] = items
        return out

    def feature_checks(self, label: str, diff: str) -> tuple[int, str]:
        """Use each touched feature like its user does: its `check`, where the gate runs. (how many ran, what failed)."""
        runner, asked = self.goal_runner(), [(repo, f) for repo, items in self.features(diff).items() for f in items if f.get("check")]
        failed = []
        for repo, f in asked[:features.CHECKS]:
            self.event(label, f"feature {f['id']}: {f['check']}")
            code, output = runner(repo, f["check"])
            if code != 0:
                failed.append(f"- {f['id']} ({f['what']}) does not work: `{f['check']}` "
                              + (f"ended with {code}" if code is not None else "could not run") + f"\n```\n{(output or '')[-1500:]}\n```")
        if len(asked) > features.CHECKS:
            self.event(label, "features not checked: " + ", ".join(f["id"] for _, f in asked[features.CHECKS:]))
        return min(len(asked), features.CHECKS), "\n".join(failed)

    def gate_tools(self) -> tuple[str, str] | None:
        """(repo, image): the writer image with the tools of that repo's gate, or None for the plain agent image."""
        return self.rt.tools(self.folder, list(self.data.get("repos") or {})) if self.rt.tools else None

    def gate_text(self) -> str:
        from mush.gates import files as gate_files
        _, copied = self.gate_files()
        text = gate_files.section(self.ws, list(self.data.get("repos") or {}), copied)
        if text and (tools := self.gate_tools()):
            text += (f"\n- Your container has the tools of the gate of {tools[0]}. Run the tests that your change touches before you end "
                     "the turn. A tool that needs the network or a service still fails.")
        return text

    def learn(self, items: list[str], source: str, signal: bool = True) -> None:
        """Lessons go to the napkin on their own (no question); one that came back is suggested as a rule."""
        items = [x for x in items if napkin.is_lesson(x)]
        if not items:
            return
        reached = napkin.add(self.ws, items, source)
        learned = self.data.setdefault("learned", [])   # lessons of this run reach every later prompt of the run
        for item in items:
            named = napkin.ID.search(item)
            key = named.group(1) if named else napkin.lesson_id(napkin.clean(item))
            if key not in learned:
                learned.append(key)
        self.event("napkin", f"{len(items)} lesson(s) from {source}")
        if signal:
            self.signal("memory.change", {"text": "\n".join(items), "kind": "lesson", "source": source})
        for lesson in reached:
            self.data.setdefault("suggest", []).append(napkin.suggestion(lesson))

    def known(self) -> list[tuple[str, str]]:
        """Findings the person refuted or accepted in an earlier review round of the same PR (`mush pr`)."""
        known = self.data.get("known")
        return [("Known decisions", prompts.block("DECISIONS", "", known))] if known else []

    # ------------------------------------------------------------ steps

    def ask(self, i: str, step: dict) -> dict:
        role = step["ask"]
        label = f"{self.label(i)} {role}"
        diff = self.latest("diff") or self.data.get("diff")
        sections = self.base_sections(diff if role in ("security", "review") else None)
        if role == 'critique':
            sections.append(('Plan', prompts.block('PLAN', '', self.latest('draft') or '')))
        if role == 'check':
            sections += self.check_prefix(diff or '')
        if role == "investigate":
            sections.append(("Reproduction", self.latest("evidence") or
                             "No gate fails: the bug is only described. Your reproduction test must expose it."))
        if role == "security":
            flags = self.latest("flags") or []
            sections += [("Flags", "\n".join(f"- {f}" for f in flags) or "None"),
                         ("Diff", prompts.block("DIFF", "", diff or ""))]
        if role == "review":
            sections += [("Pull request", prompts.block("PR", "", self.data.get("pr", ""))),
                         ("Diff", prompts.block("DIFF", "", diff or ""))]
            sections += self.known()
        prompt = self.build(role, sections)
        from mush.flows.nodes import minimum, requests

        asks = requests(self, role, prompt)
        if self.node.get('jobs'):
            replies, _ = self.gather_jobs(label, role, asks)
        else:
            replies = self.gather(label, role, asks)
        minimum(self, self.node, replies)
        result: dict = {"role": role, "replies": replies}
        if role == "security":
            result["severity"] = max((prompts.header(role, r["text"]).split()[-1] for r in replies), key=SEVERITY.index)
            result["summary"] = "\n\n".join(r["text"] for r in replies)
            if self.council and step.get("judge") and len(replies) > 1:
                result["summary"] = self.summarize(i, step["judge"], replies, diff or "")
            self.event(label, f"highest severity: {result['severity']}")
        return result

    def gather(self, label: str, role: str, asks: list[tuple[str, str, str | None]], required: bool = True) -> list[dict]:
        """(agent, prompt, job) asks in parallel, each in a new call: the usable replies. Fewer than asked is a
        degraded council and says so; none at all fails the run when the step needs a reply."""
        if not asks:
            return []
        self.event(label, f"asking {len(asks)} agent(s) in parallel")
        with ThreadPoolExecutor(max_workers=len(asks)) as pool:
            replies = [r for r in pool.map(lambda a: self.one_reply(label, role, a[0], a[1], a[2]), asks) if r]
        if not replies and required:
            raise Stop("failed", f"no valid {role} reply")
        self.event(label, f"{len(replies)} valid repl{'y' if len(replies) == 1 else 'ies'}")
        if self.council and len(replies) < len(asks):
            warning = (f"council degraded at step {label}: {len(replies)} of {len(asks)} {role} replies counted; "
                       f"the dropped ones are kept in {self.run.folder}")
            self.data.setdefault("warnings", []).append(warning)
            self.event(label, warning)
        return replies

    def gather_jobs(self, label: str, role: str, asks: list[tuple[str, str, str]],
                    spare: list[str] | None = None) -> tuple[list[dict], list[str]]:
        """Like gather, for asks that each have their own job. A job whose agent gave no usable reply is asked once
        more from another agent of the list (one that replied first). Returns the replies and the jobs that still
        have none: a missing job is never counted as an agreement (real run 2026-12-03: a critic timed out, the
        other agreed, and the plan went on as if both had). `spare`: more agents to ask again, for a single ask."""
        replies = self.gather(label, role, asks, required=False)
        done = {r["agent"] for r in replies}
        missing = [(agent, prompt, job) for agent, prompt, job in asks if job not in {r.get("job") for r in replies}]
        if missing:
            others = list(dict.fromkeys([*done, *(a for a, _, _ in asks), *(spare or [])]))
            retry = [(next((o for o in others if o != agent), agent), prompt, job) for agent, prompt, job in missing]
            self.event(label, "asking again for " + ", ".join(f"{job} ({agent})" for agent, _, job in retry))
            replies += self.gather(f"{label} again", role, retry, required=False)
        left = [job for _, _, job in asks if job not in {r.get("job") for r in replies}]
        for job in left:
            self.data.setdefault("missing", []).append(f"{role} {job} at step {label}")
            self.event(label, f"{job} has no reply: it did not run")
        return replies, left

    def one_reply(self, label: str, role: str, agent: str, prompt: str, job: str | None = None) -> dict | None:
        """One agent's usable reply, or None. A reply with no format line is asked once more with a reminder; when
        that reply still has none, the agent's `escalate` agent gets one try. A reply that is still unusable is kept
        in the run folder (dropped-<invocation>.md), never only counted."""
        attempt = 0
        while True:
            attempt += 1
            reminder = (prompts.format_reminder(role) if role in prompts.HEADERS else
                        f"\n\nStart your reply with {self.config.agents[self.agent_name].get('output', '')}\n")
            invocation, reply = self.call(role, agent, prompt if attempt == 1 else prompt + reminder,
                                          self.access(agent), job)
            if not reply.ok:
                self.keep_dropped(invocation, reply.text, reply.error)
                self.event(label, f"{invocation} dropped: {reply.error[:200]}")
                return None
            body = self.reply_body(role, reply.text)
            if body is not None:
                if body != prompts.clean(reply.text):
                    self.event(label, f"{invocation}: cut the text before the {role} format line")
                return {"id": invocation, "agent": reply.agent, "text": body, **({"job": job} if job else {})}
            self.keep_dropped(invocation, reply.text, f"no line in the {role} format")
            stronger = self.stronger(role, reply.agent, self.access(reply.agent)) if attempt == 2 else None
            self.event(label, f"{invocation} has no line in the {role} format" + (
                "; asking once more with a format reminder" if attempt == 1 else
                f"; asking the stronger agent {stronger}" if stronger else "; dropped"))
            if attempt >= 2 and not stronger:
                return None
            if stronger:
                self.switch(role, job, reply.agent, stronger, f"stuck: no reply in the {role} format after a reminder")
                agent = stronger

    def keep_dropped(self, invocation: str, text: str, why: str) -> None:
        path = self.run.folder / f"dropped-{invocation}.md"
        path.write_text(f"# Dropped: {invocation}\n\nWhy: {why[:500]}\n\n---\n\n{text}\n", encoding="utf-8", newline="\n")

    def labelled(self, replies: list[dict]) -> list[tuple[str, dict]]:
        order = list(replies)
        random.SystemRandom().shuffle(order)
        return [(chr(ord("A") + n), reply) for n, reply in enumerate(order)]

    def summarize(self, i: str, judge_role: str, replies: list[dict], diff: str) -> str:
        labelled = self.labelled(replies)
        reviews = "\n\n".join(prompts.block("REVIEW", label, r["text"]) for label, r in labelled)
        prompt = self.build(judge_role, [("Diff", prompts.block("DIFF", "", diff)), ("Reviews", reviews)],
                               first="# Security summary", jobs=(prompts.JUDGE_JOB["security"],))
        agent = self.agents_for(judge_role)[0]
        _, reply = self.call(judge_role, agent, prompt, self.access(agent))
        if not reply.ok:
            self.event(f"{self.label(i)} security", f"the judge's summary failed ({reply.error[:200]}); showing every review")
            return "\n\n".join(f"Review {label}:\n{r['text']}" for label, r in labelled)
        return prompts.clean(reply.text)

    def finding_index(self, labelled):
        try:
            if sum(len(r["text"]) for _, r in labelled) > handoffs.MAX_INLINE:
                raise handoffs.Invalid("Complete reviews exceed the inline limit. Split the review")
            return prompts.finding_index(labelled)
        except handoffs.Invalid as error:
            raise Stop("waiting", f"{error}. Rerun the review with one block per finding.") from error

    def judged_findings(self, role, agent, prompt, index):
        kind = "Check" if role == "check-judge" else "Review"
        for attempt in range(2):
            invocation, head, text = self.verdict(role, agent, prompt)
            decisions, errors = prompts.dispositions(text, index, kind)
            if not errors:
                return head, text, decisions
            missed = prompts.undecided_reviews(text, {k: "FINDINGS: 1" for k in dict.fromkeys(k[0] for k in index)})
            reason = "missing or conflicting finding decisions: " + ", ".join(errors[:20])
            if missed and kind == "Review":
                if attempt:
                    reason = f"no decision on the findings of Review {', '.join(missed)}, twice. " + reason
                else:
                    prompt += prompts.coverage_reminder(missed)
            self.keep_dropped(invocation, text, reason)
            prompt += f"\n\n# Missing decisions\n\n{reason}. Return the entire corrected verdict with one decision per ID."
        raise Stop("failed", reason + " after a second verdict")

    def judge(self, i: str, step: dict) -> dict:
        role = step["judge"]
        label = f"{self.label(i)} {role}"
        if role == "plan-judge":
            return self.plan_judge(label)
        replies = self.latest("replies")
        asked = self.latest("role")
        if self.v1 and role in ("review-judge", "check-judge") and len(replies) == 1:
            self.finding_index([("A", replies[0])])
        if not self.council and len(replies) == 1:   # one reply: nothing to merge (a PR review of several focuses has a judge)
            only = replies[0]
            self.event(label, "solo: no judge")
            result = {"verdict": only["text"], "pick": only["agent"]}
            if role == "judge":
                result["instructions"] = only["text"]
            return self.after_judge(role, result)
        labelled = self.labelled(replies)
        word = LABEL.get(asked, 'Reply')
        data = "\n\n".join(prompts.block(word.upper(), letter, r["text"]) for letter, r in labelled)
        sections = self.base_sections(self.data.get("diff") if role == "review-judge" else None)
        if role == "review-judge":
            sections += [("Pull request", prompts.block("PR", "", self.data.get("pr", ""))),
                         ("Diff", prompts.block("DIFF", "", self.data.get("diff", ""))), *self.known(),
                         ("Comment language", self.data.get("comments") or "English")]
        sections.append((f"{word}s", data))
        agent = self.agents_for(role)[0]
        self.event(label, f"judging {len(labelled)} anonymous {word.lower()}(s)")
        track = self.v1 and role in ("review-judge", "check-judge")
        if track:
            index = self.finding_index(labelled)
            sections.extend(prompts.finding_contract(index, "Check" if role == "check-judge" else "Review"))
        prompt = self.build(role, sections, judged=(f"{word}s", replies))
        if track:
            head, text, decisions = self.judged_findings(role, agent, prompt, index)
        else:
            invocation, head, text = self.verdict(role, agent, prompt)
        if not track and role == "review-judge":   # a verdict that skips a review is never a result: a CLEAN one would hide findings
            reviews = {letter: r["text"] for letter, r in labelled}
            missed = prompts.undecided_reviews(text, reviews)
            if missed:
                self.event(label, f"no decision on the findings of Review {', '.join(missed)}; asking the judge once more")
                self.keep_dropped(invocation, text, f"no decision on the findings of Review {', '.join(missed)}")
                invocation, head, text = self.verdict(role, agent, prompt + prompts.coverage_reminder(missed))
                missed = prompts.undecided_reviews(text, reviews)
            if missed:
                self.keep_dropped(invocation, text, f"no decision on the findings of Review {', '.join(missed)}")
                raise Stop("failed", f"the judge gave no decision on the findings of Review {', '.join(missed)}, twice; "
                                     f"its verdicts are in {self.run.folder} (dropped-*.md)")
        result = {"labels": {letter: r["id"] for letter, r in labelled}, "verdict": text, "head": head}
        if track:
            result["dispositions"] = decisions
        self.event(label, head)
        if role == "judge":
            if head == "VERDICT: REJECT":
                raise Stop("rejected", "the judge rejected every proposal: " + prompts.section(text, "Reasoning")[:500])
            pick = re.fullmatch(r"VERDICT: PICK ([A-Z])", head)
            chosen = dict(labelled).get(pick.group(1)) if pick else None
            result["pick"] = chosen["agent"] if chosen else None
            result["instructions"] = prompts.section(text, "Instructions for the writer") or text
        return self.after_judge(role, result)

    def verdict(self, role: str, agent: str, prompt: str) -> tuple[str, str, str]:
        """One call of a judge: (invocation, its VERDICT line, its text)."""
        invocation, reply = self.call(role, agent, prompt, self.access(agent))
        if not reply.ok:
            raise Stop("failed", f"the judge failed: {reply.error[:300]}")
        head = prompts.header(role, reply.text)
        if head is None:
            raise Stop("failed", "the judge's reply does not start with a VERDICT line")
        return invocation, head, prompts.clean(reply.text)

    def after_judge(self, role: str, result: dict) -> dict:
        if role in ("assess-judge", "review-judge"):
            name = "register.md" if role == "assess-judge" else "review.md"
            (self.run.folder / name).write_text(warning_lines(self.data) + result["verdict"] + "\n", encoding="utf-8",
                                                newline="\n")
            result["output"] = str(self.run.folder / name)
            self.event(role, f"wrote {self.run.folder / name}")
        return result

    def interview(self, i: str, step: dict) -> dict:
        """The planner asks only what the code and the register cannot answer; the answers come back to it.
        With --yes, or in the last round, it must decide and list its assumptions. Answers are kept in the run, so
        a resumed run does not ask them again."""
        label = f"{self.label(i)} {step['interview']}"
        qa: list[dict] = self.data.setdefault("interview", {}).setdefault(str(i), [])
        pending: list[str] = self.data.setdefault("interview_pending", {}).setdefault(str(i), [])
        rounds = int(step.get("rounds", 2))
        agent = self.planner("planner")
        self.answer(pending, qa, i)  # a resumed run asks only the questions left open
        for round_ in range(rounds + 1):
            alone = self.opts.yes or round_ == rounds
            register = self.latest("verdict")   # a plan flow with an assess step (a workspace's own) has a register
            sections = [*self.base_sections(), *([("Risk register", register)] if register else []),
                        ("Answers so far", "\n\n".join(f"Q: {x['q']}\nA: {x['a']}" for x in qa) or "None"),
                        ("The person", "Not available: ask nothing, decide and list your assumptions." if alone
                         else "Available. Ask the whole frontier of open decisions in this round, each with your "
                              "recommended answer.")]
            text = self.planner_reply(label, agent, self.build("planner", sections))
            head = prompts.header("planner", text)
            if head == "PLAN: READY" and (missing := self.debts_unanswered(text)):   # debts-on-done, for the plan
                self.event(label, "the plan does not answer " + ", ".join(missing) + "; asking once more")
                text = self.planner_reply(label, agent, self.build("planner", sections) + "\n\n" + debts_message(missing))
                head = prompts.header("planner", text)
                if head == "PLAN: READY" and (missing := self.debts_unanswered(text)):
                    raise Stop("failed", "the plan does not answer the open debts and issues " + ", ".join(missing)
                               + " (the built-in debts-on-done; `[hooks.debts-on-done] off = true` turns it off)")
            if head == "PLAN: READY":
                path = self.run.folder / "plan.md"
                path.write_text(f"# Plan: {self.data['task']}\n\n" + text.split("\n", 1)[-1].strip() + "\n",
                                encoding="utf-8", newline="\n")
                self.event(label, f"wrote {path}")
                return {"instructions": path.read_text(encoding="utf-8"), "output": str(path)}
            if alone:
                raise Stop("failed", "the planner gave no plan")
            questions = interview_questions(text)
            self.event(label, f"{len(questions)} question(s) for the person")
            pending[:] = questions
            self.answer(pending, qa, i)
        raise Stop("failed", "the planner gave no plan")

    def planner_reply(self, label: str, agent: str, prompt: str) -> str:
        """The planner's reply from its format line on. Like one_reply: text before the format line is cut, a reply
        with no format line is asked once more with a reminder, and every unusable reply is kept in the run folder
        (real plan run, 2026-12-02: a 17k-token plan was lost because of its first line)."""
        for attempt in (1, 2):
            invocation, reply = self.call("planner", agent,
                                          prompt if attempt == 1 else prompt + prompts.format_reminder("planner"),
                                          self.access(agent))
            if not reply.ok:
                self.keep_dropped(invocation, reply.text, reply.error)
                raise Stop("failed", f"the planner failed: {reply.error[:300]}")
            body = prompts.from_header("planner", reply.text)
            if body is not None:
                if body != prompts.clean(reply.text):
                    self.event(label, f"{invocation}: cut the text before the planner format line")
                return body
            self.keep_dropped(invocation, reply.text, "no line in the planner format")
            self.event(label, f"{invocation} has no line in the planner format"
                       + ("; asking once more with a format reminder" if attempt == 1 else ""))
        raise Stop("failed", f"the planner gave no plan and no QUESTIONS line; its replies are kept in {self.run.folder}")

    def answer(self, pending: list[str], qa: list[dict], nid: str) -> None:
        from mush.flows.nodes import ask

        while pending:
            question, _, recommended = pending[0].partition(RECOMMENDED)
            node = {'id': f'{nid}-q{len(qa)}', 'answer': 'text',
                    'ask': question + (f"{RECOMMENDED}{recommended} (answer yes to accept)" if recommended else ''),
                    'default': recommended or '(no answer: decide yourself)'}
            try:
                answer = ask(self, node, None)['answer']
            except Stop as stop:
                raise Stop(stop.status, 'the planner has questions; ' + stop.reason) from None
            if recommended and answer.strip().lower() in ('y', 'yes'):
                answer = f"yes: {recommended}"
            pending.pop(0)
            qa.append({"q": question, "a": answer})
            self.run.save()

    def planner(self, role: str = "draft") -> str:
        if not self.council:
            return self.data["agent"]
        value = self.config.model_of(role_agent(self.config.agents, role), "judge", role=role)
        names = [value] if isinstance(value, str) else list(value or [])
        return names[0] if names else next(n for n, a in self.config.data.get("models", {}).items() if "cli" in a)

    # ------------------------------------------------------------ build: plan, critique, final plan

    def draft(self, i: str, step: dict) -> dict:
        """One planner writes the plan and its group; a different agent writes the code (`choose_writer`)."""
        label = f"{self.label(i)} draft"
        from mush import plans
        planned = plans.for_task(self.ws, self.data["task_id"]) if self.data.get("task_id") else None
        if planned:   # the task is a ticket of an approved plan: build from it, no draft call (plans/flows.md step 5)
            self.data["group"] = self.opts.group or "NC"   # the diff raises it (change_group)
            self.event(label, f"the task {self.data['task_id']} comes from an approved plan: no draft call")
            return {"draft": planned, "planner": None, "group": self.data["group"], "instructions": planned}
        agent = self.planner()
        reply = self.one_reply(label, "draft", agent, self.build("draft", self.base_sections()))
        if reply is None:
            raise Stop("failed", f"the planner gave no plan; its replies are kept in {self.run.folder}")
        head, _, body = reply["text"].partition("\n")
        group = self.opts.group or head.split()[-1]
        agent = reply["agent"]  # a fallback planner wrote it: it does not write its own plan
        self.data["group"] = group
        self.event(label, f"{agent} wrote the plan; group {group}" + (" (your --group)" if self.opts.group else ""))
        return {"draft": body.strip(), "planner": agent, "group": group, "instructions": body.strip()}

    def critique(self, label: str) -> dict:
        """One critic checks the plan (NC: none). Its problems go to the writer with the plan, and the writer checks
        each against the code: no plan judge call and no second critic (2026-12-06: each was a full call on the
        same plan). The person sees the plan and the problems at approval."""
        agent = self.agents_for("critique")[0]
        plan_text = self.latest("draft") or self.latest("instructions") or ""
        sections = [*self.base_sections(), ("Plan", prompts.block("PLAN", "", plan_text)),
                    ("Your job", self.job_text(CRITIC_JOB))]
        others = [a for a in self.agents_for("critique") if a != agent]
        replies, missing = self.gather_jobs(label, "critique", [(agent, self.build("critique", sections),
                                                                 CRITIC_JOB)], others)
        result = {"role": "critique", "replies": replies, "missing": missing}
        problems = [r for r in replies if prompts.header("critique", r["text"]) != "CRITIQUE: AGREE"]
        if problems:
            reply = prompts.clean(problems[0]["text"])
            text = prompts.section(reply, "Problems") or reply
            plan_file = self.run.folder / "plan.md"
            if self.data["flow"] == "plan" and plan_file.is_file():   # the person approves the plan with its review
                with plan_file.open("a", encoding="utf-8", newline="\n") as file:
                    file.write(f"\n## Plan review\n\n{text}\n")
            result["instructions"] = (
                f"{plan_text}\n\n## Plan critique\n\nAnother agent checked this plan and reports "
                "the problems below. Check each one against the code. Apply each that holds, with the smallest "
                "change to the plan. For each that does not hold, write one line under `## Changes`: the problem "
                f"and the `path:line` that refutes it.\n\n{text}")
            self.event(label, "the writer gets the plan and the critic's problems")
        return result

    def plan_judge(self, label: str) -> dict:
        """The judge merges the plan and the critiques into one plan. No judge call when every critic agrees."""
        replies = self.latest("replies") or []
        missing = self.latest("missing") or []
        if not self.council or not replies or all(prompts.header("critique", r["text"]) == "CRITIQUE: AGREE"
                                                  for r in replies):
            why = graph.SOLO_SKIP if not self.council else "no critique" if not replies else \
                "every critic that replied agrees" if missing else "every critic agrees"
            self.event(label, f"skipped: {why}")
            return graph.skip(why)
        labelled = self.labelled(replies)
        data = "\n\n".join(prompts.block("CRITIQUE", letter, r["text"]) for letter, r in labelled)
        sections = [*self.base_sections(), ("Plan", prompts.block("PLAN", "", self.latest("draft") or "")),
                    ("Critiques", data)]
        agent = self.agents_for("plan-judge")[0]
        self.event(label, f"judging {len(labelled)} anonymous critique(s)")
        _, reply = self.call("plan-judge", agent, self.build("plan-judge", sections, judged=("Critiques", replies)),
                             self.access(agent))
        if not reply.ok:
            raise Stop("failed", f"the plan judge failed: {reply.error[:300]}")
        head = prompts.header("plan-judge", reply.text)
        if head is None:
            raise Stop("failed", "the plan judge's reply does not start with a PLAN line")
        text = prompts.clean(reply.text)
        self.event(label, head)
        if head == "PLAN: REJECTED":
            raise Stop("rejected", "the judge rejected the plan: " + prompts.section(text, "Reasoning")[:500])
        return {"labels": {letter: r["id"] for letter, r in labelled}, "verdict": text, "head": head,
                "instructions": prompts.section(text, "Instructions for the writer") or text}

    def approve(self, i: str, step: dict) -> dict:
        text = self.latest("instructions") or self.latest("verdict") or ""
        self.rt.say(f"\n{text}\n")
        for item in self.data.get("missing", []):
            self.rt.say(f"not checked: {item} (no agent gave a usable reply)")
        if self.data.get("group") or self.data.get("size"):
            self.rt.say(f"Group: {self.group()} (NC: no critic, one reviewer; C: one critic, two reviewers). "
                        "`--group` sets it yourself.")
        self.rt.say(f"Areas:\n{self.areas_text()}")
        if self.data["flow"] == "plan":
            areas = prompts.section(text, "Areas")
            if areas:
                self.rt.say(f"The plan names these areas; each lead must agree:\n{areas}")
        self.ask_person(f"{self.label(i)} approve", "approve and continue?", self.opts.yes)
        return {"approved": True}

    def ask_person(self, label: str, question: str, yes: bool) -> None:
        if yes:
            self.event(label, f"{question} yes (--yes)")
            return
        answer = self.prompt(self.rt.confirm, question)
        if answer is None:
            raise Stop("waiting", f"{question} Resume with `mush {self.data['flow']} --resume {self.run.id}` "
                                  "in a terminal, or add --yes")
        if not answer:
            raise Stop("stopped", f"not approved: {question}")
        self.event(label, f"{question} yes")

    def choose_writer(self) -> str:
        writers = [name for name, spec in self.config.data.get("models", {}).items() if spec.get("cli") in WRITING_CLIS]
        if not writers:
            raise Stop("failed", "no model can write: add a claude or codex model")
        if not self.council and self.data["agent"] in writers:
            return self.data["agent"]
        planner = self.latest("planner")  # the planner never writes its own plan, when another agent can
        if planner and any(not self.same(w, planner) for w in writers):
            writers = [w for w in writers if not self.same(w, planner)]
        setting = self.node.get("model") or self.config.model_of(getattr(self, "agent_name", "writer")) or WINNER
        if setting == "auto":
            from mush import pick
            setting = next((n for n in pick.order(self.config, "write") if n in writers
                            and pick.blocked(self.config, n, "write") is None), None) or WINNER
        if self.council and setting != WINNER:
            if setting in writers:
                return setting
            self.event("write", f"agents.writer.model = {setting} is the planner; another model writes")
        if self.latest("pick") in writers:
            return self.latest("pick")
        counts = runs.writes_per_agent(self.ws)
        return min(writers, key=lambda name: (counts.get(name, 0), writers.index(name)))

    def write(self, i: str, step: dict, instructions: str | None = None, key: str | None = None,
              writer: str | None = None) -> dict:
        """One writer and the gate after each attempt. The review loop passes its fixes as `instructions`, its own
        attempts `key` and the writer of the change."""
        role = step["write"]
        label = f"{self.label(i)} {role}"
        writer = writer or self.choose_writer()
        attempts = self.data.setdefault("attempts", {}).setdefault(key or str(i), [])
        test = self.latest("test") if step.get("keep_test") else None
        retries = int(step.get("retries", 0))
        loop = retries + 1
        most = 1 if not retries else 2 * loop + 1   # the repair ladder: same model, stronger model, premise check
        while len(attempts) < most:
            sections = [*self.base_sections(),
                        ("Instructions for the writer", instructions or self.latest("instructions") or "")]
            if attempts:   # C17: a ledger line per earlier attempt, the last attempt in full (never all in full)
                last = attempts[-1]
                ledger = "\n".join(f"- Attempt {a['n']}: {a['result']} — {ledger_reason(a['gate'])}" for a in attempts[:-1])
                sections.append(("Earlier attempts", (f"Ledger of the earlier attempts:\n{ledger}\n\n" if ledger else "")
                                 + f"### Attempt {last['n']} (the last one)\n\nResult: {last['result']}\n\n"
                                 f"Gate output:\n\n```\n{last['gate']}\n```"))
            if self.policy.get("stalls"):
                from mush.intelligence.advice import stall
                action = stall(attempts)
                if action == "replan" and not attempts[-1].get("paused"):
                    attempts[-1]["paused"] = True
                    self.run.save()
                    raise Stop("waiting", "Patch oscillation with the same failing check. Replan before resuming.")
                if action:
                    sections.append(("Retry contract", "Name a different hypothesis, identify new evidence and test "
                                      "one change. Do not repeat the previous patch or weaken the checks."))
            step_rung = rung(len(attempts), loop) if retries else LADDER[0]
            self.event(label, f"attempt {len(attempts) + 1} of {most}" + (f" ({step_rung})" if retries else ""))
            stronger = self.stronger(role, writer, Access.WRITE) if retries and len(attempts) == loop else None
            if stronger:  # the gate failed `loop` times: a stronger writer tries, with the ledger, not the chain
                self.switch(role, None, writer, stronger, f"stuck: the gate failed after {len(attempts)} attempt(s)")
                self.signal("agent.stuck", {"text": f"the gate failed after {len(attempts)} attempt(s)", "model": writer,
                                            "try": len(attempts) + 1})
                writer = stronger
            if step_rung == LADDER[2]:
                sections.append(("Premise check", PREMISE))
            before = agents.snapshot(self.folder)  # edits already in the trail are not this agent's
            invocation, reply = self.call(role, writer, self.build(role, sections), Access.WRITE)
            writer = reply.agent  # a fallback writer keeps the change: it gets the review's fixes
            diff = agents.diff(self.folder)
            own = agents.diff(self.folder, since=before)
            protected = self.protected(agents.changed_paths(self.folder, before))
            if protected:
                agents.restore(self.folder, before, paths=protected)
                message = 'protected paths changed: ' + ', '.join(protected)
                attempts.append({'n': len(attempts) + 1, 'result': message, 'gate': message})
                self.run.save()
                self.event(label, message)
                continue
            head = self.reply_header(role, reply.text) if reply.ok else None
            if head and head.endswith("STOPPED"):
                why = prompts.section(reply.text, "Why") or prompts.section(reply.text, "Not done")
                raise Stop("stopped", f"the {role} agent stopped: {why[:500]}")
            dependencies = prompts.lines_with(reply.text, "DEPENDENCY:") if reply.ok else []
            installed, manual, install_error = self.install(label, dependencies, diff)
            if installed:
                diff = agents.diff(self.folder)  # the lockfiles changed
                own = agents.diff(self.folder, since=before)
            hits = scan.secrets(diff)
            if hits:
                raise Stop("blocked", "a secret in the diff: " + "; ".join(hits) + "; remove it from the trail")
            if test and file_hash(self.folder / test["path"]) != test["sha"]:
                raise Stop("stopped", f"the writer changed the reproduction test {test['path']}")
            hook_ok, hook_output = hooks.run(self, self.node.get('after', []), own)
            if self.node.get('after'):
                diff = agents.diff(self.folder)
                own = agents.diff(self.folder, since=before)
            if hook_ok and (role == "test-first" or step.get('red')):
                return self.red(label, reply, own)
            note = head or (f"the writer failed: {reply.error[:300]}" if not reply.ok else "no RESULT line")
            if not reply.ok and own.strip() and health.classify(reply.error) == "stuck":
                note += "; its partial edits stay in the trail: continue them, do not start again"
            from mush import triggers
            done = None
            if hook_ok and not install_error and own.strip() and head and head.endswith("DONE"):
                done = triggers.failed(self.signal("agent.done", {"text": reply.text[:4000], "files": scan.files(own),
                                                                  "model": writer, "try": len(attempts) + 1}))
            if not hook_ok:
                gate = GateRun(False, hook_output)
            elif done:   # a trigger on agent.done failed: its output is this attempt's gate output
                gate = GateRun(False, f"the {done['flow']} trigger failed on agent.done:\n{done.get('output', '')}")
            elif install_error:
                gate = GateRun(False, install_error)
            elif not own.strip():
                gate = GateRun(False, "the writer changed nothing")
            elif step.get("gate"):
                gate = self.gate_run(label, block=True)
            else:
                gate = GateRun(True, "")
            if gate.ok and own.strip():   # the built-in proof-on-done: the result against the fixed test goals
                proved, why = self.proof(label, writer)
                if not proved:
                    gate = GateRun(False, "the proof check failed: the result does not meet the fixed test goals\n" + why)
            if gate.ok and own.strip():   # the built-in debts-on-done: each open debt and issue is answered
                missing = self.debts_unanswered(reply.text)
                if missing:
                    gate = GateRun(False, debts_message(missing))
            attempts.append({"n": len(attempts) + 1, "result": note, "gate": tail(gate.output), "gate_ok": gate.ok})
            if self.policy.get("tracking"):
                from mush.intelligence import digest
                from mush.intelligence.advice import profile
                attempts[-1].update(call=invocation, patch=digest(diff), verified=bool(step.get("gate") and gate.outcomes),
                                    gate_revision=digest([self.config.data.get("gate"), self.gate_text()]),
                                    advice=profile(self.data["task"], list(scan.files(diff)), self.risk_reasons(diff), self.data.get("areas",[])))
            self.run.save()
            if gate.ok:
                flags = scan.weakened(diff)
                for flag in flags:
                    self.event(label, f"flag: {flag}")
                outside = self.outside(diff)
                if outside:
                    self.event(label, "the diff leaves the named areas: " + ", ".join(outside))
                if len(attempts) > 1:  # a later attempt fixed what an earlier one broke
                    self.learn(napkin.items(prompts.section(reply.text, "Lesson")), "a fixed gate failure")
                self.found_debts(reply.text, "the writer")
                return {"writer": writer, "diff": diff, "flags": flags, "outside": outside,
                        "handoff": self.writer_handoff(reply.text),
                        "dependencies": dependencies, "installed": installed, "manual": manual,
                        "gate_status": "skipped" if self.v1 and not step.get("gate") else "passed",
                        "gate": [asdict(o) | {"stamp": None} for o in gate.outcomes]}
            self.event(label, "the gate failed" if own.strip() else "nothing changed")
        ledger = "; ".join(f"{a['n']}: {ledger_reason(a['gate'])}" for a in attempts[-3:])
        raise Stop("failed", f"the gate failed after {len(attempts)} attempt(s)"
                             + (" (same model, stronger model, premise check)" if retries else "")
                             + f"; the person decides. Last attempts: {ledger}. The edits stay in the trail")

    # ------------------------------------------------------------ free mode (plans/triggers.md, step 3)

    def free(self, i: str, step: dict) -> dict:
        """One agent session does the whole task, turn by turn (`mush do`). Each turn ends with a header: DONE runs
        the checks (the built-in gate-on-done and review-on-done, then the workspace's agent.done triggers) and a
        failed check goes back to the agent as its next input; ASK asks the person; PUSH is DONE plus a note to push
        with `mush pr`; STUCK, a check that failed `loop` times, or no change for NO_PROGRESS turns climbs the stuck
        ladder: the same model with more effort, a stronger model, then the person."""
        from mush import triggers
        label = f"{self.label(i)} work"
        state = self.data.setdefault("free", {"turns": [], "fails": {}, "session": None, "cli": None, "ladder": 0,
                                              "idle": 0, "writer": None})
        writer = state["writer"] or self.choose_writer()
        state["writer"] = writer
        self.data["session_writer"] = writer
        turns, limit = int(step.get("turns", 30)), int(step.get("loop", 2))
        folder = self.run.folder / "session"
        message = state.pop("next", None)   # what mush tells the agent this turn (None: the first turn)
        handoff = None
        from mush import goals as goal_files
        # the test goals first, in the same session (plans/proof.md): no extra call, no second copy of the context
        if "goals" not in state:
            state["goals"] = "on" if goal_files.step_on(self.config.data) and not (self.data.get("goals") or {}).get("version") else "off"
            state["goal_tries"] = 0
        if state["goals"] == "on" and message is None:
            message = goal_files.FIRST_TURN
        if not state["turns"] and "goal-on-start" not in triggers.turned_off(self.config.data) and not state.get("intake"):
            state["intake"] = "on"   # the built-in goal-on-start: the goal first, then the code
            from mush.flows import tasktemplate
            open_end = tasktemplate.no_done_when(self.data["task"]) and not self.data.get("goals")
            if self.data.get("goal"):
                lines = [HAS_GOAL, *([NO_DONE_WHEN] if open_end and "done when" not in self.data["goal"].lower() else [])]
            elif open_end and not self.opts.yes and not self.data.get("fix_items"):
                state["goal"], lines, message = "open", [GOAL_TURN], None   # the test goals (FIRST_TURN) come after the yes
            else:   # the task says how to check it, or nobody wants a question (--yes)
                lines = [INTAKE, *([NO_DONE_WHEN] if open_end else [])]
            message = "\n\n".join([*lines, *([message] if message else [])])
        if state.get("ask"):   # resumed after an ASK that nobody answered: ask again
            answer = self.free_answer(i) or (self.rt.ask(state["ask"]) if self.rt.ask else None)
            if answer is None:
                raise Stop("waiting", f"the agent asks: {state['ask']} Resume with `mush do --resume {self.run.id}` "
                                      "in a terminal to answer")
            question = state.pop("ask")
            message = self.goal_answer(state, answer) if state.get("goal_text") else self.answered(state, question, answer)
        while len(state["turns"]) < turns:
            n = len(state["turns"]) + 1
            cli = self.config.models[writer].get("cli")
            resume = bool(state["session"] and state["cli"] == cli)
            session = {"dir": str(folder / cli), "cli": cli, "id": state["session"] if resume else None, "resume": resume}
            if cli == "claude" and not session["id"]:
                session["id"] = str(uuid.uuid4())
            if resume and message:   # the agent remembers the task: only the news
                prompt = message
            else:                    # a new session: the whole prompt, and the news at the end
                # the person's answers stay in every new session: a failed turn or a switch must not lose them
                answers = "\n\n".join(f"Q: {x['q']}\nA: {x['a']}" for x in state.get("answers", []))
                news = None if message and message.startswith(ANSWER_HEAD) else message
                prompt = self.build("free", [*self.base_sections(), *([("Handoff", handoff)] if handoff else []),
                                             *([("The person's answers", answers)] if answers else []),
                                             *([("From mush", news)] if news else [])])
            before = agents.snapshot(self.folder)
            self.event(label, f"turn {n} of at most {turns} ({writer})")
            _, reply = self.call("free", writer, prompt, Access.WRITE, session=session)
            if reply.agent != writer:   # a fallback took the turn: it keeps the work, with its own session
                writer = state["writer"] = self.data["session_writer"] = reply.agent
            reply_cli = self.config.models.get(reply.agent, {}).get("cli")
            if reply.session:
                state["session"], state["cli"] = reply.session, reply_cli
            own = agents.diff(self.folder, since=before)
            head = prompts.header("free", reply.text) if reply.ok else None
            word = (head or "").split(":")[0]
            state["turns"].append({"n": n, "model": writer, "head": head or ("failed" if not reply.ok else "no header"),
                                   "files": scan.files(own)})
            state["idle"] = 0 if own.strip() or word == "ASK" else state["idle"] + 1
            state.setdefault("states", []).append(hashlib.sha256(agents.diff(self.folder).encode("utf-8")).hexdigest()[:12])
            if reply.ok and word != "GOAL" and not self.data.get("done_when") and (done_when := prompts.section(reply.text, "Done when")):
                self.data["done_when"] = done_when.strip()
                self.data["task"] = f"{self.data['task']}\n\nDone when (written by the agent at the start): {done_when.strip()}"
                self.event("intake", f"Done when: {done_when.strip()[:300]}")
            self.run.save()
            if hits := scan.secrets(agents.diff(self.folder)):
                raise Stop("blocked", "a secret in the diff: " + "; ".join(hits) + "; remove it from the trail")
            if reply.ok:
                self.propose_lessons(napkin.items(prompts.section(reply.text, "Lesson")))
                self.found_debts(reply.text, "the free agent")
            if reply.ok and state.get("goal") == "open" and word in ("GOAL", "DONE", "PUSH", "GOALS"):
                state["idle"] = 0
                parts = {t: (prompts.section(reply.text, t) or "").strip() for t in ("Goal", "Not part of it", "Done when")}
                if word != "GOAL" or not parts["Goal"]:
                    message = "The person did not agree on a goal yet. Do not go on with the code.\n\n" + GOAL_TURN
                    state["goal_misses"] = state.get("goal_misses", 0) + 1
                    if state["goal_misses"] < 2:
                        continue
                    state["goal"] = "none"   # two tries: the work goes on, and the person still accepts it at the end
                    self.event("goal", "the agent gave no goal in two turns")
                    if word == "GOAL":
                        message = "Go on with the task."
                        continue
                else:
                    state["goal_text"] = parts
                    question = goal_question(parts)
                    answer = self.free_answer(i) or (self.rt.ask(question) if self.rt.ask else None)
                    if answer is None:
                        state["ask"] = question
                        raise Stop("waiting", f"{question} Resume with `mush do --resume {self.run.id} --answer \"yes\"`, or give the change as the answer")
                    message = self.goal_answer(state, answer)
                    continue
            if reply.ok and state["goals"] == "on" and word in ("GOALS", "DONE", "PUSH"):
                message = self.free_goals(label, state, head, reply.text, before, writer)
                state["idle"] = 0
                continue
            stuck = ""
            if not reply.ok and health.classify(reply.error) in ("quota", "login"):
                # the subscription is down, not the agent: no ladder (a stronger model of it fails the same way)
                writer, handoff = self.other_subscription(label, writer, reply.error)
                state["writer"] = self.data["session_writer"] = writer
                state["session"], state["fails"], state["idle"] = None, {}, 0
                message = None
                continue
            if not reply.ok:
                stuck = f"the call failed: {reply.error[:300]}"
            elif word in ("DONE", "PUSH"):
                failed = triggers.failed(self.free_checks(label, writer, reply.text, n))
                if failed is None:
                    if word == "PUSH":
                        self.signal("before.push", {"text": "the agent asks to push", "model": writer})
                    self.ask_person("free", "the agent says the task is done and every check passed; accept the change?",
                                    self.opts.yes)
                    diff = agents.diff(self.folder)
                    return {"writer": writer, "diff": diff, "turns": n, "gate_status": state.get("gate", "skipped"),
                            "summary": prompts.section(reply.text, "Changes") or (reply.text.splitlines()[1:2] or [""])[0],
                            **({"push": f"push it with `mush pr {self.data['trail']}`"} if word == "PUSH" else {})}
                key = failed["flow"]
                state["fails"][key] = state["fails"].get(key, 0) + 1
                if state["fails"][key] >= (1 if state["ladder"] >= 2 else limit):   # the premise check gets one try
                    stuck = f"the {key} check failed {state['fails'][key]} times"
                else:
                    message = (f"mush ran its checks after your {word}. The {key} check failed "
                              f"({state['fails'][key]} of {limit}):\n\n{failed.get('output', '')}\n\n"
                              "Fix the cause, then end the turn with DONE again.")
            elif word == "ASK" and question_count(ask_text(head, reply.text)) > ASK_MAX:
                message = (f"Ask the person at most {ASK_MAX} questions at once, each with your recommended answer. "
                           "Find the rest in the repo and the memory, or decide it and say what you assumed. Then "
                           "end the turn with ASK again, or go on with the task.")
            elif word == "ASK":
                question = ask_text(head, reply.text)
                answer = self.free_answer(i) or (self.rt.ask(question) if self.rt.ask else None)
                if answer is None:
                    state["ask"] = question
                    raise Stop("waiting", f"the agent asks: {question} Resume with `mush do --resume {self.run.id}` "
                                          "in a terminal to answer")
                message = self.answered(state, question, answer)
            elif word == "STUCK":
                stuck = head.split(":", 1)[1].strip() or "the agent says it is stuck"
            else:
                message = ("Your reply has no first line mush knows. The first line must be exactly one of: DONE, PUSH, "
                          "ASK: <question>, STUCK: <why>. Go on with the task, then end the turn that way.")
            if not stuck and state["idle"] >= NO_PROGRESS:
                stuck = f"no change in the trail for {state['idle']} turns"
            if not stuck and ping_pong(state["states"]):
                stuck = f"the trail switched between the same two states for {PING_PONG} turns"
                state["states"] = []
            if stuck:
                writer, handoff, message = self.stuck_ladder(label, state, writer, stuck)
                self.data["session_writer"] = writer
        raise Stop("stopped", f"the agent used all {turns} turns; the edits stay in the trail")

    def answered(self, state: dict, question: str, answer: str) -> str:
        state.setdefault("answers", []).append({"q": question, "a": answer})
        return (f"{ANSWER_HEAD} ({question}):\n\n{answer}"
                + ("\n\nThe goal is still open: end this turn with `GOAL` and its sections." if state.get("goal") == "open" else ""))

    def goal_answer(self, state: dict, answer: str) -> str:
        """goal-on-start: the person's answer to the goal. A yes saves it in the run and in the task; other words change it."""
        parts = state.pop("goal_text")
        if not AGREED.fullmatch(answer.strip()):
            return (f"The person did not say yes to the goal. Their answer:\n\n{answer}\n\nChange the goal, and end the turn with "
                    "`GOAL` and its sections again. Change no file yet.")
        state["goal"] = "agreed"
        done_when = parts["Done when"]
        self.data["goal"] = "\n\n".join([parts["Goal"], *(f"{t}: {parts[t]}" for t in ("Not part of it", "Done when") if parts[t])])
        if done_when:
            self.data["done_when"] = done_when
            self.data["task"] = f"{self.data['task']}\n\nDone when (agreed with the person): {done_when}"
        self.event("goal", f"agreed: {parts['Goal'][:300]}")
        if self.data.get("task_id"):
            from mush import tasks
            try:
                if not tasks.get(self.ws, self.data["task_id"]).goal:
                    tasks.set_goal(self.ws, self.data["task_id"], self.data["goal"])
            except (tasks.TaskError, OSError) as error:
                self.event("goal", f"not saved in the task: {error}")
        self.run.save()
        from mush import goals as goal_files
        return ("The person agreed on the goal. Stay inside it. " + (goal_files.FIRST_TURN if state["goals"] == "on" else
                "Do the task now, and end the turn with `DONE` when each \"Done when\" is met."))

    def goal_check(self, label: str, writer: str, diff: str) -> tuple[str, str, str]:
        """proof-on-done for a run with no fixed test goals: a judge compares the change with the agreed goal, or with the
        "Done when" of the task. A judge that cannot run does not send the agent back; the record says so."""
        from mush import goals as goal_files
        from mush.flows import tasktemplate
        done_when = self.data.get("done_when") or ("" if tasktemplate.no_done_when(self.data["task"]) else tasktemplate.parse(self.data["task"])["Done when"])
        goal = self.data.get("goal") or ""
        checks = [x.strip().removeprefix("- ").strip() for x in done_when.splitlines() if x.strip(" -*")][:8]
        asked = [*([("goal", goal), ("scope", "The change does nothing that the goal says is not part of it.")] if goal else []),
                 *((f"d{n}", text) for n, text in enumerate(checks, 1))]
        if not asked:
            return "done", "the task has no goal and no \"Done when\"", ""
        try:
            found = self.judge_goals(writer, [{"id": k, "text": t} for k, t in asked], diff)
        except (RuntimeError, handoffs.Invalid) as error:
            self.data.setdefault("warnings", []).append(f"the goal was not checked: {str(error)[:200]}")
            return "done", f"the goal check could not run: {str(error)[:200]}", ""
        results = [{"id": k, "text": t, "check": "judge", "status": found.get(k, ("failed", ""))[0],
                    "output": found.get(k, ("", "the goal judge gave no verdict for it"))[1]} for k, t in asked]
        failed = [r for r in results if r["status"] == "failed"]
        self.data.setdefault("goal_checks", []).append({"ok": not failed, "results": results})
        self.event(label, f"goal check: {len(results) - len(failed)} of {len(results)} met")
        if not failed:
            return "done", f"the goal is met ({len(results)} checks)", ""
        return "failed", f"{len(failed)} of {len(results)} goal checks not met", goal_files.report({"results": results})

    def judge_goals(self, writer: str | None, asked: list[dict], change: str) -> dict:
        from mush import goals as goal_files
        names = self.agents_for("goal-judge")
        chosen = next((n for n in names if not self.same(n, writer)), names[0])
        if self.v1 and len(change) > handoffs.MAX_INLINE:
            raise handoffs.Invalid("Proof needs the complete diff. Split the change before judging.")
        listed = "\n".join(f"- {g['id']}: {g['text']}" for g in asked)
        sections = [*self.base_sections(change), ("Goals to check", prompts.block("GOALS", "", listed)),
                    ("The change", prompts.block("DIFF", "", change if self.v1 else change[-60000:]))]
        _, reply = self.call("goal-judge", chosen, self.build("goal-judge", sections), self.access(chosen))
        if not reply.ok or prompts.header("goal-judge", reply.text) is None:
            raise RuntimeError(f"the goal judge gave no GOALS line: {(reply.error or reply.text)[:200]}")
        return goal_files.verdicts(reply.text)

    def propose_lessons(self, lessons: list[str]) -> None:
        """Free mode: the built-in yes-on-memory (it cannot be turned off). The person keeps the agent's lessons, or
        not; `--yes` keeps them; with nobody to ask they stay in the run (`proposed_lessons`), not in the napkin."""
        from mush import triggers
        lessons = [x for x in lessons if napkin.is_lesson(x)]
        if not lessons:
            return

        def ask() -> tuple[str, str, str]:
            if self.opts.yes:
                return "done", "kept (--yes)", ""
            answer = self.rt.confirm("keep these lessons in the napkin?\n- " + "\n- ".join(lessons))
            if answer:
                return "done", "the person said yes", ""
            if answer is None:
                self.data.setdefault("proposed_lessons", []).extend(lessons)
                return "failed", "nobody to ask: kept in the run, not in the napkin", ""
            return "failed", "the person said no", ""
        results = self.signal("memory.change", {"text": "\n".join(lessons), "kind": "lesson", "source": "the free agent",
                                                "builtin": [("yes-on-memory", ask)]})
        if results and not triggers.failed(results):
            self.learn(lessons, "the free agent", signal=False)

    def found_debts(self, text: str, source: str) -> None:
        """`## Issue`, `## Debt` and `## Fixes` of a reply (plans/core.md, B). An issue is saved on its own; a debt
        after the person's yes (the built-in yes-on-memory); the ids in `## Fixes` are closed when the run ends done."""
        from mush import debts, triggers
        task_id = self.data.get("task_id")
        found_issues = [i for i in debts.items(prompts.section(text, "Issue")) if not debts.repeats(i.summary, "issue")]
        found_debts = [d for d in debts.items(prompts.section(text, "Debt")) if not debts.repeats(d.summary, "debt")]
        fixed = debts.fixes(prompts.section(text, "Fixes"))
        left = debts.items(prompts.section(text, "Left for later"))
        if left:   # parts of the task left on purpose: they become debts when `mush pr` opens the PR
            kept = {x["summary"] for x in self.data.get("left", [])}
            self.data.setdefault("left", []).extend(
                {"summary": i.summary, "why": i.why, "fix_when": i.fix_when, "files": i.files} for i in left
                if i.summary not in kept)
        if fixed:
            self.data["fixes"] = sorted(set(self.data.get("fixes", [])) | set(fixed))
        if self.data.get("fix_items"):
            from mush import fixnow
            self.data.setdefault("not_real", {}).update(fixnow.not_real(prompts.section(text, "Not a problem")))
        if not task_id or not (found_issues or found_debts):
            return
        area = (self.data.get("areas") or [""])[0]
        seen = self.data.setdefault("debt_texts", [])   # a free agent may repeat a section in a later turn
        known = {napkin.normal(str(n.get("summary"))) for n in debts.all_items(self.ws, "issue", open_only=True)}
        found_issues = [i for i in found_issues if i.summary not in seen and napkin.normal(i.summary) not in known]
        found_debts = [d for d in found_debts if d.summary not in seen]
        for item in found_issues:
            try:
                new = debts.add(self.ws, "issue", item, task_id, "agent", area, f"Found by {source} in run {self.run.id}.",
                                [f"run:{self.run.id}"])
            except (debts.DebtError, ValueError, OSError) as error:
                self.event("issue", f"not saved: {error}")
                continue
            seen.append(item.summary)
            self.data.setdefault("issues", []).append(new)
            self.event("issue", f"{new}: {item.summary[:120]}")
        if found_issues:
            self.signal("memory.change", {"text": "\n".join(i.summary for i in found_issues), "kind": "issue",
                                          "source": source})
        if not found_debts:
            return
        listing = "\n- ".join(d.summary + (f" (fix when: {d.fix_when})" if d.fix_when else "") for d in found_debts)

        def ask() -> tuple[str, str, str]:
            if self.opts.yes:
                return "done", "kept (--yes)", ""
            answer = self.rt.confirm(f"keep these debts of task {task_id} (fix later)?\n- " + listing)
            if answer:
                return "done", "the person said yes", ""
            if answer is None:
                self.data.setdefault("proposed_debts", []).extend(d.summary for d in found_debts)
                return "failed", "nobody to ask: kept in the run, not in the memory", ""
            return "failed", "the person said no", ""
        results = self.signal("memory.change", {"text": listing, "kind": "debt", "source": source,
                                                "builtin": [("yes-on-memory", ask)]})
        seen.extend(d.summary for d in found_debts)
        if results and not triggers.failed(results):
            for item in found_debts:
                try:
                    new = debts.add(self.ws, "debt", item, task_id, "agent", area,
                                    f"Found by {source} in run {self.run.id}." + (f" Fix when: {item.fix_when}" if item.fix_when else ""),
                                    [f"run:{self.run.id}"])
                except (debts.DebtError, ValueError, OSError) as error:
                    self.event("debt", f"not saved: {error}")
                    continue
                self.data.setdefault("debts", []).append(new)
                self.event("debt", f"{new}: {item.summary[:120]}")

    def close_fixed(self) -> None:
        """The debts and issues the run said it fixes (`## Fixes`) are closed as fixed by the run's task."""
        from mush import debts, fixnow
        fixnow.finish(self)
        task_id = self.data.get("task_id")
        for item_id in self.data.get("fixes", []):
            try:
                debts.close(self.ws, item_id, "fixed", task_id or "", f"run {self.run.id}")
            except (debts.DebtError, OSError) as error:
                self.event("fixes", f"{item_id}: {error}")
                continue
            self.event("fixes", f"{item_id} is fixed by {task_id or 'this run'}")

    def free_goals(self, label: str, state: dict, head: str, text: str, before, writer: str) -> str:
        """A turn of the goals phase of free mode: the agent's goals, or a DONE before them. Returns what mush tells
        the agent next. Two tries, as the goals step; then the person decides when it is concerning."""
        from mush import goals as goal_files
        state["goal_tries"] += 1
        if head == "GOALS: NONE":
            state["goals"] = "none"
            why = prompts.section(text, "Why")
            self.event(label, f"no test goals: {why[:300]}")
            state["goals_result"] = {"goals": "none", "why": why}
            return "No test goals are fixed. Now do the task, and end with DONE."
        if head != "GOALS":
            problems = ["you ended with DONE before the test goals: write the goals and their tests first"]
            data = raw = None
        else:
            data, raw, problems, _ = self.check_goal_reply(label, text, before)
        if not problems:
            result = self.fix_goals(label, data, raw, text, writer)
        elif state["goal_tries"] < 2:
            feedback = "\n".join(f"- {p}" for p in problems)
            self.event(label, f"goals try {state['goal_tries']} not accepted: " + "; ".join(problems)[:400])
            return ("mush did not accept your test goals:\n\n" + feedback +
                    "\n\nFix them and end the turn with GOALS again. Do not write the code yet.")
        else:
            result = self.fix_goals(label, data, raw, text, writer, failed="\n".join(f"- {p}" for p in problems))
        state["goals"] = result["goals"]
        state["goals_result"] = result
        if result["goals"] != "fixed":
            return "No test goals are fixed. Now do the task, and end with DONE."
        fixed = goal_files.files(goal_files.load(self.run))
        return (f"mush checked your test goals: each goal test fails on the current code. They are now fixed (version "
                f"{result['version']}); only the person can change them."
                + (f" Do not change these files: {', '.join(fixed)}." if fixed else "")
                + " Now do the task. End with DONE when every goal is met: mush then checks each one.")

    def free_answer(self, i: str) -> str | None:
        """An answer given on the command line (`--answer <node>=<text>` or `--answer <text>`), used once."""
        for item in list(self.opts.answer or []):
            node, sep, value = item.partition("=")
            if (sep and node == i) or not sep:
                self.opts.answer.remove(item)
                return value if sep else item
        return None

    def goal_runner(self):
        rt = self.rt

        def runner(repo: str, command: str):
            if rt.prove is None:
                return None, "this runtime cannot run goal checks"
            try:
                return rt.prove(self.ws, self.data["trail"], repo, command)
            except Exception as error:
                return None, f"{type(error).__name__}: {error}"
        return runner

    def check_goal_reply(self, label: str, text: str, before) -> tuple[dict | None, str | None, list[str], list[str]]:
        """A reply with goals: (goals, raw TOML, problems, the goal tests that pass now). Files that are not tests are
        undone; each goal test must fail on the current code (red), where the gate runs."""
        from mush import goals as goal_files
        own = agents.diff(self.folder, since=before)
        others = [f for f in scan.files(own) if not scan.is_test(f)]
        raw = goal_files.from_reply(text)
        problems: list[str] = []
        if others:
            agents.restore(self.folder, before, paths=others)
            problems.append("you changed files that are not tests (undone): " + ", ".join(others))
        data = None
        if raw is None:
            problems.append("the reply has no ```toml block with the goals")
        else:
            try:
                data = goal_files.parse(raw)
            except goal_files.GoalsError as error:
                problems.append(str(error))
        green: list[str] = []
        if data is not None:
            missing = [f for f in goal_files.files(data) if not (self.folder / f).is_file()]
            if missing:
                problems.append("these test files do not exist: " + ", ".join(missing))
            else:
                runner = self.goal_runner()
                for goal in data["goal"]:
                    if goal["check"] != "test":
                        continue
                    repo = goal_files.repo_of(goal, self.data.get("repos", {}))
                    code, output = runner(repo, goal["run"]) if repo else (None, "no repo")
                    if code is None:
                        problems.append(f"{goal['id']}: the test could not run: {output[-500:]}")
                    elif goal_files.passes(goal, code, output):
                        green.append(goal["id"])
                    else:
                        self.event(label, f"red: {goal['id']} fails on the current code")
                if green:
                    problems.append("these tests pass on the current code, so they do not test the task: " + ", ".join(green))
        return data, raw, problems, green

    def fix_goals(self, label: str, data: dict | None, raw: str | None, text: str, writer: str, failed: str = "") -> dict:
        """Show the goals, ask the person only when something is concerning, then fix them. failed: why the goals
        agent could not write goals that mush accepts (two tries)."""
        from mush import goals as goal_files
        concern = f"the goals agent could not write goals that mush accepts:\n{failed}" if failed else ""
        if not concern and data is not None:
            conflict = prompts.section(text, "Plan conflict").strip()
            if conflict and conflict.lower().rstrip(".") != "none":
                concern = "the goals agent says the plan and the task disagree:\n" + conflict
            elif all(g["check"] == "judge" for g in data["goal"]) and self.code_task():
                concern = "a task that changes code got only judge goals (no test, no command)"
        if data is not None:
            self.rt.say("\nTest goals:\n" + goal_files.text(data) + "\n")
        if concern:
            answer = True if self.opts.yes else self.rt.confirm(f"{concern}\nGo on" + (" with these goals?" if data else " without goals?"))
            if answer is None:
                raise Stop("waiting", f"the test goals need the person: {concern[:600]}")
            if not answer:
                raise Stop("stopped", f"the person stopped the run at the test goals: {concern[:300]}")
            self.event(label, f"the person goes on: {concern[:200]}")
        if data is None or failed:
            return {"goals": "none", "why": concern}
        try:
            fixed = goal_files.save(self.run, raw, self.folder, writer)
        except goal_files.GoalsError as error:
            self.event(label, f"the goals cannot be fixed: {error}")
            return {"goals": "none", "why": str(error)}
        self.event(label, f"{len(fixed['goal'])} test goal(s) fixed: " + ", ".join(g["id"] for g in fixed["goal"]))
        return {"goals": "fixed", "version": self.data["goals"]["version"], "ids": [g["id"] for g in fixed["goal"]],
                "concern": concern or None}

    def goals_step(self, i: str, node: dict) -> dict:
        """The goals step (plans/proof.md, step 2): an agent writes the test goals and a failing test for each test
        goal; mush checks that each test fails on the current code, then fixes the goals. Two tries; then, or when
        something is concerning, the person decides. The goals show on the screen at once."""
        label = self.label(i)
        if (self.data.get("goals") or {}).get("version"):
            self.event(label, "the run already has fixed test goals")
            return {"goals": "given", "version": self.data["goals"]["version"]}
        writer = self.choose_writer()
        feedback = ""
        for attempt in (1, 2):
            sections = [*self.base_sections()]
            plan = self.latest("instructions") or self.latest("plan")
            if plan:
                sections.append(("Plan", prompts.block("PLAN", "", str(plan))))
            if feedback:
                sections.append(("Your last goals were not accepted", feedback))
            before = agents.snapshot(self.folder)
            _, reply = self.call("goals", writer, self.build("goals", sections), Access.WRITE)
            head = self.reply_header("goals", reply.text) if reply.ok else None
            if head == "RESULT: NONE":
                why = prompts.section(reply.text, "Why")
                self.event(label, f"no test goals: {why[:300]}")
                return {"goals": "none", "why": why}
            if head == "RESULT: STOPPED" or not reply.ok:
                raise Stop("stopped", "the goals agent stopped: " + (prompts.section(reply.text, "Why") or reply.error)[:500])
            data, raw, problems, _ = self.check_goal_reply(label, reply.text, before)
            if not problems:
                return self.fix_goals(label, data, raw, reply.text, writer)
            feedback = "\n".join(f"- {p}" for p in problems)
            self.event(label, f"goals try {attempt} not accepted: " + "; ".join(problems)[:400])
        return self.fix_goals(label, data, raw, reply.text, writer, failed=feedback)

    def code_task(self) -> bool:
        """True unless the task names only docs (a goal of docs only needs no test)."""
        from mush import triggers
        named = trails.task_files(self.ws, self.data["task"])
        return not named or not all(triggers.is_doc(f, triggers.docs(self.config.data)) for f in named)

    def proof(self, label: str, writer: str | None = None) -> tuple[bool, str]:
        """The proof check (built-in proof-on-done): the fixed test files, then each goal, where the gate runs.
        A failure raises proof.fail. (True, "") when the run has no goals."""
        from mush import goals as goal_files
        if not (self.run.folder / goal_files.FILE).is_file():
            return True, ""
        def judge(asked: list[dict]) -> dict:
            return self.judge_goals(writer, asked, agents.diff(self.folder))

        self.event(label, "proof: checking the test goals")
        try:
            record = goal_files.prove(self.run, self.folder, self.data.get("repos", {}), self.goal_runner(),
                                      lambda t: self.event(label, t), judge)
        except handoffs.Invalid as error:
            raise Stop("waiting", str(error)) from error
        done = [r for r in record["results"] if r["status"] == "passed"]
        self.event(label, f"proof: {len(done)} of {len(record['results'])} goal(s) met"
                          + (f"; fixed files changed and undone: {', '.join(record['changed'])}" if record["changed"] else ""))
        if record["ok"]:
            return True, ""
        text = goal_files.report(record)
        self.signal("proof.fail", {"text": text[:4000], "model": writer,
                                   "files": record["changed"] or None})
        return False, text

    def debts_unanswered(self, text: str) -> list[str]:
        """The ids of the pack's open debts and issues that the plan or this reply does not name (none when
        `debts-on-done` is off). A plan of this run counts too."""
        from mush import context
        if not context.check_on(self.config.data):
            return []
        plan = self.run.folder / "plan.md"
        known = text + "\n" + str(self.latest("instructions") or "") + (
            "\n" + plan.read_text(encoding="utf-8", errors="replace") if plan.is_file() else "")
        missing = context.unanswered(self.pack_items(), known)
        if missing:
            self.event("debts", "not answered: " + ", ".join(missing))
        return missing

    def free_checks(self, label: str, writer: str, text: str, n: int) -> list[dict]:
        """agent.done in free mode: the built-in gate-on-done and review-on-done (unless `[triggers] off`), then the
        workspace's agent.done triggers. A failed one stops the rest."""
        from mush import triggers
        diff = agents.diff(self.folder)
        files = scan.files(diff)
        state = self.data["free"]

        def gate() -> tuple[str, str, str]:
            docs = triggers.docs(self.config.data)
            if files and all(triggers.is_doc(f, docs) for f in files):
                state["gate"] = "skipped"
                return "done", "only docs changed: no gate", ""
            only = triggers.changed_repos(self.data.get("repos", {}), Path(self.data["folder"]), files)
            run = self.gate_run(label, block=True, only=only)
            state["gate"] = "passed" if run.ok else "failed"
            if not run.ok:   # kept for the task log: a gate fail that repeats becomes an issue (mush.detect)
                state.setdefault("gate_outputs", []).append(tail(run.output)[-2000:])
            repos = f" ({', '.join(sorted(only))})" if only else ""
            return ("done" if run.ok else "failed"), f"code changed{repos}", tail(run.output)

        def proof() -> tuple[str, str, str]:
            ran, broken = self.feature_checks(label, diff)
            if broken:
                return "failed", "a feature that the change touches does not work", broken
            status, why, output = goals()
            return status, why + (f"; {ran} feature check(s) passed" if ran else ""), output

        def goals() -> tuple[str, str, str]:
            from mush import goals as goal_files
            if not (self.run.folder / goal_files.FILE).is_file():
                return self.goal_check(label, writer, diff) if diff.strip() else ("done", "nothing changed: no goal check", "")
            ok, why = self.proof(label, writer)
            return ("done", "every test goal is met", "") if ok else ("failed", "a test goal is not met", why)

        def review() -> tuple[str, str, str]:
            if not diff.strip():
                return "done", "nothing changed: no review", ""
            if files and all(triggers.is_doc(f, triggers.docs(self.config.data)) for f in files):
                return "done", "only docs changed: no review", ""
            tag = f"{label} review"
            group = self.change_group(diff)
            replies = self.first_checks(tag, group, diff)
            verdict = self.check_verdict(tag, replies, diff)
            if verdict["lgtm"]:
                return "done", f"group {group}: LGTM", ""
            text = "\n\n".join(f["text"] for f in verdict["findings"]) or verdict.get("text", "")
            return "failed", f"group {group}: {len(verdict['findings'])} finding(s)", text

        def answered() -> tuple[str, str, str]:
            missing = self.debts_unanswered(text)
            if not missing:
                return "done", "every open debt and issue is answered", ""
            return "failed", f"{len(missing)} open debt(s) or issue(s) not answered", debts_message(missing)

        return self.signal("agent.done", {"text": text[:4000], "files": files, "model": writer, "try": n,
                                          "builtin": [("debts-on-done", answered), ("gate-on-done", gate),
                                                      ("proof-on-done", proof), ("review-on-done", review)]})

    def other_subscription(self, label: str, writer: str, error: str) -> tuple[str, str]:
        """The writer's subscription is down (a usage limit or a broken login): the next writer of another
        subscription that the limit rules allow, in a new session with a handoff; else the person decides."""
        from mush import pick
        key = health.subscription(self.config.models[writer])
        mark = health.mark(key, health.classify(error), error)
        reason = health.describe(mark)
        self.event("health", f"{key} is down: {reason}")
        for name in dict.fromkeys([*pick.order(self.config, "write"), *self.config.models]):
            spec = self.config.models.get(name) or {}
            if not spec.get("cli") or health.subscription(spec) == key or health.down(health.subscription(spec)):
                continue
            if pick._can(self.config, name, True) and pick.blocked(self.config, name, "write") is None:
                self.switch("free", None, writer, name, reason)
                diff = agents.diff(self.folder)
                return name, (f"Another agent worked on this task; its subscription stopped ({reason}). Its edits "
                              f"are in the trail ({len(scan.files(diff))} file(s): {', '.join(scan.files(diff)[:20])}). "
                              "Continue from them; do not start again.")
        raise Stop("waiting", f"{reason}. No other subscription may write now. Resume with "
                              f"`mush do --resume {self.run.id}` when it is back; the edits stay in the trail")

    def stuck_ladder(self, label: str, state: dict, writer: str, reason: str) -> tuple[str, str | None, str | None]:
        """The repair ladder of free mode (built-in, on agent.stuck): after `loop` failed tries on the same model, a
        stronger model in a new session with the full brief and a handoff; after `loop` more, the premise check on
        that model; then the person. Returns (writer, handoff, message)."""
        from mush import pick
        self.signal("agent.stuck", {"text": reason, "model": writer})
        state["ladder"] += 1
        state["fails"], state["idle"] = {}, 0
        if state["ladder"] == 2:   # the premise check: the same (stronger) model tests what its fixes assume
            self.event(label, f"premise check: {reason}")
            return writer, None, PREMISE
        new = None
        if state["ladder"] == 1:   # a stronger model, in a new session: the full brief and a handoff, not the chain
            new = self.stronger("free", writer, Access.WRITE)
            if new is None:
                ranked = [m for m in pick.order(self.config, "plan") if not self.same(m, writer)]
                new = next((m for m in ranked if pick._can(self.config, m, True)), None)
        if new is None:
            raise Stop("waiting", f"stuck: {reason}. The person decides: resume with `mush do --resume {self.run.id}` "
                                  "after a change, or stop the run; the edits stay in the trail")
        self.switch("free", None, writer, new, f"stuck: {reason}")
        state["session"] = None
        diff = agents.diff(self.folder)
        return new, (f"Another agent worked on this task and got stuck: {reason}.\n\nIts edits are in the trail "
                     f"({len(scan.files(diff))} file(s): {', '.join(scan.files(diff)[:20])}). Continue from them; do "
                     "not start again."), None

    def install(self, label: str, lines: list[str], diff: str) -> tuple[list[str], list[str], str]:
        """Update the lockfile of each manifest a `DEPENDENCY:` line names, in an install container that reaches
        only the package registries (D19). Returns (manifests installed, manifests left to the person, error)."""
        manifests = sorted({line.split()[0] for line in lines if line.split()})
        if not manifests:
            return [], [], ""
        commands = {**INSTALL_COMMANDS, **self.config.data.get("sandbox", {}).get("install", {})}
        changed = set(scan.files(diff))
        installed, manual = [], []
        for manifest in manifests:
            path = Path(manifest)
            if path.is_absolute() or ".." in path.parts or manifest not in changed:
                return installed, manual, f"DEPENDENCY names {manifest}, which is not a manifest the writer changed"
            command = commands.get(path.name)
            if command is None or self.rt.install is None:
                manual.append(manifest)
                self.event(label, f"{manifest}: no install command; its lockfile is left to the person")
                continue
            self.event(label, f"installing for {manifest}: {command}")
            try:
                ok, output = self.rt.install(self.folder, path.parent.as_posix(), command)
            except Exception as error:
                ok, output = False, f"{type(error).__name__}: {error}"
            if not ok:
                self.event(label, f"install failed for {manifest}")
                return installed, manual, f"install for {manifest} failed ({command}):\n{tail(output)}"
            installed.append(manifest)
        return installed, manual, ""

    def red(self, label: str, reply: Reply, diff: str) -> dict:
        """The reproduction test exists, touches only test files, and fails on the current code, by name."""
        lines = prompts.lines_with(reply.text, "TEST:")
        if not lines:
            raise Stop("failed", "the test-first reply has no TEST line")
        path, _, name = lines[0].partition(" ")
        changed = scan.files(diff)
        if path not in changed:
            raise Stop("stopped", f"the test-first agent did not add {path}")
        others = [f for f in changed if not scan.is_test(f)]
        if others:
            raise Stop("stopped", f"the test-first agent changed files that are not tests: {', '.join(others)}")
        gate = self.gate_run(label, block=False)
        if gate.ok:
            raise Stop("stopped", f"the reproduction test {path} passes on the current code: it does not show the bug")
        if not ((name and name in gate.output) or Path(path).name in gate.output):
            raise Stop("stopped", f"the gate fails, but its output does not name {path} {name}: "
                                  "another check fails first; fix that before this run")
        self.event(label, f"red: {path} {name} fails on the current code")
        return {"test": {"path": path, "name": name, "sha": file_hash(self.folder / path)},
                "red": gate.output if self.v1 else tail(gate.output)}

    def outside(self, diff: str) -> list[str]:
        named = set(self.data["areas"])
        if not named:
            return []
        touched = {self.team.owner(*self.split(f)) for f in scan.files(diff)}
        leave = sorted((a for a in touched if not named & set(self.team.chain(a))), key=lambda a: a or "")
        return [f"{a or 'workspace'} (lead: {self.team.lead(a) or 'unknown'})" for a in leave]

    # ------------------------------------------------------------ build: the review loop

    def loop(self, i: str, step: dict) -> dict:
        """Fresh reviewers with one job each → the judge verifies (no judge when all say LGTM) → the writer fixes
        the confirmed findings → the gate → one reviewer rechecks the fix diff. Ends at LGTM, or stops with the open
        findings after `rounds` reviews. Nits never block."""
        label = f"{self.label(i)} review"
        rounds = int(step.get("rounds", 3))
        state = self.data.setdefault("loops", {}).setdefault(str(i), {"rounds": []})
        distances = self.graph.upstream_distances(i)
        writes = [(distances[nid], -state.get('seq', 0), nid) for nid, state in self.data['nodes'].items()
                  if nid in distances and state.get('status') == 'done' and 'writer' in state.get('result', {})
                  and graph.node_tools(self.graph.nodes[nid], self.config.agents) == 'write']
        write_id = min(writes)[2] if writes else None
        writer = self.data['nodes'][write_id]['result']['writer'] if write_id else None
        if writer is None:
            raise Stop("failed", "the review loop needs a write step before it")
        group = self.change_group(agents.diff(self.folder), floor=self.group())
        self.event(label, f"group {group}")
        out: dict = {}
        while len(state["rounds"]) < rounds:
            n = len(state["rounds"])
            diff = agents.diff(self.folder)
            tag = f"{label} round {n + 1}"
            replies = self.first_checks(tag, group, diff) if n == 0 else \
                self.recheck(tag, state["rounds"][-1]["findings"], state.get("fix_diff", ""), state["rounds"][:-1])
            verdict = self.check_verdict(tag, replies, diff)
            state["rounds"].append({"replies": replies, **verdict})
            self.report()
            self.run.save()
            if verdict["lgtm"]:
                self.event(tag, "LGTM" + (" (with nits)" if verdict["nits"] else ""))
                return {**out, "review": "LGTM", "rounds": n + 1, "nits": verdict["nits"],
                        "output": str(self.run.folder / "review.md")}
            self.event(tag, f"{len(verdict['findings'])} finding(s) to fix")
            if n + 1 == rounds:
                break
            fixes = self.fixes(verdict["findings"])
            before = agents.snapshot(self.folder)
            from mush.flows.nodes import writer_fix
            out = writer_fix(self, write_id, fixes, f'{i}-fix{n + 1}', writer)
            writer = out["writer"]  # a fallback or stronger writer keeps the change
            state["fix_diff"] = agents.diff(self.folder, since=before)
            self.run.save()
        left = state["rounds"][-1]["findings"]
        raise Stop("stopped", f"{len(left)} finding(s) still open after {rounds} review round(s); see "
                              f"{self.run.folder / 'review.md'}; the edits stay in the trail")

    def risk_reasons(self,diff):
        if not diff:
            return []
        from mush import debts
        globs = []
        for area in self.config.data.get("areas",{}).values():
            repo = area.get("repo")
            globs.extend(f"{repo}/{g}" if repo and self.ws.hub else g for g in area.get("risky",[]))
        debt_files = [f for n in debts.all_items(self.ws,open_only=True) for f in n.get("files") or []]
        return risk(diff,globs,debt_files,self.outside(diff))[1]

    def change_group(self, diff: str, floor: str = "NC") -> str:
        """The group of the change from the diff (plans/flows.md: code decides; a model can only raise it, through
        `floor`; only the person lowers it, with --group). Saved in the run with its reasons, for the run view."""
        from mush import debts
        if self.opts.group:
            self.data["risk"] = {"group": self.opts.group, "why": ["set by the person (--group)"]}
            return self.opts.group
        globs = []
        for name, area in (self.config.data.get("areas") or {}).items():
            for glob in area.get("risky") or []:
                repo = area.get("repo")
                globs.append(f"{repo}/{glob}" if repo and self.ws.hub else glob)
        try:
            debt_files = sorted({f for n in debts.all_items(self.ws, open_only=True) for f in (n.get("files") or [])})
        except Exception:   # a broken note must not stop the review; the notes check reports it
            debt_files = []
        group, why = risk(diff, globs, debt_files, self.outside(diff))
        if group == "NC" and floor == "C":
            group, why = "C", ["the planner's group"]
        if (self.config.data.get("review") or {}).get("second") == "always" and group == "NC":
            group, why = "C", ["[review] second = \"always\""]
        self.data["risk"] = {"group": group, "why": why}
        if why:
            self.event("risk", f"group {group}: " + "; ".join(why))
        return group

    def group(self) -> str:
        """The planner's group. A run saved before the groups has a size: S is NC, M and L are C."""
        return self.data.get("group") or ("NC" if self.data.get("size") == "S" else "C")

    def reviewers(self) -> list[str]:
        return self.agents_for("check")

    def other_family(self) -> str | None:
        """A reviewer of the other model family than the writer (Claude writes, Codex reviews, and the other way),
        that may do the call now. None: only one family is logged in or may run; the reviewer is then a fresh
        session of the same family."""
        from mush import pick
        writer = self.latest("writer") or self.data.get("session_writer") or self.data.get("agent")
        own = (self.config.models.get(writer) or {}).get("cli")
        names = [*pick.order(self.config, "review"), *self.config.models]
        for name in dict.fromkeys(names):
            spec = self.config.models.get(name) or {}
            if not spec.get("cli") or spec.get("cli") == own:
                continue
            if pick._can(self.config, name, False) and pick.blocked(self.config, name, "review") is None:
                return name   # it may read the trail and passes the limit rules (the reserve, no paid extra)
        return None

    def within_limits(self, agent: str) -> str:
        """A reviewer over a limit rule (the reserve, no paid extra) is replaced before the call: by the other family,
        else by a fresh session of the writer's model (plans/flows.md decision 3). The call layer cannot do it: the
        writer is never in a reviewer's fallback chain, so the chain's last agent ran over the limit."""
        from mush import pick
        limit = pick.blocked(self.config, agent, "review")
        if limit is None:
            return agent
        writer = self.latest("writer") or self.data.get("session_writer")
        other = self.other_family()
        if not other and writer and writer in self.config.models and pick.blocked(self.config, writer, "review") is None:
            other = writer   # the same family: a fresh session, it does not see the writer's context
        if other:
            self.switch("check", None, agent, other, limit)
            return other
        return agent

    def offset(self) -> int:
        """Which agent gets which job changes from run to run, so no model always does the same job."""
        return int(hashlib.sha256(self.run.id.encode()).hexdigest(), 16)

    def check_prefix(self, diff: str) -> list[tuple[str, str]]:
        """The context pack every reviewer of a round shares, first, so the providers can cache it."""
        files = "\n".join(f"- {f}" for f in scan.files(diff)) or "None"
        return [("Rules", self.rules(diff)), ("Lessons (the napkin)", self.lessons(diff)), ("Areas", self.areas_text()),
                ("Changed files", files), ("Diff", prompts.block("DIFF", "", diff))]

    def writer_handoff(self, text):
        if not self.v1:
            return "\n\n".join(f"{title}:\n{prompts.section(text, title)}"
                               for title in ("Handoff", "Not done") if prompts.section(text, title))
        try:
            packet = handoffs.parse(text)
        except handoffs.Invalid as error:
            raise Stop("waiting", f"Invalid writer handoff: {error}. Check existing edits before resuming.") from error
        if packet.status in ("failed", "blocked"):
            raise Stop("waiting", f"Writer reported {packet.status}. Inspect the edits before resuming.")
        rendered = packet.markdown()
        if len(rendered) > handoffs.MAX_INLINE:
            raise Stop("waiting", "Writer handoff exceeds the inline limit. Inspect the edits and split the task.")
        return rendered

    def job_sections(self, job: str) -> list[tuple[str, str]]:
        """Each job sees only what it needs: the break check sees no task and no plan, the ui check
        sees the task. The task check sees the task
        first, then the plan and the handoff note. One job, not a separate plan check and gap pass: each was a full
        reviewer call on the same diff (2026-12-06)."""
        task = ("Task", self.data["task"])
        plan = ("Plan", prompts.block("PLAN", "", self.latest("instructions") or ""))
        handoff = ("Handoff", prompts.block("HANDOFF", "", self.latest("handoff") or "None"))
        return {"task": [task, plan, handoff], "ui": [task]}.get(job.rpartition("#")[2], [])

    def first_checks(self, tag: str, group: str, diff: str) -> list[dict]:
        who = self.reviewers()  # solo: the one agent
        bare = self.build("check", [])  # its skills marker: the skills whose jobs the node can name
        jobs = [self.find_job(j, bare) if j else "" for j in self.node.get('jobs', [])] or list(GROUP_JOBS[group])
        start = 0 if isinstance(self.node.get('model'), list) else self.offset()
        pairs = [(who[(start + k) % len(who)], job) for k, job in enumerate(jobs)]
        if group == "C" and len(pairs) > 1 and not isinstance(self.node.get('model'), list):
            other = self.other_family()   # the second opinion comes from the other family; mush picks it
            if other:
                pairs[1] = (other, pairs[1][1])
                if pairs[0][0] == other:   # two jobs, two agents: the task job goes to another reviewer
                    pairs[0] = (next((a for a in who if a != other), other), pairs[0][1])
        pairs = [(self.within_limits(agent), job) for agent, job in pairs]
        prefix = self.check_prefix(diff)
        replies, _ = self.gather_jobs(tag, "check", [
            (agent, self.build("check", [*prefix, *self.job_sections(job),
                                         *([("Your job", self.job_text(job))] if job else [])]), job or None)
            for agent, job in pairs])
        if not replies:
            raise Stop("failed", f"no review job gave a usable reply at {tag}")
        from mush.flows.nodes import minimum

        minimum(self, self.node, replies)
        return replies

    def recheck(self, tag: str, findings: list[dict], fix_diff: str, earlier: list[dict] | None = None) -> list[dict]:
        """Later rounds: the first finder checks the fix diff only. A second rechecker cost a full call per round
        and the judge still verifies every finding it reports. C17: the findings of the rounds before the last one
        come as a ledger, one line each, so a fix that brings an old finding back is recognised."""
        who = self.reviewers()
        finders = [a for f in findings for a in f["finders"] if a in who]
        pairs = [finders[0] if finders else who[0]]
        text = "\n\n".join(f["text"] for f in findings)
        sections = [("Rules", self.rules(fix_diff)), ("Lessons (the napkin)", self.lessons(fix_diff)),
                    ("Areas", self.areas_text()),
                    *([("Ledger of the earlier rounds (fixed: check that none comes back)", "\n".join(
                        f"- round {k}: {f['id']} {first_line(f['text'])}" for k, r in enumerate(earlier, 1)
                        for f in r.get("findings", [])))] if earlier and any(r.get("findings") for r in earlier) else []),
                    ("Findings of the last round", prompts.block("FINDINGS", "", text)),
                    ("Fix diff", prompts.block("DIFF", "", fix_diff)), ("Your job", self.job_text(RECHECK_JOB))]
        prompt = self.build("check", sections)
        return self.gather(tag, "check", [(agent, prompt, RECHECK_JOB) for agent in pairs])

    def check_verdict(self, tag: str, replies: list[dict], diff: str) -> dict:
        """The verdict, and a record of the review for calibration (plans/flows.md step 7): the findings the
        reviewers reported, the ones the judge kept, and the kept titles (a title seen in two tasks is a lesson)."""
        verdict = self._verdict(tag, replies, diff)
        raw = sum(len(blocks(r["text"])) for r in replies if prompts.header("check", r["text"]) != "CHECK: LGTM")
        kept = verdict.get("findings") or []
        with self.lock:
            self.data.setdefault("reviews", []).append({
                "raw": raw, "kept": len(kept), "group": (self.data.get("risk") or {}).get("group"),
                "titles": [finding_title(f["text"]) for f in kept if finding_title(f["text"])]})
        return verdict

    def _verdict(self, tag: str, replies: list[dict], diff: str) -> dict:
        """LGTM without a judge when every reviewer says so; else the judge verifies (also a single reviewer)."""
        nits = "\n".join(line for r in replies for line in napkin.items(prompts.section(r["text"], "Nits")))
        clean = all(prompts.header("check", r["text"]) == "CHECK: LGTM" for r in replies)
        if self.v1 and clean:
            self.finding_index([(chr(65 + i), r) for i, r in enumerate(replies)])
        if clean:
            self.event(tag, "every reviewer says LGTM: no judge call")
            return {"lgtm": True, "text": "", "findings": [], "nits": nits}
        mode = self.node.get('merge', 'judge')
        if self.council and mode in ('all', 'vote'):
            changes = [r for r in replies if prompts.header('check', r['text']) != 'CHECK: LGTM']
            if mode == 'vote' and len(changes) < len(replies) - len(changes):
                return {'lgtm': True, 'text': '', 'findings': [], 'nits': nits}
            found = []
            for reply in changes:
                for body in blocks(reply['text']) or [reply['text']]:
                    number = len(found) + 1
                    found.append({'id': f'F{number}', 'text': body, 'finders': [reply['agent']]})
            return {'lgtm': False, 'text': '\n\n'.join(r['text'] for r in changes),
                    'findings': found, 'nits': nits}
        # plans/flows.md finding 9: the judge verifies each finding against the code, also for a single reviewer
        labelled = self.labelled(replies)
        data = "\n\n".join(prompts.block("CHECK", letter, f"Job: {r.get('job', '?')}\n\n{r['text']}")
                           for letter, r in labelled)
        sections = [*self.check_prefix(diff), ("Task", self.data["task"]),
                    *self.job_sections(TASK_JOB)[1:], ("Reviews", data)]
        agent = self.agents_for("check-judge")[0]
        self.event(tag, f"judging {len(labelled)} anonymous review(s)")
        if self.v1:
            index = self.finding_index(labelled)
            sections.extend(prompts.finding_contract(index, "Check"))
            head, text, decisions = self.judged_findings("check-judge", agent, self.build("check-judge", sections), index)
        else:
            _, reply = self.call("check-judge", agent, self.build("check-judge", sections), self.access(agent))
            if not reply.ok:
                raise Stop("failed", f"the review judge failed: {reply.error[:300]}")
            head = prompts.header("check-judge", reply.text)
            if head is None:
                raise Stop("failed", "the review judge's reply does not start with a VERDICT line")
            text = prompts.clean(reply.text)
        by_label = dict(labelled)
        found, confirmed = [], {}
        for k, b in enumerate(blocks(text), 1):
            labels = re.findall(r"\bCheck ([A-Z])\b", next((line for line in b.splitlines()
                                                             if line.startswith("Found by:")), ""))
            who = [by_label[x] for x in labels if x in by_label]
            for reply_ in who:
                confirmed[reply_["id"]] = confirmed.get(reply_["id"], 0) + 1
            found.append({"id": block_id(b) or f"F{k}", "text": b, "finders": [r["agent"] for r in who]})
        lgtm = head == "VERDICT: LGTM"
        if not lgtm and not found:  # CHANGES without blocks mush can read: never read as LGTM
            found = [self.unparsed(text, [])]
        if not lgtm:
            self.learn(napkin.items(prompts.section(text, "Lessons")), "a review finding")
        nits = "\n".join(napkin.items(prompts.section(text, "Nits"))) or nits
        return {"lgtm": lgtm, "text": text, "head": head, "findings": [] if lgtm else found, "nits": nits,
                "labels": {letter: r["id"] for letter, r in labelled}, "confirmed": confirmed,
                **({"dispositions": decisions} if self.v1 else {})}

    @staticmethod
    def unparsed(text: str, finders: list[str]) -> dict:
        body = prompts.section(text, "Findings") or text
        return {"id": "F1", "text": f"### F1 (the findings, as the review wrote them)\n{body}", "finders": finders}

    @staticmethod
    def fixes(findings: list[dict]) -> str:
        """The writer gets the findings the judge confirmed, each with its Fix line. No fix proposals or fix checks
        by the reviewers: that cascade cost up to a third of a build's tokens (2026-12-06), and the gate and the
        recheck catch a wrong fix."""
        parts = ["## Review fixes", "",
                 "Fix each finding below. Follow its Fix line unless the code shows a better fix; then say why. "
                 "Change nothing else."]
        for f in findings:
            parts += ["", f["text"]]
        return "\n".join(parts)

    def report(self) -> None:
        """`review.md` in the run folder: each round's verdict, the open findings and the nits, of every review loop."""
        lines = [f"# Review of the build: {self.data['task']}", ""]
        loops = {nid: loop["rounds"] for nid, loop in self.data["loops"].items() if loop.get("rounds")}
        for nid, n, r in ((nid, n, r) for nid, rounds in loops.items() for n, r in enumerate(rounds, 1)):
            result = "LGTM" if r["lgtm"] else f"{len(r['findings'])} finding(s)"
            lines += [f"## {nid + ', round' if len(loops) > 1 else 'Round'} {n}: {result}", ""]
            lines += [f["text"] + "\n" for f in r["findings"]]
            if r["nits"]:
                lines += ["Nits (they do not block):", "", r["nits"], ""]
        (self.run.folder / "review.md").write_text(warning_lines(self.data) + "\n".join(lines).rstrip() + "\n",
                                                   encoding="utf-8", newline="\n")

    def gate(self, i: str, step: dict) -> dict:
        label = f"{self.label(i)} gate"
        expected_failure = step.get("expect") == "failed"
        only = None
        if step.get("repos"):
            only = set(step["repos"]) & set(self.data["repos"])
            if not only:   # never "passed": nothing was checked
                self.event(label, f"skipped: this trail has none of its repos ({', '.join(step['repos'])})")
                return {"gate_status": "skipped"}
        gate = self.gate_run(label, block=not (step.get("evidence") or expected_failure), only=only)
        if step.get("evidence"):
            evidence = gate.output if getattr(self, "v1", False) else tail(gate.output)
            return {"evidence": "" if gate.ok else evidence, "gate_status": "passed" if gate.ok else "failed"}
        if expected_failure:
            outcomes = gate.outcomes
            results = [value for outcome in outcomes for value in outcome.results.values()]
            if gate.ok:
                raise Stop("failed", "the gate passed; a failure was expected")
            if (not outcomes or "failed" not in results or
                    any(value not in ("passed", "cached", "failed") for value in results) or
                    any(reason != f"{target}: failed" for outcome in outcomes
                        for reason in outcome.reasons for target in [reason.split(": ", 1)[0]]) or
                    any(line.startswith("FAIL notes:") or "timed out after " in line
                        for line in gate.output.splitlines())):
                raise Stop("failed", "the gate could not verify the expected check failure")
            return {"gate_status": "failed", "evidence": gate.output if getattr(self, "v1", False) else tail(gate.output)}
        if not gate.ok:
            raise Stop("failed", "the gate failed")
        return {"gate_status": "passed", "gate": [asdict(o) | {"stamp": None} for o in gate.outcomes]}

    def gate_repos(self) -> set[str] | None:
        """The repos of a hub whose gate has to run: those that the trail changed; before any change (the evidence of
        `fix`), those of the run's areas. None: every repo of the trail."""
        from mush import triggers
        repos = self.data.get("repos") or {}
        files = scan.files(agents.diff(self.folder)) if len(repos) > 1 else []
        if files:
            return triggers.changed_repos(repos, self.folder, files)
        if len(repos) <= 1:
            return None
        return {self.team.areas[a].repo for a in self.data.get("areas") or [] if a in self.team.areas} & set(repos) or None

    def gate_run(self, label: str, block: bool, only: set[str] | None = None) -> GateRun:
        only = only if only is not None else self.gate_repos()
        if block:  # no stamp, and no `mush check` by hand, while the flow runs (M07)
            for path in self.data["repos"].values():
                tree = source.tree(Path(path))
                stamps.block(self.ws, tree, f"mush run {self.run.id} has not finished")
                with self.lock:
                    if tree not in self.data.setdefault("blocked", []):
                        self.data["blocked"].append(tree)
            self.run.save()
        self.event(label, "running the gate" + (f" of {', '.join(sorted(only))}" if only else ""))
        try:
            gate = self.rt.gate(self.ws, self.data["trail"], only=only) if only is not None else \
                self.rt.gate(self.ws, self.data["trail"])
        except Exception as error:
            gate = GateRun(False, f"the gate could not run: {error}")
        if gate.ok and (self.policy.get("denied_dependencies") or self.policy.get("shared_checks")):
            from mush.intelligence import dependencies, sharing
            denied = sharing.denied(self.ws.root, self.data.get("areas", []), self.policy)
            violation = dependencies.check(agents.diff(self.folder), denied) if denied else ""
            if violation:
                gate = GateRun(False,violation)
        self.event(label, "gate passed" if gate.ok else "gate failed")
        self.signal("gate.pass" if gate.ok else "gate.fail",
                    {"text": tail(gate.output), "files": scan.files(agents.diff(self.folder))})
        return gate

    def unblock(self) -> None:
        for tree in self.data.get("blocked", []):
            stamps.unblock(self.ws, tree)
        self.data["blocked"] = []
        self.run.save()

    # ------------------------------------------------------------ run

    def gate_outcomes(self) -> list[dict]:
        """The last gate outcome of each repo: the paths of a Route can each have a gate for their own repo."""
        out: dict[str, dict] = {}
        for state in sorted(self.data["nodes"].values(), key=lambda s: s.get("seq", 0)):
            if state["status"] == "done":
                out |= {outcome["repo"]: outcome for outcome in (state.get("result") or {}).get("gate") or []}
        return list(out.values())

    def finish(self) -> None:
        if self.latest("severity") == "high":
            self.rt.say(f"\n{self.latest('summary')}\n")
            # --yes never accepts a high finding: the person decides (judge role, Security summary)
            self.ask_person("security", "the security review rates a finding high; accept the change anyway?", False)
        if self.data.get("missing"):
            # like a high security finding: --yes never accepts a check that did not run
            self.ask_person("missing", "these checks did not run: " + "; ".join(self.data["missing"])
                            + ". Accept the change without them?", False)
        outside = self.latest("outside") or []
        if outside:
            self.ask_person("areas", f"the diff leaves the named areas: {', '.join(outside)}; "
                                     "do their leads agree?", self.opts.yes)
        for outcome in self.gate_outcomes():
            folder = Path(self.data["repos"][outcome["repo"]])
            if source.tree(folder) != outcome["tree"]:
                self.event("stamp", f"{outcome['repo']} changed after the gate; run `mush check` to stamp it")
                continue
            stamps.unblock(self.ws, outcome["tree"])
            outcome["stamp"] = str(stamps.record(self.ws, outcome["tree"], outcome["repo"], outcome["results"]))
            self.event("stamp", f"stamped {outcome['repo']} {outcome['tree'][:12]}")
        self.unblock()
        for flag in self.latest("flags") or []:
            self.rt.say(f"flag: {flag}")
        for manifest in self.latest("installed") or []:
            self.rt.say(f"dependency changed in {manifest}; mush updated its lockfile")
        for manifest in self.latest("manual") or []:
            self.rt.say(f"dependency changed in {manifest}; update its lockfile yourself (no install command)")
        if self.latest("review") == "LGTM":
            nits = self.latest("nits")
            self.rt.say(f"review: LGTM after {self.latest('rounds')} round(s)"
                        + (f"; nits (they do not block):\n{nits}" if nits else ""))
        for line in self.data.get("suggest", []):
            self.rt.say(line)
        if self.data.get("switches"):
            self.rt.say("agent switches in this run:\n" + "\n".join(self.data["switches"]))
        if self.data.get("trail"):
            self.rt.say(f"trail {self.data['trail']}: {self.folder}; review the diff and commit it, then "
                        f"`mush pr {self.data['trail']}` pushes it and opens the PR")
        plan = self.run.folder / "plan.md"
        if self.data["flow"] == "plan" and plan.is_file():  # approved: share it with the team (mush.plans)
            from mush import plans

            saved = plans.save(self.ws, self.run.id, self.data["task"], plan, self.run.folder / "register.md")
            self.data["saved_plan"] = str(saved)
            self.event("plan", f"saved {saved}; commit it")
            made = plans.make_tasks(self.ws, saved, (self.data.get("areas") or [""])[0])
            if made:
                self.event("plan", "tickets as tasks: " + ", ".join(f"{n} -> {t}" for n, t in made)
                           + f"; build one with `mush build --task {made[0][1]}`")
        self.close_fixed()
        self.run.finish("done")
        self.event("done", "the run finished")

    def execute(self) -> runs.Run:
        from mush.flows.nodes import apply_answers

        apply_answers(self)
        from mush import triggers
        if self.data.get("task_id") and "known_before" not in self.data:   # what mush knows before the work (plans/core.md, D)
            try:
                from mush import context
                areas = list(self.data.get("areas") or [])
                parents = [a for x in areas for a in self.team.chain(x) if a]
                self.data["known_before"] = context.summary(self.ws, self.data["task_id"], areas, self.data["task"], parents)
                self.event("context", self.data["known_before"])
                self.rt.say(self.data["known_before"])
            except (OSError, ValueError) as error:
                self.event("context", f"not built: {error}")
        if not any(t.get("event") == "task.start" for t in self.data.get("triggers", [])):
            bad = triggers.failed(self.signal("task.start", {"text": self.data["task"]}))
            if bad:
                self.run.finish("stopped", f"the {bad['flow']} trigger failed on task.start: {bad.get('output', '')[:1000]}")
                self.event("stopped", self.data["reason"])
                return self.run
        if self.opts.goals and not (self.data.get("goals") or {}).get("version"):
            from mush import goals as goal_files
            try:
                fixed = goal_files.save(self.run, Path(self.opts.goals).read_text(encoding="utf-8"), self.folder,
                                        "the person (--goals)")
            except (OSError, goal_files.GoalsError) as error:
                self.run.finish("failed", f"the test goals cannot be fixed: {error}")
                self.event("failed", self.data["reason"])
                return self.run
            self.event("goals", f"{len(fixed['goal'])} test goal(s) fixed: " + ", ".join(g["id"] for g in fixed["goal"]))
        try:
            return self._execute()
        except KeyboardInterrupt:
            self.run.finish('stopped', 'the run was interrupted')
            raise
        except Exception as error:
            self.run.finish('failed', f'{type(error).__name__}: {error}')
            self.event('failed', self.data['reason'])
            return self.run
        finally:
            if self.data['status'] == 'waiting':
                self.signal("run.wait", {"text": self.data.get("reason", "")})
                self.lifecycle('on_wait')
            elif self.data['status'] in ('done', 'failed', 'stopped', 'rejected', 'blocked'):
                self.signal("run.end", {"text": f"{self.data['status']}: {self.data.get('reason', '')}".strip(": ")})
                self.lifecycle('on_end')
                try:   # the task log keeps the numbers after the run folder is cleaned (plans/core.md, C)
                    from mush import detect, tasklog
                    tasklog.record(self.ws, self.data, self.run.folder)
                    for item in detect.on_run_end(self.ws, self.data):   # a gate fail that repeats, a bug after push
                        self.data.setdefault("issues", []).append(item)
                        self.event("issue", f"{item}: found in the records (mush.detect)")
                    from mush import triggers
                    if "lessons-on-end" not in triggers.turned_off(self.config.data):   # plans/flows.md step 7
                        for line in detect.lessons_of_run(self.ws, self.data):
                            self.event("lessons-on-end", line)
                except (OSError, ValueError) as error:
                    self.event("task log", f"not written: {error}")

    def map_graph(self) -> None:
        """The flow definition of this run (nodes, edges, step labels), kept in the run for the Activity map."""
        try:
            # the exact definition this run uses (with the canvas positions), so the map matches the run later too
            labels = {n["id"]: self.label(n["id"]) for n in self.graph.flow["nodes"]}
            with self.lock:
                self.data["graph"] = {"nodes": copy.deepcopy(self.graph.flow["nodes"]), "edges": copy.deepcopy(self.graph.edges),
                                      "labels": labels}
                self.run.save()
        except Exception:  # the map must never stop a run
            pass

    def _execute(self) -> runs.Run:
        from mush.flows.nodes import NODES
        stopped = []
        active = {}
        attempted = set()

        self.map_graph()

        def invoke(nid):
            self.run.step({"kind": "node", "node": self.label(nid), "node_id": nid, "state": "start"})
            worker = copy.copy(self)
            worker.sources = {}
            worker.slots = {}
            worker.source_versions = {}
            worker.node = self.graph.nodes[nid]
            upstream = graph.Upstream({e['from']: self.data['nodes'][e['from']]['result']
                                      for e in self.graph.incoming[nid]
                                      if self.graph.edge(e, self.data['nodes'])}, worker.latest)
            kind = graph.kind(worker.node)
            def execute():
                result = NODES[kind](worker, worker.node, upstream)
                if kind == 'agent' and graph.node_tools(worker.node, worker.config.agents) != 'write' and worker.node.get('after'):
                    ok, output = hooks.run(worker, worker.node['after'])
                    if not ok:
                        raise Stop('failed', output)
                return prompts.with_skipped(result) if isinstance(result, dict) else result

            if self.policy and (kind == "connect" or kind == "agent" and (
                    graph.node_tools(worker.node, worker.config.agents) == "write"
                    or any(k in worker.node for k in ("after","free","loop")))):
                from mush.intelligence import resources
                try:
                    with resources.reserve(self.ws.root,self.policy["resources"],"writer"):
                        return execute()
                except resources.Blocked as error:
                    raise Stop("waiting", str(error)) from error
            return execute()

        with ThreadPoolExecutor(max_workers=max(1, min(32, len(self.graph.nodes)))) as pool:
            while True:
                if not stopped:
                    ready, dead = self.graph.ready(self.data['nodes'], set(active.values()) | attempted)
                    while dead:
                        for nid in dead:
                            self.run.complete(nid, graph.skip(self.graph.dead_reason(nid, self.data['nodes'])), 'skipped')
                        ready, dead = self.graph.ready(self.data['nodes'], set(active.values()) | attempted)
                    for nid in ready:
                        attempted.add(nid)
                        active[pool.submit(invoke, nid)] = nid
                if not active:
                    break
                done, _ = wait(active, return_when=FIRST_COMPLETED)
                for future in done:
                    nid = active.pop(future)
                    try:
                        result = future.result()
                        # A solo skip is a live pass-through. Only dead-path skips kill outgoing edges.
                        self.run.complete(nid, result)
                    except Stop as stop:
                        if stop.status == 'waiting':
                            with self.lock:
                                self.data['nodes'][nid] = {'status': 'waiting', 'result': {}, 'seq': 0}
                                self.run.save()
                        stopped.append(stop)
                    except Exception as error:
                        stopped.append(Stop('failed', f"node {nid}: {type(error).__name__}: {error}"))
        try:
            if stopped:
                priority = ('blocked', 'failed', 'rejected', 'stopped', 'waiting')
                raise min(stopped, key=lambda stop: priority.index(stop.status))
            if not any(s.get('status') == 'done' and graph.kind(self.graph.nodes[nid]) == 'end'
                       for nid, s in self.data['nodes'].items()):
                raise Stop('failed', 'the graph stopped without reaching an End node')
            self.finish()
        except Stop as stop:
            if stop.status not in ('blocked', 'waiting'):
                self.unblock()
            self.run.finish(stop.status, stop.reason)
            self.event(stop.status, stop.reason)
        return self.run


def solo_agent(workspace: Workspace, flow: str, definition: dict, opts: Options) -> str:
    """The model of a solo run: --model, else `solo_model` of the flow, else the first model of the first role."""
    config = workspace.config
    agent = opts.model or config.data.get("flows", {}).get(flow, {}).get("solo_model")
    if agent is None:
        role = next((prompts.agent_role(workspace.config, n["agent"]) for n in definition["nodes"] if "agent" in n and n["agent"] in workspace.config.agents), "propose")
        value = config.model_of(role_agent(config.agents, role), role=role)
        names = [value] if isinstance(value, str) else list(value or [])
        agent = names[0] if names else next((n for n, a in config.data.get("models", {}).items() if "cli" in a), None)
    if agent is None or agent not in config.models:
        raise FlowError(f"no model for a solo run: {agent or 'none'}; set --model or [models]")
    if "api" in config.models[agent]:
        raise FlowError(f"model '{agent}' is an api model: it cannot read the trail (plan D6)")
    return agent


def council_for(workspace: Workspace, flow: str, opts: Options) -> bool:
    if opts.council is not None:
        return opts.council
    # plans/flows.md decision 2: a built-in flow has one agent per role by default (a council of planners or writers
    # does not pay); a flow the person drew (its own `nodes`) keeps the members its steps name
    settings = workspace.config.data.get("flows", {}).get(flow, {})
    return bool(settings.get("council", "nodes" in settings))


def heads(repos: dict[str, str]) -> dict[str, str]:
    return {repo: git_out(Path(path), "rev-parse", "HEAD") for repo, path in repos.items()}


def start(rt: Runtime, flow: str, task: str, opts: Options, extra: dict | None = None) -> runs.Run:
    """Start a run. extra (review): `folder` (the PR head), `repos`, `pr` (its text) and `diff`."""
    ws = rt.workspace
    if not task.strip():
        raise FlowError(f"mush {flow} needs a task: mush {flow} \"<what to do>\"")
    unfinished = next((r for r in runs.all_runs(ws) if r.data["flow"] == flow and r.data["task"] == task
                       and r.data["status"] in RESUMABLE), None)
    if unfinished is not None and not opts.new:  # SPEC: a stopped run resumes when you run the same command again
        try:
            return resume(rt, flow, unfinished.id, opts)
        except FlowError as error:
            if "handoff_version" in unfinished.data or "handoff_sources" in unfinished.data:
                raise
            rt.say(str(error).removesuffix("; start a new run") + "; starting a new run")
    if rt.lint:
        from mush import memorylint
        from mush.flows import system
        if flow not in system.SYSTEM and not (extra or {}).get("trigger_of") and memorylint.start_auto(ws):
            rt.say("the memory lint is due: it runs in the background; see `mush memory lint --last`")
    definition = load_graph(ws, flow)
    trigger = next(n for n in definition['nodes'] if 'start' in n).get('on', 'manual')
    if isinstance(trigger, list) and not (extra or {}).get('trigger'):
        raise FlowError(f"{flow} runs on the events {', '.join(trigger)}: mush starts it when a run raises one")
    if trigger != 'manual' and not (extra or {}).get('trigger'):
        raise FlowError(f'use mush poll {flow} for the {trigger} trigger')
    # S10: a task the person wrote (a PR review or a trigger has none) with no "Done when", in the task or the brief
    undone = not extra and not opts.goals and tasktemplate.no_done_when(task)
    team = Team(ws.config.data)
    unknown = [a for a in opts.areas if a not in team.areas]
    if unknown:
        raise FlowError(f"unknown area(s) {', '.join(unknown)}; areas: {', '.join(sorted(team.areas)) or '(none)'}")
    ask_to_leave(rt, ws, opts)
    council = council_for(ws, flow, opts)
    agent = None if council else solo_agent(ws, flow, definition, opts)
    extra = dict(extra or {})
    trail = None
    if flow in ("build", "fix", "do"):
        trail = opts.trail or f"{flow}-{slug(opts.name or task)}-{secrets.token_hex(2)}"
        opened = trails.open_trail(ws, trail)
        folder = trails.root(ws, trail) if ws.hub else next(iter(opened.values()))
        repos = {repo: str(path) for repo, path in opened.items()}
        copied, warnings = trails.copy_task_files(ws, task, folder)
        if copied:
            rt.say(f"copied into the trail: {', '.join(copied)}")
        if warnings:
            extra["warnings"] = [*extra.get("warnings", []), *warnings]
    elif "folder" in extra:
        folder, repos = Path(extra.pop("folder")), extra.pop("repos", {})
    else:  # plan: the workspace as it is, read-only
        folder = ws.root
        repos = {repo: str(path) for repo, path in ws.repos().items() if (path / ".git").exists()}
    run = runs.new(ws, flow, task, trail, {
        "council": council, "agent": agent, "areas": list(opts.areas), "folder": str(folder), "repos": repos,
        "inputs": runs.inputs(ws, task, heads(repos)), **extra,
        **({"name": names.clean(opts.name)} if names.clean(opts.name or "") else {})})
    if opts.chat:   # C18: the chat is kept as a file; the agents read the brief the person approved
        from mush import memory
        memory.save_chat(run.folder, opts.chat)
        model = ws.config.default_model("note", "judge")
        if model:
            try:
                brief = memory.make_brief(rt.call, model, run.folder)
                rt.say("Chat brief:\n\n" + brief)
                if undone and tasktemplate.no_done_when(brief):   # before the approval: the person can add it
                    rt.say(f"warning: {tasktemplate.WARNING}")
                undone = False
                ok = True if opts.yes else rt.confirm("use this brief for the run?")
                if ok is False:
                    run.finish("stopped", f"the chat brief was not approved; edit {run.folder / 'brief.md'} and run again")
                    return run
                if ok:
                    (run.folder / "brief.approved").write_text("", encoding="utf-8")
            except ValueError as error:
                rt.say(f"no chat brief: {error}")
    if undone:
        rt.say(f"warning: {tasktemplate.WARNING}")
    link_task(rt, ws, run, opts.task)
    if goal := task_goal(ws, run):
        run.data["goal"] = goal
        run.save()
    frozen = snapshots.create(ws, run, definition)
    rt = rt.rebind(frozen) if rt.rebind else replace(rt, workspace=frozen)
    rt.say(f"run {run.id}: {flow} {'council' if council else f'solo ({agent})'}"
           + (f", trail {trail} at {folder}" if trail else ""))
    return Flow(rt, run, definition, opts).execute()


def resume(rt: Runtime, flow: str, run_id: str, opts: Options) -> runs.Run:
    ws = rt.workspace
    try:
        run = runs.load(ws, run_id)
    except KeyError as error:
        raise FlowError(str(error.args[0])) from None
    if run.data["flow"] != flow:
        raise FlowError(f"run {run_id} is a {run.data['flow']} run; use `mush {run.data['flow']} --resume {run_id}`")
    if run.data["status"] in ("done", "rejected") and not opts.from_node:
        raise FlowError(f"run {run_id} is {run.data['status']}; start a new run")
    if opts.name:
        names.rename_run(run.folder, opts.name)
    if 'nodes' not in run.data or not (run.folder / 'snapshot' / 'config.json').is_file():
        raise FlowError(f'run {run_id} uses the old step format; start a new run')
    version = run.data.get("handoff_version")
    if ("handoff_version" in run.data or "handoff_sources" in run.data) and (
            type(version) is not int or version != handoffs.VERSION):
        raise FlowError("unsupported handoff version, restore the original run state before resuming")
    frozen, definition = snapshots.load(ws, run)
    now = runs.inputs(ws, run.data['task'], heads(run.data['repos']))
    changed = [key for key, value in now.items() if run.data['inputs'].get(key) != value]
    if changed:
        raise FlowError(f"run {run_id} cannot resume: its inputs changed since it started ({', '.join(changed)}); "
                        'start a new run')
    if run.data.get("trail") and ws.hub:
        trails.copy_task_files(ws, run.data["task"], Path(run.data["folder"]))
    current = ws.config.path.read_text(encoding='utf-8-sig') if ws.config.path else ''
    if runs.digest(current) != run.data.get('settings_hash'):
        rt.say('settings changed since the run started; this run keeps the old ones; add --new to start a new run')
    if run.data.get("uncertain_actions"):
        if opts.yes or not rt.terminal or rt.confirm("Check the external destination first. Is it safe to retry "
                                                      "the interrupted action without duplicating it?") is not True:
            raise FlowError("Reconcile the external action and resume interactively without --yes.")
        run.data.setdefault("reconciled_actions",[]).extend(run.data.pop("uncertain_actions"))
    if opts.from_node:
        graph_ = graph.Graph(definition)
        if opts.from_node not in graph_.nodes:
            raise FlowError(f"no node '{opts.from_node}' in run {run_id}")
        run.clear(graph_.descendants(opts.from_node))
    run.data['status'], run.data['reason'] = 'running', ''
    run.save()
    rt.say(f'run {run.id}: resuming unfinished nodes')
    rt = rt.rebind(frozen) if rt.rebind else replace(rt, workspace=frozen)
    return Flow(rt, run, definition, opts).execute()


def describe(workspace: Workspace, flow: str, opts: Options) -> list[str]:
    """Describe graph nodes through the same handler table used by execution."""
    from mush.flows.nodes import DESCRIBE, only_when, visible

    definition = load_graph(workspace, flow)
    config = copy.deepcopy(workspace.config)
    config.data['agents'] = prompts.defaults(config)
    workspace = Workspace(workspace.root, config)
    council = council_for(workspace, flow, opts)
    agent = None if council else solo_agent(workspace, flow, definition, opts)
    run = runs.Run(Path('.'), {'council': council, 'agent': agent, 'nodes': {}})
    probe = Flow.__new__(Flow)
    probe.run, probe.config, probe.opts = run, config, opts
    probe.graph = graph.Graph(definition)
    lines = [f"{flow}: {'council' if council else f'solo ({agent})'}"]
    for n, node in enumerate(visible(definition), 1):
        probe.node, probe.config = node, config   # each node starts from the same settings, as a run's worker does
        lines.append(f"{n}. " + DESCRIBE[graph.kind(node)](probe, node) + only_when(probe.graph, node))
    return lines
