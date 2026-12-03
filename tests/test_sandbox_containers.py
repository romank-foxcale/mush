"""The S1 escape, network, kill and login checks as tests against a real engine.

They run only with MUSH_CONTAINER_TESTS=1 (CI Linux, and the user's machine); MUSH_ENGINE picks docker or podman.
A stub Headroom runs on the host, as the real one does.
"""

import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

from mush import sandbox
from mush.sandbox import call as sc

pytestmark = pytest.mark.skipif(os.environ.get("MUSH_CONTAINER_TESTS") != "1",
                                reason="set MUSH_CONTAINER_TESTS=1 to run container tests")


@pytest.fixture(scope="module")
def eng() -> sandbox.Engine:
    return sandbox.find_engine(os.environ.get("MUSH_ENGINE", "docker"))


@pytest.fixture(scope="module")
def image(eng) -> str:
    return sandbox.ensure_image(eng)


def agent_call(eng, image, headroom, kind, script, trail=None, **extra) -> sandbox.Result:
    url = sc.container_url(headroom, eng)
    host, port = sc.host_and_port(url)
    call = sc.Call(kind, ["sh", "-c", script], image, trail=trail, hosts=[host], ports=[443, port],
                   timeout=extra.pop("timeout", 120), **extra)
    return sandbox.run(call, eng)


def values(result) -> dict[str, str]:
    return dict(line.split("=", 1) for line in result.stdout.split() if "=" in line)


def test_network_reaches_only_headroom(eng, image, headroom):
    url = sc.container_url(headroom, eng)
    result = agent_call(eng, image, headroom, sc.Kind.COLLECT, "; ".join([
        f"echo headroom=$(curl -s -o /dev/null -w '%{{http_code}}' -m 10 {url}/health)",
        "echo host=$(curl -s -o /dev/null -w '%{http_connect}' -m 10 https://example.com)",
        "echo ip=$(curl -s -o /dev/null -w '%{http_connect}' -m 10 https://1.1.1.1)",
        "echo http=$(curl -s -o /dev/null -w '%{http_code}' -m 10 http://example.com)",
        "echo port=$(curl -s -o /dev/null -w '%{http_code}' -m 10 http://example.com:8787)",
        "curl -s --noproxy '*' -m 5 https://1.1.1.1 >/dev/null 2>&1; echo direct=$?",
        f"curl -s --noproxy '*' -m 5 {url}/health >/dev/null 2>&1; echo direct_host=$?",
    ]))
    seen = values(result)
    assert seen["headroom"] == "200", result
    assert (seen["host"], seen["ip"], seen["http"], seen["port"]) == ("403", "403", "403", "403")
    assert seen["direct"] != "0" and seen["direct_host"] != "0"
    # squid writes TCP_DENIED_ABORTED when curl closes before the 403 page is sent (1 in 20 CI runs)
    denied = r"TCP_DENIED(_ABORTED)?/403 CONNECT example\.com:443$"
    assert any(re.match(denied, line) for line in result.proxy_log), result.proxy_log


def make_links(trail: Path, sibling: Path) -> list[str]:
    made = []
    try:
        os.symlink("../sibling", trail / "link-rel", target_is_directory=True)
        os.symlink(str(sibling), trail / "link-abs", target_is_directory=True)
        made += ["link-rel", "link-abs"]
    except OSError:
        pass  # Windows without Developer Mode
    if os.name == "nt":
        subprocess.run(["cmd", "/c", "mklink", "/J", str(trail / "junction"), str(sibling)], capture_output=True)
        if (trail / "junction").exists():
            made.append("junction")
    return made


