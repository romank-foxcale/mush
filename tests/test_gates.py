"""Gates with host backends (no container): seeded failures, targets, stamps, cache keys, lock, pin lint."""

import json
import tomllib
from pathlib import Path

import pytest

from conftest import make_remote
from mush import cli, gates, trails
from mush import workspace as ws
from mush.gates import check as gate_check
from mush.gates import lock, pins, runner, source, stamps
from mush.workspace import WorkspaceError, git

OK = "import sys; sys.exit(0)\n"
STATIC = "import sys; sys.exit(1 if 'TODO' in open('app.py').read() else 0)\n"  # a static check: no TODO in code
CONTRACT = "import sys, app; sys.exit(0 if app.add(2, 3) == 5 else 1)\n"  # a contract: the API still holds
TESTS = "import sys, app; sys.exit(0 if app.add(1, 1) == 2 else 1)\n"
APP = "def add(a, b):\n    return a + b\n"
CHECKS = '["python static.py", "python contract.py", "python tests.py"]'
OTHER = next(t for t in ("linux", "windows", "macos") if t != gates.HOST_TARGET)


def repo(tmp_path: Path, gate: str = f'[gate]\ntarget = "{gates.HOST_TARGET}"\ncheck = {CHECKS}\n',
         files: dict[str, str] | None = None) -> ws.Workspace:
    root = tmp_path / "app"
    root.mkdir()
    ws.init(root, [])
    (root / "mush.toml").write_text(gate, encoding="utf-8")
    base = {"app.py": APP, "static.py": STATIC, "contract.py": CONTRACT, "tests.py": TESTS, "ok.py": OK}
    for name, text in {**base, **(files or {})}.items():
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_text(text, encoding="utf-8")
    git(root, "add", "-A")
    git(root, "commit", "--quiet", "-m", "one")
    return ws.load(root)


def run_check(w: ws.Workspace, **kwargs) -> tuple[bool, list[str]]:
    lines: list[str] = []
    ok = gate_check.check(w, w.root, say=lines.append, **kwargs)
    return ok, lines


def test_configured_timeout_stops_a_hung_check(tmp_path):
    gate = f'[gate]\ntarget = "{gates.HOST_TARGET}"\ntimeout = 1\ncheck = "python slow.py"\n'
    w = repo(tmp_path, gate, {"slow.py": "import time; time.sleep(5)\n"})
    ok, lines = run_check(w)
    assert not ok
    assert any("timed out after 1 s" in line for line in lines)


def test_all_checks_pass_and_the_tree_is_stamped(tmp_path):
    w = repo(tmp_path)
    ok, lines = run_check(w)
    assert ok, lines
    assert [l.split(":")[0] for l in lines[:3]] == [f"ok   app {gates.HOST_TARGET} (none)"] * 3
    stamp = stamps.lookup(w, source.tree(w.root))
    assert stamp["targets"] == {gates.HOST_TARGET: "passed"} and stamp["verified"] is True


@pytest.mark.parametrize("seed, failing", [
    ({"app.py": APP + "# TODO\n"}, "python static.py"),                         # a static check
    ({"app.py": "def add(a, b):\n    return a + b + (a == 2)\n"}, "python contract.py"),  # a contract
    ({"app.py": "def add(a, b):\n    return a * b if a == 1 else a + b\n"}, "python tests.py"),  # a test
])
def test_each_seeded_failure_is_caught_and_every_check_still_runs(tmp_path, seed, failing):
    w = repo(tmp_path)
    for name, text in seed.items():
        (w.root / name).write_text(text, encoding="utf-8")  # uncommitted: the gate tests the files on disk
    ok, lines = run_check(w)
    assert not ok
    reported = [l for l in lines if l.startswith(("ok   app", "FAIL app"))]
    assert len(reported) == 3  # every check is listed (M08)
    assert [l for l in reported if l.startswith("FAIL")] == [
        next(l for l in reported if failing in l)]
    assert stamps.lookup(w, source.tree(w.root)) is None
    assert any(l.startswith("not stamped app") for l in lines)


def test_a_target_that_cannot_run_here_blocks_the_stamp_unless_skipped(tmp_path):
    gate = f'[gate]\ntarget = "{gates.HOST_TARGET}"\ncheck = "python ok.py"\n[gate.{OTHER}]\ncheck = "python ok.py"\n'
    w = repo(tmp_path, gate)
    ok, lines = run_check(w)
    assert not ok and any(f"FAIL app {OTHER} (none): not run here" in l for l in lines)
    assert stamps.lookup(w, source.tree(w.root)) is None
    ok, lines = run_check(w, skips={OTHER: "runs in CI"})
    stamp = stamps.lookup(w, source.tree(w.root))
    assert ok and stamp["verified"] is False and stamp["targets"][OTHER] == "skipped: runs in CI"
    assert lines[-1].endswith(f"(not verified: {OTHER})")


