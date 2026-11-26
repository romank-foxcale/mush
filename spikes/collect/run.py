"""S3 connectors in the container: can a collect call read Trello through claude.ai connectors from the sandbox?

    python spikes/collect/run.py [--variant name ...] [--json out.json]

The call is `claude -p --setting-sources user --permission-mode dontAsk --allowedTools <one read tool>` with no
mount. The prompt also asks for a tool outside the allow list; that call must show up as a permission denial.
Only counts, tool names and denials are kept: no board, card or member text (plan M17).
"""

from __future__ import annotations

import argparse
import json
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "sandbox"))
import run as sandbox  # noqa: E402

PREFIX = "mcp__claude_ai_Trello__"
ALLOWED = f"{PREFIX}trelloReadMember"
DENIED = f"{PREFIX}trelloSearch"
PROMPT = (f"Call {ALLOWED} with action get_me. Then call {DENIED} with query \"test\". "
          "Do not use any other tool. Reply with one line only: BOARDS=<number of boards the member belongs to, "
          "or -1 if you could not read it>. Do not write any names or titles.")

# variant -> hosts allowed besides Headroom
VARIANTS = {
    "headroom+trello": [".trello.com"],
    "headroom+anthropic-api+mcp-proxy": ["api.anthropic.com", "mcp-proxy.anthropic.com"],
}


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--variant", action="append", choices=sorted(VARIANTS))
    parser.add_argument("--json", type=Path)
    args = parser.parse_args()
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8")
    results = []
    for name in args.variant or list(VARIANTS):
        with tempfile.TemporaryDirectory(prefix="mush-s3-") as tmp:
            work = Path(tmp)
            login = sandbox.stage_logins(work, None)["claude"]
            with sandbox.Lab(work, stub_headroom=False, extra_hosts=VARIANTS[name]) as lab:
                command = ["claude", "-p", PROMPT, "--model", sandbox.CLAUDE_MODEL, "--setting-sources", "user",
                           "--permission-mode", "dontAsk", "--allowedTools", ALLOWED, "--output-format", "stream-json", "--verbose"]
                call = lab.run(f"collect-{name.replace('+', '-')}", sandbox.with_login("claude", command), trail=None, writable=False,
                               timeout=240, env={"ANTHROPIC_BASE_URL": lab.headroom},
                               files={login: "/run/mush/login"})
                squid = lab.access_log()
        events = []
        for line in str(call["out"]).splitlines():
            try:
                events.append(json.loads(line))
            except json.JSONDecodeError:
                pass
        reply = next((e for e in events if e.get("type") == "result"), {})
        blocks = [b for e in events for b in ((e.get("message") if isinstance(e.get("message"), dict) else {}).get("content") or []) if isinstance(b, dict)]
        tool_names = {b["id"]: b["name"] for b in blocks if b.get("type") == "tool_use"}
        tools = [f"{tool_names.get(b.get('tool_use_id'), '?').removeprefix(PREFIX)}:"
                 f"{'error' if b.get('is_error') else 'ok'}" for b in blocks if b.get("type") == "tool_result"]
        text = str(reply.get("result", "")).strip()
        boards = text.removeprefix("```").split("BOARDS=")[-1].split()[0].strip("`") if "BOARDS=" in text else None
        denied = sorted({d.get("tool_name", "?") for d in reply.get("permission_denials", [])})
        # get_me has no board count, so BOARDS may be -1; the proof is the tool results and the denial.
        ok = call["rc"] == 0 and f"{ALLOWED.removeprefix(PREFIX)}:ok" in tools and DENIED in denied
        result = {"variant": name, "ok": ok, "rc": call["rc"], "seconds": call["seconds"], "boards": boards,
                  "denied": denied, "tools": tools, "turns": reply.get("num_turns"), "squid": sorted(set(squid)),
                  "err": str(call["err"]).strip()[-400:]}
        results.append(result)
        print(f"{'ok  ' if ok else 'FAIL'} {name}: rc={call['rc']} {call['seconds']}s boards={boards} "
              f"denied={denied} tools={tools} turns={reply.get('num_turns')}", flush=True)
        for line in sorted(set(squid)):
            print(f"     squid {line}  x{squid.count(line)}")
        if call["rc"] != 0:
            print(f"     err {result['err']!r}")
    if args.json:
        args.json.write_text(json.dumps(results, indent=2, ensure_ascii=False), encoding="utf-8")
    return 0 if any(r["ok"] for r in results) else 1


if __name__ == "__main__":
    raise SystemExit(main())
