"""WP10: task sources and `mush next` with fake collect and triage agents."""

import json
import re
from pathlib import Path

import pytest

from mush import cli, sources
from mush import workspace as ws
from mush.agents import Access, Reply
from mush.team import Identity
from helpers import config_text

MARKER = "PRIVATE-MARKER-7f3a"
MODELS = {"claude": {"cli": "claude", "model": "m"},
          "glm": {"api": "openai", "model": "m", "base_url": "http://x", "key_env": "K"}}
TEAM = """[workspace]
lead = "roman"

[mushers]
roman = { github = "romank" }
dana = { github = "dana-gh" }
eli = { github = "eli" }

[areas]
backend = { paths = ["api/"], lead = "dana" }
db = { in = "backend", paths = ["api/db/"], lead = "roman" }
fe = { paths = ["web/"], lead = "eli" }

[sources.trello]
via = "claude"
board = "pv"
area_by = "label"
members = { "roman.k" = "roman" }

[sources.slack]
via = "claude"
channels = { "#pv-db" = "db" }
since = "7d"
"""
CONFIG = config_text(MODELS, {"triage": "glm"}, TEAM)

CARDS = [
    {"id": "trello:1", "title": "Migrate the index", "link": "https://trello.com/c/1", "source": "trello",
     "area": "db", "assignee": "roman.k", "due": "2026-12-04", "status": "open"},
    {"id": "trello:2", "title": "Fix login", "link": "https://trello.com/c/2", "source": "trello", "area": "db",
     "assignee": "dana-gh", "status": "doing"},
    {"id": "trello:3", "title": "Restyle", "link": "https://trello.com/c/3", "source": "trello", "area": "fe",
     "assignee": "romank", "status": "open"},
    {"id": "trello:4", "title": "Old", "link": "https://trello.com/c/4", "source": "trello", "status": "done"},
    {"id": "trello:5", "title": "Who?", "link": "https://trello.com/c/5", "source": "trello", "area": "db",
     "assignee": "Alex", "status": "open"},
]
MESSAGES = [
    {"id": "slack:C1/1", "title": "index talk", "link": "https://slack.com/a/1", "source": "slack", "area": "db",
     "status": "unknown", "text": f"Roman, please migrate the index this week {MARKER}"},
    {"id": "slack:C1/2", "title": "lunch", "link": "https://slack.com/a/2", "source": "slack", "status": "unknown",
     "text": f"lunch at noon? {MARKER}"},
]
TRIAGE = {"tasks": [{"title": "Migrate the search index", "area": "db", "owner": "roman", "owner_from": "text",
                     "due": None, "status": "open", "items": ["slack:C1/1"], "links": ["https://slack.com/a/1"],
                     "known": "trello:1", "unresolved": []}]}


class Fake:
    def __init__(self, replies=None):
        self.replies = {"trello": {"items": CARDS, "errors": []}, "slack": {"items": MESSAGES, "errors": []},
                        "triage": TRIAGE, "card": {"link": "https://trello.com/c/99"}, **(replies or {})}
        self.calls = []

    def __call__(self, agent, request):
        self.calls.append((agent, request))
        if request.prompt.startswith("# Card writer"):
            key = "card"
        elif request.prompt.startswith("# Triage"):
            key = "triage"
        else:
            key = re.search(r"^name: (\w+)$", request.prompt, re.M).group(1)
        reply = self.replies[key]
        text = reply if isinstance(reply, str) else json.dumps(reply)
        return Reply(agent, text, "", None, 1, 0.1, [])


@pytest.fixture
def space(tmp_path: Path) -> ws.Workspace:
    ws.init(tmp_path, [])
    (tmp_path / "mush.toml").write_text(CONFIG, encoding="utf-8")
    return ws.load(tmp_path)


ME = Identity("roman", "test")


def titles(result, group):
    return [t.title for t in result.groups[group]]


def test_next_groups_tasks_and_links_duplicates(space):
    fake = Fake()
    result = sources.next_tasks(space, fake, ME)
    assert result.errors == []
    assert titles(result, "yours") == ["Migrate the index"]  # due first; the slack twin is merged into it
    assert result.groups["yours"][0].links == ["https://trello.com/c/1", "https://slack.com/a/1"]
    assert titles(result, "in your areas, owned by others") == ["Fix login"]
    assert titles(result, "waiting on another lead") == ["Restyle"]  # mine, but in fe, which eli leads
    unresolved = result.groups["unresolved"]
    assert [t.title for t in unresolved] == ["Who?", "lunch"]
    assert unresolved[0].unresolved == ["owner: 'Alex' matches no musher"]
    assert unresolved[1].unresolved == ["triage found no task in it; check it yourself"]  # never dropped (M18)


