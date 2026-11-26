"""Git hooks: `pre-push` refuses a tree without a stamp; `commit-msg` refuses attribution (SPEC Rules).

mush installs a small sh script per hook in the repo's hooks folder. A hook that was there before is kept as
`<hook>.mush-chained` and runs first, with the same arguments and input (M27). Trails are worktrees, so they use
the hooks of their base clone. A repo with `core.hooksPath` (a hook manager) gets no hooks; `mush doctor` says so.

pre-push checks the tree of each pushed tip, not each commit in between: the stamp proves what the remote gets.
"""

from __future__ import annotations

import os
import re
import stat
import sys
from pathlib import Path

from mush import config as cfg
from mush.workspace import STATE, Workspace, WorkspaceError, git, git_out

MARK = "# mush-hook"
CHAINED = ".mush-chained"
HOOKS = ("pre-push", "commit-msg")
ZERO = re.compile(r"0+")

TEMPLATE = """#!/bin/sh
{mark}: {hook}. Installed by mush; mush init writes it again. A hook that was here before is
# {hook}{chained} and runs first.
python="{python}"
if [ ! -x "$python" ] && [ ! -x "$python.exe" ]; then
  echo "mush {hook}: $python not found; run 'mush init' again to install the hooks" >&2
  exit 1
fi
input=$(mktemp) || exit 1
trap 'rm -f "$input"' EXIT
{read_input}
if [ -x "$0{chained}" ]; then
  "$0{chained}" "$@" < "$input" || exit $?
fi
"$python" -I -m mush.githooks {hook} "$@" < "$input"  # -I: a mush/ folder in the repo is not imported
"""

# Lines that credit someone other than the committer (notes/no-attribution.md). Case does not matter.
ATTRIBUTION = [
    (re.compile(r"^\s*co-authored-by\s*:", re.I | re.M), "a Co-authored-by trailer"),
    (re.compile(r"generated\s+(with|by)\b", re.I), "a \"Generated with\" line"),
    (re.compile(r"\b(written|created|authored|assisted|made)\s+(with|by)\s+.{0,40}\b(claude|codex|cursor|copilot|"
                r"chatgpt|gpt-?\d|gemini|openai|anthropic|an? ai|llm)\b", re.I), "an agent or model credit"),
    (re.compile(r"noreply@anthropic\.com|noreply@openai\.com|cursoragent@cursor\.com", re.I), "an agent's address"),
]


def attribution(text: str) -> list[str]:
    """What in text credits someone (empty when clean). Also for PR titles and bodies (WP5, WP11)."""
    return [what for pattern, what in ATTRIBUTION if pattern.search(text)]


def message_text(raw: str) -> str:
    """The message without the diff that `git commit -v` adds below the scissors line. Comment lines stay:
    with -m or -F git keeps them in the commit."""
    kept = []
    for line in raw.splitlines():
        if re.fullmatch(r"\S -{24} >8 -{24}", line.rstrip()):
            break
        kept.append(line)
    return "\n".join(kept)


# ---------------------------------------------------------------- install


def hooks_folder(repo: Path) -> Path:
    found = git_out(repo, "rev-parse", "--git-path", "hooks")
    return (repo / found).resolve() if not Path(found).is_absolute() else Path(found)


def script(hook: str, python: str | None = None) -> str:
    python = Path(python or sys.executable).as_posix()  # sh keeps "C:/..." but would eat "C:\..."
    read_input = 'cat > "$input"' if hook == "pre-push" else ': > "$input"'  # only pre-push gets input
    return TEMPLATE.format(mark=MARK, hook=hook, chained=CHAINED, python=python, read_input=read_input)


def ours(path: Path) -> bool:
    try:
        return MARK in path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return False


def hooks_path_setting(repo: Path) -> str | None:
    return git(repo, "config", "--get", "core.hooksPath", check=False).stdout.strip() or None


