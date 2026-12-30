"""Agent adapters: one contract for every agent (SPEC: Agents).

    reply = agents.call(config, engine, image, "gpt", agents.Request(prompt, trail, Access.WRITE))

In: a prompt, a folder (the trail) and an access level. Out: the reply text, the diff the call made, the tokens
it used, and what it did. Every call is a new process in the sandbox (plan D1) with an empty context, a timeout
and a tool-call cap. The access level picks the sandbox call kind:

| access  | sandbox kind | trail      | who                                   |
|---------|--------------|------------|---------------------------------------|
| TEXT    | reader       | empty dir  | every agent; api agents only (D6)     |
| READ    | reader       | read-only  | claude, codex, cursor                 |
| WRITE   | writer       | read-write | claude, codex                         |
| COLLECT | collect      | none       | claude, with the allowed tools only   |
"""

from __future__ import annotations

import enum
import os
import subprocess
import tempfile
import time
from collections.abc import Callable
from dataclasses import dataclass, field, replace
from pathlib import Path

from mush import observe, sandbox
from mush.agents import api, events, skills
from mush.agents.events import Transcript, Usage, strip_fence
from mush.config import WRITING_CLIS, Config
from mush.sandbox import Kind

__all__ = ["Access", "AgentError", "Reply", "Request", "Usage", "call", "command", "restore", "strip_fence"]

DEFAULT_TOOL_CAP = 100
# A writer also gets Bash: the container is the access limit (D1), as for Codex, which always has a shell. Without
# it a Claude writer could not delete a file or run a test (the flows eval, 2026-12-21: a run stuck on a deletion).
CLAUDE_TOOLS = {"read": ["Read", "Grep", "Glob"], "write": ["Read", "Grep", "Glob", "Edit", "Write", "Bash"]}


class AgentError(Exception):
    pass


class Access(enum.Enum):
    TEXT = "text"
    READ = "read"
    WRITE = "write"
    COLLECT = "collect"


KINDS = {Access.TEXT: Kind.READER, Access.READ: Kind.READER, Access.WRITE: Kind.WRITER, Access.COLLECT: Kind.COLLECT}


@dataclass
class Request:
    prompt: str
    trail: Path | None = None
    access: Access = Access.READ
    timeout: float = 900
    idle: float | None = None  # stop earlier when the agent shows no step for this long; `timeout` stays the maximum
    image: str | None = None  # WRITE: the writer image with the tools of the repo's gate (sandbox.writer), else the agent image
    tool_cap: int = DEFAULT_TOOL_CAP
    allowed_tools: list[str] = field(default_factory=list)  # COLLECT: the connector's read tools, by exact name
    env: dict[str, str] = field(default_factory=dict)  # extra container variables (tests put a fake CLI on PATH)
    style: str = "to_agents"  # the [style] slot at the end of the prompt: to_agents, or to_user for a reply the person reads
    bare: bool = False  # the eval's plain agent: the prompt goes out as it is, without the style of the workspace
    on_step: Callable[[dict], None] | None = None  # each step of the agent, as it happens (the Activity feed)
    agent_limits: bool = False  # timeout and tool_cap come from the agent (Config.limits): a model timeout only adds time
    # free mode: {"dir": host folder, "cli": the CLI, "id": the session id or None, "resume": bool}; used only when the
    # model's CLI is that CLI (a fallback of another CLI starts fresh)
    session: dict | None = None
    gate: Path | None = None  # the staged gate files of the run's repos: mounted read-only at /mush/gate
    observation: observe.Observation | None = field(default=None, repr=False, compare=False)
    planned_digest: str = ""
    planned_skills: dict[str, str] = field(default_factory=dict, repr=False)
    handoffs: dict[str, str] = field(default_factory=dict, repr=False)


@dataclass
class Reply:
    agent: str
    text: str
    diff: str
    tokens: Usage | None
    tool_calls: int
    seconds: float
    activity: list[str]
    error: str = ""  # empty when the call succeeded
    login: str = ""
    proxy_log: list[str] = field(default_factory=list)
    limits: dict | None = None  # the subscription's windows, when the CLI reported them (mush.usage)
    session: str | None = None  # free mode: the session id to resume next time

    @property
    def ok(self) -> bool:
        return not self.error


