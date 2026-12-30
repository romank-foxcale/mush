"""The mush command line. Verbs that are not built yet say so and exit 2."""

from __future__ import annotations

import argparse
import json
import sys
import tomllib
from pathlib import Path

from mush import config as cfg
from mush import doctor, flows, gates, notes, team, workspace
from mush.flows import runs
from mush.gates import check as gate_check
from mush.gates import lock

# verb -> (help, work package that builds it)
VERBS = {
    "init": ("create or adopt a workspace: empty folder, one repo, or a hub of repos (give their URLs)", "WP2"),
    "plan": ("risk audit by the team, then an agreed plan", "WP5"),
    "build": ("open a trail, run the build flow, gate the result", "WP5"),
    "fix": ("diagnose, add a failing test, fix, gate", "WP5"),
    "do": ("free mode: one agent does the whole task in a trail; mush checks at the borders (gate, review, your yes)",
           "triggers"),
    "review": ("the team reviews a pull request; the judge verifies each finding", "WP11"),
    "pr": ("push a trail's branch and open its pull request; asks first whether to run extra checks", "PR"),
    "babysit": ("bring the open PR of a trail to merge-ready: conflicts reported, a flaky check rerun once (your "
                "yes), threads and red checks fixed by a `do` run, pushed through ship-check; never merges", "flows"),
    "check": ("run the gates; a pass stamps the tree", "WP6"),
    "lock": ("write mush.lock: each repo's commit and each gate image", "WP6"),
    "team": ("show the areas, their leads and the hierarchy", "WP8"),
    "next": ("your next tasks, filtered by the areas you lead", "WP10"),
    "note": ("draft a note from what was learned; you confirm it", "WP9"),
    "notes": ("list the notes; with a note path, show it and its links", "WP9"),
    "napkin": ("list the lessons mush learned (memory/napkin.md); `add <lesson>` or `drop <id>`", "napkin"),
    "features": ("the feature maps (features/<repo>.toml): what the app does and how mush checks each part; `[repo]`, `check <repo> [id]...` runs the checks on the clone", "proof"),
    "goals": ("the test goals of a run and their last check; `set <run> <goals.toml>` changes them (a new version)", "proof"),
    "tasks": ("the tasks (T042) and their runs: `show <id>`, `log <id>` (tokens, time, checks, talks with you), `source <id>` (the Slack thread, Trello card or Notion page it came from, read now), `new <title>`, `goal <id> [what must be there at the end]`, `close <id> [summary]`, `hold <id> [what it waits for]` (`open <id>` goes on), `summarize [<id>... | --all]` (a model writes what was done and decided), `drop <id>`, "
              "`open <id>`, `move <run> <id>`, `migrate` (tasks from old runs), `share on|off`, `--all`, `--json`",
              "core"),
    "calibrate": ("make mush better from its records: find problems (no model), propose one change each (one model "
                  "call; --script: none), then `list`, `yes <id> [--means X]`, `no <id> [why]`, `undo <id>`, "
                  "`findings`; nothing changes without your yes", "core"),
    "debt": ("debts: gaps we decided to fix later (T042-D1). `add <task> <text> [--fix-when X] [--files G]`, "
             "`show <id>`, `fix <id>...` (an agent checks and fixes them now), `fixed <id> [task]`, `drop <id> [why]`, `migrate` (old debt notes to T000-D<n>), `--all`", "core"),
    "issue": ("issues: problems found, not decided yet (T042-I1). `add <task> <text> [--files G]`, `show <id>`, `fix <id>...` (an agent checks and fixes them now), "
              "`debt <id> [--fix-when X]` (carry it as a debt), `fixed <id> [task]`, `drop <id> [why]`, `--all`", "core"),
    "sync": ("write the guide to the mush verbs and the active rules into AGENTS.md, and the mush skill", "WP9"),
    "status": ("progress of a run", "WP5"),
    "clean": ("remove what the container engine keeps that no mush run uses; asks first", "clean"),
    "storage": ("what mush keeps, where and how big; `clean` archives or deletes old data by the [storage] rules "
                "(asks first); `find <words>` searches the archive index", "storage"),
    "memory": ("the memory folder: `migrate` moves notes/ to memory/ (backup, no fact lost), `index` writes "
               "memory/index.md, `update` compares merged code and finished runs with what mush knows and saves what is clear, `eval [file]` measures on a question set (default .mush/eval/memory.jsonl) how often "
               "an agent gets the fact it needs and how many tokens that costs", "memory"),
    "know": ("what the project knows about a question or a task: decisions, documents, earlier work, problems and code. "
             "`--job plan|write|debug|review|pr`, `--file <repo>/<path>` (repeat), `--old` (also what was replaced), `--json`", "memory"),
    "eval": ("`flows`: replay real tasks of this hub's history (.mush/eval/flows/tasks.toml) with each flow; hidden "
             "checks on the result; prints done, checks passed, time, tokens and questions per flow", "flows"),
    "migrate": ("rewrite an old mush.toml in the new shape; shows the diff, asks, keeps mush.toml.pre-migrate.bak", "ui"),
    "ui": ("edit workspace settings in the local browser", "ui"),
    "cards": ("Trello cards that follow the work: shows what would change; `sync` does it, `auto on|off` (this computer)", "cards"),
    "key": ("API keys in the password store: `set <VAR>` (asks for the key), `remove <VAR>`, `list`", "keys"),
    "connections": ("your accounts of Slack, Trello and Notion, and the sources that you share between projects "
                    "(~/.mush/connections.toml); shows key names, never a key", "keys"),
    "poll": ("poll a flow trigger once, or start a routine.timer routine once; no daemon", "graph"),
    "run": ("start a routine: a hook with a flow on routine.manual (its name or its flow's name); the text after the name is its input",
            "triggers"),
    "skills": ("`check <ref>`: the script check of a skill (no model); --review adds the agent review. "
               "`compare <ref>`: the blind test of a skill change on saved steps (old = git HEAD)", "skills"),
}
FLOW_VERBS = {"plan", "build", "fix", "review", "do"}


