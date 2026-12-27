"""The blind test of a skill change (SPEC: Skills, "The blind test"; `mush skills compare`, the Compare button).

A skill change must make the output better, not only different. The test takes 1-5 saved steps of past runs that
used the skill (`.mush/runs/<id>/steps.jsonl`: each prompt is kept). Each step runs twice with the same model: once
with the skill as it is at git `HEAD` (the old version) and once with the working tree (the new version). The saved
prompt is rebuilt for each version: the skill's job text under `## Your job` is replaced, and the skills marker is
filled with the skill bodies inline (a text call, so both versions get the same kind of call). The prompt does not
say that it is a test.

The two outputs get the labels A and B in random order. One judge call per pair scores both against a fixed rubric
(the job `judge#compare`), and never sees which one is new. A model call is not repeatable, so each step runs k times
per version (`--runs-per-input`, default 2), each run judged on its own. One negative control checks the judge: the
first step's old output against a second old output. Both are the same version, so the judge must score a tie; when
it does not, the record says "judge not reliable". The person reads the outputs, the scores, then which one is new,
and keeps or reverts the change. The record goes to `.mush/skill-tests/<skill>/<date-time>.json`.
"""

from __future__ import annotations

import gzip
import json
import random
import re
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from mush import redact
from mush.agents import skills
from mush.flows import runs as run_store

MAX_INPUTS = 5
RUNS = 2   # the runs of each version per input (plans/skills-coverage.md, C7: k >= 2)
TESTS = Path(".mush") / "skill-tests"
ROLE = "skill-compare"
JOB_REF = re.compile(r"^([\w:./-]+)#([\w-]+)$", re.M)
SCORES = re.compile(r"^SCORES ([AB]): ([0-2]) ([0-2]) ([0-2]) ([0-2]) ([0-2])\s*$", re.M)
DECISIONS = ("keep", "revert", "undecided")


class CompareError(ValueError):
    pass


# --- inputs: the saved steps that used the skill
def uses(prompt: str, ref: str) -> bool:
    """The prompt named the skill: in its skills marker, or a job of it under `## Your job`."""
    if ref in skills.refs(prompt):
        return True
    _, found, mine = prompt.rpartition("\n## Your job\n")
    return bool(found) and any(m.group(1) == ref for m in JOB_REF.finditer(mine))


def _steps(folder: Path) -> list[dict]:
    try:
        lines = (folder / "steps.jsonl").read_text(encoding="utf-8").splitlines()
    except OSError:
        return []
    out = []
    for line in lines:
        try:
            out.append(json.loads(line))
        except ValueError:
            continue   # a line that is being written
    return out


def _full(folder: Path, step: dict) -> str:
    """The whole prompt of a step: a long one is in blobs/<n>.json.gz."""
    if step.get("blob"):
        try:
            data = json.loads(gzip.decompress((folder / "blobs" / f"{step['n']}.json.gz").read_bytes()))
            return data.get("output") or step.get("output", "")
        except (OSError, ValueError):
            return ""   # the full text is gone: the preview is not the prompt
    return step.get("output", "")


def candidates(root: Path, ref: str) -> list[dict]:
    """The saved prompts that used the skill, newest first: {id (`<run>/<n>`), run, n, node, agent, model, job, time,
    task, prompt}."""
    out = []
    for folder in (root / ".mush" / "runs").glob("*"):
        steps = [s for s in _steps(folder) if s.get("kind") == "prompt"] if folder.is_dir() else []
        if not steps:
            continue
        task = (run_store.read_state(folder) or {}).get("task", "")
        for step in steps:
            prompt = _full(folder, step)
            if prompt and uses(prompt, ref):
                out.append({"id": f"{folder.name}/{step['n']}", "run": folder.name, "n": step["n"],
                            "node": step.get("node", ""), "agent": step.get("agent", ""), "model": step.get("model", ""),
                            "job": step.get("job", ""), "time": step.get("time", ""),
                            "task": str(task).strip().splitlines()[0][:200] if str(task).strip() else "",
                            "prompt": prompt})
    return sorted(out, key=lambda c: (c["time"], c["run"], c["n"]), reverse=True)


