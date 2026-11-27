"""Print the results of an end-to-end run as a Markdown table, for notes/ or a PR.

    uv run python tests/e2e/summary.py <folder>/results.json [summary.md]
"""

from __future__ import annotations

import json
import sys
from pathlib import Path


def table(data: dict) -> str:
    lines = ["| Step | Exit | Time | Run | Calls |", "|---|---|---|---|---|"]
    for result in data["results"]:
        if "kb" in result:
            lines.append(f"| {result['label']} | - | - | {result['kb']} KB on disk | - |")
            continue
        run = result.get("run", {})
        lines.append(f"| {result['label']} | {result['exit']} | {result['seconds']} s | {run.get('status', '-')} "
                     f"| {run.get('calls', '-')} |")
    lines.append("")
    lines.append(f"Total: {data['minutes']} min. Failures: {len(data['failures'])}.")
    lines += [f"- {failure}" for failure in data["failures"]]
    return "\n".join(lines) + "\n"


def main() -> int:
    if len(sys.argv) not in (2, 3):
        print(__doc__.strip(), file=sys.stderr)
        return 2
    with open(sys.argv[1], encoding="utf-8") as file:
        data = json.load(file)
    text = table(data)
    if len(sys.argv) == 3:
        with open(sys.argv[2], "w", encoding="utf-8", newline="\n") as file:
            file.write(text)
    else:
        print(text, end="")
    return 1 if data["failures"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