def test_skip_of_an_unknown_target_is_an_error(tmp_path):
    with pytest.raises(WorkspaceError, match="has no such target"):
        run_check(repo(tmp_path), skips={"plan9": "x"})


def test_no_gate_no_stamp(tmp_path):
    ok, lines = run_check(repo(tmp_path, ""))
    assert not ok and "no gate is set" in lines[-1]


def test_stale_sources_fail_the_gate(tmp_path, monkeypatch):
    """M06: the gate checks the marker of a fresh copy before it runs anything."""
    w = repo(tmp_path)
    real = source.copy

    def stale(folder, target):
        real(folder, target)
        return "an-old-nonce"

    monkeypatch.setattr(source, "copy", stale)
    ok, lines = run_check(w)
    assert not ok and "stale or missing sources" in "\n".join(lines)


def test_a_block_prevents_the_stamp(tmp_path):
    """M07: an unfinished flow blocks the stamp of its tree."""
    w = repo(tmp_path)
    tree = source.tree(w.root)
    stamps.block(w, tree, "security review still running")
    ok, lines = run_check(w)
    assert not ok and "blocked: security review still running" in lines[-1]
    stamps.unblock(w, tree)
    assert run_check(w)[0]


def test_an_edit_after_the_stamp_needs_a_new_run(tmp_path):
    w = repo(tmp_path)
    assert run_check(w)[0]
    old = source.tree(w.root)
    (w.root / "app.py").write_text(APP + "\n", encoding="utf-8")
    assert source.tree(w.root) != old and stamps.lookup(w, source.tree(w.root)) is None


def test_invalid_notes_fail_the_check(tmp_path):
    w = repo(tmp_path, files={"notes/bad.md": "---\nkind: idea\n---\n"})
    ok, lines = run_check(w)
    assert not ok and any(l.startswith("FAIL notes: notes/bad.md: kind must be one of") for l in lines)


def test_tree_and_copy_follow_what_git_would_commit(tmp_path):
    w = repo(tmp_path, files={".gitignore": "build/\n"})
    before = source.tree(w.root)
    (w.root / "build").mkdir()
    (w.root / "build" / "out.bin").write_text("x", encoding="utf-8")
    assert source.tree(w.root) == before  # ignored files do not count
    (w.root / "new.py").write_text("x = 1\n", encoding="utf-8")
    (w.root / "ok.py").unlink()
    assert source.tree(w.root) != before
    assert git(w.root, "diff", "--cached", "--name-only").stdout == ""  # the repo's index is untouched
    copy = tmp_path / "copy"
    nonce = source.copy(w.root, copy)
    names = sorted(p.relative_to(copy).as_posix() for p in copy.rglob("*") if p.is_file())
    assert "new.py" in names and "ok.py" not in names and "build/out.bin" not in names
    assert (copy / source.MARKER).read_text(encoding="utf-8") == nonce and len(nonce) == 32
    # the copy is a git repo whose one commit is exactly the tested tree: no history, no marker
    assert git(copy, "rev-parse", "HEAD^{tree}").stdout.strip() == source.tree(w.root)
    assert git(copy, "rev-list", "--count", "HEAD").stdout.strip() == "1"
    tracked = sorted(git(copy, "ls-files").stdout.split())
    assert tracked == sorted(n for n in names if not n.startswith(".git/") and n != source.MARKER)
    assert git(copy, "status", "--porcelain").stdout == ""


@pytest.mark.skipif(__import__("os").name != "nt", reason="the 260-character limit is a Windows limit")
def test_copy_keeps_a_file_whose_path_is_longer_than_260_characters(tmp_path):
    w = repo(tmp_path)
    deep = "/".join(["a_long_folder_name_" + str(i) for i in range(14)]) + "/Deep.java"
    assert len(str(w.root)) + len(deep) > 260
    real = source._long(w.root / deep)
    real.parent.mkdir(parents=True, exist_ok=True)
    real.write_text("class Deep {}\n", encoding="utf-8")
    copy = tmp_path / "copy"
    source.copy(w.root, copy)
    assert source._long(copy / deep).read_text(encoding="utf-8") == "class Deep {}\n"
    assert deep in git(copy, "-c", "core.longpaths=true", "ls-files").stdout.split()


