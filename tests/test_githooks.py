"""WP7: git hooks, run by real git against a bare remote."""

from pathlib import Path

import pytest

from conftest import make_remote
from mush import doctor, githooks, trails
from mush import config as cfg
from mush import workspace as ws
from mush.gates import source, stamps
from mush.workspace import WorkspaceError, git, git_out


def one_repo(tmp_path: Path) -> tuple[ws.Workspace, Path]:
    remote = make_remote(tmp_path / "remotes" / "app.git")
    git(tmp_path, "clone", "--quiet", str(remote), str(tmp_path / "app"))
    ws.init(tmp_path / "app", [])
    root = tmp_path / "app"
    git(root, "add", "-A")
    git(root, "commit", "--quiet", "-m", "adopt mush")
    return ws.load(root), remote


def push(folder: Path, *args: str):
    return git(folder, "push", "--quiet", "origin", *args, check=False)


def stamp(workspace: ws.Workspace, folder: Path, repo: str, results: dict | None = None) -> str:
    tree = source.tree(folder)
    stamps.record(workspace, tree, repo, results or {"linux": "passed"})
    return tree


def test_unstamped_push_is_refused_and_a_stamped_one_passes(tmp_path: Path):
    workspace, remote = one_repo(tmp_path)
    root = workspace.root
    refused = push(root, "HEAD:main")
    assert refused.returncode != 0
    assert "has no stamp for app" in refused.stderr
    assert git_out(remote, "rev-parse", "main") != git_out(root, "rev-parse", "HEAD")

    stamp(workspace, root, "app")
    assert push(root, "HEAD:main").returncode == 0
    assert git_out(remote, "rev-parse", "main") == git_out(root, "rev-parse", "HEAD")


def test_a_stamp_of_another_repo_or_a_blocked_tree_is_refused(tmp_path: Path):
    workspace, _ = one_repo(tmp_path)
    tree = stamp(workspace, workspace.root, "other")
    assert "has no stamp for app" in push(workspace.root, "HEAD:main").stderr
    stamp(workspace, workspace.root, "app")
    stamps.block(workspace, tree, "security review running")
    result = push(workspace.root, "HEAD:main")
    assert result.returncode != 0 and "blocked: security review running" in result.stderr
    stamps.unblock(workspace, tree)
    assert push(workspace.root, "HEAD:main").returncode == 0


def test_unverified_stamp_passes_with_a_warning_and_deletion_needs_no_stamp(tmp_path: Path):
    workspace, remote = one_repo(tmp_path)
    stamp(workspace, workspace.root, "app", {"linux": "passed", "windows": "skipped: no runner"})
    result = push(workspace.root, "HEAD:main", "HEAD:refs/heads/extra")
    assert result.returncode == 0
    assert "not verified on: windows" in result.stderr
    (workspace.root / "new.txt").write_text("x\n", encoding="utf-8")  # the tree changes; deletion still passes
    assert push(workspace.root, ":extra").returncode == 0
    assert git(remote, "rev-parse", "--verify", "--quiet", "extra", check=False).returncode != 0


def test_a_trail_uses_the_base_hooks_and_its_own_stamp(tmp_path: Path):
    remote = make_remote(tmp_path / "remotes" / "api.git")
    (tmp_path / "hub").mkdir()
    ws.init(tmp_path / "hub", [str(remote)])
    workspace = ws.load(tmp_path / "hub")
    worktree = trails.open_trail(workspace, "feat")["api"]
    (worktree / "a.txt").write_text("a\n", encoding="utf-8")
    git(worktree, "add", "-A")
    git(worktree, "commit", "--quiet", "-m", "a")
    assert "has no stamp for api" in push(worktree, "feat").stderr
    stamp(workspace, worktree, "api")
    assert push(worktree, "feat").returncode == 0
    # the hub's own repo gets only commit-msg: it has no gate of its own
    folder = githooks.hooks_folder(workspace.root)
    assert githooks.ours(folder / "commit-msg") and not (folder / "pre-push").exists()


