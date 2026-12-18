"""Local state that outlives a session: `mush data` (data sets, backup, verify) and `mush sessions` (digest agent
sessions into notes and tasks), with fake agents and fake session files."""

import argparse
import json
import os
import time
from pathlib import Path

import pytest

from mush import cli, plugins
from mush import config as cfg
from mush import workspace as ws
from mush.agents import Reply, Usage
from mush.plugins import data, sessions
from helpers import config_text
from mush.sources import local_tasks

BASE = config_text({"a": {"cli": "claude", "model": "m"}}, {"judge": "a"}, """[plugins]
use = ["data", "sessions"]
""")


def make_space(tmp_path: Path, extra: str = "") -> ws.Workspace:
    root = tmp_path / "hub"
    root.mkdir()
    ws.git(root, "init", "--quiet")
    (root / ".gitignore").write_text(".mush/\n", encoding="utf-8")
    (root / "mush.toml").write_text(BASE + extra, encoding="utf-8")
    return ws.load(root)


def args(**values) -> argparse.Namespace:
    base = {"dry_run": False, "action": "list", "names": [], "pending": False, "now": False, "yes": False}
    return argparse.Namespace(**{**base, **values})


# ------------------------------------------------------------------ config


@pytest.mark.parametrize("text, problem", [
    ('[data]\nbackup = ""', "data.backup"),
    ('[data.e]\npath = "/abs"', "data.e.path"),
    ('[data.e]\npath = "../out"', "data.e.path"),
    ('[data.e]\npath = "x"\nbudget_gb = 0', "data.e.budget_gb"),
    ('[data.e]\npath = "x"\nsize = 1', "unknown key 'size'"),
    ('[data.e]\npath = "x"\nsensitive = "yes"', "data.e.sensitive"),
    ('[sessions]\nquiet_minutes = -1', "sessions.quiet_minutes"),
    ('[sessions]\nevery = 1', "unknown key 'every'"),
])
def test_config_checks_data_and_sessions(text, problem):
    import tomllib

    errors = cfg.validate(tomllib.loads(text))
    assert any(problem in e for e in errors), errors


def test_config_accepts_data_sessions_and_the_digest_role():
    import tomllib

    good = BASE + '[data]\nbackup = "~/b"\n[data.e]\npath = ".mush/data/e"\nbudget_gb = 1.5\nsensitive = true\n' \
                  'rebuild = "run x"\n[sessions]\nquiet_minutes = 0\n'
    assert cfg.validate(tomllib.loads(good.replace('judge = "a"', 'judge = "a"\ndigest = "a"'))) == []


# ------------------------------------------------------------------ data


@pytest.fixture
def data_space(tmp_path):
    backup = tmp_path / "backups"
    space = make_space(tmp_path, f'\n[data]\nbackup = "{backup.as_posix()}"\n'
                                 '[data.vectors]\npath = ".mush/data/vectors"\nbudget_gb = 0.000001\nsensitive = true\n'
                                 'rebuild = "embed again"\n')
    folder = space.root / ".mush" / "data" / "vectors"
    (folder / "sub").mkdir(parents=True)
    (folder / "a.bin").write_bytes(b"a" * 2000)
    (folder / "sub" / "b.bin").write_bytes(b"b" * 10)
    return space, folder, backup / "hub" / "vectors"


def test_data_list_shows_size_budget_and_backup(data_space, capsys):
    space, _, _ = data_space
    assert data.run(plugins.Context(space, None), args()) == 0
    out = capsys.readouterr().out
    assert "vectors" in out and "0.0 MB of 1e-06 GB sensitive OVER BUDGET" in out and "backup: never" in out
    assert "rebuild: embed again" in out