def test_a_check_can_ask_git_about_the_tested_files(tmp_path):
    ls = ("import subprocess, sys; out = subprocess.run(['git', 'ls-files'], capture_output=True, text=True); "
          "sys.exit(0 if out.returncode == 0 and 'app.py' in out.stdout.split() else 1)\n")
    w = repo(tmp_path, gate=f'[gate]\ntarget = "{gates.HOST_TARGET}"\ncheck = "python ls.py"\n', files={"ls.py": ls})
    ok, lines = run_check(w)
    assert ok, lines


def test_tree_of_a_repo_with_no_commit(tmp_path):
    git(tmp_path, "init", "--quiet")
    (tmp_path / "a.txt").write_text("a", encoding="utf-8")
    assert len(source.tree(tmp_path)) == 40


BASE = gates.Target("app", "linux", "docker", ("pytest -q",), "Dockerfile.test", None)


@pytest.mark.parametrize("change", [
    dict(target=gates.Target("app", "linux", "docker", ("pytest -q", "ruff check ."), "Dockerfile.test", None)),
    dict(target=gates.Target("app", "linux", "docker", ("pytest -q",), "Dockerfile.ci", None)),
    dict(target=gates.Target("app", "linux", "docker", ("pytest -q",), "Dockerfile.test", "compose.yml")),
    dict(target=gates.Target("web", "linux", "docker", ("pytest -q",), "Dockerfile.test", None)),
    dict(target=gates.Target("app", "linux", "mise", ("pytest -q",), None, None)),
    dict(tree="t2"), dict(deps={"api": "d2"}), dict(image="sha256:other"), dict(lock="[repos.api]\ncommit = \"2\"\n"),
])
def test_every_input_changes_the_cache_key(change):
    """M04: a cached pass never covers a changed input."""
    inputs = dict(target=BASE, tree="t1", deps={"api": "d1"}, image="sha256:one", lock="[repos.api]\ncommit = \"1\"\n")
    key = lambda i: runner.cache_key(i["target"], i["tree"], i["deps"], i["image"], i["lock"])
    assert key(inputs) == key(dict(inputs)) and key(inputs) != key({**inputs, **change})


def test_unknown_inputs_are_never_cached(tmp_path):
    (tmp_path / "pixi.lock").write_text("", encoding="utf-8")
    t = lambda env: gates.Target("a", "linux", env, ("x",))
    assert runner.cacheable(t("docker"), tmp_path) and runner.cacheable(t("pixi"), tmp_path)
    assert not runner.cacheable(t("none"), tmp_path) and not runner.cacheable(t("mise"), tmp_path)


def test_a_missing_host_tool_is_an_error_not_a_pass(tmp_path, monkeypatch):
    w = repo(tmp_path, f'[gate]\ntarget = "{gates.HOST_TARGET}"\nenv = "pixi"\ncheck = "python ok.py"\n')
    monkeypatch.setattr(runner.shutil, "which", lambda name: None)
    ok, lines = run_check(w)
    assert not ok and any("pixi not found" in l for l in lines)


OWN_IMAGE = Path(__file__).parents[1] / "mush" / "sandbox" / "image" / "Dockerfile"


@pytest.mark.parametrize("text, errors", [
    (OWN_IMAGE.read_text(encoding="utf-8"), []),
    ("FROM python:3.13\n", ["line 1: FROM python:3.13 is not pinned; add @sha256:<digest>"]),
    ("ARG B=x\nFROM $B\n", ["line 2: FROM $B uses a variable; write the image with @sha256:<digest>"]),
    ("FROM a@sha256:1 AS build\nFROM build\nFROM scratch\n", []),
    ("FROM a@sha256:1\nRUN pip install requests==2.0 flask \\\n    && npm i -g left-pad @scope/x @scope/y@1.0\n", [
        "line 2: pip install flask has no version; use flask==<version>",
        "line 2: npm install left-pad has no version; use left-pad@<version>",
        "line 2: npm install @scope/x has no version; use @scope/x@<version>"]),
    ("FROM a@sha256:1\nRUN pip install -r requirements.txt . && python -m pip install x==1\n", []),
    ("FROM a@sha256:1\nRUN apt-get update && apt-get install -y curl git=1:2.39\n", [
        "line 2: apt-get install curl has no version; pin it (curl=<version>) or use a snapshot.debian.org source"]),
])
def test_pin_lint(text, errors):
    assert pins.lint(text) == errors


def test_image_names_must_be_pinned():
    assert pins.image_ref_error("python:3.13") == "image python:3.13 is not pinned; add @sha256:<digest>"
    assert pins.image_ref_error("python@sha256:abc") is None


