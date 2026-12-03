"""The flow engine: one engine for every council (SPEC Principle 2).

A flow is a list of steps (`mush/flows/builtin/<flow>.toml`, or `.mush/flows/<flow>.toml` to override):

| step                                   | does                                                              |
|----------------------------------------|-------------------------------------------------------------------|
| `{ ask = "<role>" }`                   | every agent of the role, in parallel, each in a new sandbox call  |
| `{ ask = "security", judge = "judge" }`| reviewers of the diff, then the judge summarizes them             |
| `{ judge = "<judge role>" }`           | the judge gets the replies under shuffled anonymous labels        |
| `{ approve = true }`                   | the person approves the judge's instructions (or `--yes`)         |
| `{ write = "write", retries = n, gate = true }` | one writer; the gate after each attempt; a failed attempt  |
|                                        | starts a fresh writer with the attempts log                       |
| `{ write = "test-first", red = true }` | the reproduction test; the gate must fail and name the test       |
| `{ gate = true, evidence = true }`     | the gate output becomes the investigators' evidence               |
| `{ draft = "draft" }`                  | one planner (`[roles] planner`) writes the plan and its size      |
| `{ ask = "critique" }`                 | critics check the plan, one job each; S: none, M: one, L: all    |
| `{ judge = "plan-judge" }`             | merges plan and critiques; no call when every critic agrees      |
| `{ loop = "check", rounds = 3 }`       | the review loop: fresh reviewers with one job each, the judge,   |
|                                        | fixes from the finders checked by the others, the writer, the gate |

Council off (`--solo`, or `[flows] <flow>.council = false`): one agent, no judge, the same approve, write and gate.
A gate run inside a flow writes no stamp; the trees are blocked until the flow ends, so no push carries evidence
of an unfinished flow (M07). The flow stamps them at the end.
"""

from __future__ import annotations

import hashlib
import random
import re
import secrets
import threading
import tomllib
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, dataclass, field
from pathlib import Path

from mush import agents, napkin, notes, trails
from mush.agents import Access, Reply, Request
from mush.config import WRITING_CLIS
from mush.flows import prompts, runs, scan
from mush.gates import source, stamps
from mush.gates.check import RepoOutcome
from mush.team import Team
from mush.workspace import Workspace, git_out

BUILTIN = Path(__file__).parent / "builtin"
FLOWS = ("plan", "build", "fix", "review")
KINDS = ("ask", "judge", "approve", "write", "gate", "interview", "draft", "loop")
ASK_ROLES = {"propose", "investigate", "assess", "review", "security", "critique"}
JUDGE_ROLES = {"judge", "review-judge", "assess-judge", "plan-judge"}
ONE_AGENT = JUDGE_ROLES | {"check-judge"}
WRITE_ROLES = {"write", "test-first"}
INTERVIEW_ROLES = {"planner"}
# role -> the [roles] key that names its agents
SOURCE = {"propose": "propose", "investigate": "propose", "assess": "assess", "review": "review",
          "security": "review", "judge": "judge", "review-judge": "judge", "assess-judge": "judge", "planner": "planner",
          "draft": "planner", "critique": "critique", "plan-judge": "judge", "check": "review", "check-judge": "judge",
          "fix-propose": "review", "fix-check": "review"}
LABEL = {"propose": "Proposal", "investigate": "Proposal", "assess": "Assessment", "review": "Review",
         "security": "Review", "critique": "Critique", "check": "Check"}
SEVERITY = ["none", "low", "medium", "high"]
SIZES = ("S", "M", "L")
CRITIC_JOBS = ("TASK CHECK", "BREAK CHECK")  # in this order: an M plan gets only the first
CHECK_JOBS = ("BREAK CHECK", "TASK CHECK", "PLAN CHECK")  # an S change gets only the first
# a diff on one of these paths, or a large diff, is reviewed as L whatever the planner said
RISKY = re.compile(r"auth|login|passw|secret|token|credential|permission|crypt|migrat|payment|billing|"
                   r"\.github/workflows|deploy|dockerfile|compose", re.I)
LARGE = (15, 400)  # files, changed lines
# manifest file name -> the command that updates its lockfile; `[sandbox] install` adds or replaces entries (D19)
INSTALL_COMMANDS = {"pyproject.toml": "uv lock",
                    "package.json": "npm install --package-lock-only --ignore-scripts --no-audit --no-fund"}
RESUMABLE = ("waiting", "running", "blocked")  # running: the process ended without a status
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
    ask: Callable[[str], str | None] | None = None  # a free-text answer from the person; None: nobody to ask


@dataclass
class Options:
    council: bool | None = None
    agent: str | None = None
    yes: bool = False
    areas: list[str] = field(default_factory=list)
    trail: str | None = None
    size: str | None = None  # S, M or L: the person's choice wins over the planner's


def diff_size(diff: str) -> str:
    """L for a large diff or one on a risky path, else S: the diff can only raise the planner's size."""
    files = scan.files(diff)
    changed = sum(1 for line in diff.splitlines() if line[:1] in "+-" and not line.startswith(("+++", "---")))
    return "L" if len(files) > LARGE[0] or changed > LARGE[1] or any(RISKY.search(f) for f in files) else "S"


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


def load_steps(workspace: Workspace, flow: str) -> list[dict]:
    override = workspace.state / "flows" / f"{flow}.toml"
    path = override if override.is_file() else BUILTIN / f"{flow}.toml"
    if not path.is_file():
        raise FlowError(f"no flow '{flow}'; flows are {', '.join(FLOWS)}")
    try:
        steps = tomllib.loads(path.read_text(encoding="utf-8-sig")).get("steps")
    except tomllib.TOMLDecodeError as error:
        raise FlowError(f"{path}: not TOML: {error}") from None
    errors = [] if isinstance(steps, list) and steps else ["needs a non-empty `steps` list"]
    for n, step in enumerate(steps or [], 1):
        kind = kind_of(step)
        if kind is None:
            errors.append(f"step {n}: its first key must be one of {', '.join(KINDS)}")
            continue
        value = step[kind]
        allowed = {"ask": ASK_ROLES, "judge": JUDGE_ROLES, "write": WRITE_ROLES,
                   "interview": INTERVIEW_ROLES, "draft": {"draft"}, "loop": {"check"}}.get(kind)
        if allowed and value not in allowed:
            errors.append(f"step {n}: {kind} = {value!r}; one of {', '.join(sorted(allowed))}")
        if "judge" in step and kind == "ask" and step.get("judge") not in JUDGE_ROLES:
            errors.append(f"step {n}: judge = {step['judge']!r}; one of {', '.join(sorted(JUDGE_ROLES))}")
    if errors:
        raise FlowError(f"{path}:\n" + "\n".join(f"- {e}" for e in errors))
    return steps