def parser(flow_names: tuple[str, ...] = ()) -> argparse.ArgumentParser:
    root = argparse.ArgumentParser(prog="mush", description="Run coding agents as one team.")
    root.add_argument("--dry-run", action="store_true", help="do everything except model calls and writes")
    verbs = root.add_subparsers(dest="verb", metavar="<verb>", required=True)
    verbs.add_parser("doctor", help="check the setup without any model call")
    sub = verbs.add_parser("health", help="the subscriptions that are down (usage limit, login), in every hub; "
                                          "`clear [subscription]` ends a mark")
    sub.add_argument("args", nargs="*")
    sub = verbs.add_parser("usage", help="how much of each subscription is used (5-hour and 7-day windows), in every "
                                         "hub; `models [days]`: how each model did each job in this workspace")
    sub.add_argument("args", nargs="*")
    plugins = plugin_table()[0]
    custom = {name: ('run this configured graph flow', 'graph') for name in flow_names
              if name not in {*VERBS, *plugins, 'doctor', 'health', 'usage'}}
    for verb, (text, _) in (VERBS | custom).items():
        sub = verbs.add_parser(verb, help=text)
        sub.add_argument("args", nargs="*")
        if verb == "ui":
            sub.add_argument("--port", type=int, default=8790, help="local port (default: 8790)")
            sub.add_argument("--dev", action="store_true", help="restart when UI code changes")
        if verb == "eval":
            sub.add_argument("--dry-run", action="store_true", default=argparse.SUPPRESS, help="plan without running trials")
            sub.add_argument("--flow", action="append", default=[], help="a flow to run each task with (repeat; "
                                                                            "default: do)")
            sub.add_argument("--only", action="append", default=[], metavar="ID", help="only this task (repeat)")
            sub.add_argument("--set", dest="eval_set", help="the task file (default: .mush/eval/flows/tasks.toml)")
            sub.add_argument("--label", default="", help="a word in the result file name, e.g. baseline")
            sub.add_argument("--trials", type=int, default=1, help="repetitions per flow, alternating order")
            sub.add_argument("--split", choices=("smoke", "holdout"), default="smoke")
            sub.add_argument("--estimate-usd", type=float, help="expected spend per model-backed trial")
            sub.add_argument("--budget-usd", type=float, help="reject a planned estimate above this amount")
        if verb == "check":
            sub.add_argument("--skip-target", nargs=2, action="append", metavar=("TARGET", "REASON"), default=[],
                             help="stamp without this target; the stamp says it is not verified")
            sub.add_argument("--no-cache", action="store_true", help="run every gate even if a pass is cached")
        if verb == "team":
            sub.add_argument("--json", action="store_true", help="machine-readable, for agents")
            sub.add_argument("--codeowners", action="store_true", help="show the CODEOWNERS diff; write it after you confirm")
            sub.add_argument("--yes", action="store_true", help="with --codeowners: write without asking")
        if verb == "know":
            sub.add_argument("--job", choices=["plan", "write", "debug", "review", "pr"], default="plan", help="what you want to do")
            sub.add_argument("--file", action="append", default=[], metavar="REPO/PATH", help="a file that the work touches (repeat)")
            sub.add_argument("--area", action="append", default=[], help="an area of the work (repeat)")
            sub.add_argument("--budget", type=int, default=1500, help="how long the answer may be, in tokens (default 1500)")
            sub.add_argument("--old", action="store_true", help="also show what was replaced")
            sub.add_argument("--json", action="store_true", help="machine-readable, for agents")
        if verb == "memory":
            sub.add_argument("--dry-run", action="store_true", default=argparse.SUPPRESS,
                             help="migrate: list what would be done; write nothing")
            sub.add_argument("--auto", action="store_true", help=argparse.SUPPRESS)   # lint: started by a run
            sub.add_argument("--last", action="store_true", help="lint: show the last report; run nothing")
            sub.add_argument("--script", action="store_true", help="lint: only the script check, no model call")
        if verb == "migrate":
            sub.add_argument("--dry-run", action="store_true", default=argparse.SUPPRESS,
                             help="show the diff and what would be refused; write nothing")
            sub.add_argument("--stop-runs", action="store_true",
                             help="stop the runs that are waiting, running or blocked, and lift their push blocks")
            sub.add_argument("--yes", action="store_true", help="write without asking")
        if verb == "calibrate":
            sub.add_argument("--script", action="store_true", help="no model call: each finding is its own proposal")
            sub.add_argument("--means", default="", help="yes to a word: its meaning")
            sub.add_argument("--json", action="store_true", help="machine-readable, for agents")
        if verb in ("debt", "issue"):
            sub.add_argument("--all", action="store_true", help="also the closed ones")
            sub.add_argument("--files", action="append", default=[], metavar="GLOB", help="add: a file or glob it is about")
            sub.add_argument("--area", help="add: its area (default: the task's)")
            sub.add_argument("--dry-run", action="store_true", default=argparse.SUPPRESS,
                             help="migrate: list what would move; write nothing")
            if verb == "debt" or verb == "issue":
                sub.add_argument("--fix-when", default="", help="add (debt) or debt (issue): the condition to fix it")
        if verb == "tasks":
            sub.add_argument("--all", action="store_true", help="also the tasks that are done or dropped")
            sub.add_argument("--json", action="store_true", help="machine-readable, for agents")
            sub.add_argument("--dry-run", action="store_true", default=argparse.SUPPRESS,
                             help="migrate: list the tasks it would make; write nothing")
        if verb == "note":
            sub.add_argument("--yes", action="store_true", help="write the draft without asking")
        if verb == "skills":
            sub.add_argument("--review", action="store_true",
                             help="also run the agent review (the skill-check flow, one model call); it never edits")
            sub.add_argument("--runs", help="compare: the saved steps to test, <run-id>/<step>,... (default: the newest 5)")
            sub.add_argument("--model", help="compare: the model of [models] for both versions (default: the step's own)")
            sub.add_argument("--runs-per-input", type=int, default=2, metavar="K",
                             help="compare: run each version K times per step, each run judged (default: 2)")
            sub.add_argument("--yes", action="store_true", help="compare: do not ask keep or revert; record 'undecided'")
            sub.add_argument("--dry-run", action="store_true", default=argparse.SUPPRESS,
                             help="compare: list the steps and the calls; no model call")
        if verb in ("clean", "storage"):
            sub.add_argument("--yes", action="store_true", help="remove without asking")
        if verb == "babysit":
            sub.add_argument("--yes", action="store_true", help="rerun a flaky check and push the fixes without asking")
        if verb == "pr":
            sub.add_argument("--repo", help="in a hub: the repo, when the trail has commits in more than one")
            sub.add_argument("--title", help="the PR title (default: from the commits)")
            sub.add_argument("--body-file", type=Path, help="a file with the PR body (default: from the commits)")
            sub.add_argument("--yes", action="store_true",
                             help="push and open without asking; extra checks only when the setting says always")
        if verb == "next":
            sub.add_argument("--add", metavar="TASK", help="add a task; it goes to Trello only after you confirm")
            sub.add_argument("--area", help="with --add: the task's area")
            sub.add_argument("--owner", help="with --add: the musher who does it (default: the area's lead)")
            sub.add_argument("--paste", action="store_true", help="also triage text from stdin (notes, messages)")
            sub.add_argument("--json", action="store_true", help="machine-readable, for agents")
        if verb in FLOW_VERBS or verb in custom:
            sub.add_argument('--from', dest='from_node', metavar='NODE', help='rerun this node and its descendants')
            sub.add_argument('--answer', action='append', default=[], metavar='[NODE=]VALUE', help='answer a waiting Ask')
            sub.add_argument('--new', action='store_true', help='start a new run with the current settings')
            mode = sub.add_mutually_exclusive_group()
            mode.add_argument("--council", action="store_true", help="run as a council for this run")
            mode.add_argument("--solo", action="store_true", help="run with one agent for this run")
            sub.add_argument("--model", help="the model for a solo run")
            sub.add_argument("--agent", dest="old_agent", help=argparse.SUPPRESS)  # renamed: says so
            sub.add_argument("--resume", metavar="RUN", help="continue a run that stopped or waits")
            sub.add_argument("--area", action="append", default=[], help="an area the task belongs to (repeat)")
            sub.add_argument("--task", metavar="ID", help="the task of this run (T042); default: the task of the same "
                                                          "trail, a task with the same title, or a new one")
            sub.add_argument("--leave-task", action="store_true", help="the person agreed that this chat leaves its task and "
                                                                       "starts a run for the task of --task")
            sub.add_argument("--name", help="a short name of this run for the person (at most 80 characters); a new task "
                                            "gets it too. Default: the first sentence of the task text")
            sub.add_argument("--yes", action="store_true", help="approve the plan without asking")
            sub.add_argument("--chat", metavar="FILE", help="the chat that led to this run ('-' reads stdin); kept in "
                                                           "the run folder, read by nodes with memory = [\"chat\"]")
            if verb == "review":
                sub.add_argument("--repo", help="in a hub: the repo of a PR given by number")
                sub.add_argument("--threads", action="store_true",
                                 help="judge each conversation of the PR instead (the threads plugin)")
            else:
                if verb != "plan":
                    sub.add_argument("--trail", help="the trail name (default: from the task)")
                    sub.add_argument("--goals", metavar="FILE", help="a goals.toml: the test goals, fixed before the "
                                                                     "first step; the result must meet each one")
                if verb in ("build", "do"):
                    sub.add_argument("--group", choices=["NC", "C"],
                                     help="the group of the change instead of the planner's: NC (no critic, one "
                                          "reviewer) or C (one critic, two reviewers)")
    for name, plugin in plugins.items():
        plugin.arguments(verbs.add_parser(name, help=f"{plugin.help} (plugin)"))
    return root


def plugin_table():
    from mush import plugins

    return plugins.available({"doctor", *VERBS})


def plugin_command(config: cfg.Config, name: str, args: argparse.Namespace) -> int:
    from mush import plugins

    if config.root is None:
        print(f"no {cfg.FILE} here or above; run `mush init`", file=sys.stderr)
        return 1
    table, problems = plugin_table()
    for problem in problems:
        print(f"warning: {problem}", file=sys.stderr)
    if name not in plugins.enabled(config):
        print(f"the {name} plugin is off; turn it on in {cfg.FILE}: [plugins] use = [\"{name}\"]", file=sys.stderr)
        return 2
    space = workspace.Workspace(config.root, config)
    return table[name].run(plugins.Context(space, lambda: flows.real_runtime(space)), args)


def load_config(start: Path) -> cfg.Config:
    path = cfg.find(start)
    return cfg.load(path) if path else cfg.Config(None)


def team_command(config: cfg.Config, args: argparse.Namespace) -> int:
    if config.root is None:
        print(f"no {cfg.FILE} here or above; run `mush init`", file=sys.stderr)
        return 1
    the_team = team.Team(config.data)
    me = team.whoami(config.data)
    if args.json:
        print(json.dumps(the_team.as_json(me), indent=2, ensure_ascii=False))
        return 0
    if not args.codeowners:
        print(the_team.tree(config.root.name, me))
        return 0
    if the_team.hub:  # mush never edits the base clones; the file goes in through a trail
        for repo in config.data["repos"]:
            print(f"== {repo}: commit this as .github/CODEOWNERS through a trail\n{the_team.codeowners(repo)}")
        return 0
    target = team.codeowners_file(config.root)
    new = the_team.codeowners(None)
    changes = team.diff(target, new, target.relative_to(config.root).as_posix())
    if not changes:
        print(f"{target} is up to date")
        return 0
    print(changes, end="")
    if args.dry_run:
        return 0
    if not args.yes:
        answer = flows.terminal_confirm(f"write {target}?")
        if answer is None:
            print("not written; run again with --yes to write it", file=sys.stderr)
            return 1
        if not answer:
            print("not written")
            return 1
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(new, encoding="utf-8", newline="\n")
    print(f"wrote {target}")
    return 0


def gates_command(config: cfg.Config, args: argparse.Namespace) -> int:
    if config.root is None:
        print(f"no {cfg.FILE} here or above; run `mush init`", file=sys.stderr)
        return 1
    space = workspace.Workspace(config.root, config)
    if args.verb == "lock":
        if args.dry_run:
            print(f"would write {lock.path(space)}")
            return 0
        path, _ = lock.write(space)
        print(f"wrote {path}")
        return 0
    skips = {target: reason.strip() for target, reason in args.skip_target}
    if any(not reason for reason in skips.values()):
        print("--skip-target needs a reason", file=sys.stderr)
        return 1
    if len(args.args) > 1:
        print("mush check takes at most one trail name", file=sys.stderr)
        return 1
    if args.dry_run:
        try:
            chosen = gate_check.folders(space, Path.cwd(), args.args[0] if args.args else None)
        except workspace.WorkspaceError as error:
            print(error, file=sys.stderr)
            return 1
        for repo, folder in chosen.items():
            for target in gates.targets(config, repo):
                print(f"would run {repo} {target.name} ({target.env}): {'; '.join(target.checks)} in {folder}")
        return 0
    try:
        ok = gate_check.check(space, Path.cwd(), args.args[0] if args.args else None, skips, not args.no_cache)
    except workspace.WorkspaceError as error:
        print(error, file=sys.stderr)
        return 1
    return 0 if ok else 1


