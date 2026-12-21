"""Sandbox logic without a container engine: runs on every OS."""

import tomllib
from pathlib import Path

import pytest

from mush import config as cfg
from mush import sandbox
from mush.sandbox import call as sc
from mush.sandbox import logins
from mush.sandbox.engine import Engine, image_tag

DOCKER = Engine("docker", "docker")
PODMAN = Engine("podman", "podman")


@pytest.mark.parametrize("url, eng, expected", [
    ("http://localhost:8787", DOCKER, "http://host.docker.internal:8787"),
    ("http://127.0.0.1:8787/v1", DOCKER, "http://host.docker.internal:8787/v1"),
    ("http://localhost:8787/v1", PODMAN, "http://host.containers.internal:8787/v1"),
    ("https://headroom.example.com/v1", DOCKER, "https://headroom.example.com/v1"),
])
def test_container_url(url, eng, expected):
    assert sc.container_url(url, eng) == expected


def test_allow_list_drops_a_host_its_dot_form_covers():
    assert sc.allow_list(["chatgpt.com", ".chatgpt.com", "Pypi.org ", "pypi.org", ""]) == [".chatgpt.com", "pypi.org"]


def test_squid_conf_ports():
    conf = sc.squid_conf([8787, 443, 443])
    assert "acl allowed_ports port 443 8787" in conf and "@PORTS@" not in conf
    assert 'dstdomain -n "/etc/squid/allowed.txt"' in conf


def test_image_tag_is_stable_and_follows_the_files():
    assert image_tag() == image_tag()
    assert image_tag().startswith("localhost/mush-agent:")


def args_for(kind, tmp_path, **extra):
    call = sc.Call(kind, ["true"], "img", trail=None if kind is sc.Kind.COLLECT else tmp_path, **extra)
    return sc.container_args(call, DOCKER, "n", "net", "http://p:3128", None)


def mount(args):
    return [args[i + 1] for i, a in enumerate(args) if a == "-v"]


def test_reader_mounts_the_trail_read_only(tmp_path):
    args = args_for(sc.Kind.READER, tmp_path)
    assert mount(args) == [f"{tmp_path}:/trail:ro"]
    for flag in ("--read-only", "--cap-drop", "no-new-privileges", "--pids-limit", "--memory", "--rm"):
        assert flag in args
    assert "HTTPS_PROXY=http://p:3128" in args and "NO_PROXY=localhost,127.0.0.1" in args


@pytest.mark.parametrize("kind", [sc.Kind.WRITER, sc.Kind.TESTER, sc.Kind.INSTALL])
def test_writing_kinds_mount_read_write(tmp_path, kind):
    assert mount(args_for(kind, tmp_path)) == [f"{tmp_path}:/trail"]


def test_collect_mounts_nothing(tmp_path):
    assert mount(args_for(sc.Kind.COLLECT, tmp_path)) == []
    with pytest.raises(sandbox.SandboxError, match="mounts nothing"):
        sc.container_args(sc.Call(sc.Kind.COLLECT, [], "img", trail=tmp_path), DOCKER, "n", "net", None, None)


def test_gate_output_and_misuse(tmp_path):
    gate = sc.Call(sc.Kind.GATE, [], "img", trail=tmp_path, output=tmp_path / "out")
    assert mount(sc.container_args(gate, DOCKER, "n", "none", None, None))[-1] == f"{tmp_path / 'out'}:/out"
    with pytest.raises(sandbox.SandboxError, match="only a gate"):
        args_for(sc.Kind.WRITER, tmp_path, output=tmp_path)
    with pytest.raises(sandbox.SandboxError, match="needs a trail"):
        sc.container_args(sc.Call(sc.Kind.READER, [], "img"), DOCKER, "n", "net", None, None)


def test_token_variable_is_passed_by_name_only(tmp_path):
    staged = logins.stage("claude", tmp_path, environ={"CLAUDE_CODE_OAUTH_TOKEN": "secret-value"})
    args = sc.container_args(sc.Call(sc.Kind.READER, [], "img", trail=tmp_path), DOCKER, "n", "net", None, staged)
    assert "CLAUDE_CODE_OAUTH_TOKEN" in args and not any("secret-value" in a for a in args)
    assert staged.mounts() == []


CONFIG = """
[defaults]
base_url = "http://localhost:8787"
[models]
claude = { cli = "claude", model = "m" }
gpt    = { cli = "codex", model = "m", base_url = "http://127.0.0.1:8787/v1" }
grok   = { cli = "cursor", model = "m", login = "wsl:~/.config/cursor/auth.json" }
[sandbox]
install_hosts = ["pypi.org"]
"""


