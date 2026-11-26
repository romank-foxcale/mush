from pathlib import Path

import pytest

from mush.workspace import git


@pytest.fixture(autouse=True)
def isolated_git(tmp_path_factory: pytest.TempPathFactory, monkeypatch: pytest.MonkeyPatch) -> None:
    """Every test sees the same git setup, not the machine's global config."""
    home = tmp_path_factory.mktemp("gitconfig")
    (home / ".gitconfig").write_text(
        "[user]\n\tname = Test Musher\n\temail = test@example.invalid\n[init]\n\tdefaultBranch = main\n",
        encoding="utf-8")
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(home / ".gitconfig"))
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")


def make_remote(folder: Path, files: dict[str, str] | None = None) -> Path:
    """A bare repo with one commit on main, usable as a clone URL."""
    work = folder.with_name(folder.name + "-work")
    work.mkdir(parents=True)
    git(work, "init", "--quiet")
    for name, text in (files or {"README.md": "hello\n"}).items():
        (work / name).parent.mkdir(parents=True, exist_ok=True)
        (work / name).write_text(text, encoding="utf-8")
    git(work, "add", "-A")
    git(work, "commit", "--quiet", "-m", "first")
    git(folder.parent, "clone", "--quiet", "--bare", str(work), str(folder))
    return folder
