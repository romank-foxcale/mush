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


def _until_closed() -> None:
    sys.stdin.buffer.read()
    os._exit(0)


def _warm(config: Path) -> None:
    """Read what the pages need once, so that Windows has the files in memory: the first read can take seconds."""
    from mush.ui.state import state
    try:
        state(config)
    except Exception:   # the page shows the problem
        pass


if __name__ == "__main__":
    threading.Thread(target=_until_closed, daemon=True).start()
    from mush.ui.server import run

    threading.Thread(target=_warm, args=(Path(sys.argv[1]),), daemon=True).start()
    raise SystemExit(run(Path(sys.argv[1]), int(sys.argv[2]), ask=False))
