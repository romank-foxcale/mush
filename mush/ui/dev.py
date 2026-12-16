"""Optional development reload supervisor. Normal `mush ui` runs without a child."""

import subprocess
import sys
import time
from pathlib import Path


def supervise(path: Path, port: int) -> int:
    from mush.ui.devmode import BUSY
    from mush.ui.server import version

    BUSY.unlink(missing_ok=True)  # left by a crash
    while True:
        seen = version()
        child = subprocess.Popen([sys.executable, "-m", "mush.ui.dev", str(path), str(port)],
                                 creationflags=subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0)
        try:
            while child.poll() is None and (version() == seen or BUSY.exists()):  # no restart while an agent edits
                time.sleep(0.5)
            if child.poll() is not None:
                return child.returncode
        except KeyboardInterrupt:
            return 0
        finally:
            if child.poll() is None:
                child.terminate()
                child.wait()


if __name__ == "__main__":
    from mush.ui.server import run

    raise SystemExit(run(Path(sys.argv[1]), int(sys.argv[2]), ask=False))
