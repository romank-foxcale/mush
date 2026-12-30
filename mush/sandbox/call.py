"""One sandboxed call (SPEC: Sandbox; plan D1, D2, D11, D12).

| kind            | mounts                     | network                                                   |
|-----------------|----------------------------|-----------------------------------------------------------|
| reader          | trail read-only            | through the proxy: Headroom (Cursor: its hosts instead)   |
| writer, tester  | trail read-write           | the same                                                  |
| install         | trail read-write           | through the proxy: package registries only                |
| gate            | a copy of the trail        | none, or only the given services network                  |
| collect         | nothing                    | through the proxy: Headroom and the connector hosts       |

A proxied call gets its own internal network and its own squid container; nothing is shared between calls.
Every container has a read-only root, tmpfs for /tmp and the home folder, no capabilities and resource limits.
A timeout, no output for `idle` seconds or Ctrl+C kills the container, which ends every process in it.
"""

from __future__ import annotations

import enum
import os
import subprocess
import tempfile
import threading
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

from mush.sandbox import clean, logins, writer
from mush.sandbox.engine import AGENT_PLATFORM, AGENT_REPO, IMAGE_DIR, LABEL, SQUID, Engine, SandboxError

HOME = "/home/node"
SESSION_DIRS = {"claude": ".claude/projects", "codex": ".codex/sessions"}  # where each CLI keeps its sessions
# free mode: the session folder is mounted here, and the command links the CLI's folder to it after the login is in
# place (a mount inside the home would make docker create ~/.claude as root, and the login copy would fail)
SESSION_MOUNT = "/run/mush/session"
HANDOFF_MOUNT = "/mush/handoffs"
SKILLS_MOUNT = "/mush/skills"
GATE_MOUNT = "/mush/gate"  # the gate files of the run's repos (Dockerfile, lock files), read-only: a writer sees what the gate runs
INSTALL_HOSTS = ["pypi.org", "files.pythonhosted.org", "registry.npmjs.org", "crates.io", "static.crates.io",
                 "index.crates.io", "proxy.golang.org", "sum.golang.org"]
CURSOR_HOSTS = [".cursor.sh", ".cursor.com"]  # D11: Cursor cannot use Headroom
CLAUDE_CONNECTOR_HOSTS = ["api.anthropic.com", "mcp-proxy.anthropic.com"]  # S3
LOCAL = {"localhost", "127.0.0.1", "::1", "0.0.0.0"}
QUIET = {"DISABLE_TELEMETRY": "1", "DISABLE_ERROR_REPORTING": "1", "DISABLE_AUTOUPDATER": "1"}


class Kind(enum.Enum):
    READER = "reader"
    WRITER = "writer"
    TESTER = "tester"
    INSTALL = "install"
    GATE = "gate"
    COLLECT = "collect"


WRITES = {Kind.WRITER, Kind.TESTER, Kind.INSTALL, Kind.GATE}


@dataclass
class Limits:
    memory: str = "4g"
    cpus: str = "2"
    pids: int = 1024
    tmp: str = "1g"


@dataclass
class Call:
    kind: Kind
    command: list[str]
    image: str
    trail: Path | None = None
    hosts: list[str] = field(default_factory=list)  # allowed hosts; "x" is exact, ".x" is x and its subdomains
    ports: list[int] = field(default_factory=lambda: [443])
    env: dict[str, str] = field(default_factory=dict)
    cli: str | None = None  # whose login to stage
    login: str | None = None  # the agent's `login` key from mush.toml
    services_network: str | None = None  # gate only
    output: Path | None = None  # gate only: a writable folder mounted at /out
    skills: Path | None = None  # the skills folder, mounted read-only at /mush/skills (not in a collect call or a gate)
    gate: Path | None = None  # the staged gate files, mounted read-only at /mush/gate (a reader or writer call only)
    session: Path | None = None  # free mode: a host folder for the CLI's sessions (SESSION_DIRS), kept between calls
    timeout: float = 600
    idle: float | None = None  # stop after this many seconds with no line on stdout (an agent CLI prints one per step)
    limits: Limits = field(default_factory=Limits)
    stdin: str | None = None  # sent to the command's standard input
    on_line: Callable[[str], bool] | None = None  # each stdout line as it comes; False stops the call
    handoffs: Path | None = None  # per-call copies of validated node artifacts


