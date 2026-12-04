import json
import subprocess
import time
from datetime import datetime, timedelta, timezone

import pytest

from mush import cli
from mush import config as cfg
from mush.sandbox import call as sc
from mush.sandbox import clean
from mush.sandbox.engine import LABEL, Engine, image_tag

NOW = time.time()


def stamp(hours_ago: float) -> str:
    when = datetime.fromtimestamp(NOW - hours_ago * 3600, tz=timezone.utc)
    return when.strftime("%Y-%m-%d %H:%M:%S +0000 UTC")


class FakeEngine:
    """Answers `ps`, `network ls`, `volume ls`, `image ls` and `buildx du` from tables; records every other call."""

    name = "docker"

    def __init__(self, containers=(), networks=(), on_network=None, volumes=(), dangling=(), images=(), cache=()):
        self.tables = {"ps": containers, "network": networks, "volume": volumes, "dangling": dangling,
                       "image": images, "cache": cache}
        self.on_network = on_network or {}
        self.calls: list[tuple[str, ...]] = []

    def run(self, *args, timeout=120, check=True):
        out = ""
        if args[0] == "ps" and any(a.startswith("network=") for a in args):
            net = next(a for a in args if a.startswith("network=")).split("=", 1)[1]
            out = "\n".join(self.on_network.get(net, []))
        elif args[0] == "ps":
            out = "\n".join("\t".join(row) for row in self.tables["ps"])
        elif args[:2] == ("network", "ls"):
            out = "\n".join("\t".join(row) for row in self.tables["network"])
        elif args[:2] == ("volume", "ls"):
            out = "\n".join(self.tables["volume"])
        elif args[:2] == ("image", "ls") and "dangling=true" in args:
            out = "\n".join("\t".join(row) for row in self.tables["dangling"])
        elif args[:2] == ("image", "ls"):
            out = "\n".join("\t".join(row) for row in self.tables["image"])
        elif args[:2] == ("buildx", "du"):
            out = "\n".join(json.dumps(r) for r in self.tables["cache"])
        else:
            self.calls.append(args)
        return subprocess.CompletedProcess(args, 0, out, "")


def dead_token() -> str:
    """A token whose lock file exists but nobody holds: its run ended."""
    clean.live_dir().mkdir(parents=True, exist_ok=True)
    (clean.live_dir() / "0123456789ab.lock").write_bytes(b"")
    return "0123456789ab"


def test_this_process_is_alive_and_an_ended_run_is_not():
    mine = clean.owner()
    assert clean.alive(mine) and clean.owner() == mine
    assert not clean.alive(dead_token())
    assert not (clean.live_dir() / "0123456789ab.lock").exists()  # the ended run's lock file is gone
    assert not clean.alive("ffffffffffff") and not clean.alive("../../x")


def test_only_containers_and_networks_of_ended_runs_are_left_over():
    mine, dead = clean.owner(), dead_token()
    eng = FakeEngine(
        containers=[("c1", "mush-a-proxy", mine, stamp(30)), ("c2", "mush-b-proxy", dead, stamp(1)),
                    ("c3", "mush-old-proxy", "", stamp(7)), ("c4", "mush-new-proxy", "", stamp(1))],
        networks=[("n1", "mush-a-in", mine, stamp(30)), ("n2", "mush-gate-x-net", dead, stamp(1))],
        on_network={"n2": ["s1\tmush-gate-x-db-1"]})
    p = clean.plan(eng, {}, now=NOW)
    assert p.containers == [("c2", "mush-b-proxy"), ("c3", "mush-old-proxy"), ("s1", "mush-gate-x-db-1")]
    assert p.networks == [("n2", "mush-gate-x-net")] and p.worth_asking()


def test_images_untagged_or_unused_for_14_days_but_never_the_current_agent_image():
    clean.mark_used("localhost/mush-gate-api-linux:latest")  # built long ago, used today
    eng = FakeEngine(
        dangling=[("d1", "<none>:<none>", stamp(1), "1GB")],
        images=[("i1", image_tag(), stamp(24 * 90), "2.8GB"),
                ("i2", "localhost/mush-gate-api-linux:latest", stamp(24 * 90), "1.4GB"),
                ("i3", "localhost/mush-gate-work-linux:latest", stamp(24 * 20), "2.6GB"),
                ("i4", "localhost/mush-gate-web-linux:latest", stamp(24 * 3), "900MB")])
    p = clean.plan(eng, {}, now=NOW)
    assert [(i, n) for i, n, _ in p.images] == [("d1", "<untagged>"), ("i3", "localhost/mush-gate-work-linux:latest")]
    assert sum(s for _, _, s in p.images) == 3_600_000_000


def test_cache_not_used_for_7_days_then_the_oldest_above_the_cap():
    cache = [{"Size": "3GB", "LastUsedAt": "2 weeks ago", "Reclaimable": True},
             {"Size": "1GB", "LastUsedAt": "8 days ago", "Reclaimable": True},
             {"Size": "500MB", "LastUsedAt": "8 days ago", "Reclaimable": False},
             {"Size": "2GB", "LastUsedAt": "About an hour ago", "Reclaimable": True}]
    p = clean.plan(FakeEngine(cache=cache), {}, now=NOW)
    assert p.cache_bytes == 4_000_000_000
    assert p.cache_args == [["builder", "prune", "-f", "--filter", "until=168h"],
                            ["builder", "prune", "-f", "--max-used-space", "20000000000"]]
    capped = clean.plan(FakeEngine(cache=cache), {"clean": {"cache_max_gb": 1}}, now=NOW)
    assert capped.cache_bytes == 4_000_000_000 + 1_500_000_000  # 2.5 GB left, 1 GB allowed


