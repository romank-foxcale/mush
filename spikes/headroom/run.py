"""S2 Headroom routing spike: does each CLI reach its model through Headroom, with nothing else allowed?

    python spikes/headroom/run.py [--cli claude|codex|cursor ...] [--json out.json]

Every call runs in the S1 sandbox (spikes/sandbox/run.py) with Headroom as the only allowed host. For each call
the runner keeps the squid access log and the Headroom log lines written during the call. Only metadata is kept
from Headroom: event, forwarder, method, path, status and URL fields; never headers or bodies.
Headroom runs in WSL on the user's machine (systemd user unit, log in ~/.headroom/logs/proxy-8787.log).
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "sandbox"))
import run as sandbox  # noqa: E402

LOG = "~/.headroom/logs/proxy-8787.log"
KEEP = {"event", "forwarder", "method", "path", "status", "url", "upstream", "target", "host", "provider"}
PROMPT = "Reply with exactly the word PONG and nothing else."

CURSOR_HOSTS = [".cursor.sh", ".cursor.com"]
# variant name -> (cli, extra env, extra args, hosts allowed besides Headroom)
VARIANTS = {
    "claude": ("claude", {"ANTHROPIC_BASE_URL": "{hr}"}, [], []),
    "codex-env": ("codex", {"OPENAI_BASE_URL": "{hr}/v1"}, [], []),
    "codex-config": ("codex", {}, ["-c", 'openai_base_url="{hr}/v1"'], []),
    "cursor-endpoint": ("cursor", {"CURSOR_API_ENDPOINT": "{hr}"}, [], []),
    "cursor-direct": ("cursor", {}, [], CURSOR_HOSTS),  # user decision 2026-11-26: Cursor bypasses Headroom
}


def wsl(command: str) -> str:
    return subprocess.run(["wsl", "-d", "Ubuntu", "--", "bash", "-lc", command], capture_output=True, text=True,
                          encoding="utf-8", errors="replace", timeout=60).stdout


def log_size() -> int:
    return int(wsl(f"stat -c %s {LOG}").strip() or 0)


def log_since(offset: int) -> list[str]:
    """Request metadata from the Headroom log after offset, one line per event."""
    out = []
    for line in wsl(f"tail -c +{offset + 1} {LOG}").splitlines():
        if "event=" not in line or "event=proxy_inbound_request" in line:  # inbound requests carry headers
            continue
        fields = dict(re.findall(r"\b(\w+)=(\S+)", line))
        kept = {k: v for k, v in fields.items() if k in KEEP}
        if kept.get("path", "").startswith(("/readyz", "/livez", "/health")):
            continue
        out.append(" ".join(f"{k}={v}" for k, v in kept.items()))
    return out


def command(cli: str, args: list[str]) -> list[str]:
    base = sandbox.commands(cli, PROMPT)
    return [*base[:-1], *args, base[-1]] if cli == "codex" else [*base, *args]


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--variant", action="append", choices=sorted(VARIANTS))
    parser.add_argument("--cursor-auth", default="wsl:/home/kozyrevroman/.config/cursor/auth.json")
    parser.add_argument("--json", type=Path)
    args = parser.parse_args()
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8")
    results = []
    with tempfile.TemporaryDirectory(prefix="mush-s2-") as tmp:
        work = Path(tmp)
        logins = sandbox.stage_logins(work, args.cursor_auth)
        for name in args.variant or list(VARIANTS):
            cli, env, extra, hosts = VARIANTS[name]
            with sandbox.Lab(work, stub_headroom=False, extra_hosts=hosts) as lab:  # Headroom only, unless hosts
                env = {k: v.replace("{hr}", lab.headroom) for k, v in env.items()}
                extra = [a.replace("{hr}", lab.headroom) for a in extra]
                trail = work / f"trail-{name}"
                trail.mkdir()
                trail.chmod(0o777)
                before_squid = len(lab.access_log())
                offset = log_size()
                call = lab.run(name, sandbox.with_login(cli, command(cli, extra)), trail=trail, writable=False,
                               timeout=180, env=env, files={logins[cli]: "/run/mush/login"})
                squid = lab.access_log()[before_squid:]
                headroom = log_since(offset)
                ok = call["rc"] == 0 and "PONG" in str(call["out"])
                result = {"variant": name, "ok": ok, "rc": call["rc"], "seconds": call["seconds"],
                          "out": str(call["out"]).strip()[-200:], "err": str(call["err"]).strip()[-600:],
                          "squid": squid, "headroom": headroom}
                results.append(result)
                print(f"{'ok  ' if ok else 'FAIL'} {name}: rc={call['rc']} {call['seconds']}s "
                      f"out={result['out'][-60:]!r}", flush=True)
                for line in sorted(set(squid)):
                    print(f"     squid    {line}  x{squid.count(line)}")
                for line in sorted(set(headroom)):
                    print(f"     headroom {line}  x{headroom.count(line)}")
                if not ok:
                    print(f"     err {result['err'][-400:]!r}")
    if args.json:
        args.json.write_text(json.dumps(results, indent=2, ensure_ascii=False), encoding="utf-8")
    return 0 if all(r["ok"] for r in results) else 1


if __name__ == "__main__":
    raise SystemExit(main())