def warning_lines(data: dict) -> str:
    """The run's warnings as a quote at the top of a report: a degraded council must not read like a full one."""
    return "".join(f"> **Warning:** {w}\n" for w in data.get("warnings", [])) + ("\n" if data.get("warnings") else "")


def kind_of(step: object) -> str | None:
    """A step's kind is its first key; later keys are its options (`gate = true` on a write step)."""
    first = next(iter(step), None) if isinstance(step, dict) else None
    return first if first in KINDS else None


def slug(text: str) -> str:
    return "-".join(re.findall(r"[a-z0-9]+", text.lower()))[:30].strip("-") or "task"


def tail(text: str) -> str:
    return text if len(text) <= TAIL else "...\n" + text[-TAIL:]


def file_hash(path: Path) -> str | None:
    return hashlib.sha256(path.read_bytes()).hexdigest() if path.is_file() else None


class Flow:
    def __init__(self, rt: Runtime, run: runs.Run, steps: list[dict], opts: Options):
        self.rt, self.run, self.steps, self.opts = rt, run, steps, opts
        self.ws = rt.workspace
        self.config = self.ws.config
        self.team = Team(self.config.data)
        self.notes = notes.load(self.ws)
        self.lock = threading.Lock()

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

    def latest(self, key: str, default=None):
        for index in sorted(self.data["results"], key=int, reverse=True):
            if key in self.data["results"][index]:
                return self.data["results"][index][key]
        return default

    def agents_for(self, role: str) -> list[str]:
        if not self.council:
            return [self.data["agent"]]
        value = self.config.data.get("roles", {}).get(SOURCE[role])
        if value is None:
            value = [name for name, spec in self.config.agents.items() if "cli" in spec]
            if role == "critique":  # by default the planner does not check its own plan
                value = [name for name in value if name != self.planner()] or value
        names = [value] if isinstance(value, str) else list(value)
        if not names:
            raise Stop("failed", f"no agent for {role}: set [roles] {SOURCE[role]}")
        return names[:1] if role in ONE_AGENT else names

    def access(self, agent: str) -> Access:
        return Access.TEXT if "api" in self.config.agents[agent] else Access.READ

    def call(self, role: str, agent: str, prompt: str, access: Access, job: str | None = None) -> tuple[str, Reply]:
        invocation = f"{role}-{agent}-{secrets.token_hex(3)}"  # unique even for the same agent twice (M15)
        trail = None if access is Access.TEXT else self.folder
        try:
            reply = self.rt.call(agent, Request(prompt, trail, access))
        except Exception as error:  # one failed call must not stop the others
            reply = Reply(agent, "", "", None, 0, 0.0, [], f"{type(error).__name__}: {error}")
        with self.lock:
            self.data["calls"].append({"id": invocation, "role": role, "agent": agent, "ok": reply.ok,
                                       "error": reply.error[:500], "seconds": reply.seconds,
                                       "tool_calls": reply.tool_calls,
                                       "tokens": asdict(reply.tokens) if reply.tokens else None,
                                       **({"job": job} if job else {})})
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

    def rules(self, diff: str | None = None) -> str:
        if diff:
            chosen = notes.rules_for_files(self.team, self.notes, [self.split(f) for f in scan.files(diff)])
        else:
            chosen = notes.rules_for(self.team, self.notes, set(self.data["areas"]) or {None})
        return notes.render(chosen, self.team)

    def areas_text(self) -> str:
        named = self.data["areas"]
        if not named:
            return f"The whole workspace (lead: {self.team.workspace_lead() or 'unknown'})."
        return "\n".join(f"- {a} (lead: {self.team.lead(a) or 'unknown'})" for a in named)

    def lessons(self) -> str:
        return napkin.render(napkin.load(self.ws)) or "None yet."

    def base_sections(self, diff: str | None = None) -> list[tuple[str, str]]:
        return [("Rules", self.rules(diff)), ("Lessons (the napkin)", self.lessons()), ("Task", self.data["task"]),
                ("Areas", self.areas_text())]

    def learn(self, items: list[str], source: str) -> None:
        """Lessons go to the napkin on their own (no question); one that came back is suggested as a rule."""
        if not items:
            return
        reached = napkin.add(self.ws, items, source)
        self.event("napkin", f"{len(items)} lesson(s) from {source}")
        for lesson in reached:
            self.data.setdefault("suggest", []).append(napkin.suggestion(lesson))

    def known(self) -> list[tuple[str, str]]:
        """Findings the person refuted or accepted in an earlier review round of the same PR (`mush pr`)."""
        known = self.data.get("known")
        return [("Known decisions", prompts.block("DECISIONS", "", known))] if known else []

    # ------------------------------------------------------------ steps

    def ask(self, i: int, step: dict) -> dict:
        role = step["ask"]
        label = f"{i + 1} {role}"
        if role == "critique":
            return self.critique(label)
        diff = self.latest("diff") or self.data.get("diff")
        sections = self.base_sections(diff if role in ("security", "review") else None)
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
        prompt = prompts.build(role, sections)
        replies = self.gather(label, role, [(agent, prompt, None) for agent in self.agents_for(role)])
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

    def gather_jobs(self, label: str, role: str, asks: list[tuple[str, str, str]]) -> tuple[list[dict], list[str]]:
        """Like gather, for asks that each have their own job. A job whose agent gave no usable reply is asked once
        more from another agent of the list (one that replied first). Returns the replies and the jobs that still
        have none: a missing job is never counted as an agreement (real run 2026-12-03: a critic timed out, the
        other agreed, and the plan went on as if both had)."""
        replies = self.gather(label, role, asks, required=False)
        done = {r["agent"] for r in replies}
        missing = [(agent, prompt, job) for agent, prompt, job in asks if job not in {r.get("job") for r in replies}]
        if missing:
            others = list(dict.fromkeys([*done, *(a for a, _, _ in asks)]))
            retry = [(next((o for o in others if o != agent), agent), prompt, job) for agent, prompt, job in missing]
            self.event(label, "asking again for " + ", ".join(f"{job} ({agent})" for agent, _, job in retry))
            replies += self.gather(f"{label} again", role, retry, required=False)
        left = [job for _, _, job in asks if job not in {r.get("job") for r in replies}]
        for job in left:
            self.data.setdefault("missing", []).append(f"{role} {job} at step {label}")
            self.event(label, f"{job} has no reply: it did not run")
        return replies, left

    def one_reply(self, label: str, role: str, agent: str, prompt: str, job: str | None = None) -> dict | None:
        """One agent's usable reply, or None. A reply with no format line is asked once more with a reminder; a
        reply that is still unusable is kept in the run folder (dropped-<invocation>.md), never only counted."""
        for attempt in (1, 2):
            invocation, reply = self.call(role, agent, prompt if attempt == 1 else prompt + prompts.format_reminder(role),
                                          self.access(agent), job)
            if not reply.ok:
                self.keep_dropped(invocation, reply.text, reply.error)
                self.event(label, f"{invocation} dropped: {reply.error[:200]}")
                return None
            body = prompts.from_header(role, reply.text)
            if body is not None:
                if body != prompts.clean(reply.text):
                    self.event(label, f"{invocation}: cut the text before the {role} format line")
                return {"id": invocation, "agent": reply.agent, "text": body, **({"job": job} if job else {})}
            self.keep_dropped(invocation, reply.text, f"no line in the {role} format")
            self.event(label, f"{invocation} has no line in the {role} format"
                       + ("; asking once more with a format reminder" if attempt == 1 else "; dropped"))
        return None

    def keep_dropped(self, invocation: str, text: str, why: str) -> None:
        path = self.run.folder / f"dropped-{invocation}.md"
        path.write_text(f"# Dropped: {invocation}\n\nWhy: {why[:500]}\n\n---\n\n{text}\n", encoding="utf-8", newline="\n")

    def labelled(self, replies: list[dict]) -> list[tuple[str, dict]]:
        order = list(replies)
        random.SystemRandom().shuffle(order)
        return [(chr(ord("A") + n), reply) for n, reply in enumerate(order)]

    def summarize(self, i: int, judge_role: str, replies: list[dict], diff: str) -> str:
        labelled = self.labelled(replies)
        reviews = "\n\n".join(prompts.block("REVIEW", label, r["text"]) for label, r in labelled)
        prompt = prompts.build(judge_role, [("Diff", prompts.block("DIFF", "", diff)), ("Reviews", reviews)],
                               first="# Security summary")
        agent = self.agents_for(judge_role)[0]
        _, reply = self.call(judge_role, agent, prompt, self.access(agent))
        if not reply.ok:
            self.event(f"{i + 1} security", f"the judge's summary failed ({reply.error[:200]}); showing every review")
            return "\n\n".join(f"Review {label}:\n{r['text']}" for label, r in labelled)
        return prompts.clean(reply.text)

    def judge(self, i: int, step: dict) -> dict:
        role = step["judge"]
        label = f"{i + 1} {role}"
        if role == "plan-judge":
            return self.plan_judge(label)
        replies = self.latest("replies")
        asked = self.latest("role")
        if not self.council:
            only = replies[0]
            self.event(label, "solo: no judge")
            result = {"verdict": only["text"], "pick": only["agent"]}
            if role == "judge":
                result["instructions"] = only["text"]
            return self.after_judge(role, result)
        labelled = self.labelled(replies)
        word = LABEL[asked]
        data = "\n\n".join(prompts.block(word.upper(), letter, r["text"]) for letter, r in labelled)
        sections = self.base_sections(self.data.get("diff") if role == "review-judge" else None)
        if role == "review-judge":
            sections += [("Pull request", prompts.block("PR", "", self.data.get("pr", ""))),
                         ("Diff", prompts.block("DIFF", "", self.data.get("diff", ""))), *self.known(),
                         ("Comment language", self.data.get("comments") or "English")]
        sections.append((f"{word}s", data))
        agent = self.agents_for(role)[0]
        self.event(label, f"judging {len(labelled)} anonymous {word.lower()}(s)")
        _, reply = self.call(role, agent, prompts.build(role, sections), self.access(agent))
        if not reply.ok:
            raise Stop("failed", f"the judge failed: {reply.error[:300]}")
        head = prompts.header(role, reply.text)
        if head is None:
            raise Stop("failed", "the judge's reply does not start with a VERDICT line")
        text = prompts.clean(reply.text)
        result = {"labels": {letter: r["id"] for letter, r in labelled}, "verdict": text, "head": head}
        self.event(label, head)
        if role == "judge":
            if head == "VERDICT: REJECT":
                raise Stop("rejected", "the judge rejected every proposal: " + prompts.section(text, "Reasoning")[:500])
            pick = re.fullmatch(r"VERDICT: PICK ([A-Z])", head)
            chosen = dict(labelled).get(pick.group(1)) if pick else None
            result["pick"] = chosen["agent"] if chosen else None
            result["instructions"] = prompts.section(text, "Instructions for the writer") or text
        return self.after_judge(role, result)

    def after_judge(self, role: str, result: dict) -> dict:
        if role in ("assess-judge", "review-judge"):
            name = "register.md" if role == "assess-judge" else "review.md"
            (self.run.folder / name).write_text(warning_lines(self.data) + result["verdict"] + "\n", encoding="utf-8",
                                                newline="\n")
            result["output"] = str(self.run.folder / name)
            self.event(role, f"wrote {self.run.folder / name}")
        return result

    def interview(self, i: int, step: dict) -> dict:
        """The planner asks only what the code and the register cannot answer; the answers come back to it.
        With --yes, or in the last round, it must decide and list its assumptions. Answers are kept in the run, so
        a resumed run does not ask them again."""
        label = f"{i + 1} {step['interview']}"
        qa: list[dict] = self.data.setdefault("interview", {}).setdefault(str(i), [])
        pending: list[str] = self.data.setdefault("interview_pending", {}).setdefault(str(i), [])
        rounds = int(step.get("rounds", 2))
        agent = self.planner()
        self.answer(pending, qa)  # a resumed run asks only the questions left open
        for round_ in range(rounds + 1):
            alone = self.opts.yes or round_ == rounds
            sections = [*self.base_sections(), ("Risk register", self.latest("verdict") or "None"),
                        ("Answers so far", "\n\n".join(f"Q: {x['q']}\nA: {x['a']}" for x in qa) or "None"),
                        ("The person", "Not available: ask nothing, decide and list your assumptions." if alone
                         else "Available for up to 5 short questions.")]
            text = self.planner_reply(label, agent, prompts.build("planner", sections))
            head = prompts.header("planner", text)
            if head == "PLAN: READY":
                path = self.run.folder / "plan.md"
                path.write_text(f"# Plan: {self.data['task']}\n\n" + text.split("\n", 1)[-1].strip() + "\n",
                                encoding="utf-8", newline="\n")
                self.event(label, f"wrote {path}")
                return {"instructions": path.read_text(encoding="utf-8"), "output": str(path)}
            if alone:
                raise Stop("failed", "the planner gave no plan")
            questions = [line.split(":", 1)[1].strip() for line in text.splitlines()[1:]
                         if re.match(r"Q\d+:", line.strip())][:5]
            self.event(label, f"{len(questions)} question(s) for the person")
            pending[:] = questions
            self.answer(pending, qa)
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

    def answer(self, pending: list[str], qa: list[dict]) -> None:
        while pending:
            answer = self.rt.ask(pending[0]) if self.rt.ask else None
            if answer is None:
                self.run.save()
                raise Stop("waiting", f"the planner has questions; resume with `mush plan --resume {self.run.id}` "
                                      "in a terminal, or add --yes to let it decide")
            qa.append({"q": pending.pop(0), "a": answer or "(no answer: decide yourself)"})
            self.run.save()

    def planner(self) -> str:
        if not self.council:
            return self.data["agent"]
        roles = self.config.data.get("roles", {})
        return roles.get("planner") or roles.get("judge") or next(n for n, a in self.config.agents.items() if "cli" in a)

    # ------------------------------------------------------------ build: plan, critique, final plan

    def draft(self, i: int, step: dict) -> dict:
        """One planner writes the plan and its size; a different agent writes the code (`choose_writer`)."""
        label = f"{i + 1} draft"
        agent = self.planner()
        reply = self.one_reply(label, "draft", agent, prompts.build("draft", self.base_sections()))
        if reply is None:
            raise Stop("failed", f"the planner gave no plan; its replies are kept in {self.run.folder}")
        head, _, body = reply["text"].partition("\n")
        size = self.opts.size or head.split()[-1]
        self.data["size"] = size
        self.event(label, f"{agent} wrote the plan; size {size}" + (" (your --size)" if self.opts.size else ""))
        return {"draft": body.strip(), "planner": agent, "size": size, "instructions": body.strip()}

    def critique(self, label: str) -> dict:
        """Critics check the plan, one job each: S skips them, M asks only the first (the task check)."""
        size = self.data.get("size", "M")
        if not self.council or size == "S":
            self.event(label, "skipped: " + ("solo" if not self.council else "size S"))
            return {"role": "critique", "replies": [], "skipped": True}
        critics = self.agents_for("critique")[:1 if size == "M" else None]
        sections = [*self.base_sections(), ("Plan", prompts.block("PLAN", "", self.latest("draft") or ""))]
        asks = [(agent, prompts.build("critique", [*sections, ("Your job", CRITIC_JOBS[k % len(CRITIC_JOBS)])]),
                 CRITIC_JOBS[k % len(CRITIC_JOBS)]) for k, agent in enumerate(critics)]
        replies, missing = self.gather_jobs(label, "critique", asks)
        return {"role": "critique", "replies": replies, "missing": missing}

    def plan_judge(self, label: str) -> dict:
        """The judge merges the plan and the critiques into one plan. No judge call when every critic agrees."""
        replies = self.latest("replies") or []
        missing = self.latest("missing") or []
        if not self.council or not replies or all(prompts.header("critique", r["text"]) == "CRITIQUE: AGREE"
                                                  for r in replies):
            why = "solo" if not self.council else "no critique" if not replies else                 "every critic that replied agrees" if missing else "every critic agrees"
            self.event(label, f"skipped: {why}")
            return {"skipped": True}
        labelled = self.labelled(replies)
        data = "\n\n".join(prompts.block("CRITIQUE", letter, r["text"]) for letter, r in labelled)
        sections = [*self.base_sections(), ("Plan", prompts.block("PLAN", "", self.latest("draft") or "")),
                    ("Critiques", data)]
        agent = self.agents_for("plan-judge")[0]
        self.event(label, f"judging {len(labelled)} anonymous critique(s)")
        _, reply = self.call("plan-judge", agent, prompts.build("plan-judge", sections), self.access(agent))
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

    def approve(self, i: int, step: dict) -> dict:
        text = self.latest("instructions") or self.latest("verdict") or ""
        self.rt.say(f"\n{text}\n")
        for item in self.data.get("missing", []):
            self.rt.say(f"not checked: {item} (no agent gave a usable reply)")
        if self.data.get("size"):
            self.rt.say(f"Size: {self.data['size']} (S: no plan critique, one reviewer; M: one critic, three "
                        "reviewers; L: two critics, three reviewers and a gap pass). `--size` sets it yourself.")
        self.rt.say(f"Areas:\n{self.areas_text()}")
        if self.data["flow"] == "plan":
            areas = prompts.section(text, "Areas")
            if areas:
                self.rt.say(f"The plan names these areas; each lead must agree:\n{areas}")
        self.ask_person(f"{i + 1} approve", "approve and continue?", self.opts.yes)
        return {"approved": True}

    def ask_person(self, label: str, question: str, yes: bool) -> None:
        if yes:
            self.event(label, f"{question} yes (--yes)")
            return
        answer = self.rt.confirm(question)
        if answer is None:
            raise Stop("waiting", f"{question} Resume with `mush {self.data['flow']} --resume {self.run.id}` "
                                  "in a terminal, or add --yes")
        if not answer:
            raise Stop("stopped", f"not approved: {question}")
        self.event(label, f"{question} yes")

    def choose_writer(self) -> str:
        writers = [name for name, spec in self.config.agents.items() if spec.get("cli") in WRITING_CLIS]
        if not writers:
            raise Stop("failed", "no agent can write: add a claude or codex agent")
        if not self.council and self.data["agent"] in writers:
            return self.data["agent"]
        planner = self.latest("planner")  # the planner never writes its own plan, when another agent can
        if planner and any(w != planner for w in writers):
            writers = [w for w in writers if w != planner]
        setting = self.config.data.get("roles", {}).get("write", "winner")
        if self.council and setting != "winner":
            if setting in writers:
                return setting
            self.event("write", f"[roles] write = {setting} is the planner; another agent writes")
        if self.latest("pick") in writers:
            return self.latest("pick")
        counts = runs.writes_per_agent(self.ws)
        return min(writers, key=lambda name: (counts.get(name, 0), writers.index(name)))

    def write(self, i: int, step: dict, instructions: str | None = None, key: str | None = None,
              writer: str | None = None) -> dict:
        """One writer and the gate after each attempt. The review loop passes its fixes as `instructions`, its own
        attempts `key` and the writer of the change."""
        role = step["write"]
        label = f"{i + 1} {role}"
        writer = writer or self.choose_writer()
        attempts = self.data.setdefault("attempts", {}).setdefault(key or str(i), [])
        test = self.latest("test") if step.get("keep_test") else None
        retries = int(step.get("retries", 0))
        while len(attempts) <= retries:
            sections = [*self.base_sections(),
                        ("Instructions for the writer", instructions or self.latest("instructions") or "")]
            if attempts:
                sections.append(("Earlier attempts", "\n\n".join(
                    f"### Attempt {a['n']}\n\nResult: {a['result']}\n\nGate output:\n\n```\n{a['gate']}\n```"
                    for a in attempts)))
            self.event(label, f"attempt {len(attempts) + 1} of {retries + 1}")
            before = agents.snapshot(self.folder)  # edits already in the trail are not this agent's
            _, reply = self.call(role, writer, prompts.build(role, sections), Access.WRITE)
            diff = agents.diff(self.folder)
            own = agents.diff(self.folder, since=before)
            head = prompts.header(role, reply.text) if reply.ok else None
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
            if role == "test-first":
                return self.red(label, reply, own)
            note = head or (f"the writer failed: {reply.error[:300]}" if not reply.ok else "no RESULT line")
            if install_error:
                gate = GateRun(False, install_error)
            elif not own.strip():
                gate = GateRun(False, "the writer changed nothing")
            elif step.get("gate"):
                gate = self.gate_run(label, block=True)
            else:
                gate = GateRun(True, "")
            attempts.append({"n": len(attempts) + 1, "result": note, "gate": tail(gate.output)})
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
                return {"writer": writer, "diff": diff, "flags": flags, "outside": outside,
                        "handoff": "\n\n".join(f"{title}:\n{prompts.section(reply.text, title)}"
                                               for title in ("Handoff", "Not done")
                                               if prompts.section(reply.text, title)),
                        "dependencies": dependencies, "installed": installed, "manual": manual,
                        "gate": [asdict(o) | {"stamp": None} for o in gate.outcomes]}
            self.event(label, "the gate failed" if own.strip() else "nothing changed")
        raise Stop("failed", f"the gate failed after {len(attempts)} attempt(s); the edits stay in the trail")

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
        return {"test": {"path": path, "name": name, "sha": file_hash(self.folder / path)}, "red": tail(gate.output)}

    def outside(self, diff: str) -> list[str]:
        named = set(self.data["areas"])
        if not named:
            return []
        touched = {self.team.owner(*self.split(f)) for f in scan.files(diff)}
        leave = sorted((a for a in touched if not named & set(self.team.chain(a))), key=lambda a: a or "")
        return [f"{a or 'workspace'} (lead: {self.team.lead(a) or 'unknown'})" for a in leave]

    # ------------------------------------------------------------ build: the review loop

    def loop(self, i: int, step: dict) -> dict:
        """Fresh reviewers with one job each → the judge verifies (no judge when all say LGTM) → the finders
        propose fixes, the other reviewers check them → the writer applies them → the gate → a recheck of the fix
        diff. Ends at LGTM, or stops with the open findings after `rounds` reviews. Nits never block."""
        label = f"{i + 1} review"
        rounds = int(step.get("rounds", 3))
        state = self.data.setdefault("loops", {}).setdefault(str(i), {"rounds": []})
        writer = self.latest("writer")
        if writer is None:
            raise Stop("failed", "the review loop needs a write step before it")
        size = self.opts.size or max(self.data.get("size", "M"), diff_size(agents.diff(self.folder)), key=SIZES.index)
        self.event(label, f"size {size}")
        out: dict = {}
        while len(state["rounds"]) < rounds:
            n = len(state["rounds"])
            diff = agents.diff(self.folder)
            tag = f"{label} round {n + 1}"
            replies = self.first_checks(tag, size, diff) if n == 0 else \
                self.recheck(tag, state["rounds"][-1]["findings"], state.get("fix_diff", ""))
            verdict = self.check_verdict(tag, replies, diff)
            state["rounds"].append({"replies": replies, **verdict})
            self.report(state["rounds"])
            self.run.save()
            if verdict["lgtm"]:
                self.event(tag, "LGTM" + (" (with nits)" if verdict["nits"] else ""))
                return {**out, "review": "LGTM", "rounds": n + 1, "nits": verdict["nits"],
                        "output": str(self.run.folder / "review.md")}
            self.event(tag, f"{len(verdict['findings'])} finding(s) to fix")
            if n + 1 == rounds:
                break
            fixes = self.fixes(tag, verdict["findings"], diff)
            before = agents.snapshot(self.folder)
            out = self.write(i, {"write": "write", "retries": 2, "gate": True}, fixes, f"{i}-fix{n + 1}", writer)
            state["fix_diff"] = agents.diff(self.folder, since=before)
            self.run.save()
        left = state["rounds"][-1]["findings"]
        raise Stop("stopped", f"{len(left)} finding(s) still open after {rounds} review round(s); see "
                              f"{self.run.folder / 'review.md'}; the edits stay in the trail")

    def reviewers(self) -> list[str]:
        return self.agents_for("check")

    def offset(self) -> int:
        """Which agent gets which job changes from run to run, so no model always does the same job."""
        return int(hashlib.sha256(self.run.id.encode()).hexdigest(), 16)

    def check_prefix(self, diff: str) -> list[tuple[str, str]]:
        """The context pack every reviewer of a round shares, first, so the providers can cache it."""
        files = "\n".join(f"- {f}" for f in scan.files(diff)) or "None"
        return [("Rules", self.rules(diff)), ("Lessons (the napkin)", self.lessons()), ("Areas", self.areas_text()),
                ("Changed files", files), ("Diff", prompts.block("DIFF", "", diff))]

    def job_sections(self, job: str) -> list[tuple[str, str]]:
        """Each job sees only what it needs: the task check does not see the plan, the break check sees no task."""
        task = ("Task", self.data["task"])
        plan = ("Plan", prompts.block("PLAN", "", self.latest("instructions") or ""))
        handoff = ("Handoff", prompts.block("HANDOFF", "", self.latest("handoff") or "None"))
        return {"TASK CHECK": [task], "PLAN CHECK": [task, plan, handoff], "GAP PASS": [task, plan]}.get(job, [])

    def first_checks(self, tag: str, size: str, diff: str) -> list[dict]:
        who = self.reviewers()  # solo: the one agent
        jobs = [CHECK_JOBS[k % len(CHECK_JOBS)] for k in range(1 if size == "S" else len(who))]
        start = self.offset()
        pairs = [(who[(start + k) % len(who)], job) for k, job in enumerate(jobs)]
        prefix = self.check_prefix(diff)
        replies, _ = self.gather_jobs(tag, "check", [
            (agent, prompts.build("check", [*prefix, *self.job_sections(job), ("Your job", job)]), job)
            for agent, job in pairs])
        if not replies:
            raise Stop("failed", f"no review job gave a usable reply at {tag}")
        if size == "L" and self.council:
            agent = who[(start + len(pairs)) % len(who)]
            reviews = "\n\n".join(prompts.block("CHECK", letter, r["text"]) for letter, r in self.labelled(replies))
            prompt = prompts.build("check", [*prefix, *self.job_sections("GAP PASS"), ("Reviews", reviews),
                                             ("Your job", "GAP PASS")])
            gap, _ = self.gather_jobs(f"{tag} gap", "check", [(agent, prompt, "GAP PASS")])
            replies += gap
        return replies

    def recheck(self, tag: str, findings: list[dict], fix_diff: str) -> list[dict]:
        """Later rounds: the first finder and one other reviewer check the fix diff only."""
        who = self.reviewers()
        finders = [a for f in findings for a in f["finders"] if a in who]
        first = finders[0] if finders else who[0]
        pairs = [first] + ([next(a for a in who if a != first)] if self.council and any(a != first for a in who)
                           else [])
        text = "\n\n".join(f["text"] for f in findings)
        sections = [("Rules", self.rules(fix_diff)), ("Lessons (the napkin)", self.lessons()),
                    ("Areas", self.areas_text()), ("Findings of the last round", prompts.block("FINDINGS", "", text)),
                    ("Fix diff", prompts.block("DIFF", "", fix_diff)), ("Your job", "RECHECK")]
        prompt = prompts.build("check", sections)
        return self.gather(tag, "check", [(agent, prompt, "RECHECK") for agent in pairs])

    def check_verdict(self, tag: str, replies: list[dict], diff: str) -> dict:
        """LGTM without a judge when every reviewer says so; else the judge verifies. Solo: the one review is it."""
        nits = "\n".join(line for r in replies for line in napkin.items(prompts.section(r["text"], "Nits")))
        if all(prompts.header("check", r["text"]) == "CHECK: LGTM" for r in replies):
            self.event(tag, "every reviewer says LGTM: no judge call")
            return {"lgtm": True, "text": "", "findings": [], "nits": nits}
        if not self.council:
            only = replies[0]
            found = [{"id": f"F{k}", "text": b.replace("### ", f"### F{k} ", 1), "finders": [only["agent"]]}
                     for k, b in enumerate(blocks(only["text"]), 1)] or [self.unparsed(only["text"], [only["agent"]])]
            return {"lgtm": False, "text": only["text"], "findings": found, "nits": nits}
        labelled = self.labelled(replies)
        data = "\n\n".join(prompts.block("CHECK", letter, f"Job: {r.get('job', '?')}\n\n{r['text']}")
                           for letter, r in labelled)
        sections = [*self.check_prefix(diff), ("Task", self.data["task"]),
                    *self.job_sections("PLAN CHECK")[1:], ("Reviews", data)]
        agent = self.agents_for("check-judge")[0]
        self.event(tag, f"judging {len(labelled)} anonymous review(s)")
        _, reply = self.call("check-judge", agent, prompts.build("check-judge", sections), self.access(agent))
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
                "labels": {letter: r["id"] for letter, r in labelled}, "confirmed": confirmed}

    @staticmethod
    def unparsed(text: str, finders: list[str]) -> dict:
        body = prompts.section(text, "Findings") or text
        return {"id": "F1", "text": f"### F1 (the findings, as the review wrote them)\n{body}", "finders": finders}

    def fixes(self, tag: str, findings: list[dict], diff: str) -> str:
        """The finder of each finding proposes its fix; every other reviewer checks the fixes it did not propose
        (one call per agent for all its findings). The writer gets each finding, its fix and the objections."""
        who = self.reviewers()
        proposals: dict[str, str] = {}
        objections: dict[str, list[str]] = {}
        if self.council:
            prefix = [("Rules", self.rules(diff)), ("Lessons (the napkin)", self.lessons()),
                      ("Areas", self.areas_text()), ("Diff", prompts.block("DIFF", "", diff))]
            owner = {f["id"]: (f["finders"] or [who[0]])[0] for f in findings}
            mine = {agent: [f for f in findings if owner[f["id"]] == agent] for agent in dict.fromkeys(owner.values())}
            asks = [(agent, prompts.build("fix-propose", [*prefix, ("Findings", prompts.block(
                "FINDINGS", "", "\n\n".join(f["text"] for f in items)))]), None) for agent, items in mine.items()]
            for reply in self.gather(f"{tag} fixes", "fix-propose", asks, required=False):
                for b in blocks("## Fixes\n" + reply["text"].partition("\n")[2], "Fixes"):
                    if block_id(b):
                        proposals[block_id(b)] = b.partition("\n")[2].strip()
            checks = []
            for agent in who:
                theirs = [f for f in findings if owner[f["id"]] != agent and f["id"] in proposals]
                if theirs:
                    text = "\n\n".join(f"{f['text']}\n\nProposed fix:\n{proposals[f['id']]}" for f in theirs)
                    checks.append((agent, prompts.build("fix-check", [*prefix, ("Findings and proposed fixes",
                                                                                prompts.block("FIXES", "", text))]),
                                   None))
            for reply in self.gather(f"{tag} fix check", "fix-check", checks, required=False):
                for b in blocks("## Objections\n" + reply["text"].partition("\n")[2], "Objections"):
                    if block_id(b):
                        objections.setdefault(block_id(b), []).append(b.partition("\n")[2].strip())
        parts = ["## Review fixes", "",
                 "Fix each finding below. Apply its proposed fix; when an objection shows with evidence that the fix "
                 "is wrong or incomplete, apply the objection's better fix and say why. Change nothing else."]
        for f in findings:
            parts += ["", f["text"], "", "Proposed fix:", proposals.get(f["id"], "None: use the Fix line above."),
                      "", "Objections:", "\n\n".join(objections.get(f["id"], [])) or "None"]
        return "\n".join(parts)

    def report(self, rounds: list[dict]) -> None:
        """`review.md` in the run folder: each round's verdict, the open findings and the nits."""
        lines = [f"# Review of the build: {self.data['task']}", ""]
        for n, r in enumerate(rounds, 1):
            result = "LGTM" if r["lgtm"] else f"{len(r['findings'])} finding(s)"
            lines += [f"## Round {n}: {result}", ""]
            lines += [f["text"] + "\n" for f in r["findings"]]
            if r["nits"]:
                lines += ["Nits (they do not block):", "", r["nits"], ""]
        (self.run.folder / "review.md").write_text(warning_lines(self.data) + "\n".join(lines).rstrip() + "\n",
                                                   encoding="utf-8", newline="\n")

    def gate(self, i: int, step: dict) -> dict:
        label = f"{i + 1} gate"
        gate = self.gate_run(label, block=not step.get("evidence"))
        if step.get("evidence"):
            return {"evidence": "" if gate.ok else tail(gate.output)}
        if not gate.ok:
            raise Stop("failed", "the gate failed")
        return {"gate": [asdict(o) | {"stamp": None} for o in gate.outcomes]}

    def gate_run(self, label: str, block: bool) -> GateRun:
        if block:  # no stamp, and no `mush check` by hand, while the flow runs (M07)
            for path in self.data["repos"].values():
                tree = source.tree(Path(path))
                stamps.block(self.ws, tree, f"mush run {self.run.id} has not finished")
                with self.lock:
                    if tree not in self.data.setdefault("blocked", []):
                        self.data["blocked"].append(tree)
            self.run.save()
        self.event(label, "running the gate")
        try:
            gate = self.rt.gate(self.ws, self.data["trail"])
        except Exception as error:
            gate = GateRun(False, f"the gate could not run: {error}")
        self.event(label, "gate passed" if gate.ok else "gate failed")
        return gate

    def unblock(self) -> None:
        for tree in self.data.get("blocked", []):
            stamps.unblock(self.ws, tree)
        self.data["blocked"] = []
        self.run.save()

    # ------------------------------------------------------------ run

    def finish(self) -> None:
        if self.latest("severity") == "high":
            self.rt.say(f"\n{self.latest('summary')}\n")
            # --yes never accepts a high finding: the person decides (judge role, Security summary)
            self.ask_person("security", "the security review rates a finding high; accept the change anyway?", False)
        if self.data["flow"] == "build" and self.data.get("missing"):
            # like a high security finding: --yes never accepts a check that did not run
            self.ask_person("missing", "these checks did not run: " + "; ".join(self.data["missing"])
                            + ". Accept the change without them?", False)
        outside = self.latest("outside") or []
        if outside:
            self.ask_person("areas", f"the diff leaves the named areas: {', '.join(outside)}; "
                                     "do their leads agree?", self.opts.yes)
        outcomes = self.latest("gate") or []
        for outcome in outcomes:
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
        if self.data.get("trail"):
            self.rt.say(f"trail {self.data['trail']}: {self.folder}; review the diff and commit it, then "
                        f"`mush pr {self.data['trail']}` pushes it and opens the PR")
        plan = self.run.folder / "plan.md"
        if self.data["flow"] == "plan" and plan.is_file():  # approved: share it with the team (mush.plans)
            from mush import plans

            saved = plans.save(self.ws, self.run.id, self.data["task"], plan, self.run.folder / "register.md")
            self.data["saved_plan"] = str(saved)
            self.event("plan", f"saved {saved}; commit it")
        self.run.finish("done")
        self.event("done", "the run finished")

    def execute(self) -> runs.Run:
        try:
            while self.data["step"] < len(self.steps):
                index = self.data["step"]
                step = self.steps[index]
                kind = kind_of(step)
                result = getattr(self, kind)(index, step)
                self.data["results"][str(index)] = result
                self.data["step"] = index + 1
                self.run.save()
            self.finish()
        except Stop as stop:
            if stop.status not in ("blocked", "waiting"):
                self.unblock()
            self.run.finish(stop.status, stop.reason)
            self.event(stop.status, stop.reason)
        return self.run