def test_small_things_alone_are_not_worth_a_question_after_a_verb():
    small = FakeEngine(cache=[{"Size": "100MB", "LastUsedAt": "30 days ago", "Reclaimable": True}], volumes=["v1"])
    said = []
    assert clean.offer(small, {}, lambda q: pytest.fail("asked"), said.append) == 0 and said == []
    clean.offer(small, {}, lambda q: False, said.append, forced=True)  # `mush clean` always shows the list
    assert "1 unused anonymous volume(s) (any tool)" in said[0] and said[-1] == "not removed"


def test_after_a_yes_everything_in_the_list_is_removed_and_volumes_go_with_containers():
    eng = FakeEngine(containers=[("c2", "mush-b-proxy", dead_token(), stamp(1))], volumes=["v1", "v2"],
                     images=[("i3", "localhost/mush-gate-work-linux:latest", stamp(24 * 20), "2.6GB")],
                     cache=[{"Size": "3GB", "LastUsedAt": "2 weeks ago", "Reclaimable": True}])
    said, asked = [], []
    assert clean.offer(eng, {}, lambda q: asked.append(q) or True, said.append) == 0
    assert asked == ["Remove them?"] and said[-1] == "removed"
    assert eng.calls == [("rm", "-f", "-v", "c2"), ("volume", "rm", "v1", "v2"), ("image", "rm", "i3"),
                         ("builder", "prune", "-f", "--filter", "until=168h"),
                         ("builder", "prune", "-f", "--max-used-space", "20000000000")]


def test_without_a_terminal_nothing_is_removed_and_the_agent_is_told_to_ask():
    eng = FakeEngine(containers=[("c2", "mush-b-proxy", dead_token(), stamp(1))])
    said = []
    clean.offer(eng, {}, lambda q: None, said.append)
    assert eng.calls == [] and "run `mush clean --yes` only after their yes" in said[-1]


@pytest.mark.parametrize("data, answer", [({"clean": {"after_run": "no"}}, None), ({"clean": {"after_run": "yes"}}, "x")])
def test_after_run_no_skips_and_yes_removes_without_asking(data, answer):
    eng = FakeEngine(containers=[("c2", "mush-b-proxy", dead_token(), stamp(1))])
    clean.offer(eng, data, lambda q: pytest.fail("asked"), lambda line: None)
    assert eng.calls == ([] if answer is None else [("rm", "-f", "-v", "c2")])


def test_a_dry_run_only_lists():
    eng = FakeEngine(containers=[("c2", "mush-b-proxy", dead_token(), stamp(1))])
    said = []
    clean.offer(eng, {}, lambda q: pytest.fail("asked"), said.append, forced=True, dry_run=True)
    assert eng.calls == [] and "left-over container(s)" in said[0]


def test_the_proxy_takes_its_volumes_and_containers_carry_the_owner(tmp_path):
    eng = FakeEngine()
    proxy = sc._Proxy(eng, "mush-x", [], [443], tmp_path)
    proxy.stop()
    assert eng.calls[0] == ("rm", "-f", "-v", "mush-x-proxy")
    real = Engine("docker", "docker")
    args = sc.container_args(sc.Call(sc.Kind.GATE, ["true"], "img", trail=tmp_path), real, "n", "none", None, None)
    assert f"mush.owner={clean.owner()}" in args and LABEL in args


@pytest.mark.parametrize("text, seconds", [("32 hours ago", 32 * 3600), ("About an hour ago", 3600),
                                           ("2 weeks ago", 14 * 86400), ("Less than a second ago", 1), ("x", 0)])
def test_docker_human_times(text, seconds):
    assert clean.ago_seconds(text) == seconds


def test_config_keys():
    assert cfg.validate({"clean": {"after_run": "ask", "cache_days": 3, "cache_max_gb": 10, "image_days": 30}}) == []
    assert cfg.validate({"clean": {"after_run": "always", "cache_days": 0}}) == [
        'clean.after_run: "ask", "yes" or "no"', "clean.cache_days: a whole number, 1 or more"]


def test_mush_clean_verb_without_a_terminal_lists_and_waits_for_the_person(tmp_path, monkeypatch, capsys):
    (tmp_path / "mush.toml").write_text("", encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    eng = FakeEngine(containers=[("c2", "mush-b-proxy", dead_token(), stamp(1))])
    monkeypatch.setattr("mush.sandbox.find_engine", lambda name="docker": eng)
    assert cli.main(["clean"]) == 0
    out = capsys.readouterr().out
    assert "left-over container(s)" in out and "only after their yes" in out and eng.calls == []
    assert cli.main(["clean", "--yes"]) == 0 and eng.calls == [("rm", "-f", "-v", "c2")]
