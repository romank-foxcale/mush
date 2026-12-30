"""Settings editor: skills."""

from __future__ import annotations

import os
import re
import shutil
from pathlib import Path
from typing import Any

GLOBAL_DEPTH = 3  # ~/.claude/skills/<group>/<id>/<skill>


def global_skills_roots() -> list[tuple[str, Path]]:
    """(label, folder) of each global skills root that exists, in search order: `~/.agents/skills`, then
    `~/.claude/skills`. `MUSH_GLOBAL_SKILLS` (folders split by os.pathsep) replaces them."""
    env = os.environ.get("MUSH_GLOBAL_SKILLS")
    folders = [Path(x) for x in env.split(os.pathsep) if x.strip()] if env else         [Path.home() / ".agents" / "skills", Path.home() / ".claude" / "skills"]
    home = Path.home()
    return [(("~/" + p.relative_to(home).as_posix()) if p.is_relative_to(home) else str(p), p)
            for p in folders if p.is_dir()]


def skill_description(text: str) -> str:
    """The `description:` line of the front matter (a `>` or `|` block gives its first line)."""
    lines = text.replace("\r\n", "\n").split("\n")
    if not lines or lines[0].strip() != "---":
        return ""
    for i, line in enumerate(lines[1:], 1):
        if line.strip() == "---":
            break
        m = re.match(r"description:\s*(.*)$", line)
        if m:
            value = m[1].strip()
            if value in (">", "|", ">-", "|-"):
                value = next((x.strip() for x in lines[i + 1:] if x.strip()), "")
            return value.strip("\"'")
    return ""


def skill_jobs(folder: Path, ref: str, full: bool = False) -> list[dict[str, Any]]:
    """The jobs of a skill folder (`jobs/<job>.md`): {name, ref (`skill#job`), when, input, returns}. `full` adds
    what the logic graph draws: `flow` (the parsed `jobs/<job>.flow.json`, or None) and `steps` (see `steps`)."""
    from mush.agents.skills import split_text
    from mush.ui.common import read_small
    out: list[dict[str, Any]] = []
    for p in sorted((folder / "jobs").glob("*.md")):
        text = read_small(p) or ""
        meta = split_text(text)[0]
        job: dict[str, Any] = {"name": p.stem, "ref": f"{ref}#{p.stem}", **{k: meta.get(k, "").strip() for k in ("when", "input", "returns")}}
        if full:
            job.update(flow=flow_file(folder / "jobs" / f"{p.stem}.flow.json"), steps=steps(text))
        out.append(job)
    return out


def flow_file(path: Path) -> dict[str, Any] | None:
    """A flow file (SPEC: Skills, flow files) as the page draws it, or None when it is missing or not a JSON object."""
    import json
    from mush.ui.common import read_small
    try:
        data = json.loads(read_small(path) or "null")
    except ValueError:
        return None
    return data if isinstance(data, dict) and isinstance(data.get("nodes"), list) and isinstance(data.get("edges"), list) else None


def _plain(text: str) -> str:
    """Markdown inline marks out, one line: what the side panel of the logic graph shows."""
    return re.sub(r"\s+", " ", re.sub(r"\*\*|__|`", "", text)).strip()


def steps(text: str) -> list[dict[str, str]]:
    """The numbered steps of a job or skill file (`skillcheck.steps`), each {do, done}: the text before and after
    "Done when". Step n of a flow file is item n; the page shows it when the person clicks the node."""
    from mush import skillcheck
    out = []
    for item in skillcheck.steps(text):   # the check is the sentence after "Done when"; text after it stays in `do`
        plain = _plain(item)
        m = re.search(r"Done when (.+?)(?:\.(?=\s|$)|$)", plain)
        do = (plain[:m.start()] + " " + plain[m.end():]).strip() if m else plain
        out.append({"do": do, "done": m.group(1).strip() if m else ""})
    return out


_CHECKED: dict[Path, tuple[list[tuple[str, int, int]], dict[str, Any]]] = {}   # folder -> (its files, the view)