def conf(text=CONFIG) -> cfg.Config:
    data = tomllib.loads(text)
    assert cfg.validate(data) == []
    return cfg.Config(None, data)


def test_network_per_agent_and_kind():
    c = conf()
    claude = sandbox.network_for(c, DOCKER, sc.Kind.READER, "claude")
    assert claude.hosts == ["host.docker.internal"] and claude.ports == [443, 8787]
    assert claude.env == {"ANTHROPIC_BASE_URL": "http://host.docker.internal:8787"}
    gpt = sandbox.network_for(c, DOCKER, sc.Kind.WRITER, "gpt")
    assert gpt.base_url == "http://host.docker.internal:8787/v1" and gpt.env == {}
    assert sandbox.network_for(c, DOCKER, sc.Kind.READER, "grok").hosts == [".cursor.sh", ".cursor.com"]
    assert sandbox.network_for(c, DOCKER, sc.Kind.COLLECT, "claude").hosts == [
        "host.docker.internal", "api.anthropic.com", "mcp-proxy.anthropic.com"]
    assert sandbox.network_for(c, DOCKER, sc.Kind.INSTALL).hosts == ["pypi.org"]
    assert sandbox.network_for(conf(""), DOCKER, sc.Kind.INSTALL).hosts == sc.INSTALL_HOSTS
    assert sandbox.network_for(c, DOCKER, sc.Kind.GATE).hosts == []
    with pytest.raises(sandbox.SandboxError, match="only through Headroom"):
        sandbox.network_for(conf('[models]\nc = { cli = "claude", model = "m" }'), DOCKER, sc.Kind.READER, "c")
    with pytest.raises(sandbox.SandboxError, match="not proved"):
        sandbox.network_for(c, DOCKER, sc.Kind.COLLECT, "gpt")


@pytest.mark.parametrize("text, error", [
    ('[models]\na = { api = "openai", model = "m", login = "x" }',
     'models.a.login: a path to the CLI\'s login file ("wsl:~/..." inside WSL), only for CLI models'),
    ('[sandbox]\ninstall_hosts = "pypi.org"',
     'sandbox.install_hosts: a list of host names, e.g. ["pypi.org", ".npmjs.org"]'),
    ('[sandbox]\ninstall_hosts = ["https://pypi.org/simple"]',
     'sandbox.install_hosts: a list of host names, e.g. ["pypi.org", ".npmjs.org"]'),
])
def test_config_errors(text, error):
    assert cfg.validate(tomllib.loads(text)) == [error]


def login_file(tmp_path: Path, text: str = '{"token": "old"}') -> Path:
    path = tmp_path / "home" / "auth.json"
    path.parent.mkdir(parents=True)
    path.write_text(text, encoding="utf-8")
    return path


def test_refreshed_login_is_written_back(tmp_path):
    host = login_file(tmp_path)
    staged = logins.stage("codex", tmp_path / "call", str(host), environ={})
    assert (tmp_path / "call" / "in").read_text(encoding="utf-8") == '{"token": "old"}'
    assert staged.env() == {"MUSH_LOGIN": ".codex/auth.json"}
    assert staged.write_back() == "no login came back (the call was killed or the CLI removed it)"
    (tmp_path / "call" / "out" / "login").write_text('{"token": "old"}', encoding="utf-8")
    assert staged.write_back() == "unchanged"
    (tmp_path / "call" / "out" / "login").write_text('{"token": "new"}', encoding="utf-8")
    assert staged.write_back() == "refreshed login written back"
    assert host.read_text(encoding="utf-8") == '{"token": "new"}'
    assert not list(host.parent.glob("*.mush-tmp"))


def test_host_login_changed_during_the_call_wins(tmp_path):
    host = login_file(tmp_path)
    staged = logins.stage("codex", tmp_path / "call", str(host), environ={})
    host.write_text('{"token": "from another session"}', encoding="utf-8")
    (tmp_path / "call" / "out" / "login").write_text('{"token": "new"}', encoding="utf-8")
    assert staged.write_back() == "the host login changed during the call; kept the host file"
    assert host.read_text(encoding="utf-8") == '{"token": "from another session"}'


def test_empty_returned_login_is_ignored(tmp_path):
    host = login_file(tmp_path)
    staged = logins.stage("codex", tmp_path / "call", str(host), environ={})
    (tmp_path / "call" / "out" / "login").write_text("  \n", encoding="utf-8")
    assert staged.write_back() == "the returned login is empty; kept the host file"
    assert host.read_text(encoding="utf-8") == '{"token": "old"}'


