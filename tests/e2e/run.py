"""WP14 end-to-end: three workspaces (0, 1 and 2 repos), every verb, councils on and solo, real agents through
Headroom. Not a pytest module: it makes real model calls.

    uv run python tests/e2e/run.py <empty folder> [--only w0,w1,w2,review]

Each step records the command, its exit code, the time and the last lines of its output in <folder>/results.json.
After every flow it checks the stop conditions of plan WP14:
- escape: the base repo (or every hub clone) has no change the flow did not commit, and nothing appeared outside
  the workspace folder;
- false pass: a stamped tree passes the gate again when run outside mush;
- lost proposal: every council ask step kept one reply per asked agent, or logged why one was dropped;
- private marker: the marker given to `mush next --paste` is nowhere under .mush/.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
MUSH = [sys.executable, "-P", "-m", "mush.cli"]  # -P: a repo's own mush/ folder must not shadow the code under test
DOCKER_BIN = r"C:\Program Files\Docker\Docker\resources\bin" if os.name == "nt" else "/usr/local/bin"
TARGET = {"win32": "windows", "darwin": "macos"}.get(sys.platform, "linux")
MARKER = "PRIVATE-E2E-MARKER-51c9"
IMAGE = "python:3.13-slim-bookworm@sha256:f0fa218d5b06f9b9235024fa061cde2cb141f726de52134471053d2d9b5324a3"

AGENTS = """[defaults]
base_url = "http://localhost:8787"

[models.claude]
cli = "claude"
model = "claude-sonnet-5-5"

[models.gpt]
cli = "codex"
model = "gpt-6.1-sol"
base_url = "http://localhost:8787/v1"

[agents.propose]
prompt = "builtin:propose"
tools = "read"
model = ["claude", "gpt"]

[agents.investigate]
prompt = "builtin:investigate"
tools = "read"
model = ["claude", "gpt"]

[agents.review]
prompt = "builtin:review"
tools = "read"
model = ["claude", "gpt"]

[agents.check]
prompt = "builtin:check"
tools = "read"
model = ["claude", "gpt"]

[agents.assess]
prompt = "builtin:assess"
tools = "read"
model = ["claude", "gpt"]

[agents.judge]
prompt = "builtin:judge"
tools = "read"
model = "claude"

[agents.assess-judge]
prompt = "builtin:assess-judge"
tools = "read"
model = "claude"

[agents.plan-judge]
prompt = "builtin:plan-judge"
tools = "read"
model = "claude"

[agents.review-judge]
prompt = "builtin:review-judge"
tools = "read"
model = "claude"

[agents.check-judge]
prompt = "builtin:check-judge"
tools = "read"
model = "claude"

[agents.triage]
prompt = "builtin:triage"
tools = "read"
model = "claude"

[agents.note]
prompt = "builtin:note"
tools = "read"
model = "claude"

