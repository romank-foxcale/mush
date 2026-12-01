"""Docker gates against a real engine: build, cache, no network, services, pin lint, stale marker.

Run with MUSH_CONTAINER_TESTS=1, as the other container tests.
"""

import os
from pathlib import Path

import pytest

from mush import sandbox
from mush import workspace as ws
from mush.gates import check as gate_check
from mush.gates import runner, source, stamps
from mush.workspace import git

pytestmark = pytest.mark.skipif(os.environ.get("MUSH_CONTAINER_TESTS") != "1",
                                reason="set MUSH_CONTAINER_TESTS=1 to run container tests")

BUSYBOX = "busybox@sha256:a7dbc319b1438115a207e11930dc4bb3e643dcb3ec0bdd694bb36cd8fad289ec"
DOCKERFILE = f"FROM {BUSYBOX}\n"
COMPOSE = f"""services:
  web:
    image: {BUSYBOX}
    command: ["sh", "-c", "echo service-ok > /www/index.html && httpd -f -p 8080 -h /www"]
    tmpfs: ["/www"]
    healthcheck:
      test: ["CMD", "wget", "-q", "-O", "/dev/null", "http://127.0.0.1:8080/"]
      interval: 1s
      retries: 30
"""
CHECKS = [
    "grep -q 'def add' app.py",                                                     # static check
    "test \"$(cat app.py | wc -l)\" -ge 2",                                          # contract stand-in
    "echo report > /out/report.txt && echo tmp > /tmp/t",                           # writable output and temp
    "if wget -q -T 5 -O /dev/null http://1.1.1.1/; then exit 1; fi",                # no network
]


@pytest.fixture(scope="module")
def eng():
    return sandbox.find_engine(os.environ.get("MUSH_ENGINE", "docker"))


def toml_list(items: list[str]) -> str:
    return "[" + ", ".join("'''" + i + "'''" for i in items) + "]"


def repo(tmp_path: Path, checks: list[str] = CHECKS, services: bool = False, dockerfile: str = DOCKERFILE,
         image: str = "Dockerfile.gate") -> ws.Workspace:
    root = tmp_path / "app"
    root.mkdir(parents=True)
    ws.init(root, [])
    gate = f'[gate]\nenv = "docker"\nimage = "{image}"\ncheck = {toml_list(checks)}\n'
    if services:
        gate += 'services = "compose.test.yml"\n'
    (root / "mush.toml").write_text(gate, encoding="utf-8")
    (root / "app.py").write_text("def add(a, b):\n    return a + b\n", encoding="utf-8")
    (root / "Dockerfile.gate").write_text(dockerfile, encoding="utf-8")
    (root / "compose.test.yml").write_text(COMPOSE, encoding="utf-8")
    git(root, "add", "-A")
    git(root, "commit", "--quiet", "-m", "one")
    return ws.load(root)


def run_check(w, eng, **kwargs):
    lines: list[str] = []
    return gate_check.check(w, w.root, engine=eng, say=lines.append, **kwargs), lines


def test_docker_gate_passes_then_is_cached_then_reruns_after_an_edit(tmp_path, eng):
    w = repo(tmp_path)
    ok, lines = run_check(w, eng)
    assert ok, lines
    assert sum(l.startswith("ok   app linux (docker)") for l in lines) == len(CHECKS)
    ok, lines = run_check(w, eng)
    assert ok and "ok   app linux (docker): cached pass" in lines
    (w.root / "app.py").write_text("def add(a, b):\n    return b + a\n", encoding="utf-8")
    ok, lines = run_check(w, eng)
    assert ok and "ok   app linux (docker): cached pass" not in lines
    (w.root / "app.py").write_text("x = 1\n", encoding="utf-8")
    ok, lines = run_check(w, eng)
    assert not ok and any(l.startswith("FAIL app linux (docker): grep -q 'def add' app.py") for l in lines)
    assert stamps.lookup(w, source.tree(w.root)) is None


def test_a_changed_image_is_not_a_cached_pass(tmp_path, eng):
    w = repo(tmp_path, ["true"])
    assert run_check(w, eng)[0]
    (w.root / "Dockerfile.gate").write_text(DOCKERFILE + "ENV MUSH_TEST=2\n", encoding="utf-8")
    ok, lines = run_check(w, eng)
    assert ok and "ok   app linux (docker): cached pass" not in lines


def test_services_are_reachable_and_nothing_else(tmp_path, eng):
    w = repo(tmp_path, ["wget -q -O - http://web:8080/ | grep -q service-ok",
                        "if wget -q -T 5 -O /dev/null http://1.1.1.1/; then exit 1; fi"], services=True)
    ok, lines = run_check(w, eng)
    assert ok, lines
    left = eng.run("ps", "-aq", "--filter", "label=mush.sandbox=1").stdout.split()
    nets = eng.run("network", "ls", "-q", "--filter", "label=mush.sandbox=1").stdout.split()
    assert left == [] and nets == []