def flow_command(config: cfg.Config, args: argparse.Namespace) -> int:
    if config.root is None:
        print(f"no {cfg.FILE} here or above; run `mush init`", file=sys.stderr)
        return 1
    space = workspace.Workspace(config.root, config)
    if args.old_agent is not None:
        print("--agent is now --model (a model is a provider and a model name; an agent is a job)", file=sys.stderr)
        return 2
    opts = flows.Options(council=True if args.council else False if args.solo else None, model=args.model,
                         yes=args.yes, areas=args.area, trail=getattr(args, "trail", None),
                         group=getattr(args, "group", None), from_node=args.from_node,
                         answer=args.answer, new=args.new, chat=read_chat(getattr(args, "chat", None)),
                         goals=str(Path(args.goals).resolve()) if getattr(args, "goals", None) else None,
                         task=getattr(args, "task", None), leave=getattr(args, "leave_task", False), name=getattr(args, "name", None))
    task = " ".join(args.args)
    try:
        if args.dry_run:
            for line in flows.describe(space, args.verb, opts):
                print(line)
            return 0
        runtime = flows.real_runtime(space)
        run = flows.resume(runtime, args.verb, args.resume, opts) if args.resume else             flows.start(runtime, args.verb, task, opts)
    except (flows.FlowError, workspace.WorkspaceError) as error:
        print(error, file=sys.stderr)
        return 1
    status = run.data["status"]
    print(f"run {run.id}: {status}" + (f" ({run.data['reason']})" if run.data.get("reason") else ""))
    for warning in run.data.get("warnings", []):
        print(f"warning: {warning}", file=sys.stderr)
    return 0 if status == "done" else 3 if status == "waiting" else 1


def review_command(config: cfg.Config, args: argparse.Namespace) -> int:
    from mush import review

    if args.resume:
        return flow_command(config, args)
    if config.root is None:
        print(f"no {cfg.FILE} here or above; run `mush init`", file=sys.stderr)
        return 1
    if len(args.args) != 1:
        print("usage: mush review <pr number or URL>", file=sys.stderr)
        return 1
    space = workspace.Workspace(config.root, config)
    if args.old_agent is not None:
        print("--agent is now --model (a model is a provider and a model name; an agent is a job)", file=sys.stderr)
        return 2
    opts = flows.Options(council=True if args.council else False if args.solo else None, model=args.model,
                         yes=args.yes, areas=args.area, from_node=args.from_node, answer=args.answer, new=args.new,
                         task=getattr(args, "task", None), leave=getattr(args, "leave_task", False), name=getattr(args, "name", None))
    try:
        if args.dry_run:
            repo, number = review.pick_repo(space, args.args[0], args.repo)
            print(f"would review PR #{number} of {repo} at its head")
            for line in flows.describe(space, "review", opts):
                print(line)
            return 0
        run = review.review(flows.real_runtime(space), args.args[0], opts, args.repo)
    except (flows.FlowError, workspace.WorkspaceError) as error:
        print(error, file=sys.stderr)
        return 1
    print(f"run {run.id}: {run.data['status']}" + (f" ({run.data['reason']})" if run.data.get("reason") else ""))
    for warning in run.data.get("warnings", []):
        print(f"warning: {warning}", file=sys.stderr)
    return 0 if run.data["status"] == "done" else 1


def pr_command(config: cfg.Config, args: argparse.Namespace) -> int:
    from mush import pr, review

    if config.root is None:
        print(f"no {cfg.FILE} here or above; run `mush init`", file=sys.stderr)
        return 1
    space = workspace.Workspace(config.root, config)
    if len(args.args) > 1:
        print("usage: mush pr [trail]", file=sys.stderr)
        return 1
    trail = args.args[0] if args.args else pr.trail_of(space, Path.cwd())
    if trail is None:
        print("name the trail: mush pr <trail> (or run it inside the trail's folder)", file=sys.stderr)
        return 1
    try:
        body = args.body_file.read_text(encoding="utf-8-sig") if args.body_file else None
        opts = pr.Options(trail, args.repo, args.title, body, args.yes,
                          None if args.dry_run else team.whoami(config.data).name)
        if args.dry_run:
            for line in pr.describe(space, opts):
                print(line)
            return 0
        rt = flows.real_runtime(space)
        tools = pr.Tools(review.gh, pr.real_review(rt, review.gh), pr.real_flow(rt, args.yes), pr.real_push,
                         check=pr.real_check)
        status = pr.open_pr(rt, opts, tools)
    except (OSError, flows.FlowError, workspace.WorkspaceError) as error:
        print(error, file=sys.stderr)
        return 1
    return 0 if status in ("open", "ready", "draft") else 3


def babysit_command(config: cfg.Config, args: argparse.Namespace) -> int:
    from mush import babysit, pr, review

    if config.root is None:
        print(f"no {cfg.FILE} here or above; run `mush init`", file=sys.stderr)
        return 1
    space = workspace.Workspace(config.root, config)
    trail = args.args[0] if args.args else pr.trail_of(space, Path.cwd())
    if trail is None:
        print("name the trail: mush babysit <trail> (or run it inside the trail's folder)", file=sys.stderr)
        return 1
    try:
        rt = flows.real_runtime(space)
        tools = pr.Tools(review.gh, pr.real_review(rt, review.gh), pr.real_flow(rt, args.yes), pr.real_push,
                         check=pr.real_check)
        report = babysit.babysit(rt, trail, tools, review.gh, babysit.real_rerun(review.gh), babysit.real_work(rt),
                                 yes=args.yes)
    except (OSError, flows.FlowError, workspace.WorkspaceError) as error:
        print(error, file=sys.stderr)
        return 1
    for line in report.lines:
        print(line)
    print(f"babysit: {report.status}")
    return 0 if report.status == "merge-ready" else 3


def next_command(config: cfg.Config, args: argparse.Namespace) -> int:
    from mush import apps, sources

    if config.root is None:
        print(f"no {cfg.FILE} here or above; run `mush init`", file=sys.stderr)
        return 1
    space = workspace.Workspace(config.root, config)
    me = team.whoami(config.data)
    try:
        if args.add:
            return add_task(space, args, sources)
        if args.dry_run:
            for name, spec in config.sources.items():
                if sources.uses_key(name, spec):
                    account = f" (account {spec['account']})" if spec.get("account") else ""
                    print(f"would collect {name} with your {sources.kind_of(name, spec).title()} key{account}; no model call")
                    continue
                via = sources.reader(config, spec)
                tools = "" if via in sources.VIA_LATER | {"paste"} else ": " + ", ".join(sources.tools(name, spec))
                print(f"would collect {name} via {via}{tools}")
            return 0
        pasted = sys.stdin.read() if args.paste else None
        result = sources.next_tasks(space, flows.real_runtime(space, say=lambda s: print(s, file=sys.stderr)).call,
                                    me, args.args[0] if args.args else None, pasted)
    except (sources.SourceError, apps.AppError) as error:
        print(error, file=sys.stderr)
        return 1
    if args.json:
        print(json.dumps(result.as_json(), indent=2, ensure_ascii=False))
    else:
        print(f"me: {me.name or 'unknown'} ({me.how})")
        for line in sources.render(result):
            print(line)
    from mush.flows import system
    found = [t for ts in result.groups.values() for t in ts]
    if found and "memory log" in system.steps(config, "triage", "memory"):
        system.remember(space.root, "triage", f"{len(found)} task(s): " + "; ".join(t.title for t in found[:20]),
                        {"tasks": [{"id": t.id, "title": t.title, "area": t.area, "links": t.links} for t in found[:200]]})
    return 1 if result.errors else 0


def add_task(space: workspace.Workspace, args: argparse.Namespace, sources) -> int:
    task = sources.add(space, args.add, args.area, args.owner)
    print(f"added {task.id} to {sources.tasks_file(space)}: {task.title} [{task.area or 'workspace'}] "
          f"{', '.join(task.owners) or 'no owner'}")
    boards = {n: s for n, s in space.config.sources.items() if sources.kind_of(n, s) == "trello"}
    if not boards or args.dry_run:
        return 0
    name, spec = next(iter(boards.items()))
    question = (f"also create the Trello card {task.title!r} on board {spec.get('board')!r}, list "
                f"{spec.get('add_list', 'the first open list')!r}? [y/N] ")
    if not flows.terminal_confirm(question.removesuffix(" [y/N] ")):
        print("kept in local tasks only")
        return 0
    link = sources.write_card(space, flows.real_runtime(space).call, name, spec, task)
    tasks = sources.local_tasks(space)
    for item in tasks:
        if item.id == task.id:
            item.links.append(link)
    sources.save_local(space, tasks)
    print(f"created {link}")
    return 0


def status_command(config: cfg.Config, args: argparse.Namespace) -> int:
    if config.root is None:
        print(f"no {cfg.FILE} here or above; run `mush init`", file=sys.stderr)
        return 1
    try:
        lines = runs.status_lines(workspace.Workspace(config.root, config), args.args[0] if args.args else None)
    except KeyError as error:
        print(error.args[0], file=sys.stderr)
        return 1
    for line in lines:
        print(line)
    return 0