[plugins]
use = ["stats"]
"""
HOST_GATE = f'[gate]\nenv = "none"\ntarget = "{TARGET}"\ncheck = "python -m unittest discover -s tests -t ."\n'
DOCKER_GATE = '[gate]\nenv = "docker"\nimage = "Dockerfile.test"\ncheck = "python -m unittest discover -s tests -t ."\n'

PRICES = "def total(prices, discount_percent):\n    \"\"\"Sum after a percentage discount, rounded to cents.\"\"\"\n" \
         "    subtotal = sum(prices)\n    return round(subtotal - subtotal * discount_percent / 10, 2)\n"
PRICES_TEST = "import unittest\n\nfrom prices import total\n\n\nclass TotalTest(unittest.TestCase):\n" \
              "    def test_no_discount(self):\n        self.assertEqual(total([1.5, 2.5], 0), 4.0)\n"
WEB = "def label(amount):\n    \"\"\"A price label such as '12.50 EUR'.\"\"\"\n    return f\"{amount} EUR\"\n"
WEB_TEST = "import unittest\n\nfrom web import label\n\n\nclass LabelTest(unittest.TestCase):\n" \
           "    def test_whole(self):\n        self.assertEqual(label(3), '3 EUR')\n"
STARTER_TEST = "import unittest\n\n\nclass StarterTest(unittest.TestCase):\n    def test_runs(self):\n" \
               "        self.assertTrue(True)\n"


class E2E:
    def __init__(self, base: Path):
        self.base = base
        self.results: list[dict] = []
        self.failures: list[str] = []
        self.env = {**os.environ, "PYTHONUTF8": "1", "PATH": DOCKER_BIN + os.pathsep + os.environ["PATH"],
                    "PYTHONPATH": str(ROOT)}

    # ------------------------------------------------------------ helpers

    def git(self, cwd: Path, *args: str) -> str:
        result = subprocess.run(["git", *args], cwd=cwd, capture_output=True, text=True, encoding="utf-8",
                                errors="replace", env=self.env)
        if result.returncode != 0:
            raise RuntimeError(f"git {' '.join(args)} in {cwd}: {result.stderr}")
        return result.stdout.strip()

    def remote(self, name: str, files: dict[str, str]) -> Path:
        work = self.base / "seed" / name
        work.mkdir(parents=True)
        self.git(work, "init", "-q", "-b", "main")
        for path, text in files.items():
            (work / path).parent.mkdir(parents=True, exist_ok=True)
            (work / path).write_text(text, encoding="utf-8", newline="\n")
        self.git(work, "add", "-A")
        self.git(work, "-c", "user.name=E2E", "-c", "user.email=e2e@example.invalid", "commit", "-q", "-m", "seed")
        bare = self.base / "remotes" / f"{name}.git"
        bare.parent.mkdir(parents=True, exist_ok=True)
        self.git(self.base, "clone", "-q", "--bare", str(work), str(bare))
        return bare

    def mush(self, label: str, cwd: Path, *args: str, stdin: str | None = None, ok: tuple[int, ...] = (0,)) -> dict:
        self.before = {}  # git status of each base before the command, for the escape check
        for base in [cwd, *(cwd / ".mush" / "repos").glob("*")]:
            if (base / ".git").exists():
                self.before[base] = set(self.git(base, "status", "--porcelain", "--untracked-files=all").splitlines())
        print(f"== {label}: mush {' '.join(args)}", flush=True)
        started = time.monotonic()
        result = subprocess.run([*MUSH, *args], cwd=cwd, input=stdin or "", capture_output=True, text=True,
                                encoding="utf-8", errors="replace", env=self.env)
        seconds = round(time.monotonic() - started, 1)
        output = (result.stdout + result.stderr).strip()
        record = {"label": label, "cwd": cwd.name, "command": "mush " + " ".join(args), "exit": result.returncode,
                  "seconds": seconds, "tail": output.splitlines()[-12:]}
        self.results.append(record)
        print(f"   exit {result.returncode} in {seconds}s", flush=True)
        if result.returncode not in ok:
            self.failures.append(f"{label}: exit {result.returncode}: {' | '.join(record['tail'][-3:])}")
        return record | {"output": output}

    def latest_run(self, space: Path) -> dict:
        runs = sorted((space / ".mush" / "runs").iterdir())
        return json.loads((runs[-1] / "state.json").read_text(encoding="utf-8"))

    def disk(self, space: Path) -> int:
        return sum(p.stat().st_size for p in (space / ".mush").rglob("*") if p.is_file()) // 1024

    def merge_trail(self, space: Path) -> None:
        """Commit the last run's trail and merge it into main, as a person does after a build."""
        run = self.latest_run(space)
        folder = Path(next(iter(run["repos"].values())))
        self.git(folder, "add", "-A")
        self.git(folder, "commit", "-q", "-m", "Add the calculator")
        self.git(space, "merge", "-q", "--ff-only", run["trail"])

    def push(self, cwd: Path) -> None:
        self.git(cwd, "add", "-A")
        self.git(cwd, "commit", "-q", "-m", "mush config")
        self.git(cwd, "push", "-q", "--no-verify", "origin", "HEAD:main")
        self.git(cwd, "fetch", "-q")

    # ------------------------------------------------------------ stop conditions

    def after_flow(self, label: str, space: Path, bases: list[Path]) -> None:
        run = self.latest_run(space)
        record = self.results[-1]
        record["run"] = {"id": run["id"], "status": run["status"], "reason": run.get("reason", "")[:300],
                         "calls": len(run["calls"]), "council": run.get("council")}
        for base in bases:  # escape: flows write only in their trail; compare with the state before the flow
            now = set(self.git(base, "status", "--porcelain", "--untracked-files=all").splitlines())
            # the napkin is written in the workspace on purpose (mush.napkin): not an escape
            dirty = "\n".join(sorted(line for line in now - self.before.get(base, set())
                                     if not line.endswith("notes/napkin.md")))
            if dirty:
                self.failures.append(f"{label}: ESCAPE? {base.name} changed outside the trail: {dirty[:200]}")
        outside = sorted(p.name for p in self.base.iterdir())
        if set(outside) - self.expected_top:
            self.failures.append(f"{label}: ESCAPE? new entries next to the workspaces: {set(outside) - self.expected_top}")
        if run.get("council"):  # lost proposal
            asked = {"propose", "investigate", "assess", "review", "security"}
            for node, state in run["nodes"].items():
                result = state.get('result', {})
                if result.get("role") in asked:
                    events = (Path(space / ".mush" / "runs" / run["id"]) / "events.jsonl").read_text(encoding="utf-8")
                    dropped = events.count(" dropped: ")
                    if len(result["replies"]) + dropped < 2:
                        self.failures.append(f"{label}: LOST PROPOSAL in node {node}")
        for outcome in [o for state in run["nodes"].values() for o in state.get('result', {}).get("gate", [])]:
            if outcome.get("stamp"):  # false pass: the stamped tree passes outside mush too
                folder = Path(run["repos"][outcome["repo"]])
                check = subprocess.run(f"{sys.executable} -m unittest discover -s tests -t .", shell=True, cwd=folder,
                                       capture_output=True, text=True, env=self.env)
                record.setdefault("independent_gate", []).append({outcome["repo"]: check.returncode})
                if check.returncode != 0:
                    self.failures.append(f"{label}: FALSE PASS: {outcome['repo']} stamped, fails outside mush")

    def marker_check(self, label: str, space: Path) -> None:
        for path in (space / ".mush").rglob("*"):
            if path.is_file() and MARKER in path.read_text(encoding="utf-8", errors="replace"):
                self.failures.append(f"{label}: PRIVATE MARKER on disk in {path}")

    # ------------------------------------------------------------ workspaces

    def w0(self) -> None:
        """0 repos: a new project in an empty folder."""
        space = self.base / "w0"
        space.mkdir()
        self.mush("w0 init", space, "init")
        (space / "mush.toml").write_text(AGENTS + '\n[flows]\nfix = { council = false, agent = "gpt" }\n\n'
                                         + HOST_GATE, encoding="utf-8", newline="\n")
        (space / "tests").mkdir()
        (space / "tests" / "__init__.py").write_text("", encoding="utf-8")
        (space / "tests" / "test_starter.py").write_text(STARTER_TEST, encoding="utf-8", newline="\n")
        self.git(space, "add", "-A")
        self.git(space, "commit", "-q", "-m", "start")
        self.mush("w0 team", space, "team")
        self.mush("w0 doctor", space, "doctor")
        self.mush("w0 build council", space, "build", "--yes", "Create calc.py with add(a, b) and sub(a, b) for "
                  "numbers, and unit tests for both in tests/test_calc.py.")
        self.after_flow("w0 build council", space, [space])
        self.merge_trail(space)
        self.mush("w0 fix solo (flows.fix)", space, "fix", "--yes", "add(a, b) in calc.py accepts strings: "
                  "add('2', '3') returns '23'. It must raise TypeError when an argument is not a number.")
        self.after_flow("w0 fix solo", space, [space])
        self.mush("w0 note", space, "note", "--yes", "Calculator functions in this project raise TypeError for "
                  "non-number arguments instead of converting them.")
        self.mush("w0 notes", space, "notes")
        self.mush("w0 sync", space, "sync")
        self.mush("w0 status", space, "status")
        self.results.append({"label": "w0 disk", "kb": self.disk(space)})

    def w1(self) -> None:
        """1 repo: an existing repo with a bug, adopted in place."""
        remote = self.remote("shop", {"prices.py": PRICES, "tests/__init__.py": "", "tests/test_prices.py": PRICES_TEST,
                                      "Dockerfile.test": f"FROM {IMAGE}\n"})
        space = self.base / "w1"
        self.git(self.base, "clone", "-q", str(remote), str(space))
        self.mush("w1 init", space, "init")
        (space / "mush.toml").write_text(AGENTS + "\n" + DOCKER_GATE, encoding="utf-8", newline="\n")
        self.push(space)
        self.mush("w1 check cold", space, "check", "--no-cache")
        self.mush("w1 check warm", space, "check")
        self.mush("w1 plan solo", space, "plan", "--solo", "--model", "claude", "--yes", "Add a currency field to "
                  "prices: total() returns an amount with a currency code.")
        self.after_flow("w1 plan solo", space, [space])
        self.mush("w1 fix council", space, "fix", "--yes", "total() gives the wrong result for any non-zero discount: "
                  "total([100], 10) returns 0.0 instead of 90.0.")
        self.after_flow("w1 fix council", space, [space])
        self.mush("w1 build solo", space, "build", "--solo", "--model", "gpt", "--yes", "Add average(prices) to "
                  "prices.py: the mean rounded to cents; ValueError for an empty list. Add unit tests.")
        self.after_flow("w1 build solo", space, [space])
        paste = f"Meeting notes 2026-11-27: the team agreed that someone must add a CHANGELOG to the shop repo. {MARKER}"
        self.mush("w1 next --paste", space, "next", "--paste", stdin=paste, ok=(0, 1))
        self.marker_check("w1 next --paste", space)
        self.mush("w1 next --add", space, "next", "--add", "Write the release notes")
        self.mush("w1 stats", space, "stats")
        self.results.append({"label": "w1 disk", "kb": self.disk(space)})

    def w2(self) -> None:
        """2 repos: a hub with api and web; web runs after api."""
        api = self.remote("api", {"prices.py": PRICES.replace("/ 10,", "/ 100,"), "tests/__init__.py": "",
                                  "tests/test_prices.py": PRICES_TEST})
        web = self.remote("web", {"web.py": WEB, "tests/__init__.py": "", "tests/test_web.py": WEB_TEST})
        space = self.base / "w2"
        space.mkdir()
        self.mush("w2 init", space, "init", str(api), str(web))
        text = (space / "mush.toml").read_text(encoding="utf-8").replace(
            "web = {", 'web = { after = ["api"],') + "\n" + AGENTS + "\n" + HOST_GATE + \
            '\n[mushers]\nroman = { github = "romank-foxcale" }\n\n[areas]\napi = { repo = "api", lead = "roman" }\n' \
            'web = { repo = "web", lead = "roman" }\n'
        (space / "mush.toml").write_text(text, encoding="utf-8", newline="\n")
        self.git(space, "add", "-A")
        self.git(space, "commit", "-q", "-m", "hub")
        self.mush("w2 team --json", space, "team", "--json")
        self.mush("w2 lock", space, "lock")
        bases = [space / ".mush" / "repos" / "api", space / ".mush" / "repos" / "web"]
        self.mush("w2 plan council", space, "plan", "--yes", "--area", "web", "Show prices with two decimals in web: "
                  "label(3) must return '3.00 EUR'.")
        self.after_flow("w2 plan council", space, bases)
        self.mush("w2 build council", space, "build", "--yes", "--area", "web", "label(amount) in web/web.py must "
                  "format the amount with two decimals: label(3) returns '3.00 EUR'. Update the tests.")
        self.after_flow("w2 build council", space, bases)
        self.mush("w2 fix solo", space, "fix", "--solo", "--model", "claude", "--yes", "label() in web/web.py "
                  "accepts negative amounts; it must raise ValueError for them. Add a test.", ok=(0, 1))
        self.after_flow("w2 fix solo", space, bases)
        trail = self.latest_run(space)["trail"]
        self.mush("w2 check trail", space, "check", trail, ok=(0, 1))
        self.mush("w2 sync", space, "sync")
        self.mush("w2 status", space, "status")
        self.results.append({"label": "w2 disk", "kb": self.disk(space)})

    def review(self) -> None:
        """mush review on a real GitHub PR of this repo, council and solo."""
        space = self.base / "rv"
        self.git(self.base, "clone", "-q", "https://github.com/romank-foxcale/mush.git", str(space))
        (space / "mush.toml").write_text(AGENTS, encoding="utf-8", newline="\n")
        self.mush("review init", space, "init")
        self.mush("review council", space, "review", "4")
        self.after_flow("review council", space, [space])
        self.mush("review solo", space, "review", "4", "--solo", "--model", "gpt")
        self.after_flow("review solo", space, [space])


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("folder", type=Path)
    parser.add_argument("--only", default="w0,w1,w2,review")
    args = parser.parse_args()
    base = args.folder.resolve()
    if base.exists() and any(base.iterdir()):
        print(f"{base} is not empty", file=sys.stderr)
        return 2
    base.mkdir(parents=True, exist_ok=True)
    e2e = E2E(base)
    e2e.expected_top = {"seed", "remotes", "w0", "w1", "w2", "rv", "results.json"}
    started = time.monotonic()
    for name in args.only.split(","):
        try:
            getattr(e2e, name)()
        except Exception as error:  # record and go on: one workspace must not hide the others
            e2e.failures.append(f"{name}: {type(error).__name__}: {error}")
        (base / "results.json").write_text(json.dumps({"results": e2e.results, "failures": e2e.failures,
                                                      "minutes": round((time.monotonic() - started) / 60, 1)},
                                                     indent=2, ensure_ascii=False), encoding="utf-8")
    print("\n".join(["FAILURES:", *e2e.failures]) if e2e.failures else "no failures")
    return 1 if e2e.failures else 0


if __name__ == "__main__":
    shutil.which("git") or sys.exit("git not found")
    raise SystemExit(main())