def test_unpinned_images_are_refused(tmp_path, eng):
    ok, lines = run_check(repo(tmp_path / "a", ["true"], dockerfile="FROM busybox:1.37\n"), eng)
    assert not ok and "line 1: FROM busybox:1.37 is not pinned" in "\n".join(lines)
    ok, lines = run_check(repo(tmp_path / "b", ["true"], image="busybox:1.37"), eng)
    assert not ok and "image busybox:1.37 is not pinned" in "\n".join(lines)


def test_a_pinned_image_name_works(tmp_path, eng):
    ok, lines = run_check(repo(tmp_path, ["true"], image=BUSYBOX), eng)
    assert ok, lines


def test_stale_sources_fail_inside_the_container(tmp_path, eng, monkeypatch):
    w = repo(tmp_path, ["true"])
    real = source.copy

    def stale(folder, target):
        real(folder, target)
        return "an-old-nonce"

    monkeypatch.setattr(source, "copy", stale)
    ok, lines = run_check(w, eng, use_cache=False)
    assert not ok and f"exit {runner.STALE}" in "\n".join(lines) and "stale or missing sources" in "\n".join(lines)


def test_a_hub_dockerfile_builds_from_its_own_folder_and_its_files_decide_the_cache(tmp_path, eng):
    """image = "hub:<path>": the Dockerfile and its context live in the workspace, not in the repo (a repo the
    team does not change). The folder is git-ignored here, so only its own hash can make the cached pass stale."""
    w = repo(tmp_path, ["grep -q v1 /marker.txt"], image="hub:gates/app/Dockerfile")
    gates_dir = w.root / "gates" / "app"
    gates_dir.mkdir(parents=True)
    (gates_dir / "Dockerfile").write_text(DOCKERFILE + "COPY marker.txt /marker.txt\n", encoding="utf-8")
    (gates_dir / "marker.txt").write_text("v1\n", encoding="utf-8")
    (w.root / ".gitignore").write_text((w.root / ".gitignore").read_text(encoding="utf-8") + "gates/\n",
                                       encoding="utf-8")
    git(w.root, "commit", "--quiet", "-am", "ignore gates")
    ok, lines = run_check(w, eng)
    assert ok, lines
    assert "ok   app linux (docker): cached pass" in run_check(w, eng)[1]
    (gates_dir / "marker.txt").write_text("v2\n", encoding="utf-8")  # only the hub folder changed
    ok, lines = run_check(w, eng)
    assert not ok and "ok   app linux (docker): cached pass" not in lines


GIT_IMAGE = "alpine/git@sha256:c0280cf9572316299b08544065d3bf35db65043d5e3963982ec50647d2746e26"


def test_git_works_on_the_copy_inside_the_container(tmp_path, eng):
    """The copy belongs to another user in the container; mush sets safe.directory, so git answers."""
    w = repo(tmp_path, ["git ls-files | grep -qx app.py", "test -z \"$(git status --porcelain)\""],
             dockerfile=f"FROM {GIT_IMAGE}\nENTRYPOINT []\n")
    ok, lines = run_check(w, eng)
    assert ok, lines

def test_hub_services_are_reachable_and_their_file_decides_the_cache(tmp_path, eng):
    """services = "hub:<path>": the compose file lives in the workspace, not in the repo."""
    w = repo(tmp_path, ["wget -q -O - http://web:8080/ | grep -q service-ok"])
    gate = (w.root / "mush.toml").read_text(encoding="utf-8") + 'services = "hub:gates/app/compose.yml"\n'
    (w.root / "mush.toml").write_text(gate, encoding="utf-8")
    (w.root / "gates" / "app").mkdir(parents=True)
    (w.root / "gates" / "app" / "compose.yml").write_text(COMPOSE, encoding="utf-8")
    (w.root / "compose.test.yml").unlink()  # nothing in the repo
    (w.root / ".gitignore").write_text((w.root / ".gitignore").read_text(encoding="utf-8") + "gates/\n",
                                       encoding="utf-8")
    git(w.root, "add", "-A")
    git(w.root, "commit", "--quiet", "-m", "hub services")
    w = ws.load(w.root)
    ok, lines = run_check(w, eng)
    assert ok, lines
    assert "ok   app linux (docker): cached pass" in run_check(w, eng)[1]
    (w.root / "gates" / "app" / "compose.yml").write_text(COMPOSE.replace("service-ok", "changed"), encoding="utf-8")
    ok, lines = run_check(w, eng)
    assert not ok and "ok   app linux (docker): cached pass" not in lines