def test_missing_login_says_how_to_fix(tmp_path):
    with pytest.raises(logins.LoginError, match="set `login` for the agent in mush.toml or set CURSOR_API_KEY"):
        logins.stage("cursor", tmp_path, str(tmp_path / "none.json"), environ={})


def test_wsl_login_is_read_and_written_through_wsl(tmp_path, monkeypatch):
    calls = []

    def fake(*args, data=None):
        calls.append((args, data))
        return type("R", (), {"returncode": 0, "stdout": b'{"t": 1}'})()

    monkeypatch.setattr(logins, "_wsl", fake)
    staged = logins.stage("cursor", tmp_path, "wsl:~/.config/cursor/auth.json", environ={})
    assert calls[0][0] == ("sh", "-c", 'cat "$HOME/.config/cursor/auth.json"')
    (tmp_path / "out" / "login").write_bytes(b'{"t": 2}')
    assert staged.write_back() == "refreshed login written back"
    script = calls[-1][0][2]
    assert 'cat > "$HOME/.config/cursor/auth.json.mush-tmp"' in script and "umask 077" in script
    assert calls[-1][1] == b'{"t": 2}'


def test_the_agent_image_runs_as_amd64_and_a_gate_image_keeps_the_host_platform(tmp_path):
    """D20: cursor-agent and uv in the image are x86-64; an Apple-chip Mac must run the image under emulation."""
    def platform(image, kind=sc.Kind.READER):
        args = sc.container_args(sc.Call(kind, [], image, trail=tmp_path), DOCKER, "n", "net", None, None)
        return args[args.index("--platform") + 1] if "--platform" in args else None

    assert platform(image_tag()) == "linux/amd64"
    assert platform("localhost/mush-gate:abc", sc.Kind.GATE) is None
    assert platform("localhost/mush-agent-other:1") is None


NL = chr(10)
DENIED = "1 0 10.0.0.2 TCP_DENIED/403 0 CONNECT example.com:443 - HIER_NONE/- -"


def proxy_with_log(tmp_path, text):
    """A proxy whose engine records its commands; `cp` writes `text` as the copied access.log (None: no file)."""
    from types import SimpleNamespace

    calls = []

    def run(*args, check=True, timeout=120):
        calls.append(args)
        if args[0] == "cp" and text is not None:
            Path(args[2]).write_text(text, encoding="utf-8")
        return SimpleNamespace(stdout="", returncode=0)
    proxy = sc._Proxy.__new__(sc._Proxy)
    proxy.eng, proxy.name, proxy.work = SimpleNamespace(run=run), "p", tmp_path
    return proxy, calls


def test_the_proxy_log_is_read_after_squid_stops(tmp_path):
    """CI sandbox job, 2026-12-01, 12-02 and 12-03: reads of a running squid missed the TCP_DENIED line, even when
    they waited until the log stopped growing. squid writes every line on shutdown, so stop it, then copy the log."""
    proxy, calls = proxy_with_log(tmp_path, DENIED + NL + "not a log line" + NL)
    assert proxy.log() == ["TCP_DENIED/403 CONNECT example.com:443"]
    assert [c[0] for c in calls] == ["exec", "wait", "cp"] and calls[2][1] == "p:/var/log/squid/access.log"
    assert "kill -TERM $(pidof squid)" in calls[0]


def test_no_proxy_log_is_no_lines(tmp_path):
    proxy, _ = proxy_with_log(tmp_path, None)
    assert proxy.log() == []


@pytest.mark.parametrize("kind", [sc.Kind.READER, sc.Kind.WRITER])
def test_the_skills_folder_is_mounted_read_only(tmp_path, kind):
    skills = tmp_path / "skills"
    args = args_for(kind, tmp_path, skills=skills)
    assert f"{skills}:/mush/skills:ro" in mount(args)


@pytest.mark.parametrize("kind", [sc.Kind.COLLECT, sc.Kind.GATE])
def test_collect_and_gate_mount_no_skills(tmp_path, kind):
    with pytest.raises(sandbox.SandboxError, match="mounts no skills"):
        args_for(kind, tmp_path, skills=tmp_path)


def test_the_gate_files_are_mounted_read_only_for_a_writer(tmp_path):
    gate = tmp_path / "gate-files"
    assert f"{gate}:/mush/gate:ro" in mount(args_for(sc.Kind.WRITER, tmp_path, gate=gate))
    with pytest.raises(sandbox.SandboxError, match="mounts no gate files"):
        args_for(sc.Kind.GATE, tmp_path, gate=gate)
