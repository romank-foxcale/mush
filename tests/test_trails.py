from pathlib import Path

import pytest

from conftest import make_remote
from mush import trails
from mush import workspace as ws
from mush.workspace import WorkspaceError, git, git_out


def zero_repo(tmp_path: Path) -> ws.Workspace:
    """0 repos: init an empty folder, then make the first commit."""
    root = tmp_path / "solo"
    root.mkdir()
    ws.init(root, [])
    git(root, "add", "-A")
    git(root, "commit", "--quiet", "-m", "init")
    return ws.load(root)


def one_repo(tmp_path: Path) -> ws.Workspace:
    """1 repo: a clone of a remote, adopted in place."""
    remote = make_remote(tmp_path / "remotes" / "app.git")
    git(tmp_path, "clone", "--quiet", str(remote), str(tmp_path / "app"))
    ws.init(tmp_path / "app", [])
    return ws.load(tmp_path / "app")


def hub(tmp_path: Path) -> ws.Workspace:
    remotes = [make_remote(tmp_path / "remotes" / f"{name}.git") for name in ("api", "web")]
    (tmp_path / "hub").mkdir()
    ws.init(tmp_path / "hub", [str(r) for r in remotes])
    return ws.load(tmp_path / "hub")


MODES = [zero_repo, one_repo, hub]


def commit(worktree: Path, name: str = "change.txt") -> None:
    (worktree / name).write_text("x\n", encoding="utf-8")
    git(worktree, "add", name)
    git(worktree, "commit", "--quiet", "-m", "change")


@pytest.mark.parametrize("make", MODES)
def test_open_creates_a_worktree_per_repo_on_the_trail_branch(tmp_path: Path, make):
    workspace = make(tmp_path)
    opened = trails.open_trail(workspace, "feat-1")
    assert set(opened) == set(workspace.repos())
    for repo, worktree in opened.items():
        assert worktree == workspace.root / ".mush" / "trails" / "feat-1" / repo
        assert git_out(worktree, "branch", "--show-current") == "feat-1"
    assert trails.list_trails(workspace) == {"feat-1": sorted(workspace.repos())}
    assert trails.open_trail(workspace, "feat-1") == opened  # reopening reuses


@pytest.mark.parametrize("make", MODES)
def test_clean_trail_is_removed_and_branch_kept(tmp_path: Path, make):
    workspace = make(tmp_path)
    trails.open_trail(workspace, "t")
    removed = trails.remove_trail(workspace, "t")
    assert all(not p.exists() for p in removed)
    assert not (workspace.state / "trails" / "t").exists()
    for base in workspace.repos().values():
        assert git(base, "show-ref", "--verify", "refs/heads/t", check=False).returncode == 0


@pytest.mark.parametrize("make", MODES)
def test_dirty_trail_is_refused(tmp_path: Path, make):
    workspace = make(tmp_path)
    opened = trails.open_trail(workspace, "t")
    first = next(iter(opened.values()))
    (first / "untracked.txt").write_text("work\n", encoding="utf-8")
    with pytest.raises(WorkspaceError, match="uncommitted changes"):
        trails.remove_trail(workspace, "t")
    assert all(p.exists() for p in opened.values())  # nothing removed, not even the clean ones


@pytest.mark.parametrize("make", MODES)
def test_unpushed_commit_is_refused(tmp_path: Path, make):
    workspace = make(tmp_path)
    opened = trails.open_trail(workspace, "t")
    commit(next(iter(opened.values())))
    with pytest.raises(WorkspaceError, match="1 commit"):
        trails.remove_trail(workspace, "t")


def test_pushed_commit_is_safe(tmp_path: Path):
    workspace = one_repo(tmp_path)
    worktree = trails.open_trail(workspace, "t")["app"]
    commit(worktree)
    git(worktree, "push", "--quiet", "--no-verify", "origin", "t")  # hooks: test_githooks.py
    assert trails.remove_trail(workspace, "t")


def test_commit_landed_on_default_branch_is_safe(tmp_path: Path):
    """0 repos has no remote: work merged into main exists elsewhere."""
    workspace = zero_repo(tmp_path)
    worktree = trails.open_trail(workspace, "t")[workspace.root.name]
    commit(worktree)
    git(workspace.root, "merge", "--quiet", "--ff-only", "t")
    assert trails.remove_trail(workspace, "t")


def test_trail_can_cover_some_repos(tmp_path: Path):
    workspace = hub(tmp_path)
    assert set(trails.open_trail(workspace, "t", ["web"])) == {"web"}
    with pytest.raises(WorkspaceError, match="unknown repo"):
        trails.open_trail(workspace, "t", ["db"])


@pytest.mark.parametrize("name", ["../x", "a b", "-x", "x.lock", "a..b", ""])
def test_bad_names_are_refused(tmp_path: Path, name: str):
    workspace = zero_repo(tmp_path)
    with pytest.raises(WorkspaceError, match="bad trail name"):
        trails.open_trail(workspace, name)


def test_missing_trail(tmp_path: Path):
    with pytest.raises(WorkspaceError, match="no trail"):
        trails.remove_trail(zero_repo(tmp_path), "nope")


def test_hub_trail_gets_the_plan_that_the_task_names(tmp_path: Path):
    workspace = hub(tmp_path)
    plan = workspace.root / "plans" / "big.md"
    plan.parent.mkdir()
    plan.write_text("# Plan\n", encoding="utf-8")
    trails.open_trail(workspace, "t")
    folder = trails.root(workspace, "t")
    copied, warnings = trails.copy_task_files(workspace, "Do `plans/big.md`, phase 3.", folder)
    assert (copied, warnings) == (["plans/big.md"], [])
    assert (folder / "plans" / "big.md").read_text(encoding="utf-8") == "# Plan\n"
    trails.remove_trail(workspace, "t")
    assert not folder.exists()  # the copy goes with the trail


def test_hub_task_files_skip_missing_and_state_files(tmp_path: Path):
    workspace = hub(tmp_path)
    assert trails.task_files(workspace, "do plans/none.md and .mush/repos/api/README.md") == []


@pytest.mark.parametrize("make", [zero_repo, one_repo])
def test_repo_trail_warns_about_an_uncommitted_plan(tmp_path: Path, make):
    workspace = make(tmp_path)
    plan = workspace.root / "plans" / "big.md"
    plan.parent.mkdir(exist_ok=True)
    plan.write_text("# Plan\n", encoding="utf-8")
    trails.open_trail(workspace, "t")
    folder = next(iter(trails.open_trail(workspace, "t").values()))
    copied, warnings = trails.copy_task_files(workspace, "do plans/big.md", folder)
    assert copied == [] and len(warnings) == 1 and "plans/big.md is not committed" in warnings[0]
    assert not (folder / "plans" / "big.md").exists()