def solo_agent(workspace: Workspace, flow: str, steps: list[dict], opts: Options) -> str:
    config = workspace.config
    agent = opts.agent or config.data.get("flows", {}).get(flow, {}).get("agent")
    if agent is None:
        role = next((s["ask"] for s in steps if "ask" in s), "propose")
        value = config.data.get("roles", {}).get(SOURCE[role])
        names = [value] if isinstance(value, str) else list(value or [])
        agent = names[0] if names else next((n for n, a in config.agents.items() if "cli" in a), None)
    if agent is None or agent not in config.agents:
        raise FlowError(f"no agent for a solo run: {agent or 'none'}; set --agent or [agents]")
    if "api" in config.agents[agent]:
        raise FlowError(f"agent '{agent}' is an api agent: it cannot read the trail (plan D6)")
    return agent


def council_for(workspace: Workspace, flow: str, opts: Options) -> bool:
    if opts.council is not None:
        return opts.council
    return bool(workspace.config.data.get("flows", {}).get(flow, {}).get("council", True))


def heads(repos: dict[str, str]) -> dict[str, str]:
    return {repo: git_out(Path(path), "rev-parse", "HEAD") for repo, path in repos.items()}


def start(rt: Runtime, flow: str, task: str, opts: Options, extra: dict | None = None) -> runs.Run:
    """Start a run. extra (review): `folder` (the PR head), `repos`, `pr` (its text) and `diff`."""
    ws = rt.workspace
    steps = load_steps(ws, flow)
    if not task.strip():
        raise FlowError(f"mush {flow} needs a task: mush {flow} \"<what to do>\"")
    team = Team(ws.config.data)
    unknown = [a for a in opts.areas if a not in team.areas]
    if unknown:
        raise FlowError(f"unknown area(s) {', '.join(unknown)}; areas: {', '.join(sorted(team.areas)) or '(none)'}")
    unfinished = next((r for r in runs.all_runs(ws) if r.data["flow"] == flow and r.data["task"] == task
                       and r.data["status"] in RESUMABLE), None)
    if unfinished is not None:  # SPEC: a stopped run resumes when you run the same command again
        try:
            return resume(rt, flow, unfinished.id, opts)
        except FlowError as error:
            rt.say(str(error).removesuffix("; start a new run") + "; starting a new run")
    council = council_for(ws, flow, opts)
    agent = None if council else solo_agent(ws, flow, steps, opts)
    extra = dict(extra or {})
    trail = None
    if flow in ("build", "fix"):
        trail = opts.trail or f"{flow}-{slug(task)}-{secrets.token_hex(2)}"
        opened = trails.open_trail(ws, trail)
        folder = trails.root(ws, trail) if ws.hub else next(iter(opened.values()))
        repos = {repo: str(path) for repo, path in opened.items()}
    elif "folder" in extra:
        folder, repos = Path(extra.pop("folder")), extra.pop("repos", {})
    else:  # plan: the workspace as it is, read-only
        folder = ws.root
        repos = {repo: str(path) for repo, path in ws.repos().items() if (path / ".git").exists()}
    run = runs.new(ws, flow, task, trail, {
        "council": council, "agent": agent, "areas": list(opts.areas), "folder": str(folder), "repos": repos,
        "inputs": runs.inputs(ws, steps, task, heads(repos)), **extra})
    rt.say(f"run {run.id}: {flow} {'council' if council else f'solo ({agent})'}"
           + (f", trail {trail} at {folder}" if trail else ""))
    return Flow(rt, run, steps, opts).execute()


