"""Restricted host-CLI calls for settings-UI assistants.

These calls deliberately do not use the mush agent sandbox: they use the person's
logged-in CLI subscription.  They always start in a fresh empty directory and are
never given the workspace path.  Real flow agents continue to run in containers.
"""

from __future__ import annotations

import os
import shutil
import signal
import subprocess
import tempfile
import time
from pathlib import Path
from typing import Any

from mush.agents.events import Transcript


HOST_BINARIES = {"claude": "claude", "codex": "codex", "cursor": "cursor-agent"}


class HostTextError(Exception):
    pass


def problem(spec: Any) -> str | None:
    """Why a model cannot be used by a host UI assistant; None means runnable."""
    if not isinstance(spec, dict) or not isinstance(spec.get("model"), str) or not spec["model"]:
        return "no model name"
    if "api" in spec:
        return "UI assistants use CLI subscriptions, not API models"
    cli = spec.get("cli")
    binary = HOST_BINARIES.get(cli)
    if binary is None:
        return "not a supported subscription CLI"
    if shutil.which(binary) is None:
        return f"{binary} is not installed or not on PATH"
    from mush.ui.discovery import login_status
    if login_status().get(cli) is False:
        return f"not logged in to the host {binary} subscription"
    return None


def command(spec: dict[str, Any], folder: Path) -> list[str]:
    """A fixed, non-shell command with persistence/customizations disabled where supported."""
    cli, model = spec["cli"], spec["model"]
    effort = spec.get("effort")
    if cli == "claude":
        return ["claude", "--print", "--model", model, "--no-session-persistence", "--safe-mode",
                "--restricted", "--strict-mcp-config", "--permission-mode", "dontAsk", "--tools", "",
                "--settings", '{"disableAllHooks":true}', "--output-format", "stream-json", "--verbose",
                *(["--effort", effort] if isinstance(effort, str) and effort else [])]
    if cli == "codex":
        return ["codex", "exec", "--model", model, "--sandbox", "read-only", "--cd", str(folder),
                "--skip-git-repo-check", "--ephemeral", "--ignore-user-config", "--ignore-rules",
                "--config", "features.hooks=false",
                *(["--config", f'model_reasoning_effort="{effort}"']
                  if isinstance(effort, str) and effort else []),
                "--color", "never", "--json", "-"]
    if cli == "cursor":
        return ["cursor-agent", "--print", "--mode", "ask", "--sandbox", "enabled", "--trust",
                "--workspace", str(folder), "--model", model, "--output-format", "stream-json"]
    raise HostTextError(f"unsupported subscription CLI: {cli}")


def _stop(process: subprocess.Popen[Any]) -> None:
    if process.poll() is not None:
        return
    try:
        if os.name == "nt":
            subprocess.run(["taskkill", "/PID", str(process.pid), "/T", "/F"], capture_output=True, check=False)
        else:
            os.killpg(process.pid, signal.SIGKILL)
    except OSError:
        process.kill()


def run(job: dict[str, Any], spec: dict[str, Any], prompt: str, timeout: float) -> str | None:
    """Run one subscription CLI in an empty cwd, with cancellation and a hard timeout."""
    why = problem(spec)
    if why:
        raise HostTextError(why)
    cli = spec["cli"]
    started = time.monotonic()
    with tempfile.TemporaryDirectory(prefix="mush-ui-text-") as raw_folder:
        folder = Path(raw_folder)
        stdin_path, stdout_path, stderr_path = folder / "input", folder / "output", folder / "error"
        stdin_path.write_text(prompt, encoding="utf-8")
        creation = subprocess.CREATE_NEW_PROCESS_GROUP if os.name == "nt" else 0
        try:
            with stdin_path.open("rb") as stdin, stdout_path.open("wb") as stdout, stderr_path.open("wb") as stderr:
                process = subprocess.Popen(command(spec, folder), cwd=folder, stdin=stdin, stdout=stdout, stderr=stderr,
                                           start_new_session=os.name != "nt", creationflags=creation)
                while process.poll() is None:
                    if job.get("state") == "cancelled":
                        _stop(process)
                        process.wait()
                        return None
                    if time.monotonic() - started >= timeout:
                        _stop(process)
                        process.wait()
                        raise HostTextError(f"timed out after {timeout:.0f} s")
                    time.sleep(0.05)
        except OSError as error:
            raise HostTextError(f"cannot start {HOST_BINARIES[cli]}: {error}") from None
        output = stdout_path.read_text(encoding="utf-8", errors="replace")
        error_text = stderr_path.read_text(encoding="utf-8", errors="replace").strip()
    transcript = Transcript(cli)
    try:
        for line in output.splitlines():
            if line.strip():
                transcript.feed(line)
    except (ValueError, TypeError, KeyError) as error:
        raise HostTextError(f"could not read the {cli} reply: {error}") from None
    if process.returncode:
        detail = transcript.error or error_text[-500:] or f"exit code {process.returncode}"
        raise HostTextError(detail)
    if transcript.error:
        raise HostTextError(transcript.error)
    if transcript.tool_calls:
        raise HostTextError("the UI assistant attempted to use a tool; its reply was discarded")
    reply = transcript.reply()
    if not reply:
        raise HostTextError(error_text[-500:] or "the UI assistant returned no text")
    return reply