def note_command(space: workspace.Workspace, config: cfg.Config, args: argparse.Namespace) -> int:
    """`mush note "<text>"`: the `note` role drafts (a text call), mush checks and shows it, a yes writes it (D10)."""
    from mush.agents import Access, Request
    from mush.flows import prompts

    text = " ".join(args.args).strip()
    if not text:
        print('usage: mush note "<what was learned>"', file=sys.stderr)
        return 1
    from mush.flows import system
    agent = system.model(config, "note", "judge")   # the note flow's agent node, else the defaults
    if agent is None:
        print("no model: add one to [models]", file=sys.stderr)
        return 1
    if args.dry_run:
        print(f"would ask {agent} to draft a note; nothing is written")
        return 0
    runtime = flows.real_runtime(space, say=lambda s: print(s, file=sys.stderr))

    def drafter(prompt: str) -> str:
        reply = runtime.call(agent, Request(system.prompt(config, "note", [("Input", prompt)]), None, Access.TEXT,
                                            timeout=600, style=system.style(config, "note")))
        if not reply.ok:
            raise ValueError(f"the note call failed: {reply.error[:300]}")
        return reply.text

    def confirm(question: str) -> bool:
        if args.yes:
            return True
        return bool(flows.terminal_confirm(question))

    try:
        written = notes.note_flow(space, text, drafter, confirm)
    except ValueError as error:
        print(error, file=sys.stderr)
        return 1
    for path in written:
        print(f"wrote {path}; run `mush sync` to spread it")
    if written and "memory log" in system.steps(config, "note", "memory"):
        system.remember(space.root, "note", text, {"notes": [str(p) for p in written]})
    return 0


def skills_command(config: cfg.Config, args: argparse.Namespace) -> int:
    """`mush skills check <ref> [--review]`: part 1 of the skill check prints the problems; the exit code is 1 when
    there is an error. `--review` runs the system flow `skill-check`: its agent step reviews the skill with the
    `skill#check` job and the part 1 result, and the reply is shown for the person to decide (Approve)."""
    from mush import skillcheck

    if len(args.args) == 2 and args.args[0] == "compare":
        return compare_command(config, args)
    if len(args.args) != 2 or args.args[0] != "check":
        print("usage: mush skills check <ref> [--review]  (ref: name, project:name, global:path or a folder)\n"
              "       mush skills compare <ref> [--runs <run-id>/<step>,...] [--runs-per-input K] [--model <name>] [--yes] "
              "[--dry-run]",
              file=sys.stderr)
        return 2
    ref = args.args[1]
    folder = skillcheck.folder_of(ref, config.root)
    if folder is None:
        print(f"no skill '{ref}': give a name, project:name, global:path or a folder with a SKILL.md", file=sys.stderr)
        return 1
    problems = skillcheck.check(folder)
    for problem in problems:
        print(problem)
    print(f"{ref}: {skillcheck.summary(problems)}")
    code = 1 if skillcheck.errors(problems) else 0
    if not args.review:
        return code
    from mush.agents import Access, Request
    from mush.flows import system
    agent = system.model(config, "skill-check", "helper", "judge")   # the flow's agent node, else the defaults
    if config.root is None or agent is None:
        print("the agent review needs a workspace with a model: run `mush init` and add one to [models]", file=sys.stderr)
        return code or 1
    if args.dry_run:
        print(f"would ask {agent} to review the skill; nothing is written")
        return code
    runtime = flows.real_runtime(workspace.Workspace(config.root, config), say=lambda s: print(s, file=sys.stderr))

    def call(prompt: str) -> str:
        reply = runtime.call(agent, Request(prompt, None, Access.TEXT, timeout=config.limits("skill-check")[0],
                                            style=system.style(config, "skill-check")))
        if not reply.ok:
            raise ValueError(f"the review call failed: {reply.error[:300]}")
        return reply.text

    try:
        print("\n" + skillcheck.review(config, folder, problems, call))
    except ValueError as error:
        print(error, file=sys.stderr)
        return code or 1
    return code


def compare_command(config: cfg.Config, args: argparse.Namespace) -> int:
    """`mush skills compare <ref>`: the blind test of a skill change (mush/skilltest.py). The old version is the
    skill at git HEAD, the new one the working tree. Both outputs, the scores, then which one is new; then keep or
    revert. Revert runs `git checkout HEAD -- <folder>` only after the person types yes to that command."""
    import tempfile
    from mush import skilltest
    from mush.agents import Access, Request, skills

    ref = args.args[1]
    folder = skills.locate(ref, config.root)
    if config.root is None or folder is None:
        print(f"no skill '{ref}' here: give a name, project:name or global:path" if config.root else
              f"no {cfg.FILE} here or above; run `mush init`", file=sys.stderr)
        return 1
    ids = [x.strip() for x in (args.runs or "").split(",") if x.strip()]
    k = getattr(args, "runs_per_input", skilltest.RUNS)
    if k < 1:
        print("--runs-per-input: at least 1", file=sys.stderr)
        return 1
    with tempfile.TemporaryDirectory(prefix="mush-skill-old-") as tmp:
        try:
            v = skilltest.versions(folder, Path(tmp))
            steps = skilltest.pick(config.root, ref, ids)
            lines = skilltest.plan(config, ref, steps, args.model, k)
        except skilltest.CompareError as error:
            print(error, file=sys.stderr)
            return 1
        print(f"blind test of {ref}: old = {v.rel} at {v.head[:10]}, new = the working tree")
        for line in lines:
            print(f"  {line}")
        if args.dry_run:
            print("dry run: no model call, nothing written")
            return 0
        runtime = flows.real_runtime(workspace.Workspace(config.root, config), say=lambda s: print(s, file=sys.stderr))

        def call(model: str, prompt: str) -> str:
            reply = runtime.call(model, Request(prompt, None, Access.TEXT, timeout=config.limits(skilltest.ROLE)[0]))
            if not reply.ok:
                raise skilltest.CompareError(f"the call to {model} failed: {reply.error[:300]}")
            return reply.text

        try:
            record = skilltest.run(config, ref, steps, v, call, args.model, say=lambda s: print(s, file=sys.stderr),
                                   runs=k)
        except skilltest.CompareError as error:
            print(error, file=sys.stderr)
            return 1
        for r in record["inputs"]:
            print(f"\n=== {r['id']}{' run ' + str(r['run']) if k > 1 else ''} ({r['model']}) ===")
            for label in "AB":
                print(f"\n--- output {label} ---\n{r['outputs'][label].strip()}")
            print(f"\n--- judge ---\n{r['judge_text']}")
            print(f"\nscores: A {r['totals'].get('A', '?')}/10, B {r['totals'].get('B', '?')}/10; winner: {r['winner'] or '?'}")
        print("\n=== which one is new ===")
        for r in record["inputs"]:
            new = next(label for label, who in r["labels"].items() if who == "new")
            print(f"{r['id']}{' run ' + str(r['run']) if k > 1 else ''}: {new} is the new version (judge: {'new wins' if r['new_won'] == 'yes' else 'old wins' if r['new_won'] == 'no' else r['new_won']})")
        s = record["summary"]
        print(f"new: {s['new_wins']} win(s), {s['new_total']} points; old: {s['old_wins']} win(s), {s['old_total']} points; "
              f"ties: {s['ties']}")
        control = record.get("control")
        if control:
            print(f"negative control ({control['id']}, old vs old): " +
                  ("tie, the judge is reliable" if control["tie"] else
                   f"winner {control['winner'] or '?'}: judge not reliable, do not trust the scores above"))
        path = skilltest.save(config.root, record)
        command = " ".join(v.revert)
        decision = "undecided"
        if not args.yes and sys.stdin is not None and sys.stdin.isatty():
            answer = flows.terminal_ask("Keep the new version or revert it? Type keep, revert, or press Enter to decide later.")
            if answer == "keep":
                decision = "keep"
            elif answer == "revert":
                print(f"This runs: {command}\nIt puts back the HEAD version of the files git tracks in {v.rel}. "
                      "Your changes to them are lost; this cannot be undone.")
                if flows.terminal_confirm("Revert?"):
                    try:
                        skilltest.revert(v)
                    except skilltest.CompareError as error:
                        print(error, file=sys.stderr)
                        skilltest.decide(path, decision)
                        return 1
                    decision = "revert"
                    print(f"reverted {v.rel}")
        skilltest.decide(path, decision)
        print(f"recorded {path.relative_to(config.root).as_posix()} (decision: {decision})")
        if decision == "undecided":
            print(f"to revert later: {command}")
    return 0


def features_command(config: cfg.Config, args: argparse.Namespace) -> int:
    """`mush features [repo]` shows the feature maps; `mush features check <repo> [id]...` runs their checks on the clone."""
    from mush import features
    if config.root is None:
        print(f"no {cfg.FILE} here or above; run `mush init`", file=sys.stderr)
        return 1
    space = workspace.Workspace(config.root, config)
    words = list(args.args)
    run = bool(words) and words[0] == "check"
    chosen = words[1:2] if run else words[:1]
    repos = space.repos()
    if run and not chosen or any(r not in repos for r in chosen):
        print(f"usage: mush features [repo] | mush features check <repo> [id]...; the repos are {', '.join(repos)}", file=sys.stderr)
        return 1
    ok = True
    for repo in chosen or repos:
        try:
            items = features.load(config.root, repo)
        except features.FeatureError as error:
            print(error, file=sys.stderr)
            ok = False
            continue
        if not run:
            print(features.text(repo, items) if items else f"{repo}: no map ({features.FOLDER}/{repo}.toml)")
            continue
        unknown = set(words[2:]) - {f["id"] for f in items}
        if unknown:
            print(f"{repo} has no feature {', '.join(sorted(unknown))}", file=sys.stderr)
            return 1
        for f in items:
            if f.get("check") and (not words[2:] or f["id"] in words[2:]):
                if args.dry_run:
                    print(f"would run {f['id']}: {f['check']}")
                    continue
                code, output = flows.real_prove(space, "", repo, f["check"])
                ok = ok and code == 0
                print(f"{f['id']}: " + ("passed" if code == 0 else f"FAILED ({code})\n{output[-1500:]}"))
    return 0 if ok else 1


