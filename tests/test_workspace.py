from pathlib import Path

import pytest

from conftest import make_remote
from mush import cli
from mush import workspace as ws
from mush.workspace import WorkspaceError, git, git_out


def test_empty_folder_becomes_a_repo_with_config(tmp_path: Path):
    actions = ws.init(tmp_path, [])
    assert (tmp_path / ".git").is_dir()
    assert (tmp_path / "mush.toml").is_file()
    assert ".mush/" in (tmp_path / ".gitignore").read_text(encoding="utf-8").splitlines()
    assert actions[0].startswith("git init")
    workspace = ws.load(tmp_path)
    assert not workspace.hub and workspace.repos() == {tmp_path.name: tmp_path}


def test_existing_repo_is_adopted_and_gitignore_kept(tmp_path: Path):
    git(tmp_path, "init", "--quiet")
    (tmp_path / ".gitignore").write_text("dist/", encoding="utf-8")  # no final newline
    actions = ws.init(tmp_path, [])
    assert not any(a.startswith("git init") for a in actions)
    assert (tmp_path / ".gitignore").read_text(encoding="utf-8") == "dist/\n.mush/\n"


def test_subfolder_of_a_repo_is_refused(tmp_path: Path):
    git(tmp_path, "init", "--quiet")
    (tmp_path / "sub").mkdir()
    with pytest.raises(WorkspaceError, match="inside the repo"):
        ws.init(tmp_path / "sub", [])


def test_non_empty_plain_folder_is_refused(tmp_path: Path):
    (tmp_path / "notes.txt").write_text("x", encoding="utf-8")
    with pytest.raises(WorkspaceError, match="not empty"):
        ws.init(tmp_path, [])
    assert not (tmp_path / "mush.toml").exists()


def test_hub_clones_each_repo(tmp_path: Path):
    api = make_remote(tmp_path / "remotes" / "api.git")
    web = make_remote(tmp_path / "remotes" / "web.git")
    hub = tmp_path / "hub"
    hub.mkdir()
    ws.init(hub, [str(api), str(web)])
    workspace = ws.load(hub)
    assert workspace.hub
    assert set(workspace.repos()) == {"api", "web"}
    for clone in workspace.repos().values():
        assert (clone / "README.md").read_text(encoding="utf-8") == "hello\n"
    assert git_out(hub, "status", "--porcelain") == "?? .gitignore\n?? mush.toml"  # clones are ignored


def test_a_repo_branch_is_the_base_of_its_trails_and_the_lock(tmp_path: Path):
    from mush import trails
    from mush.gates import lock

    api = make_remote(tmp_path / "remotes" / "api.git")
    work = tmp_path / "remotes" / "api.git-work"
    git(work, "switch", "--quiet", "-c", "develop")
    (work / "dev.txt").write_text("dev\n", encoding="utf-8")
    git(work, "add", "-A")
    git(work, "commit", "--quiet", "-m", "dev")
    git(work, "push", "--quiet", str(api), "develop")
    hub = tmp_path / "hub"
    hub.mkdir()
    git(hub, "init", "--quiet")
    (hub / "mush.toml").write_text(f'[repos]\napi = {{ url = "{api.as_posix()}", branch = "develop" }}\n',
                                   encoding="utf-8")
    actions = ws.init(hub, [])
    assert any(a.endswith(" on develop") for a in actions)
    workspace = ws.load(hub)
    base = workspace.repos()["api"]
    assert trails.default_branch(base) == "origin/develop"
    opened = trails.open_trail(workspace, "feat")
    assert (opened["api"] / "dev.txt").is_file()  # the trail starts from develop, not from the default main
    assert lock.default_commit(base) == git_out(base, "rev-parse", "origin/develop")  # mush.lock pins develop
    git(base, "remote", "set-head", "origin", "main")  # a clone made before the key was set
    assert "set api's base branch to develop" in ws.init(hub, [])


def test_a_repo_branch_must_be_a_name():
    from mush import config as cfg

    assert cfg.validate({"repos": {"api": {"url": "x", "branch": ""}}}) == [
        'repos.api.branch: the branch that trails start from, e.g. "develop"']


def test_hub_init_again_clones_only_missing(tmp_path: Path):
    api = make_remote(tmp_path / "remotes" / "api.git")
    hub = tmp_path / "hub"
    hub.mkdir()
    ws.init(hub, [str(api)])
    assert ws.init(hub, []) == ["all repos are cloned; nothing to do"]