def check_view(folder: Path) -> dict[str, Any]:
    """Part 1 of the skill check (mush/skillcheck.py, no model) for the page: {state: ok, warnings or errors,
    summary, problems: [{level, file, line, message}]}. Kept until a file of the skill changes."""
    from mush import skillcheck
    stamp = sorted((str(p), s.st_mtime_ns, s.st_size) for p in folder.rglob("*") for s in (p.stat(),))
    kept = _CHECKED.get(folder)
    if kept is None or kept[0] != stamp:
        kept = _CHECKED[folder] = (stamp, _check_view(skillcheck.check(folder)))
    return kept[1]


def _check_view(problems: list) -> dict[str, Any]:
    from mush import skillcheck
    bad = skillcheck.errors(problems)
    return {"state": "errors" if bad else "warnings" if problems else "ok", "summary": skillcheck.summary(problems),
            "problems": [{"level": p.level, "file": p.file, "line": p.line, "message": p.message} for p in problems]}


def skill_usage(data: dict[str, Any], flows: list[tuple[str, dict[str, Any]]], base: Path) -> dict[str, dict[str, Any]]:
    """Who uses each skill and each job, from mush.toml and the flows (no model call): {skill ref: {users: [...],
    jobs: {job: [...]}}}. A skill is used by the agents and the steps that name it, and by the built-in node types
    and roles. A job is used by a step that picks it (`jobs`), and by a built-in role or engine step that uses it when
    the step names none. An agent never picks a job: a step does."""
    from mush.agents import skills
    from mush.config import agent_defaults
    from mush.flows import engine, prompts
    out: dict[str, dict[str, Any]] = {}

    def add(ref: str, who: str, job: str = "") -> None:
        entry = out.setdefault(ref, {"users": [], "jobs": {}})
        if who not in entry["users"]:
            entry["users"].append(who)
        if job and who not in entry["jobs"].setdefault(job, []):
            entry["jobs"][job].append(who)

    agents = data.get("agents") if isinstance(data.get("agents"), dict) else {}
    for name, spec in agents.items():
        for ref in spec.get("skills", []) if isinstance(spec, dict) and isinstance(spec.get("skills"), list) else []:
            if isinstance(ref, str):
                add(ref, "agent " + name)
    defaults = agent_defaults(agents)
    for flow, spec in flows:
        nodes = spec.get("nodes") if isinstance(spec, dict) else None
        for node in nodes if isinstance(nodes, list) else []:
            if not isinstance(node, dict) or "agent" not in node:
                continue
            who = f"step {flow}/{node.get('id', '?')}"
            for ref in node.get("skills", []) if isinstance(node.get("skills"), list) else []:
                if isinstance(ref, str):
                    add(ref, who)
            jobs = node.get("jobs") if isinstance(node.get("jobs"), list) else []
            names = prompts.step_skills(node, defaults, base) if any(isinstance(j, str) and j and "#" not in j for j in jobs) else []
            for job in jobs:
                if not isinstance(job, str) or not job:
                    continue
                try:
                    full = job if "#" in job else skills.find_job(job, names, base)
                except ValueError:
                    continue   # an unknown job: the config check reports it
                skill, _, name = full.rpartition("#")
                add(skill, who, name)
    for kind in prompts.types():
        for ref in prompts.type_skills(kind):
            add(ref, "built-in type " + kind)
    builtin = [(f"built-in role {role}", j) for role, jobs in prompts.ROLE_JOB.items() for j in jobs]
    builtin += [(f"built-in judge of {what}", j) for what, j in prompts.JUDGE_JOB.items()]
    builtin += [("built-in engine", j) for j in (engine.CRITIC_JOB, *engine.CHECK_JOBS, engine.RECHECK_JOB)]
    for who, full in builtin:
        skill, _, name = full.rpartition("#")
        add(skill, who, name)
    return out