def install(repo: Path, hooks: tuple[str, ...] = HOOKS, dry_run: bool = False,
            python: str | None = None) -> list[str]:
    """Install or update the hooks in repo. Returns what changed (nothing when all are current)."""
    setting = hooks_path_setting(repo)
    if setting:
        return [f"hooks not installed in {repo}: core.hooksPath is {setting}; add `python -I -m mush.githooks "
                f"<hook> \"$@\"` to that hook manager's {' and '.join(hooks)}"]
    folder = hooks_folder(repo)
    actions = []
    for hook in hooks:
        target = folder / hook
        chained = folder / (hook + CHAINED)
        text = script(hook, python)
        if target.is_file() and ours(target):
            if target.read_text(encoding="utf-8") == text:
                continue
            actions.append(f"update the {hook} hook in {repo}")
        elif target.exists():
            if chained.exists():
                raise WorkspaceError(f"{target} and {chained} both exist and neither is mush's; merge them into "
                                     f"{chained.name} and run `mush init` again")
            actions.append(f"keep the {hook} hook of {repo} as {chained.name}; it runs before mush's")
            if not dry_run:
                target.rename(chained)
        else:
            actions.append(f"install the {hook} hook in {repo}")
        if not dry_run:
            folder.mkdir(parents=True, exist_ok=True)
            target.write_text(text, encoding="utf-8", newline="\n")
            target.chmod(target.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    return actions


def missing(repo: Path, hooks: tuple[str, ...] = HOOKS) -> list[str]:
    """Problems with repo's hooks, for `mush doctor`."""
    setting = hooks_path_setting(repo)
    if setting:
        return [f"core.hooksPath is {setting}: mush's hooks do not run"]
    folder = hooks_folder(repo)
    problems = []
    for hook in hooks:
        target = folder / hook
        if not ours(target):
            problems.append(f"no mush {hook} hook")
        elif not Path(re.search(r'^python="(.*)"$', target.read_text(encoding="utf-8"), re.M).group(1)).exists():
            problems.append(f"the {hook} hook names a Python that is gone")
    return problems


def workspace_hooks(workspace: Workspace) -> dict[Path, tuple[str, ...]]:
    """Repo -> its hooks. A hub's own repo holds only notes and config, so it gets commit-msg alone."""
    found = {path: HOOKS for path in workspace.repos().values() if (path / ".git").exists()}
    if workspace.hub and (workspace.root / ".git").exists():
        found[workspace.root] = ("commit-msg",)
    return found


def install_all(workspace: Workspace, dry_run: bool = False) -> list[str]:
    actions = []
    for repo, hooks in workspace_hooks(workspace).items():
        actions.extend(install(repo, hooks, dry_run))
    return actions


# ---------------------------------------------------------------- run


def locate(top: Path) -> tuple[Workspace, str] | None:
    """The workspace and repo name of a repo or trail folder; None outside a workspace."""
    parts = top.resolve().parts
    if STATE in parts:  # a clone or trail: the workspace is above .mush, even if the repo has its own mush.toml
        index = len(parts) - 1 - parts[::-1].index(STATE)
        root = Path(*parts[:index])
        repo = parts[index + 2] if parts[index + 1] == "repos" else parts[index + 3]
    else:
        found = cfg.find(top)
        if found is None:
            return None
        root, repo = found.parent, found.parent.name
    if not (root / cfg.FILE).is_file():
        return None
    return Workspace(root, cfg.load(root / cfg.FILE)), repo


def pre_push(top: Path, lines: list[str], say=print) -> int:
    from mush.gates import stamps  # gates import the sandbox; keep commit-msg light

    located = locate(top)
    if located is None:
        say(f"mush pre-push: {top} is in no mush workspace; push not checked")
        return 0
    workspace, repo = located
    refused = 0
    for line in lines:
        fields = line.split()
        if len(fields) != 4 or ZERO.fullmatch(fields[1]):  # a deleted ref has no tree to check
            continue
        ref, sha = fields[0], fields[1]
        result = git(top, "rev-parse", "--verify", "--quiet", f"{sha}^{{tree}}", check=False)
        if result.returncode != 0:
            say(f"mush pre-push: {ref} ({sha[:12]}) has no tree to check; push refused")
            refused += 1
            continue
        tree = result.stdout.strip()
        stamp = stamps.lookup(workspace, tree)
        reason = stamps.blocked(workspace, tree)
        if reason:
            say(f"mush pre-push: {ref} tree {tree[:12]} is blocked: {reason}; push refused")
            refused += 1
        elif stamp is None or stamp.get("repo") != repo:
            say(f"mush pre-push: {ref} tree {tree[:12]} has no stamp for {repo}; commit everything, run "
                "`mush check`, then push")
            refused += 1
        elif not stamp.get("verified", False):
            skipped = ", ".join(t for t, r in stamp.get("targets", {}).items() if r.startswith("skipped"))
            say(f"mush pre-push: {ref} tree {tree[:12]} is stamped, not verified on: {skipped}")
    return 1 if refused else 0


def commit_msg(message_file: Path, say=print) -> int:
    found = attribution(message_text(message_file.read_text(encoding="utf-8-sig", errors="replace")))
    if found:
        say(f"mush commit-msg: the message has {', '.join(found)}; commits credit no one but the committer "
            "(notes/no-attribution.md). Commit refused")
        return 1
    return 0


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8")
    say = lambda text: print(text, file=sys.stderr)  # noqa: E731 - git shows a hook's stderr
    if not argv or argv[0] not in HOOKS:
        say(f"usage: python -m mush.githooks {{{','.join(HOOKS)}}} <git's arguments>")
        return 2
    top = Path(git_out(Path.cwd(), "rev-parse", "--show-toplevel"))
    try:
        if argv[0] == "pre-push":
            return pre_push(top, sys.stdin.read().splitlines(), say)
        if len(argv) < 2:
            say("mush commit-msg: git gave no message file")
            return 1
        message = Path(argv[1])
        return commit_msg(message if message.is_absolute() else Path(os.getcwd()) / message, say)
    except (WorkspaceError, cfg.ConfigError) as error:
        say(f"mush {argv[0]}: {error}")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