def resume(rt: Runtime, flow: str, run_id: str, opts: Options) -> runs.Run:
    ws = rt.workspace
    try:
        run = runs.load(ws, run_id)
    except KeyError as error:
        raise FlowError(str(error.args[0])) from None
    if run.data["flow"] != flow:
        raise FlowError(f"run {run_id} is a {run.data['flow']} run; use `mush {run.data['flow']} --resume {run_id}`")
    if run.data["status"] in ("done", "rejected"):
        raise FlowError(f"run {run_id} is {run.data['status']}; start a new run")
    steps = load_steps(ws, flow)
    now = runs.inputs(ws, steps, run.data["task"], heads(run.data["repos"]))
    changed = [key for key, value in now.items() if run.data["inputs"].get(key) != value]
    if changed:
        raise FlowError(f"run {run_id} cannot resume: its inputs changed since it started ({', '.join(changed)}); "
                        "start a new run")
    run.data["status"], run.data["reason"] = "running", ""
    run.save()
    rt.say(f"run {run.id}: resuming at step {run.data['step'] + 1} of {len(steps)}")
    return Flow(rt, run, steps, opts).execute()


def describe(workspace: Workspace, flow: str, opts: Options) -> list[str]:
    """`--dry-run`: the steps and who does each, without a call."""
    steps = load_steps(workspace, flow)
    council = council_for(workspace, flow, opts)
    agent = None if council else solo_agent(workspace, flow, steps, opts)
    run = runs.Run(Path("."), {"council": council, "agent": agent, "results": {}})
    probe = Flow.__new__(Flow)
    probe.run, probe.config = run, workspace.config
    lines = [f"{flow}: {'council' if council else f'solo ({agent})'}"]
    for n, step in enumerate(steps, 1):
        kind = kind_of(step)
        role = step[kind]
        if kind == "draft":
            lines.append(f"{n}. draft (the plan): {probe.planner()}")
        elif kind == "loop":
            judge = f", judge {probe.agents_for('check-judge')[0]}" if council else ""
            lines.append(f"{n}. review loop: {', '.join(probe.agents_for('check'))}{judge}, "
                         f"up to {step.get('rounds', 3)} round(s)")
        elif kind in ("ask", "judge"):
            if (kind == "judge" or role == "critique") and not council:
                lines.append(f"{n}. {role}: skipped (solo)")
                continue
            lines.append(f"{n}. {role}: {', '.join(probe.agents_for(role))}")
        else:
            extra = ", ".join(f"{k} = {v}" for k, v in step.items() if k != kind)
            lines.append(f"{n}. {kind}{f' {role}' if isinstance(role, str) else ''}{f' ({extra})' if extra else ''}")
    return lines