def pick(root: Path, ref: str, ids: list[str] | None) -> list[dict]:
    """The steps to test: the given ids (1-5), else the newest 5."""
    found = candidates(root, ref)
    if not found:
        raise CompareError(f"no saved step used the skill '{ref}': run a flow that uses it first")
    if not ids:
        return found[:MAX_INPUTS]
    if len(ids) > MAX_INPUTS:
        raise CompareError(f"pick at most {MAX_INPUTS} steps")
    by_id = {c["id"]: c for c in found}
    unknown = [i for i in ids if i not in by_id]
    if unknown:
        raise CompareError(f"not a saved step that used '{ref}': {', '.join(unknown)} (see `mush skills compare {ref} --dry-run`)")
    return [by_id[i] for i in dict.fromkeys(ids)]


# --- the two versions: git HEAD and the working tree
@dataclass
class Versions:
    new: Path        # the skill folder in the working tree
    old: Path        # its copy at HEAD, in a temp folder
    top: Path        # the git repo
    rel: str         # the folder, relative to the repo
    head: str        # the commit

    @property
    def revert(self) -> list[str]:
        """The command that puts the HEAD version back (tracked files only)."""
        return ["git", "-C", str(self.top), "checkout", "HEAD", "--", self.rel]


def _git(cwd: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["git", "-C", str(cwd), *args], capture_output=True)


def versions(folder: Path, into: Path) -> Versions:
    """Write the skill folder as it is at git HEAD into `into`. CompareError when the skill is not in git, has no
    file at HEAD, or has no change."""
    found = _git(folder, "rev-parse", "--show-toplevel")
    if found.returncode:
        raise CompareError(f"the skill folder {folder} is not in a git repo, so it has no saved version to compare "
                           "with (a global skill usually is not); commit it first")
    top = Path(found.stdout.decode().strip())
    rel = folder.resolve().relative_to(top.resolve()).as_posix()
    names = _git(top, "ls-tree", "-r", "-z", "--name-only", "HEAD", "--", rel).stdout.decode().split("\0")
    names = [n for n in names if n]
    if not names:
        raise CompareError(f"the skill {rel} has no file at git HEAD: commit the old version first")
    if not _git(top, "status", "--porcelain", "--", rel).stdout.strip():
        raise CompareError(f"the skill {rel} has no change against git HEAD: edit it first")
    for name in names:
        target = into / Path(name).relative_to(rel)
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(_git(top, "show", f"HEAD:{name}").stdout)
    head = _git(top, "rev-parse", "HEAD").stdout.decode().strip()
    return Versions(folder, into, top, rel, head)


# --- the prompts
def _job_body(folder: Path, name: str) -> str | None:
    path = folder / "jobs" / f"{name}.md"
    return skills.split(path)[1] if path.is_file() else None


def rebuild(prompt: str, ref: str, folder: Path, root: Path | None) -> str:
    """The saved prompt with the skill read from `folder`: its jobs under `## Your job` and its body in the skills
    marker (inline, with the other skills as they are now). A job that the version does not have is left out."""
    head, found, mine = prompt.rpartition("\n## Your job\n")
    if found:
        marks = list(JOB_REF.finditer(mine))
        parts = [mine[:marks[0].start()] if marks else mine]
        for i, m in enumerate(marks):
            chunk = mine[m.start():marks[i + 1].start() if i + 1 < len(marks) else len(mine)]
            if m.group(1) == ref:
                tail = chunk[len(chunk.rstrip()):]
                body = _job_body(folder, m.group(2))
                chunk = "" if body is None else f"{m.group(0)}\n\n{body}{tail}"
            parts.append(chunk)
        prompt = head + found + "".join(parts)
    return skills.resolve(prompt, False, root, {ref: folder})[0]


def returns(prompt: str, ref: str, folders: list[Path], root: Path | None = None) -> str:
    """What the step's jobs return, for the judge: each `returns` line once, from both versions, with no version
    name (when the change edits it, both lines are given)."""
    _, found, mine = prompt.rpartition("\n## Your job\n")
    lines: list[str] = []
    for m in JOB_REF.finditer(mine) if found else ():
        sources = folders if m.group(1) == ref else [skills.locate(m.group(1), root)]
        for folder in sources:
            path = folder / "jobs" / f"{m.group(2)}.md" if folder else None
            value = skills.split(path)[0].get("returns", "").strip() if path and path.is_file() else ""
            if value and value not in lines:
                lines.append(value)
    return "\n".join(f"- {x}" for x in lines) or "The step names no job: judge the outputs against its input."


