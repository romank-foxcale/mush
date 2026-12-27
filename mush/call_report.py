"""Read the local A1 manifests without printing arbitrary provider or workspace content."""

from __future__ import annotations

import argparse
import json
import re
from collections import Counter
from pathlib import Path

from mush.flows import runs
from mush.observe import MAX_BYTES

ID = re.compile(r"[a-f0-9]{24}")
KINDS = {"graph", "debt", "related", "rules", "lessons", "job", "task", "areas", "diff", "handoff",
         "reviews", "plan", "other"}


def number(value):
    return value if type(value) in (float, int) and 0 <= value < 10**17 else None


def report(folder: Path, run: Path | None = None) -> list[str]:
    expected = set()
    if run is not None:
        state = runs.read_state(run) or {}
        expected = {c["observation"] for c in state.get("calls", []) if isinstance(c, dict)
                    and isinstance(c.get("observation"), str)}
    totals, missing, sections = Counter(), Counter(), Counter()
    attempts = []
    for file in folder.glob("*.json"):
        try:
            if not ID.fullmatch(file.stem) or file.is_symlink():
                raise ValueError
            with file.open("rb") as source:
                raw = source.read(MAX_BYTES + 1)
            if len(raw) > MAX_BYTES:
                raise ValueError
            entry = json.loads(raw)
            if entry.get("schema") != 1 or entry["id"] != file.stem or entry["outcome"] not in ("ok", "failed", "pending"):
                raise ValueError
            plan = entry.get("plan") or {}
            rows = plan.get("sections", [])
            parts = [(row["kind"] if row["kind"] in KINDS else "other", number(row["bytes"])) for row in rows]
            usage = entry.get("usage") or {}
            counts = {k: number(usage.get(k)) for k in ("input", "cached", "output")}
        except (OSError, ValueError, KeyError, AttributeError, TypeError, RecursionError):
            missing["invalid"] += 1
            continue
        expected.discard(file.stem)
        totals[entry["outcome"]] += 1
        if entry.get("usage_incomplete"):
            missing["incomplete_usage"] += 1
        if plan.get("sections_omitted") or plan.get("sources_omitted") or entry.get("skills_omitted"):
            missing["truncated_lists"] += 1
        if not plan:
            missing["plan"] += 1
        for key, value in parts:
            sections[key] += value or 0
        for key in ("skill_bytes", "style_bytes", "request_bytes", "render_ms", "observer_before_dispatch_ms"):
            counts[key] = number(entry.get(key))
        for key, value in counts.items():
            if value is None:
                missing[key] += 1
            else:
                totals[key] += value
        parent = entry.get("previous_id")
        previous = parent[:8] if isinstance(parent, str) and ID.fullmatch(parent) else "-"
        provider = entry.get("provider")
        if provider not in ("claude", "codex", "cursor", "openai", "anthropic"):
            provider = "unknown"
        attempts.append((number(entry.get("started_ns")) or 0,
                         f"{file.stem[:8]}  attempt {number(entry.get('attempt')) or '?'}  previous {previous}  "
                         f"{provider}  {entry['outcome']}  {counts['request_bytes'] if counts['request_bytes'] is not None else '?'} bytes"))
    missing["files"] += len(expected)
    missing["interrupted_writes"] += sum(1 for _ in folder.glob("*.tmp"))
    lines = [f"Calls {len(attempts)}   OK {totals['ok']}   Failed {totals['failed']}   Pending {totals['pending']}"]
    if not attempts:
        lines.append("No valid A1 observations found. Enable MUSH_OBSERVE_CALLS=1 before launching Mush.")
    else:
        def shown(key):
            if missing[key] == len(attempts):
                return "unknown"
            return f"{totals[key]:.3f}" if key.endswith("_ms") else str(totals[key])
        lines += [f"Rendered bytes {shown('request_bytes')}   Skills {shown('skill_bytes')}   Style {shown('style_bytes')}",
                  "Section body bytes   " + ("   ".join(f"{k} {v}" for k, v in sorted(sections.items())) or "unknown"),
                  f"Reported tokens   Fresh {shown('input')}   Cached {shown('cached')}   Output {shown('output')}",
                  f"Final rendering {shown('render_ms')} ms   Observer before dispatch {shown('observer_before_dispatch_ms')} ms"]
    lines.append("Missing or unreadable   " + ("   ".join(f"{k} {v}" for k, v in sorted(missing.items()) if v) or "none"))
    lines.extend(line for _, line in sorted(attempts))
    return lines


def main():
    parser = argparse.ArgumentParser(description="Show local totals for an observed flow or standalone calls.")
    parser.add_argument("workspace", type=Path, nargs="?", default=Path.cwd(), help="workspace containing .mush")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--run", help="run folder name (default: latest run with observations)")
    mode.add_argument("--standalone", action="store_true", help="calls outside graph runs")
    args = parser.parse_args()
    state = args.workspace / ".mush"
    if args.standalone:
        lines = report(state / "observations")
    else:
        base = state / "runs"
        if args.run:
            run = base / args.run
            if run.resolve().parent != base.resolve() or not run.is_dir():
                parser.error("unknown run")
        else:
            run = max((p for p in base.glob("*") if (p / "context/calls").is_dir()),
                      key=lambda p: (p / "context/calls").stat().st_mtime_ns, default=None)
            if run is None:
                parser.error("no observed flow runs here (use --standalone for calls outside a flow)")
        lines = report(run / "context/calls", run)
    print("\n".join(lines))


if __name__ == "__main__":
    main()
