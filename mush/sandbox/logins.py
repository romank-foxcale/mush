"""Agent logins in the sandbox (plan D12).

A login reaches the container as a read-only copy; the container copies it into its tmpfs home. After the call,
mush writes a refreshed login back to the host, but only when the host file did not change during the call.
A token variable set on the host (CLAUDE_CODE_OAUTH_TOKEN, CURSOR_API_KEY) wins over the file; it is passed by
name, so its value never appears on a command line.
"""

from __future__ import annotations

import hashlib
import os
import subprocess
from dataclasses import dataclass
from pathlib import Path

# CLI -> login path relative to the home folder (the same inside the container, home /home/node)
FILES = {"claude": ".claude/.credentials.json", "codex": ".codex/auth.json", "cursor": ".config/cursor/auth.json"}
TOKENS = {"claude": "CLAUDE_CODE_OAUTH_TOKEN", "cursor": "CURSOR_API_KEY"}


class LoginError(Exception):
    pass


def _wsl(*args: str, data: bytes | None = None) -> subprocess.CompletedProcess[bytes]:
    return subprocess.run(["wsl", "--", *args], input=data, capture_output=True, timeout=60)


@dataclass(frozen=True)
class Source:
    """Where a login lives: a host path, or a path inside WSL (`wsl:~/...` or `wsl:/home/...`)."""
    spec: str

    @property
    def in_wsl(self) -> bool:
        return self.spec.startswith("wsl:")

    def read(self) -> bytes | None:
        if self.in_wsl:
            result = _wsl("sh", "-c", f'cat "{self._wsl_path()}"')
            return result.stdout if result.returncode == 0 else None
        path = Path(self.spec).expanduser()
        return path.read_bytes() if path.is_file() else None

    def write(self, data: bytes) -> None:
        """Replace the login atomically (write a sibling, then rename), keeping it private."""
        if self.in_wsl:
            target = self._wsl_path()
            script = f'umask 077 && cat > "{target}.mush-tmp" && mv -f "{target}.mush-tmp" "{target}"'
            if _wsl("sh", "-c", script, data=data).returncode != 0:
                raise LoginError(f"cannot write {self.spec}")
            return
        path = Path(self.spec).expanduser()
        temp = path.with_name(path.name + ".mush-tmp")
        temp.write_bytes(data)
        if os.name != "nt":
            temp.chmod(0o600)
        os.replace(temp, path)

    def _wsl_path(self) -> str:
        path = self.spec[4:]
        return "$HOME/" + path[2:] if path.startswith("~/") else path


def source(cli: str, login: str | None = None) -> Source:
    return Source(login) if login else Source(str(Path.home() / FILES[cli]))


def _hash(data: bytes | None) -> str | None:
    return hashlib.sha256(data).hexdigest() if data is not None else None


@dataclass
class Staged:
    """One login prepared for one call."""
    cli: str
    folder: Path  # mounted at /run/mush/login: in (read-only file) and out/ (writable)
    source: Source | None  # None: a token variable is used
    token_env: str | None
    original: str | None  # hash of the host file when staged

    def mounts(self) -> list[str]:
        if self.source is None:
            return []
        return ["-v", f"{self.folder / 'in'}:/run/mush/login/in:ro", "-v", f"{self.folder / 'out'}:/run/mush/login/out"]

    def env(self) -> dict[str, str | None]:
        """Variables for the container; None means: pass the host variable by name."""
        if self.token_env:
            return {self.token_env: None}
        return {"MUSH_LOGIN": FILES[self.cli]}

    def write_back(self) -> str:
        """Keep a token the CLI refreshed. Returns what happened, for the run log."""
        if self.source is None:
            return "token variable; nothing to write back"
        refreshed = self.folder / "out" / "login"
        if not refreshed.is_file():
            return "no login came back (the call was killed or the CLI removed it)"
        new = refreshed.read_bytes()
        if _hash(new) == self.original:
            return "unchanged"
        if not new.strip():
            return "the returned login is empty; kept the host file"
        if _hash(self.source.read()) != self.original:
            return "the host login changed during the call; kept the host file"
        self.source.write(new)
        return "refreshed login written back"


def stage(cli: str, folder: Path, login: str | None = None, environ: dict[str, str] | None = None) -> Staged:
    """Copy the login into folder for one call, or choose the token variable when it is set."""
    environ = os.environ if environ is None else environ
    variable = TOKENS.get(cli)
    if variable and environ.get(variable):
        return Staged(cli, folder, None, variable, None)
    src = source(cli, login)
    data = src.read()
    if data is None:
        hint = f" or set {variable}" if variable else ""
        raise LoginError(f"no {cli} login at {src.spec}; log in with `{cli}` on this machine, set `login` for the "
                         f"agent in mush.toml{hint}")
    (folder / "out").mkdir(parents=True, exist_ok=True)
    (folder / "in").write_bytes(data)
    if os.name != "nt":  # the container runs as the host user there (engine.user_args)
        (folder / "out").chmod(0o700)
    return Staged(cli, folder, src, None, _hash(data))