def check_access(config: Config, agent: str, access: Access) -> None:
    """Plan D6 and the Models table: api models only get text; Cursor never writes; collect is claude only."""
    if agent not in config.models:
        raise AgentError(f"unknown model '{agent}'")
    spec = config.models[agent]
    cli = spec.get("cli")
    if "api" in spec and access is not Access.TEXT:
        raise AgentError(f"model '{agent}' is an api model: it has no tools, so it can only work on text (plan D6)")
    if access is Access.WRITE and cli not in WRITING_CLIS:
        raise AgentError(f"model '{agent}' ({cli}) cannot write; use a claude or codex model")
    if access is Access.COLLECT and cli != "claude":
        raise AgentError(f"model '{agent}': collect works only through a claude model (S3)")


CODEX_LIMITS = ('codex "$@"; rc=$?; '
                'log=$(ls -t "$HOME"/.codex/sessions/*/*/*/*.jsonl 2>/dev/null | head -n 1); '
                '[ -n "$log" ] && grep \'"rate_limits"\' "$log" | tail -n 1; exit $rc')


CODEX_SKIP = "auth.json|tmp|cache|log|.tmp"   # never kept on the host: the login, and what codex makes again


def codex_kept(script: str) -> str:
    """Free mode for codex: the whole codex home (not only `sessions/`: codex 0.163 finds a thread in its SQLite
    files, `state_*.sqlite` and `thread_history_*.sqlite`) is copied in from the mounted session folder before the
    call and back after it, without the login (the flows eval, 2026-12-21: `no rollout found for thread id`)."""
    from mush.sandbox.call import SESSION_MOUNT
    home = '"$HOME/.codex"'
    save = (f'for f in {home}/* {home}/.[!.]*; do [ -e "$f" ] || continue; case "${{f##*/}}" in {CODEX_SKIP}) ;; '
            f'*) cp -a "$f" {SESSION_MOUNT}/ 2>/dev/null ;; esac; done')
    run = script.rsplit("; exit $rc", 1)[0]
    return f'mkdir -p {home} && cp -a {SESSION_MOUNT}/. {home}/ 2>/dev/null; {run}; {save}; exit $rc'


def linked(cli: str, script: str) -> str:
    """A shell script that first links the CLI's session folder to the mounted session folder (free mode)."""
    from mush.sandbox.call import SESSION_DIRS, SESSION_MOUNT
    folder = f'"$HOME/{SESSION_DIRS[cli]}"'
    return f'mkdir -p "$(dirname {folder})" && rm -rf {folder} && ln -s {SESSION_MOUNT} {folder} && {script}'


