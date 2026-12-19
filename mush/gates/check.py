"""`mush check`: validate the notes, run every gate target of each repo, and stamp each tree that passed all.

Which trees: the trail named on the command line, else the trail the current folder is in, else the one repo of a
0/1-repo workspace. A hub without a trail has nothing of its own to check.
A target that cannot run here (another platform, a missing tool) leaves the tree unstamped, unless the person
skips it with a reason: then the stamp says "not verified" for that target (plan D14).
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from mush import gates, notes, trails
from mush.gates import lock, runner, source, stamps
from mush.sandbox.engine import Engine, SandboxError, find_engine
from mush.workspace import Workspace, WorkspaceError


@dataclass
class RepoOutcome:
    repo: str
    tree: str
    results: dict[str, str] = field(default_factory=dict)  # target -> passed | cached | skipped: ... | failed ...
    stamp: Path | None = None
    reasons: list[str] = field(default_factory=list)  # why there is no stamp


def folders(workspace: Workspace, cwd: Path, trail: str | None) -> dict[str, Path]:
    """repo -> the folder to check."""
    found = trails.list_trails(workspace)
    if trail is None:
        try:
            relative = cwd.resolve().relative_to((workspace.state / "trails").resolve())
            trail = relative.parts[0] if relative.parts else None
        except ValueError:
            trail = None
    if trail is not None:
        if trail not in found:
            raise WorkspaceError(f"no trail '{trail}'; trails: {', '.join(found) or '(none)'}")
        return {repo: trails.path(workspace, trail, repo) for repo in found[trail]}
    if workspace.hub:
        raise WorkspaceError("a hub has no code of its own: name a trail (`mush check <trail>`) or run it in one")
    return dict(workspace.repos())


def dependencies(workspace: Workspace, repo: str, checked: dict[str, Path]) -> list[runner.Dependency]:
    after = workspace.config.data.get("repos", {}).get(repo, {}).get("after", [])
    return [runner.Dependency(name, checked.get(name)) for name in after]


def check(workspace: Workspace, cwd: Path, trail: str | None = None, skips: dict[str, str] | None = None,
          use_cache: bool = True, engine: Engine | None = None, say: Callable[[str], None] = print,
          stamp: bool = True, outcomes: list[RepoOutcome] | None = None, only: set[str] | None = None) -> bool:
    """Run everything; True when every checked tree is stamped and the notes are valid.

    stamp=False (a flow that has not finished, M07): run and report, but write no stamp and ignore blocks; the
    flow stamps the trees itself when it ends. outcomes, when given, receives each repo's outcome."""
    skips = skips or {}
    ok = True
    all_notes = notes.load(workspace)
    for error in notes.validate(workspace, all_notes):
        say(f"FAIL notes: {error}")
        ok = False
    for warning in [*notes.warnings_for(workspace, all_notes), *notes.evidence_changed(workspace, all_notes),
                    *lock.drift(workspace)]:
        say(f"warn {warning}")

    checked = folders(workspace, cwd, trail)
    if only is not None:  # free mode: only the repos that changed (and what depends on them is in `after`)
        checked = {repo: folder for repo, folder in checked.items() if repo in only}
    lock_text = lock.text(workspace)
    eng = engine
    for repo, folder in checked.items():
        outcome = RepoOutcome(repo, source.tree(folder))
        targets = gates.targets(workspace.config, repo)
        unknown = sorted(set(skips) - {t.name for t in targets})
        if unknown:
            raise WorkspaceError(f"--skip-target {', '.join(unknown)}: {repo} has no such target")
        if not targets:
            outcome.reasons.append("no gate is set: add [gate] to mush.toml")
        for target in targets:
            label = f"{repo} {target.name} ({target.env})"
            if target.name in skips:
                outcome.results[target.name] = f"skipped: {skips[target.name]}"
                say(f"skip {label}: {skips[target.name]}")
                continue
            runnable, why = target.can_run_here()
            if not runnable:
                outcome.results[target.name] = "not run"
                outcome.reasons.append(f"{target.name}: {why}; or skip it with --skip-target {target.name} \"<reason>\"")
                say(f"FAIL {label}: not run here: {why}")
                continue
            if target.env == "docker" and eng is None:
                try:
                    eng = find_engine(workspace.config.data.get("sandbox", {}).get("engine", "docker"))
                except SandboxError as error:
                    outcome.results[target.name] = "error"
                    outcome.reasons.append(f"{target.name}: {error}")
                    say(f"FAIL {label}: {error}")
                    continue
            result = runner.run(workspace, target, folder, dependencies(workspace, repo, checked), lock_text, eng,
                                timeout=target.timeout, use_cache=use_cache)
            outcome.results[target.name] = result.status
            for item in result.checks:
                state = "ok  " if item.passed else "FAIL"
                say(f"{state} {label}: {item.command} ({item.seconds}s"
                    f"{'' if item.passed else f', exit {item.returncode}'})")
                if not item.passed:
                    say("     " + item.output.strip().replace("\n", "\n     "))
            if result.status == "cached":
                say(f"ok   {label}: cached pass")
            elif result.status == "error":
                say(f"FAIL {label}: {result.detail}")
            if result.status not in ("passed", "cached"):
                outcome.reasons.append(f"{target.name}: {result.status}")
        if outcomes is not None:
            outcomes.append(outcome)
        reason = stamps.blocked(workspace, outcome.tree) if stamp else None
        if reason:
            outcome.reasons.append(f"blocked: {reason}")
        if outcome.reasons:
            ok = False
            say(f"not stamped {repo} {outcome.tree[:12]}: " + "; ".join(outcome.reasons))
        elif not stamp:
            say(f"passed {repo} {outcome.tree[:12]} (the flow stamps it when it ends)")
        else:
            outcome.stamp = stamps.record(workspace, outcome.tree, repo, outcome.results)
            unverified = [t for t, r in outcome.results.items() if r.startswith("skipped")]
            say(f"stamped {repo} {outcome.tree[:12]}" + (f" (not verified: {', '.join(unverified)})" if unverified else ""))
    return ok

