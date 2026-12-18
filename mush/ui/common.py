"""Settings editor: common."""

from __future__ import annotations

from pathlib import Path
from typing import Any


def write_result(fn):
    """Return disk conflicts in the same format as form errors."""
    from functools import wraps
    from mush.tomledit import WriteConflict, _err, write_guard

    @wraps(fn)
    def guarded(*args, **kwargs):
        try:
            from inspect import signature
            bound = signature(fn).bind(*args, **kwargs).arguments
            with write_guard(bound['path'], bound['payload']):
                return fn(*args, **kwargs)
        except WriteConflict as error:
            return error.status, {"ok": False, "errors": [_err("file", error.message)]}
    return guarded

def inside(base: Path, rel: Any) -> Path | None:
    """The file `rel` inside the folder `base`; None for an absolute path, `..`, `~`, a drive or a URL."""
    if not isinstance(rel, str) or not rel.strip() or ":" in rel or rel[0] in "/\\~":
        return None
    if ".." in rel.replace("\\", "/").split("/") or Path(rel).is_absolute():
        return None
    full = (base / rel).resolve()
    return full if full.is_relative_to(base.resolve()) else None


def read_small(path: Path) -> str | None:
    from mush.tomledit import MAX_TEXT
    try:
        return path.read_text("utf-8")[:MAX_TEXT]
    except (OSError, UnicodeDecodeError):
        return None


def context(base: Path) -> dict[str, list[str]]:
    """The built-in prompts and the skill references that an agent can name."""
    from mush.tomledit import ROLES_DIR
    from mush.ui.skills import skill_list
    prompts = ["builtin:" + p.stem for p in sorted(ROLES_DIR.glob("*.md"))]
    return {"prompts": prompts, "skills": list(dict.fromkeys(s["ref"] for s in skill_list(base)))}


def skills_use(data: dict[str, Any]) -> list[str]:
    """The references of `[skills].use` (empty when there is no block or it is wrong)."""
    block = data.get("skills")
    use = block.get("use") if isinstance(block, dict) else None
    return [u for u in use if isinstance(u, str)] if isinstance(use, list) else []


def gate_warnings(data: dict[str, Any]) -> list[dict[str, Any]]:
    """A flow node that runs the gate while no gate is set up: a warning, not an error."""
    from mush.tomledit import _err
    if "gate" in data or data.get("gates"):
        return []
    flows = data.get("flows") if isinstance(data.get("flows"), dict) else {}
    out = []
    for name, flow in flows.items():
        nodes = flow.get("nodes") if isinstance(flow, dict) and isinstance(flow.get("nodes"), list) else []
        ids = [str(n.get("id")) for n in nodes if isinstance(n, dict) and n.get("gate") is True]
        if ids:
            out.append(_err(f"flows.{name}", f"node {', '.join(repr(i) for i in ids)} runs the gate, but no [gate] or "
                            "[gates.<repo>] is set up (Gates tab)", name, "gate"))
    return out


def job_warnings(data: dict[str, Any], root: Path | None = None) -> list[dict[str, Any]]:
    """A step on an api model (no file access) whose skills have jobs, but that names none: the call gets only the
    SKILL.md bodies and cannot open a job file. A warning, not an error (SPEC: Skills)."""
    from mush.agents import skills
    from mush.config import agent_defaults
    from mush.flows import prompts
    from mush.tomledit import _err
    models = data.get("models") if isinstance(data.get("models"), dict) else {}
    agents = agent_defaults(data.get("agents") if isinstance(data.get("agents"), dict) else {})
    flows = data.get("flows") if isinstance(data.get("flows"), dict) else {}
    out = []
    for name, flow in flows.items():
        nodes = flow.get("nodes") if isinstance(flow, dict) and isinstance(flow.get("nodes"), list) else []
        for n in nodes:
            if not isinstance(n, dict) or not isinstance(n.get("agent"), str) or (
                    isinstance(n.get("jobs"), list) and any(n["jobs"])):
                continue
            spec = agents.get(n["agent"]) if isinstance(agents.get(n["agent"]), dict) else {}
            used = n.get("model", spec.get("model"))
            api = any(isinstance(models.get(m), dict) and "api" in models[m]
                      for m in (used if isinstance(used, list) else [used]) if isinstance(m, str))
            found = skills.jobs_of(prompts.step_skills(n, agents, root), root) if api else []
            if found:
                out.append(_err(f"flows.{name}", f"node '{n.get('id')}' runs on an api model, which cannot open a job "
                                f"file, and names no job; pick one of {', '.join(found)}", name, "jobs"))
    return out


def check(data: dict[str, Any], root: Path | None = None, writes=()) -> list[dict[str, Any]]:
    """Use the config checker, including files that this form will create."""
    from dataclasses import asdict
    from mush import config

    pending = {str(p.resolve()) for p, _ in writes}
    found = config.problems(data, root)
    # A prompt sent with an agent form exists after this save. All other checks still apply.
    def planned(p):
        if p.field != 'prompt' or root is None or p.item not in data.get('agents', {}):
            return False
        ref = data['agents'][p.item].get('prompt')
        return config.inside(ref) and str((root / ref).resolve()) in pending and p.message.startswith('no prompt file ')
    return [asdict(p) for p in found if not planned(p)]

