"""The adapter contract in the real sandbox, with a fake CLI that replays recorded streams (no model call).

Run with MUSH_CONTAINER_TESTS=1, as the sandbox container tests.
"""

import json
import os
from pathlib import Path

import pytest

from mush import agents, sandbox, style
from mush import config as cfg
from mush.agents import Access, Usage
from mush.workspace import git

pytestmark = pytest.mark.skipif(os.environ.get("MUSH_CONTAINER_TESTS") != "1",
                                reason="set MUSH_CONTAINER_TESTS=1 to run container tests")

FIXTURES = Path(__file__).parent / "fixtures" / "agents"
FAKE = r"""#!/bin/sh
# A fake agent CLI: needs a prompt on stdin, prints a recorded stream, may write, may hang or fail.
cat > /tmp/prompt
[ -s /tmp/prompt ] || { echo "no prompt on stdin" >&2; exit 9; }
cat "/trail/.fake/$FAKE_STREAM.jsonl"
[ -n "${FAKE_WRITE:-}" ] && echo written > /trail/written.txt
[ -n "${FAKE_SLEEP:-}" ] && sleep "$FAKE_SLEEP"
exit "${FAKE_EXIT:-0}"
"""
PATH = "/trail/.fake:/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin"


@pytest.fixture(scope="module")
def eng():
    return sandbox.find_engine(os.environ.get("MUSH_ENGINE", "docker"))


@pytest.fixture(scope="module")
def image(eng):
    return sandbox.ensure_image(eng)


@pytest.fixture
def trail(tmp_path: Path) -> Path:
    folder = tmp_path / "trail"
    fake = folder / ".fake"
    fake.mkdir(parents=True)
    for name in ("claude", "codex", "cursor-agent"):
        (fake / name).write_text(FAKE, encoding="utf-8", newline="\n")
        (fake / name).chmod(0o755)
    for source in FIXTURES.glob("*.jsonl"):
        (fake / source.name).write_bytes(source.read_bytes())
    tool = json.dumps({"type": "assistant", "message": {"content": [{"type": "tool_use", "name": "Read",
                                                                      "input": {"file_path": "x"}}]}})
    (fake / "many-tools.jsonl").write_text((tool + "\n") * 50, encoding="utf-8", newline="\n")
    git(folder, "init", "--quiet")
    (folder / "hello.txt").write_text("mush fixture 42\n", encoding="utf-8")
    (folder / ".git" / "info" / "exclude").write_text("/.fake/\n", encoding="utf-8")
    git(folder, "add", "-A")
    git(folder, "commit", "--quiet", "-m", "one")
    if os.name != "nt":
        folder.chmod(0o777)
    return folder


@pytest.fixture
def config(tmp_path: Path, headroom: str) -> cfg.Config:
    login = tmp_path / "login.json"
    login.write_text('{"fake": true}', encoding="utf-8")
    path = login.as_posix()
    data = {
        "defaults": {"base_url": headroom},
        "agents": {"claude": {"cli": "claude", "model": "m", "login": path},
                   "gpt": {"cli": "codex", "model": "m", "login": path, "base_url": f"{headroom}/v1"},
                   "grok": {"cli": "cursor", "model": "m", "login": path},
                   "oai": {"api": "openai", "model": "om", "key_env": "MUSH_TEST_KEY", "base_url": f"{headroom}/v1"},
                   "ant": {"api": "anthropic", "model": "am", "key_env": "MUSH_TEST_KEY"}},
    }
    assert cfg.validate(data) == []
    return cfg.Config(None, data)


def call(config, eng, image, agent, trail, access=Access.READ, stream="", **env) -> agents.Reply:
    request = agents.Request("the prompt", trail, access, timeout=60, tool_cap=env.pop("cap", 100),
                             env={"PATH": PATH, "FAKE_STREAM": stream, **env})
    return agents.call(config, eng, image, agent, request)


@pytest.mark.parametrize("agent, stream, tokens", [
    ("claude", "claude-read", Usage(6035, 5057, 65)),
    ("gpt", "codex-read", Usage(13764, 13312, 50)),
    ("grok", "cursor-read", Usage(5526, 13696, 87)),
])
def test_reader_contract(config, eng, image, trail, agent, stream, tokens):
    reply = call(config, eng, image, agent, trail, stream=stream)
    assert reply.ok, reply.error
    assert (reply.text, reply.tokens, reply.tool_calls, reply.diff) == ("mush fixture 42", tokens, 1, "")
    assert reply.login == "unchanged"


@pytest.mark.parametrize("agent, stream", [("claude", "claude-write"), ("gpt", "codex-write")])
def test_writer_contract(config, eng, image, trail, agent, stream):
    reply = call(config, eng, image, agent, trail, Access.WRITE, stream, FAKE_WRITE="1")
    assert reply.ok and reply.text == "DONE", reply.error
    assert "+++ b/written.txt" in reply.diff and ".fake" not in reply.diff


def test_reader_cannot_write_even_if_the_cli_tries(config, eng, image, trail):
    reply = call(config, eng, image, "claude", trail, stream="claude-read", FAKE_WRITE="1")
    assert not (trail / "written.txt").exists() and reply.diff == ""


def test_tool_cap_stops_the_call(config, eng, image, trail):
    reply = call(config, eng, image, "claude", trail, stream="many-tools", FAKE_SLEEP="300", cap=3)
    assert reply.error == "stopped at the cap of 3 tool calls"
    assert reply.tool_calls == 4 and reply.seconds < 60


def test_timeout_and_failure_are_errors(config, eng, image, trail):
    slow = agents.call(config, eng, image, "claude", agents.Request(
        "p", trail, Access.READ, timeout=5, env={"PATH": PATH, "FAKE_STREAM": "claude-read", "FAKE_SLEEP": "300"}))
    assert slow.error == "timed out after 5 s"
    failed = call(config, eng, image, "gpt", trail, stream="codex-read", FAKE_EXIT="3")
    assert failed.error.startswith("exit code 3")


def test_empty_prompt_never_reaches_the_cli(config, eng, image, trail):
    reply = agents.call(config, eng, image, "claude", agents.Request(
        "", trail, Access.READ, timeout=60, env={"PATH": PATH, "FAKE_STREAM": "claude-read"}))
    assert reply.error.startswith("exit code 9") and "no prompt on stdin" in reply.error


@pytest.mark.parametrize("agent, path, text, tokens, auth", [
    ("oai", "/v1/chat/completions", "```\nSTUB OPENAI\n```", Usage(20, 10, 5), ("authorization", "Bearer k-123")),
    ("ant", "/v1/messages", "STUB ANTHROPIC", Usage(7, 3, 2), ("x-api-key", "k-123")),
])
def test_api_contract(config, eng, image, stub_headroom, monkeypatch, agent, path, text, tokens, auth):
    monkeypatch.setenv("MUSH_TEST_KEY", "k-123")
    before = len(stub_headroom.requests)
    reply = agents.call(config, eng, image, agent, agents.Request("judge this", None, Access.TEXT, timeout=60))
    assert reply.ok, reply.error
    assert (reply.text, reply.tokens) == (text, tokens)
    assert agents.strip_fence(reply.text) in ("STUB OPENAI", "STUB ANTHROPIC")
    sent = stub_headroom.requests[before]
    assert sent["path"] == path and sent["headers"][auth[0]] == auth[1]
    styled = "judge this" + style.section(style.safe(config))  # the default style reaches the API too
    assert sent["body"]["messages"] == [{"role": "user", "content": styled}] and styled.endswith(".\n")