@dataclass
class Result:
    returncode: int | None  # None when killed
    stdout: str
    stderr: str
    seconds: float
    killed: bool  # by the timeout
    login: str = ""  # what happened to the login
    proxy_log: list[str] = field(default_factory=list)  # 'RESULT/CODE METHOD URL' lines from squid
    stopped: bool = False  # on_line asked to stop
    idle: bool = False  # killed because nothing came for `Call.idle` seconds


def container_url(url: str, eng: Engine) -> str:
    """A base URL as the container sees it: a local host becomes the engine's host alias."""
    parts = urlsplit(url)
    if parts.hostname in LOCAL:
        port = f":{parts.port}" if parts.port else ""
        return urlunsplit((parts.scheme, f"{eng.host_alias}{port}", parts.path, parts.query, parts.fragment))
    return url


def host_and_port(url: str) -> tuple[str, int]:
    parts = urlsplit(url)
    if not parts.hostname:
        raise SandboxError(f"not a URL: {url}")
    return parts.hostname, parts.port or (443 if parts.scheme == "https" else 80)


def allow_list(hosts: list[str]) -> list[str]:
    """squid refuses both 'x' and '.x' in one list; '.x' already covers x."""
    unique = sorted(set(h.strip().lower() for h in hosts if h.strip()))
    return [h for h in unique if not (not h.startswith(".") and f".{h}" in unique)]


def squid_conf(ports: list[int]) -> str:
    text = (IMAGE_DIR / "squid.conf").read_text(encoding="utf-8")
    return text.replace("@PORTS@", " ".join(str(p) for p in sorted(set(ports))))


def container_args(call: Call, eng: Engine, name: str, network: str, proxy: str | None,
                   staged: logins.Staged | None) -> list[str]:
    """The `run` arguments for the call's container (no image or command)."""
    limits = call.limits
    args = ["run", "--rm", *(["-i"] if call.stdin is not None else []), "--name", name, "--label", LABEL,
            *clean.owner_args(), "--network", network,
            "--read-only", "--tmpfs", f"/tmp:rw,exec,size={limits.tmp}",
            "--tmpfs", f"{HOME}:rw,exec,size={limits.tmp},mode=1777",
            "--cap-drop", "ALL", "--security-opt", "no-new-privileges",
            "--pids-limit", str(limits.pids), "--memory", limits.memory, "--cpus", limits.cpus,
            "-e", f"HOME={HOME}", *eng.user_args()]
    if call.image.startswith((AGENT_REPO + ":", writer.REPO + ":")):  # a gate image keeps the host's own platform
        args += ["--platform", AGENT_PLATFORM]
    env: dict[str, str | None] = {**QUIET, **call.env}
    if proxy:
        env.update({"HTTPS_PROXY": proxy, "HTTP_PROXY": proxy, "https_proxy": proxy, "http_proxy": proxy,
                    "NO_PROXY": "localhost,127.0.0.1", "no_proxy": "localhost,127.0.0.1"})
    if staged:
        env.update(staged.env())
        args += staged.mounts()
    for key, value in env.items():
        args += ["-e", key if value is None else f"{key}={value}"]
    if call.kind is Kind.COLLECT:
        if call.trail is not None:
            raise SandboxError("a collect call mounts nothing")
    elif call.trail is None:
        raise SandboxError(f"a {call.kind.value} call needs a trail")
    else:
        mode = "" if call.kind in WRITES else ":ro"
        args += ["-v", f"{call.trail}:/trail{mode}", "-w", "/trail"]
    if call.handoffs is not None:
        if call.kind not in (Kind.READER, Kind.WRITER):
            raise SandboxError(f"a {call.kind.value} call mounts no handoffs")
        args += ["-v", f"{call.handoffs}:{HANDOFF_MOUNT}:ro"]
    if call.skills is not None:
        if call.kind in (Kind.COLLECT, Kind.GATE):
            raise SandboxError(f"a {call.kind.value} call mounts no skills")
        args += ["-v", f"{call.skills}:{SKILLS_MOUNT}:ro"]
    if call.gate is not None:
        if call.kind in (Kind.COLLECT, Kind.GATE):
            raise SandboxError(f"a {call.kind.value} call mounts no gate files")
        args += ["-v", f"{call.gate}:{GATE_MOUNT}:ro"]
    if call.session is not None:
        if call.cli not in SESSION_DIRS:
            raise SandboxError(f"{call.cli} keeps no session mush can resume")
        args += ["-v", f"{call.session}:{SESSION_MOUNT}"]
    if call.output is not None:
        if call.kind is not Kind.GATE:
            raise SandboxError("only a gate has an output folder")
        args += ["-v", f"{call.output}:/out"]
    return args