def command(cli: str, model: str, access: Access, base_url: str | None, allowed_tools: list[str],
            effort: str | None = None, session: str | None = None, resume: bool = False,
            skills: bool = False, gate: bool = False, kept: bool = False, handoffs: bool = False) -> list[str]:
    """The CLI command in the container. The prompt goes on stdin. The container is the access limit (D1), so
    the provider sandboxes are off; Claude's tool set still keeps a reader to reading. `effort` is the agent's
    reasoning effort (`effort` of the model); none: the CLI's default. `kept`: free mode mounts a session folder; a new
    codex session has no id yet (codex makes it), and its home must be kept from that first call on."""
    if cli == "claude":
        keep = (["--resume", session] if resume else ["--session-id", session]) if session else ["--no-session-persistence"]
        argv = ["claude", "--print", "--model", model, *keep, "--setting-sources", "user",
                "--settings", '{"disableAllHooks": true}', "--output-format", "stream-json", "--verbose",
                *(["--effort", effort] if effort else [])]
        if access is Access.COLLECT:
            return [*argv, "--permission-mode", "dontAsk", "--allowedTools", *allowed_tools]
        mode = "bypassPermissions" if access is Access.WRITE else "dontAsk"   # a writer's Bash runs with no prompt
        # the skills are outside the working folder: without --add-dir, Claude refuses to read them (seen in the
        # flows eval, 2026-12-21: "permission denied" on /mush/skills/*/SKILL.md)
        from mush.sandbox.call import GATE_MOUNT, HANDOFF_MOUNT, SKILLS_MOUNT
        dirs = [d for d, on in ((SKILLS_MOUNT, skills), (GATE_MOUNT, gate), (HANDOFF_MOUNT, handoffs)) if on]
        argv = [*argv, "--strict-mcp-config", "--permission-mode", mode, *[a for d in dirs for a in ("--add-dir", d)],
                "--tools", *CLAUDE_TOOLS["write" if access is Access.WRITE else "read"]]
        return ["sh", "-c", linked("claude", 'exec claude "$@"'), *argv] if session else argv
    if cli == "codex":
        # Not --ephemeral: the session log holds the subscription's windows (`rate_limits`), and `codex exec --json`
        # does not. The home is a tmpfs, so the log goes with the container; after codex ends, the shell prints the
        # last line with `rate_limits` for mush.usage, and keeps codex's exit code.
        return ["sh", "-c", codex_kept(CODEX_LIMITS) if session or kept else CODEX_LIMITS, "codex", "exec", *(["resume", session] if session and resume else []), "--model", model, "--dangerously-bypass-approvals-and-sandbox",
                "--skip-git-repo-check", "--config", "features.hooks=false",
                "--config", f'openai_base_url="{base_url}"',
                *(["--config", f'model_reasoning_effort="{effort}"'] if effort else []),
                *([] if session and resume else ["--color", "never"]), "--json", "-"]   # `exec resume` has no --color
    if cli == "cursor":
        return ["cursor-agent", "--print", "--trust", "--force", "--workspace", "/trail", "--model", model,
                "--output-format", "stream-json"]
    raise AgentError(f"unknown cli '{cli}'")


def _repos(trail: Path) -> list[tuple[Path, str]]:
    """(worktree, path prefix) of each repo: one for a repo trail, one per worktree for a hub trail."""
    if (trail / ".git").exists():
        return [(trail, "")]
    return [(repo, f"{repo.name}/") for repo in sorted(trail.iterdir()) if (repo / ".git").exists()]


def diff(trail: Path, since: dict[str, str] | None = None) -> str:
    """Every change in the trail against HEAD, new files included, without touching the trail's index. A hub
    trail (a folder of worktrees) gives each repo's diff with paths under <repo>/. With `since` (a `snapshot`),
    only the changes made after that snapshot: edits that were in the trail before a step are not the step's."""
    return "".join(_diff(repo, prefix, (since or {}).get(prefix, "HEAD")) for repo, prefix in _repos(trail))


def snapshot(trail: Path) -> dict[str, str]:
    """The trail as it is on disk now, committed or not: a git tree per repo prefix, for `diff(since=...)`."""
    return {prefix: _index(repo, "write-tree").strip() for repo, prefix in _repos(trail)}


def changed_paths(trail: Path, since: dict[str, str]) -> list[str]:
    """Literal changed paths, including both sides of renames and unusual file names."""
    return [prefix + path for repo, prefix in _repos(trail)
            for path in _index(repo, 'diff', '--cached', '--no-renames', '--name-only', '-z',
                               since.get(prefix, 'HEAD')).split('\0') if path]