def test_backup_copies_changes_only_and_never_deletes(data_space):
    space, folder, dest = data_space
    item = data.sets(space)["vectors"]
    assert data.backup(space, item, say=lambda s: None) == {"copied": 2, "same": 0, "kept": 0}
    manifest = json.loads((dest / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["files"]["sub/b.bin"]["sha256"] == data.sha256(folder / "sub" / "b.bin")
    assert data.verify(space, item) == []
    (folder / "sub" / "b.bin").unlink()  # deleted by mistake in the workspace
    (folder / "a.bin").write_bytes(b"c" * 2000)
    assert data.backup(space, item, say=lambda s: None) == {"copied": 1, "same": 0, "kept": 1}
    assert (dest / "sub" / "b.bin").read_bytes() == b"b" * 10  # still in the backup
    assert (dest / "a.bin").read_bytes() == b"c" * 2000


def test_verify_finds_a_damaged_copy_and_unsaved_changes(data_space):
    space, folder, dest = data_space
    item = data.sets(space)["vectors"]
    assert data.verify(space, item) == ["vectors: no backup in " + str(dest) + "; run `mush data backup vectors`"]
    data.backup(space, item, say=lambda s: None)
    (dest / "a.bin").write_bytes(b"x" * 2000)
    (folder / "new.bin").write_bytes(b"n")
    (folder / "sub" / "b.bin").write_bytes(b"B" * 10)
    found = data.verify(space, item)
    assert "vectors: a.bin in the backup does not match its hash" in found
    assert "vectors: new.bin is not backed up" in found
    assert "vectors: sub/b.bin changed since the backup" in found
    assert data.run(plugins.Context(space, None), args(action="verify")) == 1


def test_data_that_git_would_commit_or_a_backup_inside_is_refused(tmp_path, capsys):
    space = make_space(tmp_path, '\n[data]\nbackup = "inside"\n[data.raw]\npath = "raw"\n')
    os.chdir(space.root)  # "inside" resolves against the current folder
    (space.root / "raw").mkdir()
    found = data.problems(space)
    assert any("git does not ignore raw" in p for p in found)
    assert any("is inside the workspace" in p for p in found)
    assert data.run(plugins.Context(space, None), args(action="backup")) == 1
    assert not (space.root / "inside").exists()


# ------------------------------------------------------------------ sessions


def claude_line(kind, text, cwd, **extra):
    content = [{"type": "text", "text": text}] if kind == "assistant" else text
    return {"type": kind, "cwd": str(cwd), "message": {"role": kind, "content": content}, **extra}


def write_jsonl(path: Path, lines: list[dict], age_minutes: float = 60) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(line) + "\n" for line in lines), encoding="utf-8")
    old = time.time() - age_minutes * 60
    os.utime(path, (old, old))
    return path


@pytest.fixture
def homes(tmp_path, monkeypatch):
    claude, codex = tmp_path / "claude-home", tmp_path / "codex-home"
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(claude))
    monkeypatch.setenv("CODEX_HOME", str(codex))
    return claude / "projects", codex / "sessions"


def claude_session(projects: Path, cwd: Path, name: str, lines: list[dict], age: float = 60) -> Path:
    return write_jsonl(projects / sessions.encoded(cwd.resolve()) / f"{name}.jsonl", lines, age)


SECRET = "ghp_" + "a" * 36


