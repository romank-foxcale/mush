"""The memory sources of an agent node: rules and lessons by default, history, the code map and the chat."""

import json

from mush import memory
from mush.flows import graph

from test_graph_engine import line
from test_node_task import problems


def test_the_default_is_rules_and_lessons_and_bad_sources_are_reported():
    assert memory.chosen({}) == ("rules", "lessons")
    assert memory.chosen({"memory": ["codemap", "chat"]}) == ("codemap", "chat")
    found = problems(line({"id": "a", "agent": "reader", "memory": ["codemap", "dreams"]}))
    assert found == ["node 'a': memory 'dreams' is not a source; sources are rules, lessons, history, codemap, chat"]
    assert "node 'g': 'memory' is only for an agent node" in problems(line({"id": "g", "check": True, "memory": []}))


def test_history_lists_plans_and_kept_results_of_the_areas_newest_first(tmp_path):
    (tmp_path / "plans" / "active").mkdir(parents=True)
    (tmp_path / "plans" / "active" / "db.md").write_text("# Move the db\n\n## Goal\n\nMove db to Postgres 16.\n\nareas: db\n",
                                                          encoding="utf-8")
    (tmp_path / "plans" / "active" / "ui.md").write_text("# New page\n\nareas: ui\n", encoding="utf-8")
    log = tmp_path / ".mush" / "memory"
    log.mkdir(parents=True)
    (log / "learn.jsonl").write_text(json.dumps({"when": "2026-12-01", "kind": "learn", "summary": "db: run migrations in deploy"}) + "\n",
                                     encoding="utf-8")
    text = memory.history(tmp_path, {"db"})
    assert "plan plans/active/db.md: Move the db — Move db to Postgres 16." in text
    assert "learn 2026-12-01: db: run migrations in deploy" in text and "New page" not in text
    assert memory.history(tmp_path / "empty", set()) == "None yet."


def test_the_code_map_lists_functions_and_classes_and_is_kept_per_repo(tmp_path):
    repo = tmp_path / "app"
    (repo / "src").mkdir(parents=True)
    (repo / "src" / "time.py").write_text('def parse_date(text: str) -> str:\n    """Parse an ISO date."""\n    return text\n\n'
                                         'class Clock:\n    def now(self):\n        return 1\n', encoding="utf-8")
    (repo / ".venv").mkdir()
    (repo / ".venv" / "skip.py").write_text("def hidden(): pass\n", encoding="utf-8")
    text = memory.codemap(tmp_path, {"app": repo})
    assert "app src/time.py:1 parse_date(text: str) — Parse an ISO date." in text
    assert "app src/time.py:5 Clock" in text and "app src/time.py:6 Clock.now(self)" in text and "hidden" not in text
    assert len(list((tmp_path / ".mush" / "codemap").glob("app-*.jsonl"))) == 1
    assert memory.codemap(tmp_path, {"app": repo}, ["lib/"]).startswith("No Python code found")


def test_the_chat_is_kept_masked_and_the_agents_read_the_brief_not_the_chat(tmp_path):
    from mush.agents import Reply
    memory.save_chat(tmp_path, "## user\nUse key sk-ant-api03-" + "a" * 40 + " and keep the 3 s limit.\n")
    assert "a" * 40 not in (tmp_path / "chat.md").read_text(encoding="utf-8")
    assert memory.chat(tmp_path) == "The chat was saved, but no brief was made for it."
    sent = []
    brief = memory.make_brief(lambda m, r: (sent.append(r.prompt), Reply(m, "## Decisions\n- Keep the 3 s limit.", "", None, 0, 0, []))[1],
                              "m", tmp_path)
    assert "BEGIN CHAT" in sent[0] and "keep the 3 s limit" in sent[0] and brief.startswith("## Decisions")
    text = memory.chat(tmp_path)
    assert "- Keep the 3 s limit." in text and "has not approved" in text and "Use key" not in text
    (tmp_path / "brief.approved").write_text("", encoding="utf-8")
    assert "has not approved" not in memory.chat(tmp_path)
    assert memory.chat(tmp_path / "none").startswith("No chat was saved")


def test_a_node_reads_only_the_memory_it_names_and_the_chat_of_its_run(tmp_path):
    from mush.agents import Reply
    from mush.flows import engine
    from mush.flows.engine import Options
    from test_graph_engine import runtime, space

    definition = line({"id": "a", "agent": "reader", "memory": ["chat", "history"]}, {"id": "b", "agent": "reader"})
    workspace = space(tmp_path, definition)
    seen = []

    def call(model, request):
        seen.append(request.prompt)
        if request.prompt.startswith("# Chat brief"):
            return Reply(model, "## Decisions\n- Retry in the queue, not the client.", "", None, 0, 0, [])
        return Reply(model, "ANSWER: ok", "", None, 0, 0, [])
    run = engine.start(runtime(workspace, call, confirm=lambda q: True), "plan", "x",
                       Options(chat="## user\nLet us retry in the queue, not the client.\n"))
    assert run.data["status"] == "done", run.data.get("reason")
    first = next(p for p in seen if "BEGIN CHAT\n## Decisions" in p)   # node a gets the brief, not the raw chat
    assert "- Retry in the queue, not the client." in first and "Let us retry" not in first
    assert "## Rules" not in first and "## History" in first
    assert any("## Rules" in p and "BEGIN CHAT" not in p for p in seen)   # node b: the default memory
    assert (run.folder / "chat.md").is_file() and (run.folder / "brief.approved").is_file()


def test_a_refused_brief_stops_the_run_before_any_node(tmp_path):
    from mush.agents import Reply
    from mush.flows import engine
    from mush.flows.engine import Options
    from test_graph_engine import runtime, space

    workspace = space(tmp_path, line({"id": "a", "agent": "reader", "memory": ["chat"]}))
    calls = []
    run = engine.start(runtime(workspace, lambda m, r: (calls.append(r.prompt), Reply(m, "## Decisions\n- x", "", None, 0, 0, []))[1],
                               confirm=lambda q: False), "plan", "x", Options(chat="hi"))
    assert run.data["status"] == "stopped" and "brief was not approved" in run.data["reason"]
    assert len(calls) == 1   # only the brief call