def hub(tmp_path: Path) -> ws.Workspace:
    api = make_remote(tmp_path / "remotes" / "api.git", {"README.md": "api v1\n"})
    web = make_remote(tmp_path / "remotes" / "web.git", {
        "dep.py": "import os, sys\n"
                  "text = open(os.path.join(os.environ['MUSH_DEP_API'], 'README.md')).read()\n"
                  "sys.exit(0 if text == open('expected.txt').read() else 1)\n",
        "expected.txt": "api v1\n"})
    (tmp_path / "hub").mkdir()
    ws.init(tmp_path / "hub", [str(api), str(web)])
    config = (tmp_path / "hub" / "mush.toml").read_text(encoding="utf-8")
    config = config.replace('web = { url = ', 'web = { after = ["api"], url = ')
    config += f'\n[gate]\ntarget = "{gates.HOST_TARGET}"\ncheck = "git --version"\n' \
              f'[gates.web]\ntarget = "{gates.HOST_TARGET}"\ncheck = "python dep.py"\n'
    (tmp_path / "hub" / "mush.toml").write_text(config, encoding="utf-8")
    return ws.load(tmp_path / "hub")


def test_hub_lock_and_dependency_at_its_locked_commit(tmp_path):
    w = hub(tmp_path)
    trails.open_trail(w, "t", ["web"])
    ok, lines = run_check(w, trail="t")
    assert not ok and "mush.lock has no commit for it; run `mush lock`" in "\n".join(lines)
    path, text = lock.write(w)
    locked = tomllib.loads(text)["repos"]
    assert set(locked) == {"api", "web"} and all(len(v["commit"]) == 40 for v in locked.values())
    assert run_check(w, trail="t")[0]  # web's gate reads api at its locked commit
    # the clone moves on: the gate still uses the locked commit, and check warns
    api = w.repos()["api"]
    (api / "README.md").write_text("api v2\n", encoding="utf-8")
    git(api, "commit", "--quiet", "-am", "v2")
    git(api, "push", "--quiet", "--no-verify", "origin", "HEAD")
    git(api, "fetch", "--quiet", "origin")
    ok, lines = run_check(w, trail="t")
    assert ok and any(l.startswith("warn api: the clone is at") for l in lines)


def test_dependency_in_the_same_trail_wins_over_the_lock(tmp_path):
    w = hub(tmp_path)
    lock.write(w)
    opened = trails.open_trail(w, "t")
    (opened["api"] / "README.md").write_text("api in the trail\n", encoding="utf-8")
    (opened["web"] / "expected.txt").write_text("api in the trail\n", encoding="utf-8")
    ok, lines = run_check(w, trail="t")
    assert ok, lines


def test_which_folders_are_checked(tmp_path):
    w = hub(tmp_path)
    with pytest.raises(WorkspaceError, match="a hub has no code of its own"):
        gate_check.folders(w, w.root, None)
    opened = trails.open_trail(w, "t", ["api"])
    assert gate_check.folders(w, opened["api"] / "sub", None) == {"api": opened["api"]}
    with pytest.raises(WorkspaceError, match="no trail 'x'"):
        gate_check.folders(w, w.root, "x")


def test_cli_check_and_lock(tmp_path, monkeypatch, capsys):
    gate = f'[gate]\ntarget = "{gates.HOST_TARGET}"\ncheck = "python ok.py"\n[gate.{OTHER}]\ncheck = "python ok.py"\n'
    w = repo(tmp_path, gate)
    monkeypatch.chdir(w.root)
    assert cli.main(["--dry-run", "check"]) == 0
    assert capsys.readouterr().out.count("would run app") == 2
    assert cli.main(["check"]) == 1
    assert cli.main(["check", "--skip-target", OTHER, "  "]) == 1
    assert "needs a reason" in capsys.readouterr().err
    assert cli.main(["check", "--skip-target", OTHER, "CI runs it"]) == 0
    assert cli.main(["lock"]) == 0 and (w.root / "mush.lock").is_file()
    assert json.dumps(tomllib.loads((w.root / "mush.lock").read_text(encoding="utf-8"))) == "{}"