def test_an_existing_hook_runs_first_with_the_same_input(tmp_path: Path):
    workspace, _ = one_repo(tmp_path)
    folder = githooks.hooks_folder(workspace.root)
    (folder / "pre-push").unlink()
    (folder / "commit-msg").unlink()
    log = tmp_path / "log.txt"
    (folder / "pre-push").write_text(f'#!/bin/sh\necho "$1" >> "{log.as_posix()}"\ncat >> "{log.as_posix()}"\n'
                                     f'[ ! -f "{(tmp_path / "fail").as_posix()}" ]\n', encoding="utf-8", newline="\n")
    (folder / "commit-msg").write_text('#!/bin/sh\necho "Co-authored-by: Bot <b@x>" >> "$1"\n',
                                       encoding="utf-8", newline="\n")
    (folder / "pre-push").chmod(0o755)
    (folder / "commit-msg").chmod(0o755)
    actions = githooks.install(workspace.root)
    assert len(actions) == 2 and all("mush-chained" in a for a in actions)
    assert githooks.install(workspace.root) == []  # current: nothing to do

    stamp(workspace, workspace.root, "app")
    (tmp_path / "fail").write_text("", encoding="utf-8")
    assert push(workspace.root, "HEAD:main").returncode != 0  # the project's hook still decides
    (tmp_path / "fail").unlink()
    assert push(workspace.root, "HEAD:main").returncode == 0
    text = log.read_text(encoding="utf-8")
    assert text.count("origin") == 2 and "refs/heads/main" in text  # arguments and stdin reached it

    (workspace.root / "b.txt").write_text("b\n", encoding="utf-8")
    git(workspace.root, "add", "b.txt")
    result = git(workspace.root, "commit", "--quiet", "-m", "plain message", check=False)
    assert result.returncode != 0 and "Co-authored-by" in result.stderr  # mush runs after the chained hook


def test_a_foreign_hook_with_a_chained_one_is_not_overwritten(tmp_path: Path):
    workspace, _ = one_repo(tmp_path)
    folder = githooks.hooks_folder(workspace.root)
    (folder / "pre-push").write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    (folder / "pre-push.mush-chained").write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    with pytest.raises(WorkspaceError, match="both exist"):
        githooks.install(workspace.root)
    assert (folder / "pre-push").read_text(encoding="utf-8") == "#!/bin/sh\nexit 0\n"


@pytest.mark.parametrize("message, ok", [
    ("Add the gate cache\n\nKeys use the Dockerfile text.", True),
    ("Fix\n\nCo-authored-by: Claude <noreply@anthropic.com>", False),
    ("Fix\n\nco-authored-by: Jane <j@x.org>", False),
    ("Fix\n\n🤖 Generated with [Claude Code](https://claude.com/claude-code)", False),
    ("Fix\n\nWritten with Codex", False),
    ("Fix\n\nSigned-off-by: Jane <j@x.org>", True),
    ("Document the generator\n\nThe generator writes AGENTS.md.", True),
    ("Fix\n# Generated with a tool: git keeps this line with -F", False),
    ("Fix\n# ------------------------ >8 ------------------------\ndiff\n+Co-authored-by: x", True),
])
def test_commit_message_rules(tmp_path: Path, message: str, ok: bool):
    workspace, _ = one_repo(tmp_path)
    (workspace.root / "mush").mkdir()  # a repo's own mush/ folder must not shadow the installed package
    (workspace.root / "mush" / "__init__.py").write_text("raise SystemExit('wrong mush')\n", encoding="utf-8")
    (workspace.root / "c.txt").write_text(message, encoding="utf-8")
    git(workspace.root, "add", "c.txt")
    path = tmp_path / "msg.txt"
    path.write_text(message, encoding="utf-8")
    result = git(workspace.root, "commit", "--quiet", "--cleanup=scissors", "-F", str(path), check=False)
    assert (result.returncode == 0) == ok, result.stderr


def test_hooks_path_setting_is_reported_not_overridden(tmp_path: Path):
    workspace, _ = one_repo(tmp_path)
    git(workspace.root, "config", "core.hooksPath", ".husky")
    assert "core.hooksPath is .husky" in githooks.install(workspace.root)[0]
    assert not (workspace.root / ".husky").exists()
    checks = {c.name: c for c in doctor.hooks(cfg.load(workspace.root / "mush.toml"))}
    assert not checks["hooks app"].ok and "core.hooksPath" in checks["hooks app"].detail


def test_doctor_finds_missing_and_stale_hooks(tmp_path: Path):
    workspace, _ = one_repo(tmp_path)
    config = cfg.load(workspace.root / "mush.toml")
    assert all(c.ok for c in doctor.hooks(config))
    folder = githooks.hooks_folder(workspace.root)
    (folder / "commit-msg").unlink()
    (folder / "pre-push").write_text(githooks.script("pre-push", str(tmp_path / "gone" / "python")), encoding="utf-8")
    detail = doctor.hooks(config)[0].detail
    assert "no mush commit-msg hook" in detail and "Python that is gone" in detail
    assert ws.init(workspace.root, []) == [f"update the pre-push hook in {workspace.root.resolve()}",
                                           f"install the commit-msg hook in {workspace.root.resolve()}"]
    assert all(c.ok for c in doctor.hooks(config))


def test_outside_a_workspace_the_push_is_not_checked(tmp_path: Path):
    remote = make_remote(tmp_path / "remote.git")
    git(tmp_path, "clone", "--quiet", str(remote), str(tmp_path / "plain"))
    said = []
    assert githooks.pre_push(tmp_path / "plain", ["refs/heads/main abc refs/heads/main 000"], said.append) == 0
    assert "no mush workspace" in said[0]