def skill_list(base: Path) -> list[dict[str, str]]:
    """Every skill of the three sources: {name, ref, source, group, description, jobs}. A global one also has `root`
    (its root, when there are two) and `hidden_by` (the earlier root that has the same path, else \"\")."""
    from mush.tomledit import SKILLS_DIR
    from mush.ui.common import read_small
    out: list[dict[str, str]] = []

    def add(folder: Path, name: str, ref: str, source: str, group: str) -> None:
        out.append({"name": name, "ref": ref, "source": source, "group": group,
                    "description": skill_description(read_small(folder / "SKILL.md") or ""), "jobs": skill_jobs(folder, ref)})

    def kids(folder: Path) -> list[Path]:
        try:
            return sorted(p for p in folder.iterdir() if p.is_dir() and not p.name.startswith("."))  # no .trash
        except OSError:
            return []

    for p in kids(SKILLS_DIR):
        add(p, p.name, p.name, "mush", "")
    for p in kids(base / "skills"):
        add(p, p.name, "project:" + p.name, "project", "")
    roots = global_skills_roots()
    seen: dict[str, str] = {}  # reference -> the root label that holds it first

    def walk(folder: Path, rel: list[str], label: str) -> None:
        """A folder with SKILL.md is a skill; else look inside, up to GLOBAL_DEPTH levels
        (synced skills are at synced/<id>/<skill>). The group is the first folder (synced, deprecated).
        A path that an earlier root has already is hidden by it: shown, but not pickable."""
        for p in kids(folder):
            parts = [*rel, p.name]
            ref = "global:" + "/".join(parts)
            if (p / "SKILL.md").is_file():
                add(p, p.name, ref, "global", parts[0] if len(parts) > 1 else "")
                out[-1]["root"] = label if len(roots) > 1 else ""
                out[-1]["hidden_by"] = seen[ref] if ref in seen and seen[ref] != label else ""
                seen.setdefault(ref, label)
            elif len(parts) < GLOBAL_DEPTH:
                walk(p, parts, label)

    for label, root in roots:
        walk(root, [], label)
    return out


def skill_dir(ref: Any, base: Path) -> tuple[Path | None, str]:
    """(folder, source) of a reference; folder is None when the reference is bad or the skill is missing."""
    from mush.tomledit import NAME, SKILLS_DIR
    if not isinstance(ref, str) or not ref:
        return None, ""
    if ref.startswith("project:"):
        source, rel, root = "project", ref[8:], base / "skills"
        ok = NAME.fullmatch(rel) is not None
    elif ref.startswith("global:"):
        source, rel, root = "global", ref[7:], None
        parts = rel.split("/")
        ok = 1 <= len(parts) <= GLOBAL_DEPTH and all(NAME.fullmatch(p) for p in parts)
        for _, candidate in global_skills_roots():  # the first root that has it
            if ok and (candidate / rel / "SKILL.md").is_file():
                root = candidate
                break
        ok = ok and root is not None
    else:
        source, rel, root = "mush", ref, SKILLS_DIR
        ok = NAME.fullmatch(rel) is not None
    folder = root / rel if ok and root is not None else None
    return (folder if folder and (folder / "SKILL.md").is_file() else None), source


def skill_info(ref: Any, base: Path) -> dict[str, Any] | None:
    from mush.ui import skillfiles
    from mush.ui.common import read_small
    folder, source = skill_dir(ref, base)
    if folder is None:
        return None
    files = skillfiles.files(folder)
    return {"ref": ref, "source": source, "text": read_small(folder / "SKILL.md") or "",
            "files": [f for f in files if f != "SKILL.md"], "editable": source == "project",
            "writable": skillfiles.writable(source), "check": skillfiles.check(folder), "sources": skillfiles.sources(folder),
            "skill_check": check_view(folder), "jobs": skill_jobs(folder, ref, True),
            "flow": flow_file(folder / "SKILL.flow.json"), "steps": steps(read_small(folder / "SKILL.md") or ""),
            "copy_name": "" if source == "project" else adapted_skill_name(folder.name, base)}


def in_chat(ref: str, base: Path) -> bool:
    """A Claude Code chat loads this skill by itself: it is in `~/.claude/skills`."""
    if not ref.startswith("global:"):
        return False
    folder, _ = skill_dir(ref, base)
    return folder is not None and folder.resolve().is_relative_to((Path.home() / ".claude" / "skills").resolve())


def chat_skills(raw: Any, base: Path) -> dict[str, bool] | None:
    """The `chat` part of a save of the Skills page, {reference: may a chat choose it}, as {skill name: bool}. Two
    skills with one name share one setting: shown when one of them is. None: not valid."""
    if not isinstance(raw, dict) or not all(isinstance(v, bool) for v in raw.values()):
        return None
    out: dict[str, bool] = {}
    for ref, show in raw.items():
        if in_chat(ref, base):
            name = ref.rpartition("/")[2].removeprefix("global:")
            out[name] = out.get(name, False) or show
    return out