@pytest.fixture
def two_sessions(tmp_path, homes):
    projects, codex = homes
    space = make_space(tmp_path)
    root = space.root
    claude_session(projects, root, "s1", [
        claude_line("user", "<system-reminder>injected rules</system-reminder>Use Postgres 16 for every gate.", root),
        {"type": "assistant", "cwd": str(root), "message": {"content": [
            {"type": "thinking", "thinking": "private reasoning"},
            {"type": "tool_use", "name": "Bash", "input": {"command": "ls"}}]}},
        {"type": "user", "cwd": str(root), "message": {"content": [
            {"type": "tool_result", "content": "TOOL OUTPUT"}]}},
        claude_line("assistant", f"Agreed. The token {SECRET} stays out of files.", root),
        claude_line("assistant", "side task", root, isSidechain=True),
    ])
    claude_session(projects, root / "sub", "s2", [claude_line("user", "in a subfolder", root / "sub")])
    other = tmp_path / "hub2"  # shares the prefix "hub" but is another workspace
    claude_session(projects, other, "s3", [claude_line("user", "another project", other)])
    claude_session(projects, root, "s4", [claude_line("user", "still going", root)], age=1)  # not quiet yet
    write_jsonl(codex / "2026" / "11" / "30" / "rollout-x.jsonl", [
        {"type": "session_meta", "payload": {"id": "x", "cwd": str(root)}},
        {"type": "response_item", "payload": {"type": "message", "role": "developer",
                                              "content": [{"type": "input_text", "text": "SYSTEM PROMPT"}]}},
        {"type": "response_item", "payload": {"type": "message", "role": "user",
                                              "content": [{"type": "input_text", "text": "Plan the move."}]}},
        {"type": "response_item", "payload": {"type": "function_call", "name": "shell"}},
        {"type": "response_item", "payload": {"type": "message", "role": "assistant",
                                              "content": [{"type": "output_text", "text": "Plan written."}]}},
    ])
    write_jsonl(codex / "2026" / "11" / "30" / "rollout-y.jsonl", [
        {"type": "session_meta", "payload": {"id": "y", "cwd": str(tmp_path / "elsewhere")}}])
    return space


def test_pending_finds_quiet_sessions_of_this_workspace_only(two_sessions):
    state = sessions.load_state(two_sessions)
    found = sessions.pending(two_sessions, state, 10)
    assert sorted(s.path.stem for s in found) == ["rollout-x", "s1", "s2"]
    assert len(sessions.pending(two_sessions, sessions.load_state(two_sessions), 0)) == 4  # --now: s4 too


def test_read_keeps_the_words_only_and_redacts_secrets(two_sessions):
    found = {s.path.stem: s for s in sessions.pending(two_sessions, sessions.load_state(two_sessions), 10)}
    assert sessions.read(found["s1"]) == 5
    text = "\n".join(f"{who}: {t}" for who, t in found["s1"].turns)
    assert text == "PERSON: Use Postgres 16 for every gate.\nAGENT: Agreed. The token [GitHub token redacted] " \
                   "stays out of files."
    sessions.read(found["rollout-x"])
    assert found["rollout-x"].turns == [("PERSON", "Plan the move."), ("AGENT", "Plan written.")]


def test_chunks_split_long_sessions():
    turns = [("PERSON", "x" * 40), ("AGENT", "y" * 40), ("PERSON", "z" * 40)]
    assert len(sessions.chunks(turns, 100)) == 2 and len(sessions.chunks(turns, 1000)) == 1


class FakeRuntime:
    def __init__(self, digest_reply="DIGEST: 2\nFACT: Gates use Postgres 16.\nTASK: Move the db gate to Docker\n",
                 fail=False):
        self.prompts: list[str] = []
        self.digest_reply, self.fail = digest_reply, fail

    def call(self, agent, request):
        self.prompts.append(request.prompt)
        if self.fail:
            return Reply(agent, "", "boom", None, 1, 0.1, [])
        if request.prompt.startswith("# Session digest"):
            return Reply(agent, self.digest_reply, "", Usage(4, 0, 2), 1, 0.1, [])
        return Reply(agent, "NOTE: notes/postgres-16.md\n\n---\nkind: rule\nstatus: active\nsummary: Use Postgres 16 "
                            "in every gate.\nevidence: []\n---\n\nThe production engine.\n", "", Usage(4, 0, 2), 1,
                     0.1, [])


def run_sessions(space, runtime, monkeypatch, answers=None, **flags):
    replies = iter(answers or [])
    monkeypatch.setattr("mush.flows.terminal_confirm", lambda q: next(replies))
    monkeypatch.setattr("sys.stdin.isatty", lambda: answers is not None)
    return sessions.run(plugins.Context(space, lambda: runtime), args(**flags))


