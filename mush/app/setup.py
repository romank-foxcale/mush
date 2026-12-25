"""Create or open a project from the app, and install what mush needs on this computer.

The app has no console, so a program that it starts would flash a window. Everything that starts programs runs as
`python -m mush.app.setup <verb>`: hidden when only the answer matters, in a terminal of the app when the person must
see it (an install, a sign-in, the creation of a project).
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import time
import tomllib
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

RECENT = Path.home() / ".mush" / "app.json"      # the folders that were open last
HEADROOM = "http://127.0.0.1:8787"
WINGET = {"git": "Git.Git", "docker": "Docker.DockerDesktop", "claude": "Anthropic.ClaudeCode", "codex": "OpenAI.Codex",
          "github": "GitHub.cli", "uv": "astral-sh.uv"}
LOGIN = {"claude": ["claude", "auth", "login"], "codex": ["codex", "login"],
         "github": ["gh", "auth", "login", "--hostname", "github.com", "--web", "--git-protocol", "https"]}
BAD_NAME = re.compile(r'[<>:"/\\|?*\x00-\x1f]|[. ]$|^(con|prn|aux|nul|com\d|lpt\d)$', re.I)


class Problem(ValueError):
    """What the person must read; the text is complete."""


def python() -> str:
    """python.exe, also when the app runs in pythonw.exe: git hooks and console programs need it."""
    exe = Path(sys.executable)
    return str(exe.with_name("python.exe")) if exe.name.lower() == "pythonw.exe" else str(exe)


def child(*args: str) -> Any:
    """The JSON answer of a verb that runs hidden."""
    done = subprocess.run([python(), "-m", "mush.app.setup", *args], capture_output=True, text=True, encoding="utf-8",
                          errors="replace", stdin=subprocess.DEVNULL, timeout=120, check=False,
                          creationflags=subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0)
    try:
        answer = json.loads(done.stdout.strip().splitlines()[-1])
    except (ValueError, IndexError):
        raise Problem(done.stderr.strip()[-400:] or "the setup gave no answer") from None
    if isinstance(answer, dict) and answer.get("problem"):
        raise Problem(answer["problem"])
    return answer


def fresh_path(env: dict[str, str] | os._Environ[str] = os.environ) -> None:
    """Add the PATH entries of the registry: a program installed a minute ago is not in the PATH of this process."""
    if sys.platform != "win32":
        return
    import winreg

    name = next((n for n in env if n.upper() == "PATH"), "PATH")
    parts = [p for p in env.get(name, "").split(os.pathsep) if p]
    seen = {os.path.normcase(p.rstrip("\\/")) for p in parts}
    for root, key in ((winreg.HKEY_LOCAL_MACHINE, r"SYSTEM\CurrentControlSet\Control\Session Manager\Environment"),
                      (winreg.HKEY_CURRENT_USER, "Environment")):
        try:
            with winreg.OpenKey(root, key) as opened:
                text = os.path.expandvars(winreg.QueryValueEx(opened, "Path")[0])
        except OSError:
            continue
        for p in text.split(os.pathsep):
            if p and os.path.normcase(p.rstrip("\\/")) not in seen:
                seen.add(os.path.normcase(p.rstrip("\\/")))
                parts.append(p)
    env[name] = os.pathsep.join(parts)


# ---- projects on this computer (no programs needed)

def remembered() -> dict[str, Any]:
    try:
        data = json.loads(RECENT.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def recent() -> list[Path]:
    folders = remembered().get("open")
    return [Path(p) for p in folders if isinstance(p, str)] if isinstance(folders, list) else []


def layout(want: dict[str, Any]) -> dict[str, Any]:
    """The layout of the window with only known values: where the terminals dock, their share, the folded menu."""
    out: dict[str, Any] = {"dock": want.get("dock") if want.get("dock") in ("right", "left", "top", "bottom") else "right",
                           "folded": want.get("folded") is True}
    for key in ("width", "height"):   # the share of the terminals in percent
        value = want.get(key)
        out[key] = min(80, max(20, value)) if isinstance(value, (int, float)) and not isinstance(value, bool) else 50
    return out


def remember(**values: Any) -> None:
    try:
        RECENT.parent.mkdir(parents=True, exist_ok=True)
        RECENT.write_text(json.dumps({**remembered(), **values}, indent=2), encoding="utf-8")
    except OSError:
        pass   # only a convenience


def found(opened: list[Path]) -> dict[str, Any]:
    """The mush projects next to the open ones, and the folder where a new project goes."""
    parents = list(dict.fromkeys(f.parent for f in [*opened, *recent()]))
    projects: dict[str, dict[str, Any]] = {}
    for parent in parents:
        try:
            for folder in sorted(parent.iterdir()):
                if (folder / "mush.toml").is_file():
                    projects[str(folder)] = {"name": folder.name, "folder": str(folder), "open": folder in opened}
        except OSError:
            continue
    return {"projects": list(projects.values()), "parent": str(parents[0] if parents else Path.home())}


def look(folder: Path) -> dict[str, Any]:
    """Can this folder open? {"ok"}, or {"why", "kind"}: "no" (not a mush project), "above" or "broken"."""
    from mush import config as cfg

    folder = folder.resolve()
    if not folder.is_dir():
        return {"ok": False, "kind": "broken", "why": f"{folder} is not a folder."}
    if (folder / cfg.FILE).is_file():
        try:
            cfg.load(folder / cfg.FILE)
        except (cfg.ConfigError, OSError, UnicodeDecodeError) as error:
            from mush import connections
            try:
                connections.load()
            except connections.ConnectionsError:   # not the fault of the project: open it, and the Connections window explains it
                return {"ok": True, "folder": str(folder)}
            return {"ok": False, "kind": "broken", "why": f"{folder.name} is a mush project, but its mush.toml has an error: {error}"}
        return {"ok": True, "folder": str(folder)}
    above = cfg.find(folder)
    if above is not None:
        return {"ok": False, "kind": "above", "folder": str(above.parent),
                "why": f"{folder.name} is not a mush project itself. It is inside the mush project {above.parent}."}
    return {"ok": False, "kind": "no", "why": f"{folder.name} is not a mush project: it has no mush.toml file."}


# ---- the computer

def answers(url: str) -> bool:
    try:
        with urllib.request.urlopen(url, timeout=3) as reply:
            return reply.status == 200
    except (OSError, ValueError):
        return False


def quiet(*command: str, timeout: float = 30) -> subprocess.CompletedProcess[str] | None:
    try:
        return subprocess.run(command, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout,
                              stdin=subprocess.DEVNULL, check=False)
    except (OSError, subprocess.TimeoutExpired):
        return None


def engine_runs() -> bool | None:
    """None: Docker is not installed."""
    from mush.sandbox.engine import find_binary

    binary = find_binary("docker")
    if binary is None:
        return None
    done = quiet(binary, "version", "--format", "{{.Server.Version}}")
    return done is not None and done.returncode == 0 and bool(done.stdout.strip())


def check() -> list[dict[str, Any]]:
    """What mush needs, in the order of the setup. `do` is the button of an item that is not ready."""
    from mush.ui.providers import subscription_status

    def item(id_: str, name: str, why: str, ok: bool, detail: str, do: str = "", need: bool = True) -> dict[str, Any]:
        return {"id": id_, "name": name, "why": why, "ok": ok, "detail": detail, "do": "" if ok else do, "need": need}

    def agent(cli: str) -> str:
        return subscription_status(cli)["status"]

    def github() -> str:
        if not shutil.which("gh"):
            return "not_installed"
        done = quiet("gh", "auth", "status", "--hostname", "github.com")
        return "logged_in" if done is not None and done.returncode == 0 else "disconnected"

    def identity() -> bool:
        return all((r := quiet("git", "config", "--global", k)) is not None and r.stdout.strip() for k in ("user.name", "user.email"))

    with ThreadPoolExecutor(6) as pool:
        docker, claude, codex, gh, head, me = (pool.submit(f, *a) for f, a in (
            (engine_runs, ()), (agent, ("claude",)), (agent, ("codex",)), (github, ()), (answers, (HEADROOM + "/health",)), (identity, ())))
    image = False
    if docker.result():
        from mush.sandbox.engine import find_binary, image_tag
        done = quiet(find_binary("docker") or "docker", "image", "inspect", "--format", "ok", image_tag())
        image = done is not None and done.returncode == 0
    git = shutil.which("git") is not None
    words = {"not_installed": ("not installed", "Install"), "logged_in": ("signed in", ""),
             "disconnected": ("not signed in", "Sign in"), "unknown": ("did not answer", "Sign in")}
    one = "logged_in" in (claude.result(), codex.result())
    return [
        item("git", "Git", "keeps the versions of your files", git, "installed" if git else "not installed", "Install"),
        item("identity", "Your name in Git", "stands on the commits you make", me.result(), "set" if me.result() else "not set", "form"),
        item("docker", "Docker", "agents work in a closed container, away from your files", bool(docker.result()),
             {None: "not installed", False: "installed, but not running", True: "running"}[docker.result()],
             "Install" if docker.result() is None else "Start"),
        item("headroom", "Headroom", "passes the calls of the agents to their models and makes them smaller", head.result(),
             "running" if head.result() else "not running" if shutil.which("headroom") else "not installed",
             "Start" if shutil.which("headroom") else "Install"),
        item("claude", "Claude Code", "an agent; you need Claude Code or Codex", claude.result() == "logged_in", *words[claude.result()], need=not one),
        item("codex", "Codex", "an agent of another company: reviews find more with both", codex.result() == "logged_in", *words[codex.result()], need=False),
        item("github", "GitHub", "for private repos and pull requests", gh.result() == "logged_in", *words[gh.result()], need=False),
        item("image", "Agent container", "the tools for the agents; without this step, the first run makes it", image,
             "ready" if image else "not made yet", "Prepare" if docker.result() else "", need=False),
    ]


def say(text: str) -> None:
    print(f"\n\x1b[1;36m{text}\x1b[0m", flush=True)


def show(*command: str) -> int:
    """Run a program where the person sees it."""
    print("\x1b[2m> " + " ".join(command) + "\x1b[0m", flush=True)
    found_ = shutil.which(command[0])
    if found_ is None:
        print(f"{command[0]} was not found")
        return 1
    return subprocess.run([found_, *command[1:]], check=False).returncode


def winget(id_: str) -> None:
    if not shutil.which("winget"):
        raise Problem("winget is missing. Install \"App Installer\" from the Microsoft Store, then try again.")
    show("winget", "install", "--id", WINGET[id_], "--exact", "--source", "winget", "--accept-package-agreements", "--accept-source-agreements")
    fresh_path()   # winget also fails for a program that is there already: the caller looks at the result


def wait_for(what: str, ready: Any, seconds: int) -> bool:
    print(f"Waiting for {what} ", end="", flush=True)
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if ready():
            print(" ready", flush=True)
            return True
        print(".", end="", flush=True)
        time.sleep(3)
    print(flush=True)
    return False


def step(id_: str) -> None:
    """Install, start or sign in one item, in a terminal that the person sees."""
    if id_ == "git":
        say("Installing Git")
        winget("git")
        if not shutil.which("git"):
            raise Problem("Git is not there after the install. Read the lines above.")
    elif id_ == "docker":
        if engine_runs() is None:
            say("Installing Docker Desktop. Windows asks for your permission.")
            winget("docker")
        if engine_runs():
            return
        say("Starting Docker Desktop. If it asks you something, answer it in its window.")
        desktop = Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "Docker" / "Docker" / "Docker Desktop.exe"
        if not desktop.is_file():
            raise Problem("Docker Desktop is not installed. Read the lines above.")
        os.startfile(desktop)
        if not wait_for("Docker", engine_runs, 240):
            raise Problem("Docker does not answer yet. If Docker or Windows asks for a restart, do it, then open Mush again.")
    elif id_ == "headroom":
        if not shutil.which("headroom"):
            say("Installing Headroom")
            if not shutil.which("uv"):
                winget("uv")
            show("uv", "tool", "install", "--python", "3.13", "headroom-ai[proxy]")
            tools = quiet("uv", "tool", "dir", "--bin")
            if tools is not None and tools.returncode == 0:
                os.environ["PATH"] += os.pathsep + tools.stdout.strip()
        say("Starting Headroom. It starts again with Windows.")
        profiles = Path.home() / ".headroom" / "deploy"
        old = sorted(p.name for p in profiles.iterdir() if (p / "manifest.json").is_file()) if profiles.is_dir() else []
        if old:
            show("headroom", "install", "start", "--profile", old[0])
        else:   # "manual" with no target: the settings of the person's own tools stay as they are
            show("headroom", "install", "apply", "--preset", "persistent-task", "--providers", "manual", "--no-telemetry")
        if not wait_for("Headroom", lambda: answers(HEADROOM + "/health"), 90):
            raise Problem(f"Headroom does not answer at {HEADROOM}. Read the lines above.")
    elif id_ in LOGIN:
        if not shutil.which(LOGIN[id_][0]):
            say("Installing " + {"claude": "Claude Code", "codex": "Codex", "github": "the GitHub command line"}[id_])
            winget(id_)
        say("Signing in. Your browser opens; finish there, then come back.")
        if show(*LOGIN[id_]) != 0:
            raise Problem("The sign-in did not finish.")
    elif id_ == "image":
        say("Making the agent container. This takes some minutes.")
        from mush.sandbox.engine import AGENT_PLATFORM, IMAGE_DIR, LABEL, find_engine, image_tag
        if show(find_engine().binary, "build", "--platform", AGENT_PLATFORM, "--label", LABEL, "-t", image_tag(), str(IMAGE_DIR)) != 0:
            raise Problem("Docker could not make the container. Read the lines above.")
    else:
        raise Problem(f"unknown step: {id_}")


# ---- a new project

def plan(want: dict[str, Any]) -> dict[str, Any]:
    """Check what the person typed before anything is made. Returns the plan: folder, urls and what will happen."""
    from mush import workspace

    kind = want.get("kind")
    if kind == "folder":
        folder = Path(str(want.get("folder") or ""))
        if not want.get("folder") or not folder.is_dir():
            raise Problem("Choose the folder of your code.")
        folder, urls = folder.resolve(), []
        if (folder / "mush.toml").is_file():
            raise Problem(f"{folder.name} is a mush project already. Open it as an existing project.")
        if folder == Path(folder.anchor) or folder == Path.home():
            raise Problem("Choose the folder of one project, not a whole disk or your home folder.")
        top = workspace._toplevel(folder) if shutil.which("git") else None
        if top is not None and top.resolve() != folder:
            raise Problem(f"{folder.name} is inside the Git repo {top}. Choose that folder.")
        will = [f"Add mush.toml, AGENTS.md and the mush skill to {folder}", *([] if top else ["Make the folder a Git repo"]),
                "Add Git hooks: a push needs passed checks"]
    elif kind in ("empty", "repos"):
        name, parent = str(want.get("name") or "").strip(), Path(str(want.get("parent") or ""))
        if not name or BAD_NAME.search(name):
            raise Problem("Give the project a name that Windows accepts as a folder name.")
        if not want.get("parent") or not parent.is_dir():
            raise Problem("Choose the folder where the project goes.")
        folder = parent.resolve() / name
        if folder.exists() and (not folder.is_dir() or any(folder.iterdir())):
            raise Problem(f"{folder} exists and is not empty. Choose another name.")
        top = workspace._toplevel(parent) if shutil.which("git") else None
        if top is not None:
            raise Problem(f"{parent} is inside the Git repo {top}. Choose a folder outside of it.")
        urls = []
        if kind == "repos":
            for url in want.get("urls") or []:
                url = str(url).strip()
                if re.fullmatch(r"[\w.-]+/[\w.-]+", url):   # owner/repo
                    url = "https://github.com/" + url
                if url.startswith("-") or not re.search(r"[/:]", url):
                    raise Problem(f"'{url}' is not the address of a repo.")
                urls.append(url)
            if not urls:
                raise Problem("Add at least one repo.")
            names = [workspace.repo_name(u).lower() for u in urls]
            if len(set(names)) != len(names):
                raise Problem("Two of the repos have the same name.")
        will = [f"Make the folder {folder}", *(f"Copy the repo {u}" for u in urls), "Choose the models of the agents that are signed in",
                "Add the mush guide for your agents"]
    else:
        raise Problem("Choose what to start from.")
    return {"kind": kind, "folder": str(folder), "urls": urls, "will": will}


def models(signed_in: list[str]) -> str:
    """The [defaults] and [models] of a new mush.toml, with the best ranked model of each agent that is signed in."""
    from mush import pick

    rank = pick.defaults()

    def best(cls: str, cli: str) -> str:
        return next(m.split(":", 1)[1] for m in rank[cls] if m.startswith(cli + ":"))

    text = f'\n[defaults]\nbase_url = "{HEADROOM.replace("127.0.0.1", "localhost")}"   # the local Headroom proxy\nmodel = "auto"   # mush picks the model of each step\n'
    if "claude" in signed_in:
        text += f'\n[models.claude]\ncli = "claude"\nmodel = "{best("write", "claude")}"\n'
        text += f'\n[models.sonnet]   # for the small jobs\ncli = "claude"\nmodel = "{best("light", "claude")}"\n'
    if "codex" in signed_in:
        text += f'\n[models.gpt]\ncli = "codex"\nmodel = "{best("write", "codex")}"\nbase_url = "{HEADROOM.replace("127.0.0.1", "localhost")}/v1"\n'
    return text


def create(made: dict[str, Any]) -> None:
    from mush import config as cfg
    from mush import workspace
    from mush.cli import init_sync
    from mush.ui.providers import subscription_status

    folder, urls = Path(made["folder"]), list(made["urls"])
    for url in urls:   # before anything is made: a wrong address or no access
        say(f"Checking {url}")
        if subprocess.run(["git", "ls-remote", "--quiet", "--heads", "--", url], stdout=subprocess.DEVNULL, check=False).returncode != 0:
            raise Problem(f"Git cannot read {url}. Check the address, and that you are signed in to GitHub.")
    say(f"Making {folder}")
    folder.mkdir(exist_ok=True)
    if made["kind"] == "folder" and workspace._toplevel(folder) is None:
        workspace.git(folder, "init", "--quiet")
        print("made it a Git repo")
    for action in workspace.init(folder, urls):
        print(action, flush=True)
    file = folder / cfg.FILE
    data = tomllib.loads(file.read_text(encoding="utf-8-sig"))
    from mush import connections
    try:
        shared = connections.models(folder, {})
    except connections.ConnectionsError:   # the check below explains it
        shared = {}
    if not data.get("models") and not data.get("defaults") and shared:
        with file.open("a", encoding="utf-8", newline="\n") as out:
            out.write(models([]))
        cfg.load(file)
        print("models: your shared ones, " + ", ".join(shared))
    elif not data.get("models") and not data.get("defaults"):
        signed = [cli for cli in ("claude", "codex") if subscription_status(cli)["status"] == "logged_in"]
        with file.open("a", encoding="utf-8", newline="\n") as out:
            out.write(models(signed))
        cfg.load(file)
        print("models: " + (", ".join(signed) or "none; sign in to an agent, then add its model on the Models page"))
    if init_sync(folder, False) != 0:
        raise Problem("mush could not write its guide. Read the lines above.")
    if made["kind"] != "folder":   # everything here is from mush; without a commit an agent gets no work folder
        workspace.git(folder, "add", "--all")
        workspace.git(folder, "commit", "--quiet", "--message", "Set up mush")
        print("saved the first version in Git")
    elif workspace.git(folder, "rev-parse", "--verify", "--quiet", "HEAD", check=False).returncode != 0:
        say("Your files are not in Git yet. Agents see only committed files: commit them before the first run.")
    say(f"{folder.name} is ready.")


def repos() -> list[str]:
    """The person's GitHub repos, newest first, for the suggestions."""
    done = quiet("gh", "api", "user/repos?sort=pushed&per_page=100", "--jq", ".[].full_name") if shutil.which("gh") else None
    return done.stdout.split() if done is not None and done.returncode == 0 else []


def main(argv: list[str]) -> int:
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8")
    fresh_path()
    verb, *rest = argv
    seen = verb in ("step", "create")
    try:
        if verb == "step":
            step(rest[0])
        elif verb == "create":
            create(json.loads(rest[0]))
        elif verb == "identity":
            for key, value in zip(("user.name", "user.email"), rest, strict=True):
                subprocess.run(["git", "config", "--global", key, value], check=True)
            print("{}")
        else:
            print(json.dumps({"check": check, "repos": repos}[verb]() if verb != "plan" else plan(json.loads(rest[0]))))
    except KeyboardInterrupt:
        return 130
    except Exception as error:   # the person reads it in the terminal or in the dialog
        if not seen:
            print(json.dumps({"problem": str(error)}))
        else:
            print(f"\n\x1b[1;31m{error}\x1b[0m", flush=True)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