def skill_users(data: dict[str, Any], ref: str) -> list[str]:
    from mush.tomledit import _names
    agents = data.get("agents", {}) if isinstance(data.get("agents"), dict) else {}
    return [a for a, v in agents.items() if isinstance(v, dict) and ref in _names(v.get("skills"))]


def skill_reply(status: int, message: str, **extra: Any) -> tuple[int, dict[str, Any]]:
    from mush.tomledit import _err
    return status, {"ok": status < 300, "errors": [] if status < 300 else [_err("skill", message)], **extra}


def skill_name_ok(name: Any) -> bool:
    """A new skill name follows the Agent Skills spec. Old skills with other names still load; only new names are checked."""
    from mush.tomledit import SKILL_NAME
    return (isinstance(name, str) and 1 <= len(name) <= 64 and SKILL_NAME.fullmatch(name) is not None
            and "anthropic" not in name and "claude" not in name)


def skill_slug(text: str) -> str:
    """Any text as a spec skill name: lowercase letters, digits and single '-'."""
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:64].strip("-")


def project_slug(base: Path) -> str:
    """The folder that holds the toml, as a spec skill name part (for the customize name)."""
    return skill_slug(base.resolve().name) or "project"


def adapted_skill_name(name: str, base: Path) -> str:
    """Choose an available project skill name while preserving the adapted suffix."""
    stem = skill_slug(f"{name}-{project_slug(base)}")
    version = 1
    while True:
        suffix = "-adapted" + (f"-v{version}" if version > 1 else "")
        candidate = stem[:64 - len(suffix)].rstrip("-") + suffix
        if not (base / "skills" / candidate).exists():
            return candidate
        version += 1


def set_front_name(text: str, name: str) -> str:
    """The SKILL.md text with the `name:` line of the front matter set to `name`. Only that line changes. No front matter,
    or no `name:` line in it: the text stays as it is."""
    lines = text.splitlines(keepends=True)
    if not lines or lines[0].strip() != "---":
        return text
    for i in range(1, len(lines)):
        if lines[i].strip() == "---":
            return text
        if re.match(r"name\s*:", lines[i]):
            eol = lines[i][len(lines[i].rstrip("\r\n")):]
            lines[i] = f"name: {name}{eol}"
            return "".join(lines)
    return text


def skill_text_name(text: str) -> str | None:
    """The `name:` value of the front matter of a SKILL.md text; None when there is no front matter or no such line."""
    lines = text.splitlines()
    if not lines or lines[0].strip() != "---":
        return None
    for line in lines[1:]:
        if line.strip() == "---":
            return None
        found = re.match(r"name\s*:\s*(.*)$", line)
        if found:
            return found.group(1).strip().strip("\"'")
    return None


def skill_text_error(text: Any, check_name: bool = False) -> str | None:
    """Why a SKILL.md text from the page is refused (None when it is fine). Same rules as a new skill: not empty, at most
    SKILL_TEXT_MAX. `check_name`: a `name:` in the front matter must stay a valid spec name (SKILL_NAME)."""
    from mush.tomledit import SKILL_NAME_HINT
    if not isinstance(text, str) or not text.strip():
        return "text: the skill text must not be empty"
    if len(text.encode("utf-8")) > SKILL_TEXT_MAX:
        return f"text: at most {SKILL_TEXT_MAX // 1024} KB"
    name = skill_text_name(text) if check_name else None
    if name is not None and not skill_name_ok(name):
        return f"text: the front matter {SKILL_NAME_HINT}"
    return None


