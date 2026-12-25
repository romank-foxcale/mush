"""One `mush ui` server for a workspace, as a child process: the UI code keeps state for one workspace only.

The child stops when its input closes, so it never outlives the app.
"""

from __future__ import annotations

import os
import socket
import subprocess
import sys
import threading
from pathlib import Path

from mush.app.setup import python


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def start(config: Path) -> tuple[subprocess.Popen[bytes], int]:
    port = free_port()
    child = subprocess.Popen([python(), "-m", "mush.app.pages", str(config), str(port)], stdin=subprocess.PIPE,
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, cwd=config.parent,
                             creationflags=subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0)
    return child, port


def own_input() -> int:
    """Take the input pipe away from the programs that this process starts, and return it. On Windows a program that gets
    a pipe which somebody reads waits until the read ends: `git` in a request then never answers."""
    pipe = os.dup(0)
    nothing = os.open(os.devnull, os.O_RDONLY)
    os.dup2(nothing, 0)   # also sets the standard input that a child gets
    os.close(nothing)
    return pipe


def _until_closed(pipe: int) -> None:
    while os.read(pipe, 4096):
        pass
    os._exit(0)


def _warm(config: Path) -> None:
    """Read what the pages need once, so that Windows has the files in memory: the first read can take seconds."""
    from mush.ui.state import state
    try:
        state(config)
    except Exception:   # the page shows the problem
        pass


if __name__ == "__main__":
    threading.Thread(target=_until_closed, args=(own_input(),), daemon=True).start()
    from mush.ui.server import run

    threading.Thread(target=_warm, args=(Path(sys.argv[1]),), daemon=True).start()
    raise SystemExit(run(Path(sys.argv[1]), int(sys.argv[2]), ask=False))