class _Proxy:
    """An internal network and a squid container that is its only way out."""

    def __init__(self, eng: Engine, prefix: str, hosts: list[str], ports: list[int], work: Path):
        self.eng, self.prefix = eng, prefix
        self.inner, self.outer, self.name = f"{prefix}-in", f"{prefix}-out", f"{prefix}-proxy"
        self.hosts, self.ports, self.work = allow_list(hosts), ports, work

    def start(self) -> str:
        self.eng.run("network", "create", "--internal", "--label", LABEL, *clean.owner_args(), self.inner)
        self.eng.run("network", "create", "--label", LABEL, *clean.owner_args(), self.outer)
        (self.work / "allowed.txt").write_text("\n".join(self.hosts) + "\n", encoding="utf-8", newline="\n")
        (self.work / "squid.conf").write_text(squid_conf(self.ports), encoding="utf-8", newline="\n")
        self.eng.run("run", "-d", "--name", self.name, "--label", LABEL, *clean.owner_args(), "--network", self.outer,
                     *self.eng.host_alias_args(),
                     "-v", f"{self.work / 'squid.conf'}:/etc/squid/squid.conf:ro",
                     "-v", f"{self.work / 'allowed.txt'}:/etc/squid/allowed.txt:ro", SQUID, timeout=300)
        self.eng.run("network", "connect", self.inner, self.name)
        for _ in range(120):
            log = self.eng.run("exec", self.name, "cat", "/var/log/squid/cache.log", check=False).stdout
            if "Accepting HTTP" in log:
                return f"http://{self.name}:3128"
            if "FATAL" in log:
                raise SandboxError(f"the proxy did not start: {log[-800:]}")
            time.sleep(0.25)
        raise SandboxError("the proxy did not start in 30 s")

    def log(self) -> list[str]:
        """The access lines of the call. squid writes a request's line when the request ends, so stop squid first: on
        shutdown it ends every connection and writes every line. Then copy the log out of the stopped container.
        A denied request is `TCP_DENIED/403`, or `TCP_DENIED_ABORTED/403` when the client closed before the error
        page was sent (the CI flake of 2026-12-01 to 12-03: the line was there with the other code; found by
        running the test 20 times in CI). The signal goes to squid itself: PID 1 is the image's bash entrypoint,
        which does not pass TERM on (`docker stop` waited its full 10 s; a TERM to squid takes about 3 s)."""
        self.eng.run("exec", self.name, "sh", "-c", "kill -TERM $(pidof squid)", check=False)
        try:
            self.eng.run("wait", self.name, timeout=15, check=False)
        except SandboxError:  # still running: copy what it wrote so far
            pass
        target = self.work / "access.log"
        self.eng.run("cp", f"{self.name}:/var/log/squid/access.log", str(target), check=False)
        lines = target.read_text(encoding="utf-8", errors="replace") if target.is_file() else ""
        out = []
        for line in lines.splitlines():
            parts = line.split()
            if len(parts) >= 7 and "/" in parts[3]:
                out.append(f"{parts[3]} {parts[5]} {parts[6]}")
        return out

    def stop(self) -> None:
        self.eng.run("rm", "-f", "-v", self.name, check=False)  # -v: the squid image makes 2 anonymous volumes
        for network in (self.inner, self.outer):
            self.eng.run("network", "rm", network, check=False)