def test_collect_calls_use_only_the_connector_read_tools(space):
    fake = Fake()
    sources.next_tasks(space, fake, ME)
    collects = [r for _, r in fake.calls if r.access is Access.COLLECT]
    assert len(collects) == 2 and all(r.trail is None for r in collects)
    trello = next(r for r in collects if "name: trello" in r.prompt)
    assert trello.allowed_tools == [f"mcp__claude_ai_Trello__{t}" for t in
                                    ("trelloReadBoard", "trelloReadList", "trelloReadCard", "trelloSearch",
                                     "trelloReadMember")]
    assert "# Tools\n\n" + "\n".join(trello.allowed_tools) in trello.prompt
    assert '# Source\n\nname: trello\nkind: trello\nboard: "pv"\narea_by: "label"' in trello.prompt
    assert "members" not in trello.prompt.rsplit("# Source\n\n", 1)[1]  # mush's own keys stay out
    assert "# Me\n\nroman.k" in trello.prompt
    triage = next(r for agent, r in fake.calls if agent == "glm")
    assert triage.access is Access.TEXT and "BEGIN ITEM slack:C1/1" in triage.prompt


def test_no_item_text_reaches_disk_or_the_output(space, monkeypatch, capsys):
    """M17: titles and links only; the text lives in memory for the triage call."""
    monkeypatch.chdir(space.root)
    monkeypatch.setenv("MUSH_ME", "roman")
    fake = Fake()
    monkeypatch.setattr(cli.flows, "real_runtime", lambda space, say=None: type("R", (), {"call": fake})())
    assert cli.main(["next"]) == 0
    assert cli.main(["next", "--json"]) == 0
    assert cli.main(["next", "--add", "Write the runbook", "--area", "db"]) == 0
    out = capsys.readouterr()
    assert MARKER not in out.out + out.err
    assert any(MARKER in r.prompt for _, r in fake.calls)  # it did reach triage
    for path in (space.root / ".mush").rglob("*"):
        if path.is_file():
            assert MARKER not in path.read_text(encoding="utf-8", errors="replace"), path


def test_allow_agents_keeps_text_from_other_agents(space):
    (space.root / "mush.toml").write_text(CONFIG.replace('since = "7d"', 'since = "7d"\nallow_agents = ["claude"]'),
                                          encoding="utf-8")
    space = ws.load(space.root)
    fake = Fake()
    result = sources.next_tasks(space, fake, ME)
    assert not any(agent == "glm" for agent, _ in fake.calls)  # M35
    untriaged = [t for t in result.groups["unresolved"] if t.source == "slack"]
    assert untriaged and all("not in slack's allow_agents" in t.unresolved[0] for t in untriaged)

    (space.root / "mush.toml").write_text(CONFIG.replace('since = "7d"', 'since = "7d"\nallow_agents = ["glm"]'),
                                          encoding="utf-8")
    result = sources.next_tasks(ws.load(space.root), Fake(), ME)
    assert "slack: model 'claude' is not in allow_agents" in result.errors


def test_bad_replies_are_reported_not_guessed(space):
    bad = [{"id": "trello:1", "title": "a", "link": "https://t/1", "source": "trello"},
           {"id": "trello:2", "title": "b", "link": "http://t/2", "source": "trello", "status": "open"},
           {"id": "trello:3", "title": "c", "link": "https://t/3", "source": "trello", "status": "late"},
           {"id": "trello:4", "title": "d", "link": "https://t/4", "source": "trello", "status": "open", "x": "1"},
           {"id": "trello:5", "title": "e", "link": "https://t/5", "source": "trello", "status": "open",
            "due": "Friday"},
           {"id": "trello:6", "title": "f", "link": "https://t/6", "source": "trello", "status": "open",
            "area": "nope"}]
    result = sources.next_tasks(space, Fake({"trello": {"items": bad, "errors": ["trelloReadBoard: 403"]},
                                             "slack": "sorry, no access"}), ME)
    assert result.errors == [
        "trello: trelloReadBoard: 403",
        "trello: item 1 dropped: missing status",
        "trello: item 2 dropped: link is not https",
        "trello: item 3 dropped: status 'late'",
        "trello: item 4 dropped: unknown field(s) x",
        "trello: item 5 dropped: due is not YYYY-MM-DD",
        "trello: 1 item(s) name an unknown area (items 6); their area is left open",
        "slack: the reply is not JSON",
    ]


