"""`mush stats`: per agent, over every run in `.mush/runs/`: calls, failures, judged entries, wins, writes that
passed the gate, and tokens. A win is a proposal the judge picked (`VERDICT: PICK`); a hybrid is no one's win."""

from __future__ import annotations

import argparse
import json
import re

from mush.flows import runs
from mush.plugins import Context, Plugin
from mush.workspace import Workspace

FIELDS = ("calls", "failed", "judged", "wins", "writes", "green", "input", "cached", "output", "seconds")


def collect(workspace: Workspace, flow: str | None = None) -> dict[str, dict[str, float]]:
    table: dict[str, dict[str, float]] = {}

    def row(agent: str) -> dict[str, float]:
        return table.setdefault(agent, dict.fromkeys(FIELDS, 0))

    for run in runs.all_runs(workspace):
        if flow and run.data.get("flow") != flow:
            continue
        for call in run.data.get("calls", []):
            r = row(call["agent"])
            r["calls"] += 1
            r["failed"] += 0 if call.get("ok") else 1
            r["seconds"] += call.get("seconds") or 0
            r["writes"] += call.get("role") in ("write", "test-first")
            for key in ("input", "cached", "output"):
                r[key] += (call.get("tokens") or {}).get(key, 0)
        results = ([s.get('result', {}) for s in sorted(run.data['nodes'].values(), key=lambda s: s.get('seq', 0))
                    if s.get('status') == 'done'] if 'nodes' in run.data else
                   [v for _, v in sorted(run.data.get('results', {}).items(), key=lambda kv: int(kv[0]))])
        replies = {r['id']: r for result in results for r in result.get('replies', [])}
        for result in results:
            if "labels" in result and re.match(r"VERDICT: (PICK|HYBRID|REJECT)", str(result.get("head", ""))):
                # a judge that picks among proposals: every reply it judged was an entry (a review judge picks none)
                asked = [replies[i] for i in result.get('labels', {}).values() if i in replies]
                for reply in asked:
                    row(reply["agent"])["judged"] += 1
                if str(result.get("head", "")).startswith("VERDICT: PICK") and result.get("pick"):
                    row(result["pick"])["wins"] += 1
            if result.get("writer") and "diff" in result:  # a write step that passed its gate
                row(result["writer"])["green"] += 1
    return table


JOB_FIELDS = ("calls", "confirmed", "input", "output", "seconds")


def jobs(workspace: Workspace, flow: str | None = None) -> dict[str, dict[str, float]]:
    """Per review job and agent (`check review-bar#break · a`): calls, findings the judge confirmed, tokens and time.
    Confirmed findings per 1,000 tokens show which job and model earn their cost."""
    table: dict[str, dict[str, float]] = {}
    for run in runs.all_runs(workspace):
        if flow and run.data.get("flow") != flow:
            continue
        confirmed: dict[str, int] = {}
        for loop in run.data.get("loops", {}).values():
            for round_ in loop.get("rounds", []):
                for invocation, n in (round_.get("confirmed") or {}).items():
                    confirmed[invocation] = confirmed.get(invocation, 0) + n
        for call in run.data.get("calls", []):
            if not call.get("job"):
                continue
            r = table.setdefault(f"{call['role']} {call['job']} · {call['agent']}", dict.fromkeys(JOB_FIELDS, 0))
            r["calls"] += 1
            r["confirmed"] += confirmed.get(call["id"], 0)
            r["seconds"] += call.get("seconds") or 0
            for key in ("input", "output"):
                r[key] += (call.get("tokens") or {}).get(key, 0)
    return table


def render_jobs(table: dict[str, dict[str, float]]) -> list[str]:
    if not table:
        return []
    lines = ["", f"{'job · agent':<34} {'calls':>5} {'confirmed':>9} {'per 1k tok':>10} {'time':>7}"]
    for name, r in sorted(table.items()):
        tokens = r["input"] + r["output"]
        rate = f"{1000 * r['confirmed'] / tokens:.2f}" if tokens else "-"
        lines.append(f"{name:<34} {int(r['calls']):>5} {int(r['confirmed']):>9} {rate:>10} {r['seconds']:>6.0f}s")
    lines.append("confirmed: review findings the judge kept; per 1k tok: confirmed findings per 1,000 tokens")
    return lines


def render(table: dict[str, dict[str, float]]) -> list[str]:
    if not table:
        return ["no agent calls yet"]
    head = f"{'agent':<12} {'calls':>5} {'failed':>6} {'wins':>9} {'green':>9} {'tokens in':>10} {'cached':>10} " \
           f"{'out':>8} {'time':>7}"
    lines = [head]
    for agent, r in sorted(table.items(), key=lambda kv: (-kv[1]["wins"], kv[0])):
        wins = f"{int(r['wins'])}/{int(r['judged'])}" if r["judged"] else "-"
        green = f"{int(r['green'])}/{int(r['writes'])}" if r["writes"] else "-"
        lines.append(f"{agent:<12} {int(r['calls']):>5} {int(r['failed']):>6} {wins:>9} {green:>9} "
                     f"{int(r['input']):>10} {int(r['cached']):>10} {int(r['output']):>8} {r['seconds']:>6.0f}s")
    lines.append("wins: picked by the judge / judged entries; green: writes that passed the gate / write calls")
    return lines


def arguments(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--flow", help="only runs of this flow (plan, build, fix, review, threads, learn)")
    parser.add_argument("--json", action="store_true", help="machine-readable")
    parser.add_argument("--jobs", action="store_true", help="with --json: per review job and agent instead")


def run(ctx: Context, args: argparse.Namespace) -> int:
    table = collect(ctx.workspace, args.flow)
    if args.json:
        print(json.dumps(jobs(ctx.workspace, args.flow) if args.jobs else table, indent=2))
    else:
        print("\n".join(render(table) + render_jobs(jobs(ctx.workspace, args.flow))))
    return 0


PLUGIN = Plugin("stats", "wins, gate passes and tokens per agent, over all runs", arguments, run)
