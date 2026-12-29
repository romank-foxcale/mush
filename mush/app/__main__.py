"""Open the app window."""

from __future__ import annotations

import argparse
import sys
import threading
from pathlib import Path


def main() -> int:
    parser = argparse.ArgumentParser(prog="python -m mush.app", description="The mush desktop app (prototype).")
    parser.add_argument("workspaces", nargs="*", type=Path, help="workspace folders (default: the ones that were open last)")
    args = parser.parse_args()
    try:
        import webview
        import winpty  # noqa: F401
    except ImportError as error:
        print(f"{error}; run it with `uv run --group app python -m mush.app` (Windows only for now)", file=sys.stderr)
        return 1
    from mush.app.server import App, Server

    app = App()
    from mush.app import setup

    for folder in args.workspaces or setup.recent():
        try:
            app.add(folder)
        except ValueError as error:   # one bad folder does not keep the app closed
            print(error, file=sys.stderr)
    server = Server(app)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    threading.Thread(target=app.watch_chats, daemon=True).start()
    window = webview.create_window("Mush", server.url, width=1440, height=900, min_size=(800, 500), text_select=True,
                                   confirm_close=True, background_color="#161a22",
                                   localization={"global.quitConfirmation": "Close Mush? This ends every terminal in it."})

    def choose() -> str | None:
        found = window.create_file_dialog(webview.FileDialog.FOLDER)
        return str(found[0]) if found else None

    server.choose = choose
    try:
        webview.start()
    finally:
        app.stop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