def goals_command(config: cfg.Config, args: argparse.Namespace) -> int:
    """`mush goals <run>` shows the test goals and their last check; `mush goals set <run> <file>` changes them."""
    from mush.ui import activity
    if config.root is None:
        print(f"no {cfg.FILE} here or above; run `mush init`", file=sys.stderr)
        return 1
    words = list(args.args)
    if len(words) == 3 and words[0] == "set":
        try:
            text = Path(words[2]).read_text(encoding="utf-8")
        except OSError as error:
            print(f"cannot read {words[2]}: {error}", file=sys.stderr)
            return 1
        status, body = activity.set_goals(config.root, words[1], text)
        if not body["ok"]:
            print("; ".join(e["message"] for e in body["errors"]), file=sys.stderr)
            return 1
        print(f"the test goals of {words[1]} are now version {body['goals']['version']}")
        return 0
    if len(words) != 1:
        print("usage: mush goals <run> | mush goals set <run> <goals.toml>", file=sys.stderr)
        return 1
    folder = activity.run_folder(config.root, words[0])
    state = activity.run_store.read_state(folder) if folder else None
    view = activity.goals_view(folder, state or {}) if folder else None
    if view is None:
        print(f"run {words[0]} has no test goals", file=sys.stderr)
        return 1
    print(view["text"].rstrip())
    last = (view["checks"] or [None])[-1]
    if last:
        print(f"\nlast check (version {last.get('version')}): " + ("all met" if last["ok"] else "not met"))
        for r in last["results"]:
            print(f"  {r['status']:<8} {r['id']}: {r['text']}")
    return 0


def tasks_command(config: cfg.Config, args: argparse.Namespace) -> int:
    from mush import tasks

    if config.root is None:
        print(f"no {cfg.FILE} here or above; run `mush init`", file=sys.stderr)
        return 1
    space = workspace.Workspace(config.root, config)
    action, rest = (args.args[0], args.args[1:]) if args.args else ("list", [])
    try:
        if action == "list" and not rest:
            found = tasks.load_all(space)
            print(tasks.as_json([t for t in found if args.all or t.status in tasks.LIVE]) if args.json
                  else "\n".join(tasks.lines(found, args.all)))
            return 0
        if action == "show" and len(rest) == 1:
            task = tasks.get(space, rest[0])
            print(tasks.as_json([task]) if args.json else "\n".join(tasks.show(task)))
            return 0
        if action == "new" and rest:
            task = tasks.new(space, " ".join(rest), "chat")
            print(f"{task.id}: {task.title}")
            return 0
        if action == "goal" and rest:
            task = tasks.set_goal(space, rest[0], " ".join(rest[1:])) if rest[1:] else tasks.get(space, rest[0])
            print(f"{task.id}: {task.goal or 'no goal yet'}")
            return 0
        if action == "hold" and rest:
            task = tasks.set_status(space, rest[0], "hold", why=" ".join(rest[1:]))
            print(f"{task.id}: on hold since {task.held}" + (f", waits for: {task.hold}" if task.hold else "") + f"; `mush tasks open {task.id}` goes on")
            return 0
        if action in ("close", "drop", "open") and rest:
            status = {"close": "done", "drop": "dropped", "open": "open"}[action]
            task = tasks.set_status(space, rest[0], status, " ".join(rest[1:]) or None)
            print(f"{task.id}: {task.status}")
            return 0
        if action == "summarize":
            from mush import tasksummary
            ids = rest or tasksummary.without(space)
            if not rest and not args.all:
                print(f"{len(ids)} closed task(s) have no summary: {', '.join(ids) or 'none'}\n"
                      "`mush tasks summarize --all` writes them, one small model call for each")
                return 0
            from mush.flows import real_runtime
            call, failed = real_runtime(space, say=lambda text: None).call, 0
            for task_id in ids:
                try:
                    made = tasksummary.write(space, task_id, call)
                    print(f"{task_id}: {made['summary']}\n  {len(made['lessons'])} lesson(s), {len(made['problems'])} problem(s) wait for your yes")
                except ValueError as error:
                    failed += 1
                    print(f"{task_id}: {error}", file=sys.stderr)
            return 1 if failed else 0
        if action == "log" and len(rest) == 1:
            from mush import tasklog
            tasks.get(space, rest[0])
            print(json.dumps(tasklog.read(space, rest[0]), indent=2) if args.json
                  else "\n".join(tasklog.lines_for(space, rest[0])))
            return 0
        if action == "source" and len(rest) == 1:
            from mush import apps, inbox
            tasks.get(space, rest[0])
            try:
                print(inbox.source_text(space, rest[0]))
            except (apps.AppError, inbox.InboxError) as error:
                print(error, file=sys.stderr)
                return 1
            return 0
        if action == "move" and len(rest) == 2:
            task = tasks.move_run(space, rest[0], rest[1])
            print(f"run {rest[0]} is now in {task.id}")
            return 0
        if action == "rename" and rest:
            print(f"{rest[0]}: {tasks.rename(space, rest[0], ' '.join(rest[1:]))}")
            return 0
        if action == "migrate" and not rest:
            dry = getattr(args, "dry_run", False)
            made = tasks.migrate(space, dry)
            for task_id, title, ids in made:
                print(f"{task_id}  {title[:70]}  ({len(ids)} run(s))")
            print(f"{'would make' if dry else 'made'} {len(made)} task(s) in {tasks.folder(space)}")
            if not dry:
                from mush import tasklog
                print(f"wrote the task log lines of {tasklog.rebuild(space)} ended run(s)")
            return 0
        if action == "share" and len(rest) == 1 and rest[0] in ("on", "off"):
            moved, where = tasks.set_share(space, rest[0] == "on")
            print(f"[tasks] share = {'true' if rest[0] == 'on' else 'false'}; moved {moved} task file(s) to {where}")
            return 0
    except (tasks.TaskError, KeyError) as error:
        print(str(error).strip("'\""), file=sys.stderr)
        return 1
    print("usage: mush tasks [show <id> | log <id> | source <id> | new <title> | goal <id> [text] | close <id> [summary] | hold <id> [what it waits for] | summarize [<id>... | --all] | drop <id> | open <id> | "
          "move <run> <id> | rename <id or run> [name] | migrate | share on|off] [--all] [--json]", file=sys.stderr)
    return 1


def calibrate_command(config: cfg.Config, args: argparse.Namespace) -> int:
    from mush import calibrate, detect

    if config.root is None:
        print(f"no {cfg.FILE} here or above; run `mush init`", file=sys.stderr)
        return 1
    space = workspace.Workspace(config.root, config)
    action, rest = (args.args[0], args.args[1:]) if args.args else ("run", [])
    try:
        if action == "run" and not rest:
            call = None if args.script else calibrate.real_call(space)
            if call is None and not args.script:
                print("no model for the calibrate step; proposals come from the findings only", file=sys.stderr)
            new, report = calibrate.run(space, call)
            print(f"{len(new)} new proposal(s); report {report}")
            print("\n".join(calibrate.lines(space)))
            return 0
        if action == "list" and not rest:
            print(json.dumps(calibrate.state(space), indent=2, ensure_ascii=False) if args.json
                  else "\n".join(calibrate.lines(space)))
            return 0
        if action == "findings" and not rest:
            found = detect.findings(space)
            print(detect.as_json(found) if args.json else "\n".join(detect.lines(found)))
            return 0
        if action in ("yes", "no") and rest:
            record = calibrate.decide(space, rest[0], action == "yes", " ".join(rest[1:]), args.means)
            where = {"applied": "applied", "upstream": "written for a mush PR: " + str((record.get("undo") or {}).get("path")),
                     "noted": "noted (no edit: do it by hand)", "rejected": "rejected"}[record["status"]]
            print(f"[{record['id']}] {where}" + (f"; number before: {record.get('before')}" if record.get("before") is not None else ""))
            return 0
        if action == "undo" and len(rest) == 1:
            calibrate.undo(space, rest[0])
            print(f"[{rest[0]}] undone")
            return 0
    except calibrate.CalibrationError as error:
        print(error, file=sys.stderr)
        return 1
    print("usage: mush calibrate [--script] | list | findings | yes <id> [--means X] | no <id> [why] | undo <id>",
          file=sys.stderr)
    return 1