def test_a_yes_writes_the_note_and_the_task_and_marks_the_sessions_read(two_sessions, monkeypatch):
    space = two_sessions
    runtime = FakeRuntime()
    # 3 sessions; each digest gives a fact and a task: yes to the first note and task, no to the rest
    code = run_sessions(space, runtime, monkeypatch, answers=[True, True, False, False, False, False])
    assert code == 0
    digests = [p for p in runtime.prompts if p.startswith("# Session digest")]
    assert len(digests) == 3
    s1 = next(p for p in digests if "Postgres 16 for every gate" in p)
    assert "TOOL OUTPUT" not in s1 and "private reasoning" not in s1 and SECRET not in s1 and "injected" not in s1
    assert "another project" not in "".join(digests) and "SYSTEM PROMPT" not in "".join(digests)
    assert (space.root / "memory" / "postgres-16.md").is_file()   # a workspace with no folder uses memory/
    assert [t.title for t in local_tasks(space)] == ["Move the db gate to Docker"]
    state = json.loads((space.state / "sessions.json").read_text(encoding="utf-8"))
    assert len(state["read"]) == 3 and "Postgres" not in json.dumps(state)  # no conversation text kept
    assert sessions.pending(space, sessions.load_state(space), 10) == []
    runs_dir = next((space.state / "runs").iterdir())
    assert "Postgres" not in (runs_dir / "state.json").read_text(encoding="utf-8")


def test_a_session_that_grows_is_read_again_from_where_it_stopped(two_sessions, monkeypatch):
    space = two_sessions
    run_sessions(space, FakeRuntime("DIGEST: 0\n"), monkeypatch, yes=True)
    path = next(sessions.homes()["claude"].rglob("s1.jsonl"))
    lines = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
    write_jsonl(path, lines + [claude_line("user", "Also: never push to main.", space.root)])
    runtime = FakeRuntime("DIGEST: 0\n")
    run_sessions(space, runtime, monkeypatch, yes=True)
    assert len(runtime.prompts) == 1
    assert "never push to main" in runtime.prompts[0] and "Postgres 16 for every gate" not in runtime.prompts[0]


def test_without_a_terminal_nothing_is_called_or_marked(two_sessions, monkeypatch, capsys):
    runtime = FakeRuntime()
    assert run_sessions(two_sessions, runtime, monkeypatch) == 3
    assert runtime.prompts == [] and "3 session(s) wait" in capsys.readouterr().err
    assert len(sessions.pending(two_sessions, sessions.load_state(two_sessions), 10)) == 3


def test_a_failed_call_keeps_the_session_pending(two_sessions, monkeypatch):
    assert run_sessions(two_sessions, FakeRuntime(fail=True), monkeypatch, yes=True) == 1
    assert len(sessions.pending(two_sessions, sessions.load_state(two_sessions), 10)) == 3
    run_sessions(two_sessions, FakeRuntime("no header"), monkeypatch, yes=True)
    assert len(sessions.pending(two_sessions, sessions.load_state(two_sessions), 10)) == 3


def test_every_verb_and_the_hook_remind_of_waiting_sessions(two_sessions, monkeypatch, capsys):
    monkeypatch.chdir(two_sessions.root)
    assert cli.main(["notes"]) == 0
    assert "3 agent session(s) in this workspace are not digested" in capsys.readouterr().err
    assert cli.main(["sessions", "--pending"]) == 0
    assert "3 agent session(s)" in capsys.readouterr().out
    (two_sessions.root / "mush.toml").write_text(BASE.replace('"data", "sessions"', '"data"'), encoding="utf-8")
    assert cli.main(["notes"]) == 0
    assert "not digested" not in capsys.readouterr().err  # plugin off: no reminder


def test_dry_run_lists_without_calls(two_sessions, monkeypatch, capsys):
    runtime = FakeRuntime()
    assert run_sessions(two_sessions, runtime, monkeypatch, dry_run=True) == 0
    assert runtime.prompts == [] and capsys.readouterr().out.count("would digest") == 3
