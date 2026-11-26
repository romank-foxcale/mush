"""The mush command line. Verbs that are not built yet say so and exit 2."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from mush import config as cfg
from mush import doctor, workspace

# verb -> (help, work package that builds it)
VERBS = {
    "init": ("create or adopt a workspace: empty folder, one repo, or a hub of repos (give their URLs)", "WP2"),
    "plan": ("risk audit by the team, then an agreed plan", "WP5"),
    "build": ("open a trail, run the build flow, gate the result", "WP5"),
    "fix": ("diagnose, add a failing test, fix, gate", "WP5"),
    "review": ("the team reviews a pull request; the judge verifies each finding", "WP11"),
    "check": ("run the gates; a pass stamps the tree", "WP6"),
    "team": ("show the areas, their leads and the hierarchy", "WP8"),
    "next": ("your next tasks, filtered by the areas you lead", "WP10"),
    "note": ("draft a note from what was learned; you confirm it", "WP9"),
    "notes": ("list the notes", "WP9"),
    "sync": ("write the active rules into AGENTS.md", "WP9"),
    "status": ("progress of a run", "WP5"),
}
FLOW_VERBS = {"plan", "build", "fix", "review"}


def parser() -> argparse.ArgumentParser:
    root = argparse.ArgumentParser(prog="mush", description="Run coding agents as one team.")
    root.add_argument("--dry-run", action="store_true", help="do everything except model calls and writes")
    verbs = root.add_subparsers(dest="verb", metavar="<verb>", required=True)
    verbs.add_parser("doctor", help="check the setup without any model call")
    for verb, (text, _) in VERBS.items():
        sub = verbs.add_parser(verb, help=text)
        sub.add_argument("args", nargs="*")
        if verb in FLOW_VERBS:
            mode = sub.add_mutually_exclusive_group()
            mode.add_argument("--council", action="store_true", help="run as a council for this run")
            mode.add_argument("--solo", action="store_true", help="run with one agent for this run")
            sub.add_argument("--agent", help="the agent for a solo run")
    return root


def load_config(start: Path) -> cfg.Config:
    path = cfg.find(start)
    return cfg.load(path) if path else cfg.Config(None)


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8")  # plan D5: never the locale encoding
    args = parser().parse_args(argv)
    if args.verb == "init":  # init works on this folder, not on a mush.toml found above it
        try:
            actions = workspace.init(Path.cwd(), args.args, dry_run=args.dry_run)
        except (workspace.WorkspaceError, cfg.ConfigError) as error:
            print(error, file=sys.stderr)
            return 1
        for action in actions:
            print(f"{'would ' if args.dry_run else ''}{action}")
        return 0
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

    print(f"mush {args.verb}: not built yet ({VERBS[args.verb][1]})", file=sys.stderr)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