def skill_customize(path: Path, payload: dict[str, Any]) -> tuple[int, dict[str, Any]]:
    """Copy a mush or global skill folder to skills/<skill>-<project>-adapted/ next to the toml; never write anywhere else."""
    from mush.tomledit import LOCK, NAME, SKILL_NAME_HINT, atomic_write, read_file, save, verify_write
    from mush.ui.common import inside
    base, ref = path.parent, payload.get("ref")
    folder, source = skill_dir(ref, base)
    if folder is None:
        return skill_reply(404, f"no skill '{ref}'")
    if source == "project":
        return skill_reply(422, "this skill is already in this project")
    new_name = adapted_skill_name(folder.name, base)
    dest = inside(base, f"skills/{new_name}")
    if dest is None or not NAME.fullmatch(folder.name) or not skill_name_ok(new_name):
        return skill_reply(422, f"the new name '{new_name}' does not fit: {SKILL_NAME_HINT}")
    new_ref = "project:" + new_name
    edited = payload.get("text")  # the edited SKILL.md from the page; the original text is copied when it is not given
    if edited is not None:
        edited = edited.replace("\r\n", "\n") if isinstance(edited, str) else edited
        problem = skill_text_error(edited)
        if problem:
            return skill_reply(422, problem)
    if dest.exists():
        return skill_reply(409, f"skills/{new_name} exists already; open it instead", exists=True, ref=new_ref, name=new_name)
    verify_write()
    shutil.copytree(folder, dest)
    md = dest / "SKILL.md"
    try:
        old = md.read_bytes().decode("utf-8")
        new = set_front_name(edited if edited is not None else old, new_name)
        if new != old:
            atomic_write(md, new.encode("utf-8"))
    except (OSError, UnicodeDecodeError):
        pass  # not readable as text: the copy stays as it is
    with LOCK:
        raw, bom, text = read_file(path)
        result = swap_skill(text, path.parent, ref, new_ref, payload.get("agent"))
        if not result.ok:
            shutil.rmtree(dest, ignore_errors=True)
            return result.status, {"ok": False, "errors": result.errors}
        save(path, raw, bom, result.text or text)
    return skill_reply(200, "", ref=new_ref, name=new_name)


def swap_skill(text: str, base: Path, ref: str, new_ref: str, agent: Any) -> Result:
    """The text after a customize: `new_ref` takes the place of `ref` in `[skills].use` (when it was there) and in the
    skills of `agent` (when it had it). `ref` stays in `use` while another agent still uses it. Nothing is written."""
    from mush.tomledit import Result, _names, parse_text
    from mush.ui.common import skills_use
    from mush.ui.forms import run_op
    data = parse_text(text).data
    use = skills_use(data)
    spec = (data.get("agents", {}).get(agent) or {}) if isinstance(agent, str) and isinstance(data.get("agents"), dict) else {}
    swap_agent = ref in _names(spec.get("skills"))
    cur = text
    if ref not in use and not swap_agent:
        return Result(True, 200, [], text)
    steps = [("skills", "", {"spec": {"use": [*use, new_ref]}})]
    if swap_agent:
        skills = list(dict.fromkeys(new_ref if s == ref else s for s in _names(spec.get("skills"))))
        comment = parse_text(text).blocks["agents"][agent].comment  # an edit without a comment would drop it
        steps.append(("agents", agent, {"spec": {**spec, "skills": skills}, "comment": comment}))
    for sec, name, payload in steps:
        result = run_op(cur, sec, "edit", name, payload, base)
        if not result.ok:
            return result
        cur = result.text or cur
    if ref in use and not skill_users(parse_text(cur).data, ref):
        result = run_op(cur, "skills", "edit", "", {"spec": {"use": [u for u in skills_use(parse_text(cur).data) if u != ref]}}, base)
        if not result.ok:
            return result
        cur = result.text or cur
    return Result(True, 200, [], cur)


HISTORY_ID = re.compile(r"\d{8}T\d{6}Z")


NEW_SKILL = ("---\nname: {name}\ndescription: Say in one line when to use this skill.\n---\n\n"
             "# {name}\n\nWrite the steps here.\n")


SKILL_TEXT_MAX = 256 * 1024  # the largest SKILL.md the new-skill dialog may write


def skill_new(path: Path, payload: dict[str, Any]) -> tuple[int, dict[str, Any]]:
    """Create skills/<name>/SKILL.md next to the toml, with a front matter template."""
    from mush.tomledit import LOCK, SKILL_NAME_HINT, atomic_write, parse_text, read_file, save
    from mush.ui.common import inside, skills_use
    from mush.ui.forms import run_op
    name = payload.get("name")
    dest = inside(path.parent, f"skills/{name}") if skill_name_ok(name) else None
    if dest is None:
        return skill_reply(422, SKILL_NAME_HINT)
    if dest.exists():
        return skill_reply(409, f"skills/{name} exists already", exists=True, ref="project:" + name)
    text = payload.get("text")  # the SKILL.md text from the dialog; the template when it is not given
    if text is None:
        text = NEW_SKILL.format(name=name)
    if not isinstance(text, str) or not text.strip():
        return skill_reply(422, "text: the skill text must not be empty")
    if len(text.encode("utf-8")) > SKILL_TEXT_MAX:
        return skill_reply(422, f"text: at most {SKILL_TEXT_MAX // 1024} KB")
    atomic_write(dest / "SKILL.md", text.encode("utf-8"))
    with LOCK:  # a new project skill is chosen for the project right away
        raw, bom, text = read_file(path)
        use = skills_use(parse_text(text).data)
        result = run_op(text, "skills", "edit", "", {"spec": {"use": [*use, "project:" + name]}}, path.parent)
        if not result.ok:
            shutil.rmtree(dest, ignore_errors=True)
            return result.status, {"ok": False, "errors": result.errors}
        save(path, raw, bom, result.text or text)
    return skill_reply(200, "", ref="project:" + name)



