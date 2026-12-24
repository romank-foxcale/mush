"""API keys in the password store of the operating system (`mush key`).

`mush.toml` names a key only by its variable (`key_env`). The value lives in the store (Windows Credential
Manager, macOS Keychain, Linux Secret Service) under the service "mush". A variable set in the environment wins
over the store. A key is never printed, logged or written to a file; a typed key shows only as `****`.
"""

from __future__ import annotations

import os
import re
import sys
from typing import Callable

SERVICE = "mush"
INDEX = "__names__"  # the store cannot list its entries; mush keeps the names (never the values) in one entry
VAR = re.compile(r"[A-Z_][A-Z0-9_]*")


class KeyError_(Exception):
    pass


def _ring():
    try:
        import keyring
        import keyring.errors
    except ImportError as error:  # pragma: no cover - a dependency of mush
        raise KeyError_("this mush has no keyring package; run: "
                        f"uv pip install --python \"{sys.executable}\" keyring") from error
    return keyring


def _names(ring) -> list[str]:
    raw = ring.get_password(SERVICE, INDEX) or ""
    return [n for n in raw.split(",") if n]


def stored(var: str) -> str | None:
    """The stored value of a key variable, or None (no store, no entry)."""
    try:
        return _ring().get_password(SERVICE, var)
    except Exception:  # no password store (for example Linux without Secret Service)
        return None


def value(var: str) -> str | None:
    """The environment wins over the store."""
    return os.environ.get(var) or stored(var)


def names() -> list[str]:
    try:
        return _names(_ring())
    except Exception:
        return []


def save(var: str, key: str) -> None:
    if not VAR.fullmatch(var):
        raise KeyError_(f"'{var}' is not a variable name (A-Z, 0-9, _)")
    if not key:
        raise KeyError_("no key was given")
    ring = _ring()
    try:
        ring.set_password(SERVICE, var, key)
        known = _names(ring)
        if var not in known:
            ring.set_password(SERVICE, INDEX, ",".join([*known, var]))
    except Exception as error:
        raise KeyError_(f"the password store refused the key: {error}") from error


def remove(var: str) -> bool:
    ring = _ring()
    found = False
    try:
        if ring.get_password(SERVICE, var) is not None:
            ring.delete_password(SERVICE, var)
            found = True
        known = _names(ring)
        if var in known:
            ring.set_password(SERVICE, INDEX, ",".join(n for n in known if n != var))
    except Exception as error:
        raise KeyError_(f"the password store refused the change: {error}") from error
    return found


def read_masked(prompt: str, write: Callable[[str], object] = sys.stdout.write) -> str:
    """Read a key without showing it. When the first character arrives, `****` shows; Backspace to empty removes it.
    Enter ends the input. Ctrl+C stops."""
    write(prompt)
    sys.stdout.flush()
    chars: list[str] = []
    shown = False

    def show(on: bool) -> None:
        nonlocal shown
        if on and not shown:
            write("****")
        elif not on and shown:
            write("\b\b\b\b    \b\b\b\b")
        shown = on
        sys.stdout.flush()

    if sys.platform == "win32":
        import msvcrt
        while True:
            ch = msvcrt.getwch()
            if ch in ("\r", "\n"):
                break
            if ch == "\x03":
                raise KeyboardInterrupt
            if ch in ("\x00", "\xe0"):  # a function key: two characters, both ignored
                msvcrt.getwch()
                continue
            if ch == "\b":
                if chars:
                    chars.pop()
            else:
                chars.append(ch)
            show(bool(chars))
    else:
        import termios
        import tty
        fd = sys.stdin.fileno()
        old = termios.tcgetattr(fd)
        try:
            tty.setraw(fd)
            while True:
                ch = sys.stdin.read(1)
                if ch in ("\r", "\n", ""):
                    break
                if ch == "\x03":
                    raise KeyboardInterrupt
                if ch in ("\x7f", "\b"):
                    if chars:
                        chars.pop()
                else:
                    chars.append(ch)
                show(bool(chars))
        finally:
            termios.tcsetattr(fd, termios.TCSADRAIN, old)
    write("\n")
    return "".join(chars).strip()


def command(args: list[str], read: Callable[[str], str] = read_masked) -> int:
    """`mush key set <VAR>`, `mush key remove <VAR>`, `mush key list`."""
    usage = "usage: mush key set <VAR> | mush key remove <VAR> | mush key list"
    if not args:
        print(usage, file=sys.stderr)
        return 2
    verb, rest = args[0], args[1:]
    try:
        if verb == "list" and not rest:
            found = names()
            print("\n".join(found) if found else "no stored keys")
            return 0
        if verb in ("set", "remove") and len(rest) == 1:
            var = rest[0]
            if verb == "remove":
                print(f"removed {var}" if remove(var) else f"no stored key {var}")
                return 0
            key = read(f"Paste the key for {var} and press Enter: ")
            save(var, key)
            print(f"Saved {var} in the password store.")
            from mush.ui.providers import api_for_var, probe
            api = api_for_var(var)
            if api:
                ok, why = probe(api, key)
                print(f"Check: {'works' if ok else 'failed: ' + why}")
            return 0
    except KeyError_ as error:
        print(f"mush key: {error}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("\nstopped; nothing saved", file=sys.stderr)
        return 1
    print(usage, file=sys.stderr)
    return 2