def step_input(prompt: str) -> str:
    """The input part of a saved prompt: after the role text, without the job (the judge must not see a version)."""
    body = prompt.split("\n---\n", 1)[1] if "\n---\n" in prompt else prompt
    return body.rpartition("\n## Your job\n")[0] or body


def judge_prompt(config, prompt: str, ref: str, folders: list[Path], a: str, b: str) -> str:
    from mush.flows import prompts
    sections = [("Step input", step_input(prompt).strip()), ("What the job returns", returns(prompt, ref, folders, config.root)),
                ("Output A", f"BEGIN OUTPUT A\n{a.strip()}\nEND OUTPUT A"),
                ("Output B", f"BEGIN OUTPUT B\n{b.strip()}\nEND OUTPUT B")]
    return prompts.build(ROLE, sections, config=config)


def scores(text: str) -> dict[str, list[int]]:
    """{label: the 5 scores} from the judge's reply; a label without a score line is missing."""
    return {m.group(1): [int(x) for x in m.groups()[1:]] for m in SCORES.finditer(text)}


# --- the test
def model_for(config, step: dict, model: str | None) -> str:
    name = model or (step["agent"] if step.get("agent") in config.models else config.default_model())
    if not name or name not in config.models:
        raise CompareError(f"no model '{name}' in [models]: give --model <name>" if name else
                           "no model in [models]: add one, or give --model <name>")
    return name


def judge_model(config, model: str | None = None) -> str:
    from mush.config import role_agent
    name = config.default_model(role_agent(config.agents, ROLE), "judge") if model is None else model
    if not name or name not in config.models:
        raise CompareError("the judge needs a model: add one to [models]")
    return name


def plan(config, ref: str, steps: list[dict], model: str | None, runs: int = RUNS) -> list[str]:
    """What the test would run, one line per input and one for the negative control (the dry run)."""
    judge = judge_model(config)
    out = []
    for step in steps:
        name = model_for(config, step, model)
        out.append(f"{step['id']} ({step['node'] or 'step'}{', ' + step['job'] if step['job'] else ''}): "
                   f"{2 * runs} calls to {name} (old and new {ref}, {runs} run(s) each), "
                   f"{runs} call(s) to the judge {judge}")
    if steps:
        extra = "" if runs >= 2 else f"1 more call to {model_for(config, steps[0], model)} (old), "
        out.append(f"negative control on {steps[0]['id']}: {extra}1 call to the judge {judge} (old vs old: must be a tie)")
    return out


def _judge(config, call, judge: str, step: dict, ref: str, v: Versions, labels: dict, outputs: dict) -> dict:
    """One judge call on a pair: the scores, the totals and the winner label (A, B, TIE, or "" when it gives none)."""
    from mush.flows import prompts
    reply = call(judge, judge_prompt(config, step["prompt"], ref, [v.old, v.new], outputs["A"], outputs["B"]))
    reply = prompts.from_header(ROLE, reply) or reply.strip()
    got = scores(reply)
    winner = (re.match(r"WINNER: (A|B|TIE)", reply) or [None, ""])[1]
    return {"labels": labels, "outputs": outputs, "scores": got, "totals": {k: sum(x) for k, x in got.items()},
            "winner": winner, "judge_text": reply}