def test_a_fenced_reply_and_a_failed_triage(space):
    fenced = "```json\n" + json.dumps({"items": CARDS[:1], "errors": []}) + "\n```"
    result = sources.next_tasks(space, Fake({"trello": fenced, "triage": "no"}), ME)
    assert titles(result, "yours") == ["Migrate the index"]
    assert "triage: the reply is not JSON" in result.errors
    assert {t.unresolved[0] for t in result.groups["unresolved"] if t.source == "slack"} == {"triage failed"}


def test_area_filter_and_debts(space):
    (space.root / "notes").mkdir()
    (space.root / "notes" / "d.md").write_text("---\nkind: debt\narea: db\nstatus: active\nsummary: Index v1 stays "
                                               "until v2 ships.\n---\n", encoding="utf-8")
    result = sources.next_tasks(space, Fake(), ME, "fe")
    assert titles(result, "waiting on another lead") == ["Restyle"] and titles(result, "yours") == []
    assert result.debts == ["notes/d.md (db): Index v1 stays until v2 ships."]
    with pytest.raises(sources.SourceError, match="unknown area 'x'"):
        sources.next_tasks(space, Fake(), ME, "x")


def test_paste_goes_to_triage(space):
    (space.root / "mush.toml").write_text(CONFIG.split("[sources.trello]")[0], encoding="utf-8")
    fake = Fake({"triage": {"tasks": [{"title": "Call Dana", "area": "db", "owner": "roman",
                                       "items": ["paste:1"], "status": "open"}]}})
    result = sources.next_tasks(ws.load(space.root), fake, ME, pasted="Meeting: Roman calls Dana.\nmore")
    assert titles(result, "yours") == ["Call Dana"]


def test_add_keeps_local_tasks_and_a_card_needs_a_yes(space, monkeypatch, capsys):
    first = sources.add(space, "Write the runbook", "db", None)
    second = sources.add(space, "Ping eli", None, "eli")
    assert (first.id, first.owners, second.id, second.owners) == ("local:1", ["roman"], "local:2", ["eli"])
    assert [t.title for t in sources.local_tasks(space)] == ["Write the runbook", "Ping eli"]
    with pytest.raises(sources.SourceError, match="unknown area"):
        sources.add(space, "x", "nope", None)
    result = sources.next_tasks(space, Fake(), ME)
    assert "Write the runbook" in titles(result, "yours")

    monkeypatch.chdir(space.root)
    monkeypatch.setenv("MUSH_ME", "roman")
    fake = Fake()
    monkeypatch.setattr(cli.flows, "real_runtime", lambda space, say=None: type("R", (), {"call": fake})())
    assert cli.main(["next", "--add", "Third"]) == 0  # stdin is not a terminal: no card
    assert "kept in local tasks only" in capsys.readouterr().out and fake.calls == []

    monkeypatch.setattr(cli.sys.stdin, "isatty", lambda: True)
    monkeypatch.setattr("builtins.input", lambda q: "y")
    assert cli.main(["next", "--add", "Fourth"]) == 0
    assert "created https://trello.com/c/99" in capsys.readouterr().out
    agent, request = fake.calls[0]
    assert request.allowed_tools == ["mcp__claude_ai_Trello__trelloReadBoard", "mcp__claude_ai_Trello__trelloReadList",
                                     "mcp__claude_ai_Trello__trelloWriteCard"]
    assert 'title: "Fourth"' in request.prompt
    assert sources.local_tasks(space)[-1].links == ["https://trello.com/c/99"]


def test_a_failed_card_call_creates_nothing_locally_beyond_the_task(space):
    task = sources.add(space, "x", None, None)
    with pytest.raises(sources.SourceError, match="gave no link: board not found"):
        sources.write_card(space, Fake({"card": {"error": "board not found"}}), "trello",
                           space.config.data["sources"]["trello"], task)


def test_dry_run_lists_sources_and_tools(space, monkeypatch, capsys):
    monkeypatch.chdir(space.root)
    assert cli.main(["--dry-run", "next"]) == 0
    out = capsys.readouterr().out
    assert out.startswith("would collect trello via claude: mcp__claude_ai_Trello__trelloReadBoard")
    assert "would collect slack via claude: mcp__claude_ai_Slack__slack_read_channel" in out


def test_the_collector_gets_the_area_names_and_unknown_areas_give_one_line(space):
    fake = Fake({"trello": {"items": [dict(CARDS[2], id=f"trello:{n}", area="ux") for n in (1, 2, 3, 5)], "errors": []}})
    result = sources.next_tasks(space, fake, ME)
    prompt = next(r for _, r in fake.calls if "name: trello" in r.prompt).prompt
    assert 'areas: ["backend", "db", "fe"]' in prompt
    assert "trello: 4 item(s) name an unknown area (items 1-4); their area is left open" in result.errors