def restore(trail: Path, since: dict[str, str], paths: list[str] | None = None) -> None:
    """Put the trail back to a `snapshot`: the edits a failed writer call made are undone, so its fallback starts
    from the same files. Files that git ignores stay."""
    for repo, prefix in _repos(trail):
        if prefix not in since:
            continue
        with tempfile.TemporaryDirectory(prefix="mush-index-") as tmp:
            env = {**os.environ, "GIT_INDEX_FILE": str(Path(tmp) / "index")}

            def git(*cmd: str) -> str:
                result = subprocess.run(["git", "-c", "core.longpaths=true", *cmd], cwd=repo, env=env,
                                        capture_output=True, text=True, encoding="utf-8", errors="replace")
                if result.returncode != 0:
                    raise AgentError(f"git {cmd[0]} failed in {repo}: {result.stderr.strip()}")
                return result.stdout

            git("read-tree", since[prefix])
            if paths is not None:
                selected = [p[len(prefix):] for p in paths if p.startswith(prefix)]
                if not selected:
                    continue
                tracked = set(git('ls-files', '-z').split('\0'))
                for name in selected:
                    path = repo / name
                    if Path(name).is_absolute() or '..' in Path(name).parts or not path.parent.resolve().is_relative_to(repo.resolve()):
                        raise AgentError(f'cannot restore path outside the repo: {name}')
                    if path.is_symlink():
                        path.unlink()
                    if name in tracked:
                        git('checkout-index', '--force', '--', name)
                    else:
                        path.unlink(missing_ok=True)
                continue
            git("checkout-index", "--all", "--force")
            for name in git("ls-files", "--others", "--exclude-standard", "-z").split("\0"):
                if name:
                    (repo / name).unlink(missing_ok=True)


def _diff(trail: Path, prefix: str, base: str) -> str:
    return _index(trail, "diff", "--cached", "--binary", f"--src-prefix=a/{prefix}", f"--dst-prefix=b/{prefix}", base)


def _index(trail: Path, *args: str) -> str:
    """Run git on a temporary index that holds HEAD plus every file on disk (new ones too, not ignored ones)."""
    with tempfile.TemporaryDirectory(prefix="mush-index-") as tmp:
        env = {**os.environ, "GIT_INDEX_FILE": str(Path(tmp) / "index")}

        def git(*cmd: str) -> str:
            result = subprocess.run(["git", "-c", "core.longpaths=true", *cmd], cwd=trail, env=env,
                                    capture_output=True, text=True, encoding="utf-8", errors="replace")
            if result.returncode != 0:
                raise AgentError(f"git {cmd[0]} failed in {trail}: {result.stderr.strip()}")
            return result.stdout

        git("read-tree", "HEAD")
        git("add", "-A")
        return git(*args)


def styled(config: Config, request: Request) -> Request:
    """Every prompt ends with the workspace style ([style] in mush.toml). A COLLECT call returns JSON only, and an
    empty prompt stays empty, so the CLI still refuses it."""
    from mush import style

    if request.bare or request.access is Access.COLLECT or not request.prompt.strip():
        return request
    return replace(request, prompt=request.prompt + style.section(style.safe(config, request.style)))


def with_skills(config: Config, agent: str, request: Request) -> tuple[Request, list[str]]:
    """Fill in the prompt's skills marker (see `agents.skills`) and name the skills to mount: none, unless the call
    gets the list. A call that can read files (READ or WRITE through a CLI model) gets the list; every other call
    gets the bodies."""
    listed = request.access in (Access.READ, Access.WRITE) and "api" not in config.models[agent]
    names = skills.refs(request.prompt) if listed else []
    try:
        prompt, _ = skills.resolve(request.prompt, listed, config.root)
    except FileNotFoundError as error:
        raise AgentError(str(error)) from None
    return replace(request, prompt=prompt), names


def call(config: Config, eng: sandbox.Engine, image: str, agent: str, request: Request) -> Reply:
    """The one way to a model: every prompt leaves here, with its skills filled in and the style added."""
    if request.observation is None and observe.enabled():
        request = replace(request, observation=observe.standalone(config, agent, request.prompt))
    observation = request.observation
    if observation is None:
        return _dispatch(config, eng, image, agent, request)
    reply = None
    try:
        reply = _dispatch(config, eng, image, agent, request)
        return reply
    finally:
        observation.finish(reply)