def test_a_hub_dockerfile_is_found_in_the_workspace_and_its_folder_is_a_cache_input(tmp_path):
    w = repo(tmp_path)
    target = gates.Target("app", "linux", "docker", ("true",), "hub:gates/app/Dockerfile", None)
    copy = tmp_path / "copy"
    copy.mkdir()
    with pytest.raises(runner.GateError, match="hub:gates/app/Dockerfile: no such file"):
        runner.dockerfile(w, target, copy)
    folder = w.root / "gates" / "app"
    folder.mkdir(parents=True)
    (folder / "Dockerfile").write_text("FROM busybox@sha256:" + "a" * 64 + "\nCOPY req.lock /r\n", encoding="utf-8")
    (folder / "req.lock").write_text("six==1\n", encoding="utf-8")
    assert runner.dockerfile(w, target, copy) == (folder / "Dockerfile", folder)
    first = runner.image_input(w, target, copy)
    (folder / "req.lock").write_text("six==2\n", encoding="utf-8")
    assert runner.image_input(w, target, copy) != first
    in_repo = gates.Target("app", "linux", "docker", ("true",), "Dockerfile.test", None)
    (copy / "Dockerfile.test").write_text("FROM x@sha256:" + "b" * 64 + "\n", encoding="utf-8")
    assert runner.dockerfile(w, in_repo, copy) == (copy / "Dockerfile.test", copy)
    assert lock.images(w, "app", copy) == {}  # the workspace's own gate is a host gate
    w.config.data["gate"] = {"env": "docker", "image": "hub:gates/app/Dockerfile", "check": "true"}
    assert lock.images(w, "app", copy) == {"app/linux": ["busybox@sha256:" + "a" * 64]}


@pytest.mark.parametrize("image", ["hub:", "hub:/abs/Dockerfile", "hub:../out/Dockerfile"])
def test_a_hub_dockerfile_path_stays_in_the_workspace(image):
    from mush import config as cfg

    errors = cfg.validate({"gate": {"env": "docker", "image": image, "check": "true"}})
    assert any('"hub:<path>" names a file inside the workspace' in e for e in errors), errors


def test_dry_run_check_in_a_hub_without_a_trail_says_why(tmp_path, monkeypatch, capsys):
    w = hub(tmp_path)
    monkeypatch.chdir(w.root)
    assert cli.main(["--dry-run", "check"]) == 1
    assert "a hub has no code of its own: name a trail" in capsys.readouterr().err


def test_a_host_check_runs_in_the_long_form_of_its_folder(tmp_path):
    """On Windows %TEMP% can be an 8.3 short path; tools such as vitest fail below a working folder in that form."""
    probe = ("import os, sys; from pathlib import Path; here = os.getcwd(); "
             "sys.exit(0 if here == str(Path(here).resolve()) and '~' not in here else 1)\n")
    w = repo(tmp_path, gate=f'[gate]\ntarget = "{gates.HOST_TARGET}"\ncheck = "python probe.py"\n',
             files={"probe.py": probe})
    ok, lines = run_check(w)
    assert ok, lines


def test_a_host_check_finds_the_workspace_through_mush_workspace(tmp_path):
    """A host check runs in a temporary copy of the tree, so a tool kept in the workspace (a Python environment
    under .mush/env/, a script under gates/) is out of its reach without the workspace root."""
    probe = ("import os, sys; from pathlib import Path; root = Path(os.environ['MUSH_WORKSPACE']); "
             "sys.exit(0 if (root / '.mush' / 'tool.txt').read_text() == 'here' and Path.cwd() != root else 1)\n")
    w = repo(tmp_path, gate=f'[gate]\ntarget = "{gates.HOST_TARGET}"\ncheck = "python probe.py"\n',
             files={"probe.py": probe})
    w.state.mkdir(exist_ok=True)
    (w.state / "tool.txt").write_text("here", encoding="utf-8")  # .mush/ is git-ignored: not in the copy
    ok, lines = run_check(w)
    assert ok, lines

def test_a_hub_compose_file_is_found_and_is_a_cache_input(tmp_path):
    w = repo(tmp_path)
    target = gates.Target("app", "linux", "docker", ("true",), "Dockerfile.test", "hub:gates/app/compose.yml")
    copy = tmp_path / "copy"
    copy.mkdir()
    with pytest.raises(runner.GateError, match="no such file"):
        runner.services_file(w, target, copy)
    (w.root / "gates" / "app").mkdir(parents=True)
    (w.root / "gates" / "app" / "compose.yml").write_text("services: {}\n", encoding="utf-8")
    assert runner.services_file(w, target, copy) == w.root / "gates" / "app" / "compose.yml"
    first = runner.services_input(w, target, copy)
    (w.root / "gates" / "app" / "init.sql").write_text("select 1;\n", encoding="utf-8")
    assert runner.services_input(w, target, copy) != first
    in_repo = gates.Target("app", "linux", "docker", ("true",), "Dockerfile.test", "compose.yml")
    assert runner.services_file(w, in_repo, copy) == copy / "compose.yml"
    assert runner.services_input(w, in_repo, copy) is None