# --- the blind test of a skill change (U10; mush/skilltest.py). One job at a time, as the other UI assistant jobs.
def compare_ready(ref: Any, base: Path) -> tuple[Path | None, str]:
    """(the skill folder, the reason it cannot be compared, or "")."""
    import tempfile
    from mush import skilltest
    folder, _ = skill_dir(ref, base)
    if folder is None:
        return None, f"no skill '{ref}'"
    with tempfile.TemporaryDirectory(prefix="mush-skill-old-") as tmp:
        try:
            skilltest.versions(folder, Path(tmp))
        except skilltest.CompareError as error:
            return folder, str(error)
    return folder, ""


def compare_view(job: dict[str, Any]) -> dict[str, Any]:
    from mush.ui.adapt import adapt_view
    out = adapt_view(job)
    for key in ("record", "file", "revert", "decision"):
        if key in job:
            out[key] = job[key]
    return out


def compare_start(path: Path, payload: dict[str, Any]) -> tuple[int, dict[str, Any]]:
    """Start the test: {ref, runs: [<run>/<n>, ...] (empty: the newest 5), model (optional)}."""
    import threading
    from mush import config, skilltest
    from mush.ui.adapt import model_run, new_job, run_job
    base, ref = path.parent, payload.get("ref")
    folder, problem = compare_ready(ref, base)
    if folder is None or problem:
        return skill_reply(422, problem)
    runs, model = payload.get("runs") or [], payload.get("model") or None
    k = payload.get("runs_per_input", skilltest.RUNS)
    if not isinstance(runs, list) or not all(isinstance(r, str) for r in runs) or not (model is None or isinstance(model, str)) \
            or type(k) is not int or k < 1:
        return skill_reply(422, "runs: a list of <run>/<step> ids; model: a model of [models]; runs_per_input: 1 or more")
    conf = config.load(path)
    try:
        steps = skilltest.pick(base, ref, runs)
        lines = skilltest.plan(conf, ref, steps, model, k)
    except skilltest.CompareError as error:
        return skill_reply(422, str(error))
    job, why = new_job("compare", str(ref), model or "")
    if job is None:
        return skill_reply(409, why)
    job["plan"] = lines

    def work(tmp: str) -> None:
        def call(name: str, prompt: str) -> str:
            reply = model_run(job, path, name, prompt)
            if reply is None:
                raise skilltest.CompareError("cancelled")
            return reply
        v = skilltest.versions(folder, Path(tmp) / "old")
        record = skilltest.run(conf, ref, steps, v, call, model, say=lambda s: job.update(phase=s), runs=k)
        saved = skilltest.save(base, record)
        job.update(state="done", phase="Done", record=record, file=saved.relative_to(base).as_posix(),
                   revert=" ".join(v.revert), decision="undecided", _versions=v, _path=saved)

    def guarded(tmp: str) -> None:
        try:
            work(tmp)
        except skilltest.CompareError as error:
            if job["state"] != "cancelled":
                job.update(state="failed", error=str(error))
    threading.Thread(target=run_job, args=(job, guarded), daemon=True).start()
    return 200, {"ok": True, "errors": [], "id": job["id"], "plan": lines}