def run(config, ref: str, steps: list[dict], v: Versions, call: Callable[[str, str], str], model: str | None = None,
        rng: random.Random | None = None, say: Callable[[str], None] = lambda s: None, runs: int = RUNS) -> dict:
    """Run the test and return the record (with the outputs, which `save` leaves out). `call(model, prompt)` is one
    text call that returns the reply text. Each input gives `runs` entries in `inputs` (field `run`); `control` is
    the negative control, and `judge_reliable` is false when the judge did not score it a tie."""
    if runs < 1:
        raise CompareError("runs per input: at least 1")
    rng = rng or random.SystemRandom()
    judge = judge_model(config)
    results, olds = [], {}
    from mush.eval_metrics import digest, tools
    for index, step in enumerate(steps):
        name = model_for(config, step, model)
        # Freeze both input variants before the first call. Keep the same model for every paired trial.
        inputs = {key: rebuild(step["prompt"], ref, folder, config.root) for key, folder in (("old", v.old), ("new", v.new))}
        if not index:
            control_prompt = inputs["old"]
        fingerprint = digest([step["id"], inputs, config.models[name], config.models[judge]])
        for k in range(1, runs + 1):
            tag = f"{step['id']}" + (f" run {k}" if runs > 1 else "")
            order = ("old", "new") if (index + k) % 2 else ("new", "old")
            responses = {}
            for version in order:
                say(f"{tag}: {version} version")
                responses[version] = call(name, inputs[version])
            old, new = responses["old"], responses["new"]
            olds.setdefault(step["id"], []).append(old)
            new_label = rng.choice("AB")
            labels = {new_label: "new", ("B" if new_label == "A" else "A"): "old"}
            outputs = {label: (new if who == "new" else old) for label, who in labels.items()}
            say(f"{tag}: judge")
            pair = _judge(config, call, judge, step, ref, v, labels, outputs)
            winner = pair["winner"]
            results.append({"id": step["id"], "run": k, "model": name, "order": list(order), "pair": fingerprint, **pair,
                            "new_won": {"TIE": "tie", "": "unknown"}.get(winner) or ("yes" if labels[winner] == "new" else "no")})
    control = None
    if steps:   # the negative control: two outputs of the old version; a judge that picks one is not reliable
        step = steps[0]
        name = model_for(config, step, model)
        two = olds[step["id"]][:2]
        if len(two) < 2:
            say(f"{step['id']}: old version again (negative control)")
            two.append(call(name, control_prompt))
        say(f"{step['id']}: judge (negative control)")
        pair = _judge(config, call, judge, step, ref, v, {"A": "old", "B": "old"}, {"A": two[0], "B": two[1]})
        control = {"id": step["id"], "model": name, **pair, "tie": pair["winner"] == "TIE"}
    reliable = control is None or control["tie"]
    return {"tools": tools(), "model_settings": digest(config.models),
            "skill": ref, "folder": v.rel, "head": v.head, "when": time.strftime("%Y-%m-%dT%H:%M:%S"),
            "judge": judge, "rubric": "judge#compare", "runs_per_input": runs, "inputs": results, "control": control,
            "judge_reliable": reliable, "summary": {**summary(results), "judge_reliable": reliable},
            "decision": "undecided"}


def summary(results: list[dict]) -> dict:
    """The new version's wins, losses and ties, and the score totals of each version."""
    out = {"new_wins": 0, "old_wins": 0, "ties": 0, "new_total": 0, "old_total": 0}
    for r in results:
        out[{"yes": "new_wins", "no": "old_wins"}.get(r["new_won"], "ties")] += 1
        for label, who in r["labels"].items():
            out[f"{who}_total"] += r["totals"].get(label, 0)
    return out


def save(root: Path, record: dict) -> Path:
    """Write the record to `.mush/skill-tests/<skill>/<date-time>.json` (secrets masked, without the outputs: a
    record keeps the scores, not the replies)."""
    folder = root / TESTS / skills.slug(record["skill"])
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{time.strftime('%Y%m%d-%H%M%S')}.json"
    n = 1
    while path.exists():
        n += 1
        path = folder / f"{time.strftime('%Y%m%d-%H%M%S')}-{n}.json"
    kept = {**record, "inputs": [{k: v for k, v in r.items() if k not in ("outputs", "judge_text")} for r in record["inputs"]]}
    if isinstance(record.get("control"), dict):
        kept["control"] = {k: v for k, v in record["control"].items() if k not in ("outputs", "judge_text")}
    path.write_text(json.dumps(redact.deep(kept), indent=2, ensure_ascii=False), encoding="utf-8", newline="\n")
    return path


def decide(path: Path, decision: str) -> None:
    """Write the person's decision into a saved record."""
    if decision not in DECISIONS:
        raise CompareError(f"decision: one of {', '.join(DECISIONS)}")
    data = json.loads(path.read_text(encoding="utf-8"))
    data["decision"] = decision
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8", newline="\n")


def revert(v: Versions) -> None:
    """Put the HEAD version back. Only after the person said yes to the exact command."""
    done = subprocess.run(v.revert, capture_output=True)
    if done.returncode:
        raise CompareError(f"git checkout failed: {done.stderr.decode(errors='replace').strip()[:300]}")