def engine_env(call: Call) -> dict[str, str] | None:
    """The environment of the engine process. A variable passed by name only (`-e NAME`, an API key) and not set
    here is taken from the password store (`mush key`); its value never goes on a command line."""
    from mush import keys
    missing = [k for k, v in call.env.items() if v is None and not os.environ.get(k)]
    found = {k: v for k in missing if (v := keys.stored(k))}
    return {**os.environ, **found} if found else None


def _collect(process: subprocess.Popen[str], call: Call, kill: Callable[[], object]) -> tuple[str, str, dict[str, bool]]:
    """Feed stdin, read stdout line by line and stderr in the background; kill on timeout or when on_line says
    stop. Ctrl+C kills too, then goes on."""
    flags = {"timeout": False, "stopped": False, "idle": False}
    last = [time.monotonic()]
    ended = threading.Event()
    err: list[str] = []
    reader = threading.Thread(target=lambda: err.append(process.stderr.read()), daemon=True)
    reader.start()

    def on_timeout() -> None:
        flags["timeout"] = True
        kill()

    def watch() -> None:
        while not ended.wait(min(1.0, call.idle / 4)):
            if time.monotonic() - last[0] >= call.idle:
                flags["idle"] = True
                on_timeout()
                return

    timer = threading.Timer(call.timeout, on_timeout)
    timer.start()
    if call.idle:
        threading.Thread(target=watch, daemon=True).start()
    lines: list[str] = []
    try:
        if call.stdin is not None:
            try:
                process.stdin.write(call.stdin)
                process.stdin.close()
            except (BrokenPipeError, OSError):
                pass
        for line in process.stdout:
            lines.append(line)
            last[0] = time.monotonic()
            if call.on_line is not None and not flags["stopped"] and call.on_line(line.rstrip("\n")) is False:
                flags["stopped"] = True
                kill()
        process.wait()
    except KeyboardInterrupt:
        kill()
        process.wait()
        raise
    finally:
        ended.set()
        timer.cancel()
        reader.join(timeout=30)
    return "".join(lines), "".join(err), flags


def run(call: Call, eng: Engine) -> Result:
    """Run one call in its own container and return its output. Always cleans up."""
    prefix = f"mush-{uuid.uuid4().hex[:10]}"
    name = f"{prefix}-{call.kind.value}"
    proxied = call.kind is not Kind.GATE
    if not proxied and call.hosts:
        raise SandboxError("a gate has no network except its services network")
    with tempfile.TemporaryDirectory(prefix="mush-call-") as tmp:
        work = Path(tmp)
        staged = logins.stage(call.cli, work / "login", call.login) if call.cli else None
        proxy = _Proxy(eng, prefix, call.hosts, call.ports, work) if proxied else None
        started = time.monotonic()
        try:
            address = proxy.start() if proxy else None
            network = proxy.inner if proxy else (call.services_network or "none")
            args = [eng.binary, *container_args(call, eng, name, network, address, staged), call.image, *call.command]
            process = subprocess.Popen(args, stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=engine_env(call),
                                       stdin=subprocess.PIPE if call.stdin is not None else subprocess.DEVNULL,
                                       text=True, encoding="utf-8", errors="replace")
            out, err, flags = _collect(process, call, lambda: eng.run("kill", name, check=False))
            result = Result(None if flags["timeout"] else process.returncode, out, err,
                            round(time.monotonic() - started, 1), flags["timeout"], stopped=flags["stopped"],
                            idle=flags["idle"])
            result.proxy_log = proxy.log() if proxy else []
            if staged:
                result.login = staged.write_back()
            return result
        finally:
            eng.run("rm", "-f", name, check=False)
            if proxy:
                proxy.stop()