def debts_command(config: cfg.Config, args: argparse.Namespace) -> int:
    from mush import debts, notes, tasks

    if config.root is None:
        print(f"no {cfg.FILE} here or above; run `mush init`", file=sys.stderr)
        return 1
    space = workspace.Workspace(config.root, config)
    kind = args.verb
    action, rest = (args.args[0], args.args[1:]) if args.args else ("list", [])
    try:
        if action == "list" and not rest:
            print("\n".join(debts.lines(debts.all_items(space, kind, open_only=not args.all))))
            return 0
        if action == "add" and len(rest) >= 2:
            item = debts.Item(" ".join(rest[1:]), args.files, args.fix_when if kind == "debt" else "")
            item_id = debts.add(space, kind, item, rest[0], "person", args.area or "",
                                f"Added by the person. Fix when: {args.fix_when}" if args.fix_when else "Added by the person.")
            print(f"{item_id}: {item.summary}; commit {notes.folder_name(space.root)}/")
            return 0
        if action == "show" and len(rest) == 1:
            note = debts.load(space, rest[0])
            print((space.root / note.path).read_text(encoding="utf-8").rstrip())
            return 0
        if action in ("fixed", "drop") and rest:
            how = "fixed" if action == "fixed" else "dropped"
            by = rest[1] if how == "fixed" and len(rest) > 1 and tasks.is_id(rest[1]) else ""
            reason = " ".join(rest[2:] if by else rest[1:])
            debts.close(space, rest[0], how, by, reason)
            print(f"{rest[0]}: {how}" + (f" by {by}" if by else ""))
            return 0
        if action == "fix" and rest:
            from mush import fixnow
            if any(debts.kind_of(i) != kind for i in rest):
                raise debts.DebtError(f"mush {kind} fix takes the ids of {kind}s")
            if getattr(args, "dry_run", False):
                print("\n".join(fixnow.describe(space, rest)))
                return 0
            try:
                run = fixnow.start(flows.real_runtime(space), rest)
            except (flows.FlowError, workspace.WorkspaceError) as error:
                print(error, file=sys.stderr)
                return 1
            print(f"run {run.id}: {run.data['status']}" + (f" ({run.data['reason']})" if run.data.get("reason") else ""))
            return 0 if run.data["status"] == "done" else 3 if run.data["status"] == "waiting" else 1
        if kind == "issue" and action == "debt" and len(rest) >= 1:
            new = debts.to_debt(space, rest[0], args.fix_when, " ".join(rest[1:]))
            print(f"{rest[0]} is now the debt {new}")
            return 0
        if kind == "debt" and action == "migrate" and not rest:
            dry = getattr(args, "dry_run", False)
            moved = debts.migrate(space, dry)
            for old, new in moved:
                print(f"{old} -> {new}")
            print(f"{'would move' if dry else 'moved'} {len(moved)} debt note(s)")
            return 0
    except (debts.DebtError, tasks.TaskError) as error:
        print(error, file=sys.stderr)
        return 1
    extra = " | debt <id> [why] [--fix-when X]" if kind == "issue" else " | migrate"
    print(f"usage: mush {kind} [add <task> <text> | show <id> | fix <id>... | fixed <id> [task] | drop <id> [why]{extra}] [--all]",
          file=sys.stderr)
    return 1


def napkin_command(config: cfg.Config, args: argparse.Namespace) -> int:
    from mush import napkin

    if config.root is None:
        print(f"no {cfg.FILE} here or above; run `mush init`", file=sys.stderr)
        return 1
    space = workspace.Workspace(config.root, config)
    action, rest = (args.args[0], args.args[1:]) if args.args else ("list", [])
    where = napkin.location(space).relative_to(space.root).as_posix()
    if action == "add" and rest:
        for lesson in napkin.add(space, [" ".join(rest)], "the person"):
            print(napkin.suggestion(lesson))
        print(f"added to {where}; commit it")
        return 0
    if action == "drop" and len(rest) == 1:
        if not napkin.drop(space, rest[0].strip("[]")):
            print(f"no lesson [{rest[0].strip('[]')}] in {where}", file=sys.stderr)
            return 1
        print(f"dropped [{rest[0].strip('[]')}]; commit {where}")
        return 0
    if action != "list":
        print("usage: mush napkin [add <lesson> | drop <id>]", file=sys.stderr)
        return 1
    lessons = napkin.load(space)
    for lesson in sorted(lessons, key=lambda x: (x.seen, x.last), reverse=True):
        print(f"[{lesson.id}] seen {lesson.seen}, last {lesson.last}: {lesson.text}")
    if not lessons:
        print(f"no lessons yet ({where})")
    return 0


def notes_command(config: cfg.Config, args: argparse.Namespace) -> int:
    if config.root is None:
        print(f"no {cfg.FILE} here or above; run `mush init`", file=sys.stderr)
        return 1
    space = workspace.Workspace(config.root, config)
    the_team = team.Team(config.data)
    all_notes = notes.load(space)
    errors = notes.validate(space, all_notes)
    if args.verb == "note":
        return note_command(space, config, args)
    if args.verb == "notes":
        area = args.args[0] if args.args else None
        if area is not None and area.endswith(".md"):  # one note and its links (plan note-links N4)
            shown = notes.show(all_notes, area)
            if shown is None:
                print(f"no note '{area}'; `mush notes` lists them", file=sys.stderr)
                return 1
            print("\n".join(shown))
        elif area is not None and area not in the_team.areas:
            print(f"unknown area '{area}'; areas: {', '.join(sorted(the_team.areas)) or '(none)'}", file=sys.stderr)
            return 1
        else:
            for line in notes.index(the_team, all_notes, area):
                print(line)
        for warning in [*notes.warnings_for(space, all_notes), *notes.evidence_changed(space, all_notes)]:
            print(f"warning: {warning}", file=sys.stderr)
        for error in errors:
            print(f"error: {error}", file=sys.stderr)
        return 1 if errors else 0
    if errors:  # sync never spreads rules from broken notes
        for error in errors:
            print(f"error: {error}", file=sys.stderr)
        return 1
    result = notes.sync(space, the_team, all_notes, dry_run=args.dry_run)
    for warning in result.warnings:
        print(f"warning: {warning}", file=sys.stderr)
    for error in result.errors:
        print(f"error: {error}", file=sys.stderr)
    for path in result.written:
        print(f"{'would write' if args.dry_run else 'wrote'} {path}")
    if not result.errors and not result.written:
        print("rules are up to date")
    return 1 if result.errors else 0


def init_sync(folder: Path, dry_run: bool) -> int:
    """After init: write the guide to the mush verbs and the rules (`mush sync`), so the first agent session in the
    workspace already finds mush. A dry run only says so; broken notes keep the files as they are."""
    if dry_run:
        print("would write the guide to the mush verbs and the rules into AGENTS.md, and the mush skill (`mush sync`)")
        return 0
    config = load_config(folder)
    if config.root is None:
        return 0
    space = workspace.Workspace(config.root, config)
    all_notes = notes.load(space)
    errors = notes.validate(space, all_notes)
    if errors:
        print("not synced: the notes have errors; fix them and run `mush sync`", file=sys.stderr)
        return 0
    result = notes.sync(space, team.Team(config.data), all_notes)
    for warning in result.warnings:
        print(f"warning: {warning}", file=sys.stderr)
    for error in result.errors:
        print(f"error: {error}", file=sys.stderr)
    for path in result.written:
        print(f"wrote {path}")
    return 1 if result.errors else 0


def remind_sessions(config: cfg.Config) -> None:
    """With the sessions plugin on: one line on stderr when agent sessions wait to be digested."""
    from mush import plugins

    if "sessions" not in plugins.enabled(config):
        return
    from mush.plugins import sessions

    try:
        line = sessions.reminder(workspace.Workspace(config.root, config))
    except (OSError, ValueError):  # a reminder never stops a verb
        return
    if line:
        print(line, file=sys.stderr)


def health_command(words: list[str]) -> int:
    from mush import health

    if words[:1] == ["clear"]:
        key = " ".join(words[1:]) or None
        cleared = health.clear(key)
        if key and not cleared:
            print(f"no mark for '{key}'; `mush health` lists them", file=sys.stderr)
            return 1
        print("\n".join(f"cleared {k}" for k in cleared) or "nothing to clear")
        return 0
    if words:
        print("usage: mush health [clear [subscription]]", file=sys.stderr)
        return 2
    marks = {k: m for k, m in health.load().items() if health.down(k)}
    if not marks:
        print("every subscription is up")
    for key, mark in sorted(marks.items()):
        print(f"{key}: down until {mark['until'].replace('T', ' ')} ({mark['class']}): {mark['why']}")
    return 0


def usage_command(words: list[str]) -> int:
    from mush import records, usage

    if not words:
        print("\n".join(usage.lines()))
        return 0
    if words[0] != "models" or len(words) > 2 or (len(words) == 2 and not words[1].isdigit()):
        print("usage: mush usage [models [days]]", file=sys.stderr)
        return 2
    try:
        space = workspace.load(Path.cwd())
    except (workspace.WorkspaceError, cfg.ConfigError) as error:
        print(error, file=sys.stderr)
        return 1
    print("\n".join(records.lines(space, int(words[1]) if len(words) == 2 else records.DAYS)))
    return 0


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8")  # plan D5: never the locale encoding
    # Read names before parsing; normal validation below still owns config errors and old-format guidance.
    try:
        path = cfg.find(Path.cwd())
        configured = tomllib.loads(path.read_text(encoding='utf-8-sig')).get('flows', {}) if path else {}
        names = tuple(name for name, value in configured.items() if isinstance(value, dict) and 'nodes' in value)
    except (OSError, ValueError, AttributeError):
        names = ()
    names = names + tuple(n for n in cfg.builtin_flows() if n not in FLOW_VERBS and n not in names)  # built-ins added in dev mode
    args = parser(names).parse_args(argv)
    if args.verb == "ui":
        from mush.ui.server import run
        path = cfg.find(Path.cwd())
        if path is None:
            print(f"no {cfg.FILE} here or above; run `mush init`", file=sys.stderr)
            return 1
        if args.args:
            print("mush ui edits the workspace mush.toml; it takes no path", file=sys.stderr)
            return 2
        return run(path, args.port, args.dev, dry_run=args.dry_run)
    if args.verb == "health":  # ~/.mush/health.json is per user, not per workspace
        return health_command(args.args)
    if args.verb == "usage":  # ~/.mush/usage.json is per user, like health
        return usage_command(args.args)
    if args.verb == "key":  # the password store is per user, not per workspace
        from mush.keys import command as key_command
        return key_command(args.args)
    if args.verb == "connections":  # per user too
        from mush import connections
        try:
            print("\n".join(connections.show()))
        except connections.ConnectionsError as error:
            print(error, file=sys.stderr)
            return 1
        return 0
    if args.verb == "migrate":  # an old file does not load: migrate reads the text itself
        from mush import migrate

        path = cfg.find(Path.cwd())
        if path is None:
            print(f"no {cfg.FILE} here or above; run `mush init`", file=sys.stderr)
            return 1
        return migrate.run(path, args.dry_run, args.stop_runs, args.yes, clean_confirm())
    if args.verb == "init":  # init works on this folder, not on a mush.toml found above it
        try:
            actions = workspace.init(Path.cwd(), args.args, dry_run=args.dry_run)
        except (workspace.WorkspaceError, cfg.ConfigError) as error:
            print(error, file=sys.stderr)
            return 1
        for action in actions:
            print(f"{'would ' if args.dry_run else ''}{action}")
        return init_sync(Path.cwd(), args.dry_run)
    try:
        config = load_config(Path.cwd())
    except cfg.ConfigError as error:
        print(error, file=sys.stderr)
        return 1

    if args.verb == "doctor":
        if config.path is None:
            print(f"no {cfg.FILE} here or above; run `mush init`")
        else:
            print(f"config: {config.path} (valid)")
        results = doctor.checks(config)
        for check in results:
            print(f"{'ok  ' if check.ok else 'FAIL'} {check.name}: {check.detail}")
        return 0 if all(check.ok for check in results) else 1

    if args.verb == "clean":
        return clean_command(config, args)
    if args.verb == "storage":
        return storage_command(config, args)
    if args.verb == "memory":
        return memory_command(config, args)
    if args.verb == "know":
        return know_command(config, args)
    if args.verb == "eval":
        return eval_command(config, args)
    if config.root is not None and args.verb not in ("doctor", "sessions"):
        remind_sessions(config)
    code = run_verb(config, args)
    if not args.dry_run:
        clean_after(config)
        if config.root is not None and args.verb in ("do", "build", "plan", "fix", "pr", "babysit", "run", "poll"):
            from mush import keep
            keep.start_auto(workspace.Workspace(config.root, config))   # compare what changed with what mush knows
    return code


