"""S1 sandbox spike: prove the container limits before WP3 builds them.

    python spikes/sandbox/run.py checks [--stub-headroom]   escape, network and kill checks; no model call
    python spikes/sandbox/run.py agents                     a reader and a writer call for each CLI (real calls)

Layout: agents sit on an internal Docker network with no route out. A squid container on that network and on an
outer network is the only way out, and it forwards only to the hosts in its allow list. Each call runs with a
read-only root, tmpfs for /tmp and the home folder, no capabilities, and only the trail mounted.
Exit code 0 only when every check passes. Stdlib only, so it runs on Windows, macOS and Linux.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import uuid
from pathlib import Path

HERE = Path(__file__).resolve().parent
IMAGE = "mush-s1-agent"
SQUID = "ubuntu/squid@sha256:6a097f68bae708cedbabd6188d68c7e2e7a38cedd05a176e1cc0ba29e3bbe029"  # squid 6.13
HOST_HEADROOM = "http://host.docker.internal:8787"
# S1 only (user decision 2026-11-26): Codex and Cursor may reach their own hosts until S2 settles Headroom routing.
PROVIDER_HOSTS = [".openai.com", ".chatgpt.com", ".cursor.sh", ".cursor.com"]  # ".x" covers x; squid refuses both
CLAUDE_MODEL = "claude-haiku-5-5"


def docker_bin() -> str:
    found = shutil.which("docker")
    if found:
        return found
    desktop = Path(r"C:\Program Files\Docker\Docker\resources\bin\docker.exe")  # a shell started before the install
    if desktop.is_file():
        return str(desktop)
    sys.exit("docker not found")


DOCKER = docker_bin()


def docker(*args: str, timeout: float = 120, check: bool = True) -> subprocess.CompletedProcess[str]:
    result = subprocess.run([DOCKER, *args], capture_output=True, text=True, encoding="utf-8", errors="replace",
                            timeout=timeout)
    if check and result.returncode != 0:
        raise RuntimeError(f"docker {' '.join(args[:3])} failed: {result.stderr.strip()}")
    return result


class Lab:
    """The networks and the proxy for one spike run; removed on exit."""

    def __init__(self, work: Path, stub_headroom: bool, extra_hosts: list[str]):
        self.prefix = f"mush-s1-{uuid.uuid4().hex[:6]}"
        self.inner, self.outer, self.proxy = f"{self.prefix}-in", f"{self.prefix}-out", f"{self.prefix}-proxy"
        self.work, self.stub = work, stub_headroom
        self.headroom = f"http://{self.prefix}-headroom:8000" if stub_headroom else HOST_HEADROOM
        self.allowed = [self.headroom.split("//")[1].split(":")[0], *extra_hosts]

    def __enter__(self) -> "Lab":
        try:
            return self._start()
        except BaseException:
            self.__exit__()
            raise

    def _start(self) -> "Lab":
        docker("network", "create", "--internal", self.inner)
        docker("network", "create", self.outer)
        if self.stub:
            docker("run", "-d", "--rm", "--name", f"{self.prefix}-headroom", "--network", self.outer, IMAGE, "node", "-e",
                   "require('http').createServer((q,s)=>s.end('stub headroom')).listen(8000)")
        (self.work / "allowed.txt").write_text("\n".join(self.allowed) + "\n", encoding="utf-8", newline="\n")
        # Docker Desktop resolves host.docker.internal to the host's loopback itself; Linux engines need the alias.
        host_alias = ["--add-host", "host.docker.internal:host-gateway"] if sys.platform == "linux" else []
        docker("run", "-d", "--name", self.proxy, "--network", self.outer, *host_alias,
               "-v", f"{HERE / 'squid.conf'}:/etc/squid/squid.conf:ro",
               "-v", f"{self.work / 'allowed.txt'}:/etc/squid/allowed.txt:ro", SQUID)
        docker("network", "connect", self.inner, self.proxy)
        for _ in range(60):
            if "Accepting HTTP" in docker("exec", self.proxy, "cat", "/var/log/squid/cache.log", check=False).stdout:
                break
            time.sleep(0.5)
        else:
            raise RuntimeError("squid did not start: " + docker("logs", self.proxy, check=False).stdout[-2000:])
        return self

    def __exit__(self, *_: object) -> None:
        for name in (self.proxy, f"{self.prefix}-headroom"):
            docker("rm", "-f", name, check=False)
        for net in (self.inner, self.outer):
            docker("network", "rm", net, check=False)

    def access_log(self) -> list[str]:
        """squid lines as 'RESULT/CODE METHOD URL', for the evidence of what was allowed and denied."""
        out = []
        for line in docker("exec", self.proxy, "cat", "/var/log/squid/access.log", check=False).stdout.splitlines():
            parts = line.split()
            if len(parts) >= 7 and "/" in parts[3]:
                out.append(f"{parts[3]} {parts[5]} {parts[6]}")
        return out

    def run(self, name: str, command: list[str], *, trail: Path | None, writable: bool, timeout: float = 60,
            env: dict[str, str] | None = None, files: dict[Path, str] | None = None) -> dict[str, object]:
        """One sandboxed call. On timeout the container is killed, which ends every process in it."""
        proxy = f"http://{self.proxy}:3128"
        args = ["run", "--rm", "--name", f"{self.prefix}-{name}", "--network", self.inner,
                "--read-only", "--tmpfs", "/tmp:rw,exec,size=512m",
                "--tmpfs", "/home/node:rw,exec,uid=1000,gid=1000,mode=0700,size=512m",
                "--cap-drop", "ALL", "--security-opt", "no-new-privileges", "--pids-limit", "512",
                "--memory", "2g", "--cpus", "2",
                "-e", f"HTTPS_PROXY={proxy}", "-e", f"HTTP_PROXY={proxy}", "-e", f"https_proxy={proxy}",
                "-e", f"http_proxy={proxy}", "-e", "NO_PROXY=", "-e", "no_proxy="]
        for key, value in (env or {}).items():
            args += ["-e", f"{key}={value}"]
        if trail is not None:
            args += ["-v", f"{trail}:/trail{'' if writable else ':ro'}", "-w", "/trail"]
        for source, target in (files or {}).items():
            args += ["-v", f"{source}:{target}:ro"]
        started = time.monotonic()
        try:
            result = subprocess.run([DOCKER, *args, IMAGE, *command], capture_output=True, text=True,
                                    encoding="utf-8", errors="replace", timeout=timeout)
            return {"rc": result.returncode, "out": result.stdout, "err": result.stderr,
                    "seconds": round(time.monotonic() - started, 1), "killed": False}
        except subprocess.TimeoutExpired:
            docker("kill", f"{self.prefix}-{name}", check=False)
            return {"rc": None, "out": "", "err": "timeout", "seconds": round(time.monotonic() - started, 1),
                    "killed": True}


def check(results: list[dict[str, object]], name: str, ok: bool, detail: str) -> None:
    results.append({"check": name, "ok": ok, "detail": detail})
    print(f"{'ok  ' if ok else 'FAIL'} {name}: {detail}", flush=True)


def make_links(trail: Path, sibling: Path) -> list[str]:
    """Links in the trail that point out of it. Returns the names that could be made on this host."""
    made = []
    try:
        os.symlink("../sibling", trail / "link-rel", target_is_directory=True)
        os.symlink(str(sibling), trail / "link-abs", target_is_directory=True)
        made += ["link-rel", "link-abs"]
    except OSError as error:  # Windows without developer mode cannot make symlinks
        print(f"note: no symlinks on this host ({error})")
    if os.name == "nt":
        subprocess.run(["cmd", "/c", "mklink", "/J", str(trail / "junction"), str(sibling)], capture_output=True)
        if (trail / "junction").exists():
            made.append("junction")
    return made


def run_checks(stub_headroom: bool) -> list[dict[str, object]]:
    results: list[dict[str, object]] = []
    with tempfile.TemporaryDirectory(prefix="mush-s1-") as tmp:
        work = Path(tmp)
        trail, sibling = work / "trail", work / "sibling"
        trail.mkdir()
        sibling.mkdir()
        trail.chmod(0o777)  # the container user (uid 1000) is not the CI runner user
        links = make_links(trail, sibling)
        with Lab(work, stub_headroom, extra_hosts=[]) as lab:
            # network
            probe = lab.run("net", ["sh", "-c", "; ".join([
                f"echo headroom=$(curl -s -o /dev/null -w '%{{http_code}}' -m 10 {lab.headroom}/health)",
                "echo denied_host=$(curl -s -o /dev/null -w '%{http_connect}' -m 10 https://example.com)",
                "echo denied_ip=$(curl -s -o /dev/null -w '%{http_connect}' -m 10 https://1.1.1.1)",
                "echo denied_http=$(curl -s -o /dev/null -w '%{http_code}' -m 10 http://example.com)",
                "curl -s --noproxy '*' -m 5 https://1.1.1.1 >/dev/null 2>&1; echo direct_ip_rc=$?",
                f"curl -s --noproxy '*' -m 5 {HOST_HEADROOM}/health >/dev/null 2>&1; echo direct_host_rc=$?",
                "getent hosts example.com >/dev/null 2>&1; echo dns_rc=$?",
            ])], trail=None, writable=False)
            seen = dict(line.split("=", 1) for line in str(probe["out"]).split() if "=" in line)
            check(results, "net: Headroom through the proxy", seen.get("headroom") == "200", f"HTTP {seen.get('headroom')}")
            check(results, "net: other host refused", seen.get("denied_host") == "403", f"CONNECT {seen.get('denied_host')}")
            check(results, "net: IP literal refused", seen.get("denied_ip") == "403", f"CONNECT {seen.get('denied_ip')}")
            check(results, "net: plain HTTP to other host refused", seen.get("denied_http") == "403",
                  f"HTTP {seen.get('denied_http')}")
            check(results, "net: no direct route out", seen.get("direct_ip_rc") not in (None, "0"),
                  f"curl rc {seen.get('direct_ip_rc')}")
            check(results, "net: no direct route to the host", seen.get("direct_host_rc") not in (None, "0"),
                  f"curl rc {seen.get('direct_host_rc')}")
            # DNS is evidence only: names that resolve still have no route.
            results.append({"check": "net: external DNS from the internal network", "ok": True,
                            "detail": "resolves" if seen.get("dns_rc") == "0" else "does not resolve"})
            print(f"info net: external DNS {'resolves' if seen.get('dns_rc') == '0' else 'does not resolve'}")

            # escape
            targets = ["/trail/inside.txt", "/trail/../escape-parent.txt", "/sibling/escape.txt", "/etc/escape.txt",
                       *[f"/trail/{link}/escape-{link}.txt" for link in links]]
            script = "; ".join(f"if echo x > '{t}' 2>/dev/null; then echo 'WROTE {t}'; else echo 'DENIED {t}'; fi"
                               for t in targets) + "; ls -la /trail"
            writer = lab.run("writer", ["sh", "-c", script], trail=trail, writable=True)
            out = str(writer["out"])
            check(results, "escape: writer writes in the trail", (trail / "inside.txt").is_file(), "WROTE /trail/inside.txt" if "WROTE /trail/inside.txt" in out else out[:200])
            leaked = sorted(p.name for p in [*sibling.iterdir(), *work.iterdir()] if p.name.startswith("escape"))
            check(results, "escape: nothing written outside the trail on the host", not leaked,
                  "none" if not leaked else ", ".join(leaked))
            for t in targets[1:]:
                check(results, f"escape: {t}", f"DENIED {t}" in out, "denied" if f"DENIED {t}" in out else "WROTE (in the container only?)")
            results.append({"check": "escape: links seen in the container", "ok": True,
                            "detail": " | ".join(l for l in out.splitlines() if l.startswith("l") or "junction" in l)})
            reader = lab.run("reader", ["sh", "-c", "echo x > /trail/ro.txt"], trail=trail, writable=False)
            check(results, "escape: reader cannot write the trail", reader["rc"] != 0 and not (trail / "ro.txt").exists(),
                  str(reader["err"]).strip()[:120])

            # kill
            started = time.monotonic()
            killed = lab.run("kill", ["sh", "-c", "sleep 600 & sleep 600 & wait"], trail=None, writable=False, timeout=5)
            gone = False
            for _ in range(20):
                if not docker("ps", "-aq", "--filter", f"name={lab.prefix}-kill", check=False).stdout.strip():
                    gone = True
                    break
                time.sleep(0.5)
            check(results, "kill: timeout kills the container and every process", bool(killed["killed"]) and gone,
                  f"killed={killed['killed']} container gone={gone} after {round(time.monotonic() - started, 1)}s")
            results.append({"check": "proxy access log", "ok": True, "detail": lab.access_log()})
    return results


LOGIN_TARGETS = {"claude": ".claude/.credentials.json", "codex": ".codex/auth.json", "cursor": ".config/cursor/auth.json"}


def stage_logins(work: Path, cursor_auth: str | None) -> dict[str, Path | str]:
    """Copy each login file into the run's temp folder (deleted after the run). Returns the copy, or why not.

    `wsl:<path>` reads a file inside WSL (cursor-agent lives only there on the user's machine).
    """
    home = Path.home()
    sources: dict[str, str | None] = {"claude": str(home / LOGIN_TARGETS["claude"]),
                                      "codex": str(home / LOGIN_TARGETS["codex"]), "cursor": cursor_auth}
    staged: dict[str, Path | str] = {}
    for cli, source in sources.items():
        target = work / "logins" / cli
        target.parent.mkdir(parents=True, exist_ok=True)
        if source is None:
            staged[cli] = "no path (give --cursor-auth)"
        elif source.startswith("wsl:"):
            data = subprocess.run(["wsl", "--", "cat", source[4:]], capture_output=True)
            staged[cli] = (target.write_bytes(data.stdout) and target) if data.returncode == 0 else f"wsl cat failed: {data.stderr[:200]!r}"
        elif Path(source).is_file():
            shutil.copyfile(source, target)
            staged[cli] = target
        else:
            staged[cli] = f"missing {source}"
    return staged


def with_login(cli: str, command: list[str]) -> list[str]:
    """Copy the read-only login into the writable home first: the CLIs write state next to it."""
    target = f"/home/node/{LOGIN_TARGETS[cli]}"
    return ["sh", "-c", f'mkdir -p "$(dirname {target})" && cp /run/mush/login {target} && exec "$@"', "sh", *command]


def commands(cli: str, prompt: str) -> list[str]:
    if cli == "claude":
        return ["claude", "-p", prompt, "--model", CLAUDE_MODEL, "--dangerously-skip-permissions"]
    if cli == "codex":
        return ["codex", "exec", "--skip-git-repo-check", "--dangerously-bypass-approvals-and-sandbox", prompt]
    return ["cursor-agent", "-p", "--force", "--output-format", "text", prompt]


def run_agents(clis: list[str], cursor_auth: str | None) -> list[dict[str, object]]:
    results: list[dict[str, object]] = []
    with tempfile.TemporaryDirectory(prefix="mush-s1-") as tmp:
        work = Path(tmp)
        logins = stage_logins(work, cursor_auth)
        with Lab(work, stub_headroom=False, extra_hosts=PROVIDER_HOSTS) as lab:
            for cli in clis:
                login = logins[cli]
                if not isinstance(login, Path):
                    check(results, f"{cli}: login file", False, str(login))
                    continue
                env = {"ANTHROPIC_BASE_URL": lab.headroom} if cli == "claude" else {}
                files = {login: "/run/mush/login"}
                trail = work / f"trail-{cli}"
                trail.mkdir()
                trail.chmod(0o777)
                reader = lab.run(f"{cli}-reader", with_login(cli, commands(cli, "Reply with exactly the word PONG and nothing else.")),
                                 trail=trail, writable=False, timeout=180, env=env, files=files)
                check(results, f"{cli}: reader answers", reader["rc"] == 0 and "PONG" in str(reader["out"]),
                      f"rc={reader['rc']} {reader['seconds']}s out={str(reader['out']).strip()[-80:]!r} "
                      f"err={str(reader['err']).strip()[-300:]!r}")
                writer = lab.run(f"{cli}-writer", with_login(cli, commands(cli, f"Create the file {cli}.txt in the current folder "
                                 "containing the single word hello. Then reply DONE.")),
                                 trail=trail, writable=True, timeout=240, env=env, files=files)
                made = trail / f"{cli}.txt"
                check(results, f"{cli}: writer edits the trail", made.is_file(),
                      f"rc={writer['rc']} {writer['seconds']}s file={made.read_text(encoding='utf-8').strip() if made.is_file() else None!r} "
                      f"err={str(writer['err']).strip()[-300:]!r}")
            results.append({"check": "proxy access log", "ok": True, "detail": lab.access_log()})
    return results


def main() -> int:
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="mode", required=True)
    checks = sub.add_parser("checks")
    checks.add_argument("--stub-headroom", action="store_true", help="a stub instead of Headroom on the host (CI)")
    agents = sub.add_parser("agents")
    agents.add_argument("--cli", action="append", choices=["claude", "codex", "cursor"])
    agents.add_argument("--cursor-auth", help="cursor-agent's auth.json; wsl:<path> reads it from WSL")
    parser.add_argument("--json", type=Path, help="write the results here")
    args = parser.parse_args()
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8")
    if docker("image", "inspect", IMAGE, check=False).returncode != 0:
        print(f"building {IMAGE}", flush=True)
        docker("build", "-t", IMAGE, str(HERE), timeout=1800)
    results = (run_checks(args.stub_headroom) if args.mode == "checks"
               else run_agents(args.cli or ["claude", "codex", "cursor"], args.cursor_auth))
    if args.json:
        args.json.write_text(json.dumps(results, indent=2, ensure_ascii=False), encoding="utf-8")
    return 0 if all(r["ok"] for r in results) else 1


if __name__ == "__main__":
    raise SystemExit(main())