def compare_decide(job: dict[str, Any], payload: dict[str, Any]) -> tuple[int, dict[str, Any]]:
    """Record keep, revert or undecided. Revert runs the shown git command only with `confirm: true`."""
    from mush import skilltest
    decision = payload.get("decision")
    if job.get("state") != "done" or "_path" not in job:
        return skill_reply(409, "the test has no result yet")
    if decision not in skilltest.DECISIONS:
        return skill_reply(422, f"decision: one of {', '.join(skilltest.DECISIONS)}")
    if decision == "revert":
        if payload.get("confirm") is not True:
            return skill_reply(422, f"revert runs `{job['revert']}`: your changes to the tracked files of the skill "
                                    "are lost. Send confirm: true to run it.")
        try:
            skilltest.revert(job["_versions"])
        except skilltest.CompareError as error:
            return skill_reply(500, str(error))
    skilltest.decide(job["_path"], decision)
    job["decision"] = decision
    return 200, compare_view(job)


def compare_api(method: str, parts: list[str], payload: dict[str, Any], ref: str, path: Path) -> tuple[int, dict[str, Any]]:
    """/api/skill-compare?ref= (GET: the saved steps that used the skill, and why it cannot be compared, if so),
    /api/skill-compare (POST: start), /api/skill-compare/<id> (GET: the job and its result),
    /api/skill-compare/<id>/decision (POST: keep, revert or undecided)."""
    from mush import skilltest
    from mush.ui.adapt import ADAPT_JOBS
    if not parts:
        if method == "GET":
            folder, problem = compare_ready(ref, path.parent)
            if folder is None:
                return skill_reply(404, problem)
            found = [{k: v for k, v in c.items() if k != "prompt"} for c in skilltest.candidates(path.parent, ref)]
            return 200, {"ok": True, "errors": [], "candidates": found, "problem": problem, "max": skilltest.MAX_INPUTS}
        return compare_start(path, payload) if method == "POST" else skill_reply(405, "method not allowed")
    job = ADAPT_JOBS.get(parts[0])
    if job is None or job.get("kind") != "compare" or len(parts) > 2:
        return skill_reply(404, "no such compare job")
    if len(parts) == 2:
        return compare_decide(job, payload) if method == "POST" and parts[1] == "decision" else skill_reply(405, "method not allowed")
    return (200, compare_view(job)) if method == "GET" else skill_reply(405, "method not allowed")


# --- the skill check in the editor (U4, U5): part 1 on the draft before Save, part 2 (the agent review) on request
def skill_check_draft(ref: Any, base: Path, payload: dict[str, Any]) -> tuple[int, dict[str, Any]]:
    """Part 1 of the check on the skill as Save would leave it: {files: {rel: text}, deleted: [rel]} applied to a temp
    copy of the folder. A skill that Save copies to the project (not writable here) is checked under its copy name.
    Nothing is written to the skill."""
    import tempfile
    from mush.ui import skillfiles
    folder, source = skill_dir(ref, base)
    if folder is None:
        return skill_reply(404, f"no skill '{ref}'")
    files, deleted = payload.get("files") or {}, payload.get("deleted") or []
    ok = lambda rel: rel == "SKILL.md" or skillfiles.rel_ok(rel)  # noqa: E731
    if not isinstance(files, dict) or not isinstance(deleted, list) or not all(ok(r) and isinstance(t, str) for r, t in files.items()) \
            or not all(isinstance(r, str) and skillfiles.rel_ok(r) for r in deleted):
        return skill_reply(422, "files: {file name: text}; deleted: [file name]")
    if any(len(t.encode("utf-8")) > skillfiles.FILE_MAX for t in files.values()):
        return skill_reply(422, f"a file is larger than {skillfiles.FILE_MAX // 1024} KB")
    name = folder.name if skillfiles.writable(source) else adapted_skill_name(folder.name, base)
    with tempfile.TemporaryDirectory(prefix="mush-skill-check-") as tmp:
        dest = Path(tmp) / name
        shutil.copytree(folder, dest, ignore=shutil.ignore_patterns(".git"))
        for rel in deleted:
            (dest / rel).unlink(missing_ok=True)
        for rel, text in files.items():
            (dest / rel).parent.mkdir(parents=True, exist_ok=True)
            (dest / rel).write_text(text.replace("\r\n", "\n"), encoding="utf-8", newline="\n")
        if name != folder.name:
            md = dest / "SKILL.md"
            md.write_text(set_front_name(md.read_text(encoding="utf-8", errors="replace"), name), encoding="utf-8", newline="\n")
        return 200, {"ok": True, "errors": [], **check_view(dest)}