def read_chat(value: str | None) -> str | None:
    if not value:
        return None
    return sys.stdin.read() if value == "-" else Path(value).read_text(encoding="utf-8", errors="replace")


def human(n: int) -> str:
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return f"{n:.0f} {unit}" if unit == "B" else f"{n:.1f} {unit}"
        n /= 1024
    return str(n)


def know_command(config: cfg.Config, args: argparse.Namespace) -> int:
    """`mush know "<question>"`: the same knowledge a run gets, for a person or an agent in a terminal."""
    from contextlib import closing

    from mush import dictionary, graph, know
    question = " ".join(args.args).strip()
    if config.root is None or not question and not args.file:
        print("mush know needs a workspace (a folder with mush.toml)" if config.root is None else
              'usage: mush know "<question or task>" [--job plan|write|debug|review|pr] [--file <repo>/<path>]', file=sys.stderr)
        return 1 if config.root is None else 2
    space = workspace.Workspace(config.root, config)
    areas = set(args.area)
    with closing(graph.refresh(space, lambda text: print(f"… {text}", file=sys.stderr))) as db:
        query = dictionary.expand(dictionary.load(space.root), question, areas or None)
        text, hits = know.pack(db, query, job=args.job, budget=args.budget, areas=areas, files=args.file, old=args.old)
    if args.json:
        print(json.dumps([{"id": h.id, "kind": h.kind, "title": h.title, "text": h.text, "state": h.state, "check": h.why_state,
                           "date": h.date, "where": h.where, "why": h.why[:2]} for h in hits], ensure_ascii=False, indent=1))
    else:
        print(text or "mush knows nothing about this.")
    return 0


def memory_command(config: cfg.Config, args: argparse.Namespace) -> int:
    """`mush memory eval [file]`: recall and prompt size of the memory on a question set."""
    from mush import memory_eval
    if config.root is None:
        print("mush memory needs a workspace (a folder with mush.toml)", file=sys.stderr)
        return 1
    what = args.args[0] if args.args else ""
    space = workspace.Workspace(config.root, config)
    if what == "migrate":
        from mush import memory_files
        dry = bool(getattr(args, "dry_run", False))
        result = memory_files.migrate(space, dry_run=dry)
        for line in result.errors:
            print(f"error: {line}", file=sys.stderr)
        for line in result.done:
            print(("would " if dry else "") + line)
        for line in result.lost:
            print(f"LOST: {line}", file=sys.stderr)
        if not result.errors and not result.lost and not dry:
            print("No fact and no lesson lost. Run `mush sync`, then commit the memory/ folder.")
        return 1 if result.errors or result.lost else 0
    if what == "lint":
        return memory_lint_command(config, space, args)
    if what == "update":
        return memory_update_command(config, space)
    if what == "index":
        from mush import memory_files
        path = memory_files.write_index(space)
        print(f"wrote {path.relative_to(config.root).as_posix()}" if path else
              "no memory/ folder: run `mush memory migrate` first")
        return 0 if path else 1
    if what != "eval":
        print("usage: mush memory update | eval [questions.jsonl] | migrate [--dry-run] | index | lint [--last] [--script]",
              file=sys.stderr)
        return 2
    path = Path(args.args[1]) if len(args.args) > 1 else config.root / memory_eval.DEFAULT_FILE
    if not path.is_file():
        print(f"no question set at {path}; one JSON line per question: "
              '{"q": "...", "areas": ["..."], "expect": ["notes/<name>.md"]}', file=sys.stderr)
        return 1
    try:
        questions = memory_eval.load_questions(path)
    except ValueError as e:
        print(str(e), file=sys.stderr)
        return 1
    result = memory_eval.run(space, questions)
    for line in memory_eval.report(result):
        print(line)
    print(f"Saved: {memory_eval.save(space, result).relative_to(config.root).as_posix()}")
    return 0


def memory_update_command(config: cfg.Config, space: workspace.Workspace) -> int:
    """`mush memory update`: save new, changed and outdated knowledge. The person answers only what is risky or contradicts, on the Knowledge page."""
    from mush import inbox, keep
    from mush.flows import real_runtime
    say = lambda text: print(f"… {text}", file=sys.stderr)   # noqa: E731
    try:
        done = keep.look(space, real_runtime(space, say=say).call, say)
    except (keep.KeepError, inbox.InboxError, OSError) as error:
        print(f"not done: {error}", file=sys.stderr)
        return 1
    waiting = sum(not keep.ready(p) or keep.mode(space.config.data) != "auto" for p in keep.open_proposals(space))
    print(f"{done['changes']} change(s) read, {done['saved']} update(s) saved; {waiting} wait for your answer on the Knowledge page"
          + (f"; {done['failed']} part(s) failed" if done["failed"] else ""))
    return 0


def eval_command(config: cfg.Config, args: argparse.Namespace) -> int:
    """`mush eval flows`: the flow eval on real tasks of this hub (plans/flows.md)."""
    from mush import flow_eval

    if args.args[:1] != ["flows"]:
        print("usage: mush eval flows [--flow do] [--only ID] [--set FILE] [--label WORD]", file=sys.stderr)
        return 2
    if config.root is None:
        print(f"no {cfg.FILE} here or above; run `mush init`", file=sys.stderr)
        return 1
    path = Path(args.eval_set) if args.eval_set else config.root / flow_eval.FILE
    try:
        tasks = flow_eval.load(path)
    except (OSError, ValueError) as error:
        print(error, file=sys.stderr)
        return 1
    tasks = [t for t in tasks if t.split == args.split]
    if args.only:
        tasks = [t for t in tasks if t.id in args.only]
    if not tasks:
        print("no task to run", file=sys.stderr)
        return 1
    flow_names = args.flow or ["do"]
    import math
    import re
    if args.trials < 1 or not re.fullmatch(r"[\w.-]*", args.label) or any(
            x is not None and (x < 0 or not math.isfinite(x)) for x in (args.estimate_usd, args.budget_usd)):
        print("invalid trial count, label or cost", file=sys.stderr)
        return 2
    count = sum(flow != flow_eval.REFERENCE for _, flow, _, _ in flow_eval.trials(tasks, flow_names, args.trials))
    estimate = (count * args.estimate_usd if args.estimate_usd is not None else None) if count else 0
    print(f"{count} planned model-backed trials, estimated USD " +
          (f"{estimate:.2f}" if estimate is not None else "unknown (set --estimate-usd)"))
    if args.budget_usd is not None and (estimate is None or estimate > args.budget_usd):
        print("missing estimate or planned spend exceeds --budget-usd", file=sys.stderr)
        return 2
    if count and estimate is None and not args.dry_run:
        print("set --estimate-usd before launching model trials (0 for a free model)", file=sys.stderr)
        return 2
    if args.dry_run:
        for task in tasks:
            print(f"{task.id} {task.kind} {task.repo} {task.base[:12]}: {task.text[:80]}")
        print(f"flows: {', '.join(flow_names)}")
        return 0
    out = config.root / flow_eval.FOLDER / "work"
    results = flow_eval.run_set(config.root, tasks, flow_names, out,
                                sink=flow_eval.partial(config.root, args.label), repeats=args.trials, estimate_usd=args.estimate_usd)
    for row in flow_eval.table(results):
        print(row)
    print(f"Saved: {flow_eval.save(config.root, results, args.label).relative_to(config.root).as_posix()}")
    return 0


