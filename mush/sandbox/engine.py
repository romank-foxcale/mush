"""The container engine (docker or podman) and the image mush builds from mush/sandbox/image/."""

from __future__ import annotations

import hashlib
import os
import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

IMAGE_DIR = Path(__file__).resolve().parent / "image"
SQUID = "docker.io/ubuntu/squid@sha256:6a097f68bae708cedbabd6188d68c7e2e7a38cedd05a176e1cc0ba29e3bbe029"  # 6.13
LABEL = "mush.sandbox=1"
DESKTOP_DOCKER = Path(r"C:\Program Files\Docker\Docker\resources\bin\docker.exe")


class SandboxError(Exception):
    pass


def find_binary(name: str) -> str | None:
    found = shutil.which(name)
    if found:
        return found
    if name == "docker" and os.name == "nt" and DESKTOP_DOCKER.is_file():  # a shell started before the install
        return str(DESKTOP_DOCKER)
    return None


@dataclass
class Engine:
    name: str  # docker | podman
    binary: str

    @property
    def host_alias(self) -> str:
        """The name a container uses for the host machine."""
        return "host.containers.internal" if self.name == "podman" else "host.docker.internal"

    def host_alias_args(self) -> list[str]:
        """Docker Desktop (Windows, macOS) and podman know the host alias; a Linux docker engine needs it added.
        On Docker Desktop the alias reaches the host's loopback; adding host-gateway there would break that."""
        return ["--add-host", f"{self.host_alias}:host-gateway"] if self.name == "docker" and sys.platform == "linux" else []

    def user_args(self) -> list[str]:
        """On Linux and macOS the container runs as the host user, so files in the trail keep their owner."""
        if os.name == "nt":
            return []
        ids = f"{os.getuid()}:{os.getgid()}"
        return ["--userns", "keep-id", "--user", ids] if self.name == "podman" else ["--user", ids]

    def run(self, *args: str, timeout: float = 120, check: bool = True) -> subprocess.CompletedProcess[str]:
        try:
            result = subprocess.run([self.binary, *args], capture_output=True, text=True, encoding="utf-8",
                                    errors="replace", timeout=timeout)
        except subprocess.TimeoutExpired as error:
            raise SandboxError(f"{self.name} {' '.join(args[:2])} timed out after {timeout}s") from error
        if check and result.returncode != 0:
            raise SandboxError(f"{self.name} {' '.join(args[:2])} failed: {result.stderr.strip()[-1000:]}")
        return result


def find_engine(name: str = "docker") -> Engine:
    binary = find_binary(name)
    if binary is None:
        raise SandboxError(f"{name} not found; install it or set [sandbox] engine")
    return Engine(name, binary)


# The agent image is x86-64 only: cursor-agent and uv come as pinned x86-64 downloads. On an arm64 host (a Mac
# with an Apple chip) the engine builds and runs it as amd64 under emulation (D20).
AGENT_REPO = "localhost/mush-agent"
AGENT_PLATFORM = "linux/amd64"


def image_tag() -> str:
    """mush-agent:<hash of the image folder>: a change to the Dockerfile or its files gives a new tag."""
    digest = hashlib.sha256()
    for path in sorted(IMAGE_DIR.iterdir()):
        if path.is_file() and path.name != "squid.conf":
            digest.update(path.name.encode() + b"\0" + path.read_bytes().replace(b"\r\n", b"\n") + b"\0")
    return f"{AGENT_REPO}:{digest.hexdigest()[:12]}"


def ensure_image(eng: Engine, timeout: float = 1800) -> str:
    tag = image_tag()
    if eng.run("image", "inspect", tag, check=False).returncode != 0:
        eng.run("build", "--platform", AGENT_PLATFORM, "--label", LABEL, "-t", tag, str(IMAGE_DIR), timeout=timeout)
    return tag


def cleanup(eng: Engine) -> None:
    """Remove containers and networks a killed mush run left behind."""
    for line in eng.run("ps", "-aq", "--filter", f"label={LABEL}", check=False).stdout.split():
        eng.run("rm", "-f", line, check=False)
    for line in eng.run("network", "ls", "-q", "--filter", f"label={LABEL}", check=False).stdout.split():
        eng.run("network", "rm", line, check=False)
