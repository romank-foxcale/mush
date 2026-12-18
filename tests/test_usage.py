"""Subscription windows (mush.usage, plan: models step 1): read from the CLI output, kept per user, shown by
`mush usage`."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
from datetime import datetime, timedelta

import pytest

from mush import agents, health, usage
from mush.agents import Access
from mush.agents.events import Transcript

NOW = datetime(2026, 12, 18, 23, 0)
EPOCH = lambda dt: dt.timestamp()  # noqa: E731

CLAUDE = {"type": "rate_limit_event", "rate_limit_info": {
    "status": "allowed", "isUsingOverage": False, "rateLimitType": "five_hour",
    "unifiedWindows": {"five_hour": {"utilization": 0.04, "resetsAt": EPOCH(NOW + timedelta(minutes=40))},
                       "seven_day": {"utilization": 0.2, "resetsAt": EPOCH(NOW + timedelta(days=4))}}}}
CODEX = {"timestamp": "x", "type": "event_msg", "payload": {"type": "token_count", "info": None, "rate_limits": {
    "limit_id": "codex", "primary": {"used_percent": 12.0, "window_minutes": 300, "resets_at": EPOCH(NOW + timedelta(hours=4))},
    "secondary": {"used_percent": 16.0, "window_minutes": 10080, "resets_at": EPOCH(NOW + timedelta(days=5))}}}}


@pytest.fixture(autouse=True)
def home(tmp_path, monkeypatch):
    monkeypatch.setattr(health, "STATE", tmp_path / "state")
    return tmp_path


def test_claude_windows_from_the_rate_limit_event():
    found = usage.windows("claude", CLAUDE)
    assert found["extra"] is False
    assert found["windows"]["5h"] == {"used": 0.04, "resets": (NOW + timedelta(minutes=40)).isoformat(timespec="minutes")}
    assert found["windows"]["7d"]["used"] == 0.2
    assert usage.windows("claude", {"type": "result"}) is None


def test_claude_without_unified_windows_uses_the_one_window_it_names():
    event = {"type": "rate_limit_event", "rate_limit_info": {"rateLimitType": "seven_day", "utilization": 0.5,
                                                              "resetsAt": EPOCH(NOW)}}
    assert usage.windows("claude", event)["windows"] == {"7d": {"used": 0.5, "resets": NOW.isoformat(timespec="minutes")}}


def test_codex_windows_from_the_session_log_line():
    found = usage.windows("codex", CODEX)["windows"]
    assert found["5h"]["used"] == pytest.approx(0.12) and found["7d"]["used"] == pytest.approx(0.16)
    assert usage.windows("codex", {"type": "turn.completed", "usage": {}}) is None


def test_the_transcript_keeps_the_last_report():
    transcript = Transcript("codex")
    transcript.feed(json.dumps({"type": "turn.completed", "usage": {"input_tokens": 5, "cached_input_tokens": 0,
                                                                     "output_tokens": 1}}))
    transcript.feed(json.dumps(CODEX))
    assert transcript.limits["windows"]["5h"]["used"] == pytest.approx(0.12)
    assert transcript.used.total == 6 and transcript.activity == ["result: success"]


def test_record_merges_and_a_passed_reset_counts_as_empty():
    usage.record("claude", usage.windows("claude", CLAUDE), now=NOW)
    usage.record("claude", {"windows": {"5h": {"used": 0.3, "resets": (NOW + timedelta(hours=1)).isoformat()}}}, now=NOW)
    saved = usage.load()["claude"]["windows"]
    assert saved["5h"]["used"] == 0.3 and saved["7d"]["used"] == 0.2
    later = usage.current(NOW + timedelta(hours=2))["claude"]["windows"]
    assert later["5h"] == {"used": 0.0, "resets": None, "pace": None, "reset": True}
    assert later["7d"]["used"] == 0.2 and 0 < later["7d"]["pace"] < 1


def test_lines_show_each_window_and_a_down_mark():
    usage.record("claude", usage.windows("claude", CLAUDE), now=NOW)
    health.mark("cursor", "quota", "usage limit reached", now=NOW)
    text = "\n".join(usage.lines(NOW))
    assert "claude (updated 2026-12-18 23:00)" in text
    assert "5h [#" in text and "4% used" in text and "resets in 0h 40m (23:40)" in text
    assert "7d" in text and "20% used" in text
    assert "cursor (updated never" in text and "DOWN until" in text


def test_nothing_recorded_yet():
    assert usage.lines(NOW) == ["no usage yet: the windows show after the first call of each subscription"]


def test_the_codex_command_prints_the_limits_line_and_keeps_the_exit_code(tmp_path):
    argv = agents.command("codex", "m", Access.READ, "http://x/v1", [])
    assert argv[:3] == ["sh", "-c", agents.CODEX_LIMITS] and argv[3:5] == ["codex", "exec"]
    assert "--ephemeral" not in argv and argv[-1] == "-"
    shell = shutil.which("sh")
    if shell is None:
        pytest.skip("no sh")
    fake = tmp_path / "bin"
    fake.mkdir()
    script = fake / "codex"
    script.write_text('#!/bin/sh\nd="$HOME/.codex/sessions/2026/12/18"; mkdir -p "$d"\n'
                      'echo \'{"type":"event_msg","payload":{"rate_limits":{"primary":{"used_percent":1}}}}\' > "$d/r.jsonl"\n'
                      'echo "ran $*"; exit 3\n', encoding="utf-8", newline="\n")
    script.chmod(0o755)
    env = {**os.environ, "HOME": str(tmp_path / "home"), "PATH": f"{fake}{os.pathsep}{os.environ['PATH']}"}
    done = subprocess.run([shell, *argv[1:5], "--json", "-"], capture_output=True, text=True, env=env, timeout=30)
    assert done.returncode == 3
    lines = done.stdout.strip().splitlines()
    assert lines[0] == "ran exec --json -" and '"rate_limits"' in lines[-1]