def memory_lint_command(config: cfg.Config, space, args: argparse.Namespace) -> int:
    """`mush memory lint`: the script check and the agent review of the memory (mush/memorylint.py). On demand only
    when more than [memory] lint_min work runs ended since the last lint; `--auto` (a run started it) skips that."""
    from mush import memorylint
    from mush.agents import Access, Request
    from mush.flows import system
    if getattr(args, "last", False):
        state, text = memorylint.latest(config.root)
        print(text or f"no lint yet ({memorylint.runs_since(space)} work run(s) ended)")
        return 0
    if not getattr(args, "auto", False):
        ok, why = memorylint.can_start(space)
        if not ok:
            print(f"not now: {why}", file=sys.stderr)
            return 1
    agent = None if getattr(args, "script", False) else system.model(config, "memory-lint", "helper", "judge")
    if getattr(args, "dry_run", False):
        print(f"would run the script check{f' and ask {agent} to review' if agent else ''}; nothing is written")
        return 0
    call = None
    if agent:
        runtime = flows.real_runtime(space, say=lambda s: print(s, file=sys.stderr))

        def call(prompt: str) -> str:
            reply = runtime.call(agent, Request(prompt, None, Access.TEXT, timeout=config.limits("memory-lint")[0],
                                                style=system.style(config, "memory-lint")))
            if not reply.ok:
                raise ValueError(reply.error[:300])
            return reply.text
    report, findings, text = memorylint.run(space, call)
    for finding in findings:
        print(f"- {finding}")
    if text:
        print("\n" + text)
    print(f"{len(findings)} script finding(s). Report: {report.relative_to(config.root).as_posix()}")
    return 0


def storage_command(config: cfg.Config, args: argparse.Namespace) -> int:
    """`mush storage`: each stored item, its size and its rules; `clean` applies the rules; `find` searches the index."""
    from mush import storage, workspace as mush_workspace
    if config.root is None:
        print("mush storage needs a workspace (a folder with mush.toml)")
        return 1
    workspace = mush_workspace.Workspace(config.root, config)
    what = args.args[0] if args.args else "list"
    if what == "find":
        for line in storage.search(workspace, " ".join(args.args[1:])):
            print(json.dumps(line, ensure_ascii=False))
        return 0
    if what == "clean":
        actions = storage.plan(workspace)
        if not actions:
            print("Nothing to clean: everything is inside its rules.")
            return 0
        for a in actions:
            print(f"{a.what:8} {human(a.bytes):>9}  {a.path}  ({a.reason})")
        print(f"Frees {human(sum(a.bytes for a in actions))}.")
        if args.dry_run:
            return 0
        if not args.yes and not flows.terminal_confirm("Archive or delete these now?"):
            print("Nothing changed.")
            return 0
        done = storage.apply(workspace, actions)
        print(f"Done: {len(done['done'])} item(s), {human(done['freed'])} freed.")
        return 0
    report = storage.report(workspace)
    for item in report["items"]:
        rules = ", ".join(f"{k} = {v}" for k, v in item["rules_now"].items()) or "kept"
        print(f"{item['name']:28} {human(item['bytes']):>9}  {item['scope']:9} {rules}")
    print(f"Workspace total: {human(report['total'])}")
    return 0


def clean_command(config: cfg.Config, args: argparse.Namespace) -> int:
    """`mush clean`: show what the container engine keeps that no mush run uses, and remove it after a yes."""
    from mush.sandbox import SandboxError, clean, find_engine
    from mush.flows import runs as run_store
    from mush.workspace import Workspace

    if config.root is not None:  # Activity step logs of old runs ([clean] steps_days)
        table = config.data.get("clean", {}) if isinstance(config.data.get("clean"), dict) else {}
        days = table.get("steps_days", run_store.STEPS_DAYS)
        gone, freed = run_store.prune_steps(Workspace(config.root, config), days, dry_run=args.dry_run)
        print(f"step logs older than {days} days: {len(gone)} run(s), {freed / 1_048_576:.1f} MB"
              + (" (would be removed)" if args.dry_run and gone else " removed" if gone else ""))

    try:
        eng = find_engine(config.data.get("sandbox", {}).get("engine", "docker"))
    except SandboxError as error:
        print(error, file=sys.stderr)
        return 1
    return clean.offer(eng, config.data, clean_confirm(), print, forced=True, dry_run=args.dry_run, yes=args.yes)


def clean_confirm():
    """Ask on a terminal. Without one (an agent runs mush), never wait: the list is shown with a hint instead."""
    return flows.terminal_confirm if sys.stdin is not None and sys.stdin.isatty() else (lambda question: None)


def clean_after(config: cfg.Config) -> None:
    """After a verb that used the container engine: offer to clean what no run uses anymore ([clean] after_run).
    A failure here never changes the verb's result."""
    from mush.sandbox import SandboxError, clean
    from mush.sandbox.engine import USED

    for eng in list(USED):
        try:
            clean.offer(eng, config.data, clean_confirm(), print)
        except (SandboxError, OSError) as error:
            print(f"clean: {error}", file=sys.stderr)


def cards_command(config: cfg.Config, args: argparse.Namespace) -> int:
    from mush import apps, cards, inbox
    if config.root is None:
        print(f"no {cfg.FILE} here or above; run `mush init`", file=sys.stderr)
        return 1
    try:
        return cards.command(workspace.Workspace(config.root, config), [] if args.dry_run else args.args)
    except (cards.CardError, apps.AppError, inbox.InboxError) as error:
        print(error, file=sys.stderr)
        return 1


def inbox_command(config: cfg.Config, kind: str, dry_run: bool) -> int:
    """`mush run slack-inbox` (also trello-inbox, notion-inbox), and `mush poll ...` for a timer: one check, reads only."""
    from mush import apps, inbox, keep
    from mush.sandbox import SandboxError
    space = workspace.Workspace(config.root, config)
    try:
        if dry_run:
            names = [p for n, s in inbox.sources_of(space, kind).items() for p in inbox.places_of(kind, n, s)]
            print(f"would read {', '.join(names) or 'nothing'}; code reads it, a model writes the summaries; no writes to {inbox.APPS[kind].title}")
            return 0
        call, before = flows.real_runtime(space).call, {x["id"]: x["latest"] for x in inbox.load(space, kind)["items"]}
        result = inbox.run(space, kind, call)
        keep.after_inbox(space, kind, before, call, lambda text: print(text, file=sys.stderr))
    except (inbox.InboxError, SandboxError, apps.AppError) as error:
        print(error, file=sys.stderr)
        return 1
    for error in result["errors"]:
        print(error, file=sys.stderr)
    left = result["counts"]
    print(f"{result['new']} new and {result['updated']} updated topic(s). In the inbox: {left['me']} for you, "
          f"{left['team']} for your team, {left['other']} other. Open the Inbox page of `mush ui`.")
    return 1 if result["errors"] else 0


def run_verb(config: cfg.Config, args: argparse.Namespace) -> int:
    if args.verb in ('run', 'poll') and config.root is not None and args.args:
        from mush.inbox import FLOWS
        hook = (config.data.get("hooks") or {}).get(args.args[0])
        kind = FLOWS.get(str(hook.get("flow") if isinstance(hook, dict) else args.args[0]))
        if kind:
            if isinstance(hook, dict) and hook.get("off"):
                print(f"the routine '{args.args[0]}' is off", file=sys.stderr)
                return 1
            return inbox_command(config, kind, bool(getattr(args, "dry_run", False)))
    if args.verb == 'poll':
        from mush.flows.poll import poll

        if config.root is None or len(args.args) != 1:
            print('mush poll needs a workspace and one flow name', file=sys.stderr)
            return 1
        try:
            results = poll(flows.real_runtime(workspace.Workspace(config.root, config)), args.args[0],
                           dry_run=args.dry_run)
            return 0 if all(r.data['status'] == 'done' for r in results) else 1
        except (flows.FlowError, workspace.WorkspaceError) as error:
            print(error, file=sys.stderr)
            return 1
    if args.verb == 'run':
        from mush.flows.poll import routine

        if config.root is None or not args.args:
            print('mush run needs a workspace and a routine name: mush run <flow> ["<input>"]', file=sys.stderr)
            return 1
        try:
            run = routine(flows.real_runtime(workspace.Workspace(config.root, config)), args.args[0],
                          'routine.manual', " ".join(args.args[1:]))
        except (flows.FlowError, workspace.WorkspaceError) as error:
            print(error, file=sys.stderr)
            return 1
        print(f"run {run.id}: {run.data['status']}" + (f" ({run.data['reason']})" if run.data.get("reason") else ""))
        return 0 if run.data["status"] == "done" else 3 if run.data["status"] == "waiting" else 1
    if args.verb == "team":
        return team_command(config, args)
    if args.verb in ("check", "lock"):
        return gates_command(config, args)
    if args.verb in ("notes", "sync", "note"):
        return notes_command(config, args)
    if args.verb == "review" and args.threads:
        return plugin_command(config, "threads", args)
    if args.verb == "review":
        return review_command(config, args)
    if args.verb not in VERBS and (args.verb in config.data.get('flows', {}) or args.verb in cfg.builtin_flows()) \
            and hasattr(args, 'resume'):
        return flow_command(config, args)
    if args.verb not in VERBS:
        return plugin_command(config, args.verb, args)
    if args.verb in ("plan", "build", "fix", "do"):
        return flow_command(config, args)
    if args.verb == "babysit":
        return babysit_command(config, args)
    if args.verb == "pr":
        return pr_command(config, args)
    if args.verb == "next":
        return next_command(config, args)
    if args.verb == "status":
        return status_command(config, args)
    if args.verb == "napkin":
        return napkin_command(config, args)
    if args.verb == "tasks":
        return tasks_command(config, args)
    if args.verb == "cards":
        return cards_command(config, args)
    if args.verb in ("debt", "issue"):
        return debts_command(config, args)
    if args.verb == "calibrate":
        return calibrate_command(config, args)
    if args.verb == "features":
        return features_command(config, args)
    if args.verb == "goals":
        return goals_command(config, args)
    if args.verb == "skills":
        return skills_command(config, args)

    print(f"mush {args.verb}: not built yet ({VERBS[args.verb][1]})", file=sys.stderr)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