def _dispatch(config: Config, eng: sandbox.Engine, image: str, agent: str, request: Request) -> Reply:
    check_access(config, agent, request.access)
    if request.handoffs and request.access not in (Access.READ, Access.WRITE):
        raise AgentError("a text or collect call cannot mount handoffs")
    observation = request.observation
    if observation:
        original, started = request.prompt, time.perf_counter()
    request, mounted = with_skills(config, agent, request)
    if observation:
        expanded = request.prompt
    request = styled(config, request)
    if request.planned_digest:
        from mush.intelligence import digest
        if digest(request.prompt) != request.planned_digest:
            raise AgentError("Context changed after planning. Refresh the snapshot before retrying.")
    assert not skills.pending(request.prompt), "a skills marker reached a model"
    spec = config.models[agent]
    if "timeout" in spec:  # the model's own timeout; an agent's longer timeout ([agents.<name>] timeout) wins
        request = replace(request, timeout=max(spec["timeout"], request.timeout) if request.agent_limits else spec["timeout"])
    if observation:
        observation.rendered(agent, spec, original, expanded, request, (time.perf_counter() - started) * 1000)
        del original, expanded
    if "api" in spec:
        return api.call(config, eng, image, agent, request)
    cli, kind = spec["cli"], KINDS[request.access]
    net = sandbox.network_for(config, eng, kind, agent)
    transcript = Transcript(cli)
    transcript.observation = observation
    session = request.session if request.session and request.session.get("cli") == cli else None
    if session:
        Path(session["dir"]).mkdir(parents=True, exist_ok=True)

    def on_line(line: str) -> bool:
        transcript.feed(line)
        if request.on_step is not None:
            try:
                for step in events.steps(cli, line):
                    request.on_step(step)
            except Exception:  # the feed must never stop the call
                pass
        return transcript.tool_calls <= request.tool_cap

    with tempfile.TemporaryDirectory(prefix="mush-text-") as empty,             tempfile.TemporaryDirectory(prefix="mush-skills-") as staged:
        handoffs = None
        if request.handoffs:
            import re
            handoffs = Path(empty) / "handoffs"
            handoffs.mkdir()
            for name, body in request.handoffs.items():
                if not re.fullmatch(r"[0-9a-f]{64}\.md", name):
                    raise AgentError("invalid handoff filename")
                (handoffs / name).write_bytes(body.encode())
        if mounted:
            skills.stage(mounted, config.root, Path(staged))
            if request.planned_skills:
                from mush.intelligence import catalog
                for name in mounted:
                    if catalog.revision(Path(staged)/skills.slug(name)) != request.planned_skills.get(name):
                        raise AgentError(f"Mounted skill {name} changed after planning")
        trail = {Access.TEXT: Path(empty), Access.COLLECT: None}.get(request.access, request.trail)
        if request.access in (Access.READ, Access.WRITE) and trail is None:
            raise AgentError(f"a {request.access.value} call needs a trail")
        result = sandbox.run(sandbox.Call(
            kind, command(cli, spec["model"], request.access, net.base_url, request.allowed_tools, spec.get("effort"),
                          session["id"] if session else None, bool(session and session.get("resume")),
                          skills=bool(mounted), gate=request.gate is not None, kept=session is not None,
                          handoffs=bool(request.handoffs)), request.image if request.image and request.access is Access.WRITE else image,
            trail=trail, hosts=net.hosts, ports=net.ports, env={**net.env, **request.env}, cli=cli,
            login=spec.get("login"), timeout=request.timeout, idle=request.idle, stdin=request.prompt, on_line=on_line,
            skills=Path(staged) if mounted else None, session=Path(session["dir"]) if session else None,
            gate=request.gate, handoffs=handoffs), eng)
    if result.stopped:
        error = f"stopped at the cap of {request.tool_cap} tool calls"
    elif result.killed:
        error = f"timed out after {request.idle:.0f} s without progress" if result.idle else f"timed out after {request.timeout:.0f} s"
    elif result.returncode != 0:
        error = transcript.error or f"exit code {result.returncode}: {result.stderr.strip()[-500:]}"
    else:
        error = transcript.error
    changed = diff(request.trail) if request.access is Access.WRITE and request.trail is not None else ""
    if transcript.limits is not None:
        from mush import health, usage
        try:
            usage.record(health.subscription(spec), transcript.limits)
        except OSError:
            pass  # the usage file is a view; a call never fails for it
    return Reply(agent, transcript.reply(), changed, transcript.used, transcript.tool_calls, result.seconds,
                 transcript.activity, error, result.login, result.proxy_log, transcript.limits,
                 (transcript.session or (session or {}).get("id")) if session else None)