def test_init_in_a_clone_that_has_mush_toml_ignores_the_state(tmp_path: Path):
    remote = make_remote(tmp_path / "remotes" / "app.git", {"mush.toml": "# mush\n"})
    git(tmp_path, "clone", "--quiet", str(remote), str(tmp_path / "app"))
    actions = ws.init(tmp_path / "app", [])
    assert actions[0] == f"add .mush/ to {(tmp_path / 'app').resolve() / '.gitignore'}"
    assert (tmp_path / "app" / ".gitignore").read_text(encoding="utf-8") == ".mush/\n"
    assert ws.init(tmp_path / "app", []) == [f"{(tmp_path / 'app').resolve() / 'mush.toml'} exists; nothing to do"]


def test_dry_run_writes_nothing(tmp_path: Path):
    actions = ws.init(tmp_path, ["github.com/acme/api"], dry_run=True)
    assert list(tmp_path.iterdir()) == []
    assert actions[-1] == f"clone https://github.com/acme/api into {tmp_path.resolve() / '.mush' / 'repos' / 'api'}"


@pytest.mark.parametrize("url, expected", [
    ("github.com/acme/api", "https://github.com/acme/api"),
    ("https://github.com/acme/api.git", "https://github.com/acme/api.git"),
    ("git@github.com:acme/api.git", "git@github.com:acme/api.git"),
])
def test_clone_url(tmp_path: Path, url: str, expected: str):
    assert ws.clone_url(url, tmp_path) == expected


@pytest.mark.parametrize("url, name", [
    ("github.com/acme/api", "api"), ("git@github.com:acme/web.git", "web"), ("C:\\remotes\\db.git", "db")])
def test_repo_name(url: str, name: str):
    assert ws.repo_name(url) == name


def test_cli_init(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]):
    monkeypatch.chdir(tmp_path)
    assert cli.main(["--dry-run", "init"]) == 0
    assert capsys.readouterr().out.startswith("would git init")
    assert cli.main(["init"]) == 0
    assert (tmp_path / "mush.toml").is_file()
    assert cli.main(["init", "github.com/acme/api"]) == 1
    assert "add the repos to its [repos] table" in capsys.readouterr().err


def test_dotted_repo_name_is_quoted(tmp_path: Path):
    remote = make_remote(tmp_path / "remotes" / "my.app.git")
    (tmp_path / "hub").mkdir()
    ws.init(tmp_path / "hub", [str(remote)])
    assert set(ws.load(tmp_path / "hub").repos()) == {"my.app"}


def test_hub_clones_keep_files_as_committed_even_with_autocrlf(tmp_path):
    """Git for Windows sets core.autocrlf=true system-wide; a Linux gate must still test the committed bytes."""
    import os

    from mush import trails

    with open(os.environ["GIT_CONFIG_GLOBAL"], "a", encoding="utf-8") as config:
        config.write("[core]\n\tautocrlf = true\n")
    api = make_remote(tmp_path / "remotes" / "api.git", {"data.txt": "a\nb\n"})
    hub = tmp_path / "hub"
    hub.mkdir()
    ws.init(hub, [str(api)])
    base = ws.load(hub).repos()["api"]
    assert (base / "data.txt").read_bytes() == b"a\nb\n"
    # a clone made before mush set this: its files and a clean trail are rewritten; a trail with changes is kept
    git(base, "config", "--unset", "core.autocrlf")
    git(base, "rm", "--cached", "-r", "--quiet", ".")
    git(base, "reset", "--hard", "--quiet")
    assert (base / "data.txt").read_bytes() == b"a\r\nb\r\n"
    clean = trails.open_trail(ws.load(hub), "clean")["api"]
    dirty = trails.open_trail(ws.load(hub), "dirty")["api"]
    (dirty / "new.txt").write_text("mine\n", encoding="utf-8")
    assert (clean / "data.txt").read_bytes() == b"a\r\nb\r\n"
    actions = ws.init(hub, [])
    assert "keep api's files as committed (core.autocrlf=false)" in actions
    assert any(a.startswith("warning:") and "dirty" in a for a in actions)
    assert (base / "data.txt").read_bytes() == b"a\nb\n" and (clean / "data.txt").read_bytes() == b"a\nb\n"
    assert (dirty / "new.txt").is_file()
    assert not any("core.autocrlf" in a for a in ws.init(hub, []))  # done once
