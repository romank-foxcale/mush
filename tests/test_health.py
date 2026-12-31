"""The shared health file (mush.health): error classes, reset times, marks that every hub sees, and the engine
skipping a subscription that is down."""

from datetime import datetime, timedelta

import pytest

from mush import cli, health
from mush.flows import engine
from mush.flows.engine import Options
from test_fallback import failing, space  # noqa: F401 (fixture)
from test_flows import runtime
from test_team_build import calls, team

NOW = datetime(2026, 12, 7, 10, 0)


@pytest.mark.parametrize("error, kind", [
    ("Claude AI usage limit reached|1765100000", "quota"),
    ("You've hit your usage limit. Upgrade to Pro or try again in 2 days 3 hours.", "quota"),
    ("exit code 1: 429 Too Many Requests", "quota"),
    ("Failed to authenticate: OAuth token revoked. Please log in again or contact your administrator.", "login"),
    ("Reconnecting... 5/5 (request timed out)", "transient"),
    ("API Error: 529 overloaded_error", "transient"),
    ("timed out after 900 s", "stuck"),
    ("timed out after 900 s without progress", "stuck"),
    ("stopped at the cap of 100 tool calls", "stuck"),
    ("no RESULT line", "other"),
])
def test_classify(error, kind):
    assert health.classify(error) == kind


@pytest.mark.parametrize("error, expected", [
    ("try again in 2 days 3 hours", NOW + timedelta(days=2, hours=3)),
    ("retry after 90 seconds", NOW + timedelta(seconds=90)),
    ("limit resets in 5h", NOW + timedelta(hours=5)),
    ("You've hit your limit · resets 3pm (Europe/Berlin)", NOW.replace(hour=15)),
    ("try again at 9:30 AM", NOW.replace(hour=9, minute=30) + timedelta(days=1)),
    ("usage limit reached", None),
])
def test_reset_time(error, expected):
    assert health.reset_time(error, NOW) == expected


def test_a_mark_is_shared_has_bounds_and_clears():
    key = health.subscription({"cli": "cursor", "model": "grok"})
    assert key == "cursor"
    assert health.subscription({"cli": "claude", "model": "a"}) == health.subscription({"cli": "claude", "model": "b"})
    entry = health.mark(key, "quota", "usage limit reached", NOW)
    assert entry["until"] == "2026-12-07T11:00"  # no reset time in the error: one hour
    assert health.down(key, NOW + timedelta(minutes=59)) and not health.down(key, NOW + timedelta(minutes=61))
    assert health.mark(key, "quota", "try again in 1 seconds", NOW)["until"] == "2026-12-07T10:05"  # at least 5 min
    assert health.mark(key, "login", "OAuth token revoked", NOW)["until"] == "2026-12-14T10:00"
    health.ok(key)
    assert health.load() == {}


def test_a_usage_limit_marks_the_subscription_and_the_next_run_skips_it_at_once(space):  # noqa: F811
    agents = team()
    run = engine.start(runtime(space, failing(agents, {("check", "c"): "You've hit your usage limit"})),
                       "build", "add the feature", Options(yes=True))
    assert run.data["status"] == "done", run.data["reason"]
    assert health.down("cursor")
    assert any("Cursor: grok -> Codex: gpt high. REASON: You've hit your usage limit (down until" in s
               for s in run.data["switches"])
    second = team()
    run = engine.start(runtime(space, second), "build", "add another feature", Options(yes=True))
    assert run.data["status"] == "done", run.data["reason"]
    assert "c" not in [agent for agent, _ in calls(second, "check")]  # no call to a subscription that is down
    assert all("REASON: You've hit your usage limit (down until" in s for s in run.data["switches"])


def test_a_transient_error_gets_one_more_try_on_the_same_agent(space):  # noqa: F811
    agents = team()
    flaky = {"n": 0}

    def call(agent, request):
        reply = agents(agent, request)
        if agents.calls[-1][0] == "draft" and flaky["n"] == 0:
            flaky["n"] += 1
            return type(reply)(agent, "", "", None, 0, 1.0, [], "Reconnecting... 5/5 (request timed out)")
        return reply

    run = engine.start(runtime(space, call), "build", "add the feature", Options(yes=True))
    assert run.data["status"] == "done", run.data["reason"]
    assert [agent for agent, _ in calls(agents, "draft")] == ["b", "b"]
    assert not run.data.get("switches")
    assert health.load() == {}


def test_a_success_clears_an_old_mark_when_the_agent_is_last_in_its_chain(space):  # noqa: F811
    health.mark("codex", "quota", "usage limit reached")
    agents = team()
    run = engine.start(runtime(space, agents), "build", "add the feature", Options(yes=True))
    assert run.data["status"] == "done", run.data["reason"]
    assert [agent for agent, _ in calls(agents, "draft")] == ["b/fallback1"]  # b is down: its fallback entry (the model of a) plans
    assert health.down("codex")


def test_the_health_verb_lists_and_clears(capsys):
    assert cli.main(["health"]) == 0
    assert "every subscription is up" in capsys.readouterr().out
    health.mark("cursor", "quota", "usage limit reached")
    assert cli.main(["health"]) == 0
    assert "cursor: down until" in capsys.readouterr().out
    assert cli.main(["health", "clear", "nope"]) == 1
    assert cli.main(["health", "clear", "cursor"]) == 0
    assert "cleared cursor" in capsys.readouterr().out
    assert health.load() == {}


def test_parallel_marks_and_reads_do_not_fail_or_lose_a_mark():
    """Windows: os.replace fails while another thread has the file open (CI, PR #42). Reviewers run in parallel."""
    from concurrent.futures import ThreadPoolExecutor

    def work(n):
        health.mark(f"sub{n % 4}", "quota", "usage limit reached")
        for _ in range(20):
            health.load()
            health.down(f"sub{(n + 1) % 4}")

    with ThreadPoolExecutor(max_workers=8) as pool:
        list(pool.map(work, range(32)))
    assert set(health.load()) == {"sub0", "sub1", "sub2", "sub3"}
    assert not list(health.path().parent.glob("health-*.tmp"))