def review_start(path: Path, payload: dict[str, Any]) -> tuple[int, dict[str, Any]]:
    """Part 2 of the skill check: the agent review of the system flow `skill-check` (`skillcheck.review`, as
    `mush skills check --review`), as a UI assistant job; poll it with GET /api/adapt/<id>. It never edits the skill."""
    import threading
    from mush import config, skillcheck
    from mush.flows import system
    from mush.ui.adapt import AdaptError, adapt_models, model_run, new_job, run_job, runnable
    folder, _ = skill_dir(payload.get("ref"), path.parent)
    if folder is None:
        return skill_reply(404, f"no skill '{payload.get('ref')}'")
    conf = config.load(path)
    model = payload.get("model") or system.model(conf, "skill-check", "helper", "judge")
    spec = adapt_models(path).get(model) if isinstance(model, str) else None
    if spec is None:
        return skill_reply(422, "the agent review needs a model of [models]")
    why = runnable(spec)
    if why:
        return skill_reply(422, f"model '{model}': {why}")
    job, why = new_job("review", str(payload.get("ref")), model)
    if job is None:
        return skill_reply(409, why)

    def work(_: str) -> None:
        def call(prompt: str) -> str:
            reply = model_run(job, path, model, prompt)
            if reply is None:
                raise AdaptError("cancelled")
            return reply
        text = skillcheck.review(conf, folder, skillcheck.check(folder), call)
        job.update(state="done", phase="Done", text=text)
    threading.Thread(target=run_job, args=(job, work), daemon=True).start()
    return 200, {"ok": True, "errors": [], "id": job["id"], "model": model}


def flow_start(path: Path, payload: dict[str, Any]) -> tuple[int, dict[str, Any]]:
    """Draw flow: the job `skill#flow` (role `skill-flow`) writes `jobs/<job>.flow.json` for one job of a skill that
    this page can write (or `SKILL.flow.json` when `job` is empty), as a UI assistant job; poll it with
    GET /api/adapt/<id>. The reply is written only when part 1 of the skill check finds no error in it."""
    import threading
    from mush import config, skillcheck
    from mush.flows import system
    from mush.ui import skillfiles
    from mush.ui.adapt import AdaptError, adapt_models, model_run, new_job, run_job, runnable
    folder, source = skill_dir(payload.get("ref"), path.parent)
    if folder is None:
        return skill_reply(404, f"no skill '{payload.get('ref')}'")
    if not skillfiles.writable(source):
        return skill_reply(403, "only a skill of this project gets a new flow file; save a project copy first")
    job_name = payload.get("job") or ""
    from mush.tomledit import NAME
    if not isinstance(job_name, str) or (job_name and (NAME.fullmatch(job_name) is None or not (folder / "jobs" / f"{job_name}.md").is_file())):
        return skill_reply(404, f"no job '{job_name}' in the skill")
    rel, out_rel = (f"jobs/{job_name}.md", f"jobs/{job_name}.flow.json") if job_name else ("SKILL.md", "SKILL.flow.json")
    conf = config.load(path)
    model = payload.get("model") or system.model(conf, "skill-check", "helper", "judge")
    spec = adapt_models(path).get(model) if isinstance(model, str) else None
    if spec is None:
        return skill_reply(422, "drawing a flow needs a model of [models]")
    why = runnable(spec)
    if why:
        return skill_reply(422, f"model '{model}': {why}")
    job, why = new_job("flow", f"{payload.get('ref')}#{job_name or 'SKILL.md'}", model)
    if job is None:
        return skill_reply(409, why)

    def work(_: str) -> None:
        reply = model_run(job, path, model, skillcheck.flow_prompt(conf, folder, rel))
        if reply is None:
            raise AdaptError("cancelled")
        text = skillcheck.flow_reply(reply)
        if text is None:
            raise AdaptError("the reply has no flow JSON")
        count = len(skillcheck.steps((folder / rel).read_text(encoding="utf-8", errors="replace")))
        bad = skillcheck.errors(skillcheck.flow_check(out_rel, text, count))
        if bad:
            raise AdaptError("the flow is not valid: " + "; ".join(p.message for p in bad[:3]))
        (folder / out_rel).write_text(text, encoding="utf-8", newline="\n")
        job.update(state="done", phase="Done", text=text, file=out_rel)
    threading.Thread(target=run_job, args=(job, work), daemon=True).start()
    return 200, {"ok": True, "errors": [], "id": job["id"], "model": model}