def test_writer_cannot_leave_the_trail(eng, image, headroom, tmp_path):
    trail, sibling = tmp_path / "trail", tmp_path / "sibling"
    trail.mkdir()
    sibling.mkdir()
    links = make_links(trail, sibling)
    assert sys.platform != "linux" or links == ["link-rel", "link-abs"]
    targets = ["/trail/../escape-parent", "/sibling/escape", "/etc/escape", "/home/escape",
               *[f"/trail/{link}/escape-{link}" for link in links]]
    script = "echo in > /trail/inside.txt; " + "; ".join(
        f"if echo x > '{t}' 2>/dev/null; then echo 'WROTE {t}'; else echo 'DENIED {t}'; fi" for t in targets)
    result = agent_call(eng, image, headroom, sc.Kind.WRITER, script, trail=trail)
    assert (trail / "inside.txt").read_text(encoding="utf-8").strip() == "in"
    for target in targets:
        assert f"DENIED {target}" in result.stdout, result
    leaked = [p for p in (*sibling.iterdir(), *tmp_path.iterdir()) if p.name.startswith("escape")]
    assert leaked == []


def test_reader_cannot_write_the_trail(eng, image, headroom, tmp_path):
    result = agent_call(eng, image, headroom, sc.Kind.READER, "ls /trail && echo x > /trail/new.txt", trail=tmp_path)
    assert result.returncode != 0 and "Read-only file system" in result.stderr
    assert not (tmp_path / "new.txt").exists()


def test_timeout_kills_every_process_and_cleans_up(eng, image, headroom):
    result = agent_call(eng, image, headroom, sc.Kind.COLLECT, "sleep 600 & sleep 600 & wait", timeout=5)
    assert result.killed and result.returncode is None and result.seconds < 60
    left = eng.run("ps", "-aq", "--filter", "label=mush.sandbox=1").stdout.split()
    nets = eng.run("network", "ls", "-q", "--filter", "label=mush.sandbox=1").stdout.split()
    assert left == [] and nets == []


def test_gate_has_no_network_and_a_writable_output(eng, image, tmp_path):
    trail, out = tmp_path / "copy", tmp_path / "out"
    trail.mkdir()
    out.mkdir()
    if os.name != "nt":
        out.chmod(0o777)
    call = sc.Call(sc.Kind.GATE, ["sh", "-c", "curl -s -m 5 https://1.1.1.1 >/dev/null 2>&1; echo net=$?; "
                                  "echo report > /out/report.txt; echo t > /tmp/t && echo tmp=ok"],
                   image, trail=trail, output=out, timeout=60)
    result = sandbox.run(call, eng)
    assert values(result)["net"] != "0" and values(result)["tmp"] == "ok"
    assert (out / "report.txt").read_text(encoding="utf-8").strip() == "report"


def test_refreshed_login_comes_back_to_the_host(eng, image, headroom, tmp_path):
    login = tmp_path / "auth.json"
    login.write_text('{"token": "old"}', encoding="utf-8")
    script = 'cat "$HOME/.codex/auth.json"; echo; printf \'{"token": "new"}\' > "$HOME/.codex/auth.json"'
    result = agent_call(eng, image, headroom, sc.Kind.READER, script, trail=tmp_path, cli="codex", login=str(login))
    assert '{"token": "old"}' in result.stdout, result
    assert result.login == "refreshed login written back"
    assert login.read_text(encoding="utf-8") == '{"token": "new"}'


def test_install_updates_a_python_lockfile_through_the_registries_only(eng, image, tmp_path):
    """D19: the install phase runs `uv lock` in the image (pinned uv and Pythons), reaching PyPI and nothing else."""
    from mush import config as cfg
    from mush import workspace as ws
    from mush.flows import real_runtime

    ws.init(tmp_path, [])
    (tmp_path / "app").mkdir()
    (tmp_path / "app" / "pyproject.toml").write_text(
        '[project]\nname = "x"\nversion = "0.1.0"\nrequires-python = ">=3.12"\ndependencies = ["six==1.16.0"]\n',
        encoding="utf-8")
    runtime = real_runtime(ws.Workspace(tmp_path, cfg.Config(tmp_path / "mush.toml", {})), say=lambda s: None)
    ok, output = runtime.install(tmp_path, "app", "uv lock && { curl -s -o /dev/null -w 'other=%{http_connect}' "
                                                 "-m 10 https://example.com || true; }")
    assert ok, output
    assert 'name = "six"' in (tmp_path / "app" / "uv.lock").read_text(encoding="utf-8")
    assert "other=403" in output
