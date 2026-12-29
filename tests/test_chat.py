"""The chat that "Continue" opens for a task (mush/chat.py)."""

import json
import time

import pytest

from mush import caller, chat, tasks
from mush.config import Config
from mush.flows import runs
from mush.workspace import Workspace

SESSION = "36810141-a57c-49f1-931a-8b71ee72eba2"


@pytest.fixture
def ws(tmp_path, monkeypatch):
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / "claude"))
    monkeypatch.delenv("CLAUDE_CODE_SESSION_ID", raising=False)
    root = tmp_path / "work"
    root.mkdir()
    return Workspace(root, Config(root / "mush.toml", {}))


def keep_log(tmp_path, session, cwd):
    folder = tmp_path / "claude" / "projects" / "work"
    folder.mkdir(parents=True, exist_ok=True)
    (folder / f"{session}.jsonl").write_text(json.dumps({"type": "user", "cwd": str(cwd)}) + "\n", encoding="utf-8")


def task_with_run(ws):
    id = "20260101-100000-review-aaaa"   # an earlier day: ids of the same second have no order
    (runs.folder(ws) / id).mkdir(parents=True)
    run = runs.Run(runs.folder(ws) / id, {"id": id, "flow": "review", "task": "Review PR #30", "status": "done", "reason": "", "started": "2026-01-01T10:00:00Z",
                                          "nodes": {}, "seq": 0, "calls": [], "caller": {"tool": "claude", "session": SESSION}})
    run.save()
    task = tasks.new(ws, "Review PR #30", "ui", "")
    task.add("runs", run.id)
    task.summary = "PR 30 has one open comment."
    tasks.save(ws, task)
    return task, run


def test_the_chat_that_started_the_run_opens_again(ws, tmp_path):
    task, _ = task_with_run(ws)
    keep_log(tmp_path, SESSION, ws.root)
    found = chat.of_task(ws, task.id)
    assert found.resumed and found.words == ["--resume", SESSION] and found.folder == ws.root


def test_without_a_log_a_new_chat_knows_the_summary_and_the_runs_and_opens_again_later(ws, tmp_path):
    task, run = task_with_run(ws)
    first = chat.of_task(ws, task.id)
    assert not first.resumed and first.words[:2] == ["--session-id", first.session]
    brief = (ws.state / "chats" / f"{task.id}.md").read_text(encoding="utf-8")
    assert "PR 30 has one open comment." in brief and run.id in brief
    assert "PR 30" not in " ".join(first.words)
    keep_log(tmp_path, first.session, ws.root)
    assert chat.of_task(ws, task.id).words == ["--resume", first.session]


def test_a_task_id_is_checked(ws):
    with pytest.raises(tasks.TaskError):
        chat.of_task(ws, "../T001")


def said(at, text):
    clock = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(at))
    return json.dumps({"type": "user", "timestamp": clock, "message": {"content": text}, "cwd": "."}) + "\n"


def test_each_continue_is_a_run_with_its_own_part_of_the_chat(ws, tmp_path, monkeypatch):
    task, run = task_with_run(ws)
    keep_log(tmp_path, SESSION, ws.root)
    log = chat._log(SESSION)
    monkeypatch.setattr(chat, "process", lambda session: None)
    first = chat.new_run(ws, task.id, chat.of_task(ws, task.id))
    assert chat.new_run(ws, task.id, chat.of_task(ws, task.id)) == first     # nothing was said: the same run
    folder = runs.folder(ws) / first
    state = runs.read_state(folder)
    assert state["continues"] == run.id and tasks.get(ws, task.id).get("runs") == [run.id, first]
    now = caller._time(state["started"])
    with log.open("a", encoding="utf-8") as file:
        file.write(said(now - 60, "before the click") + said(now + 1, "Bo replied"))
    assert [s["title"] for s in caller.view(ws.root, folder)["steps"]] == ["Bo replied"]
    # a later Continue takes what comes after it
    later = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(now + 100))   # before the clock is replaced below
    monkeypatch.setattr(runs, "now", lambda: later)
    monkeypatch.setattr(chat.secrets, "token_hex", lambda n: "ffff")
    monkeypatch.setattr(chat.time, "strftime", lambda *a: "99991231-235959")
    second = chat.new_run(ws, task.id, chat.of_task(ws, task.id))
    monkeypatch.undo()
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / "claude"))
    with log.open("a", encoding="utf-8") as file:
        file.write(said(now + 101, "and one more thing"))
    assert second != first
    assert [s["title"] for s in caller.view(ws.root, folder)["steps"]] == ["Bo replied"]
    assert [s["title"] for s in caller.view(ws.root, runs.folder(ws) / second)["steps"]] == ["and one more thing"]


def test_the_map_of_a_chat_shows_the_chat_and_one_node_for_each_flow(ws, tmp_path, monkeypatch):
    task, _ = task_with_run(ws)
    keep_log(tmp_path, SESSION, ws.root)
    monkeypatch.setattr(chat, "process", lambda session: None)
    folder = runs.folder(ws) / chat.new_run(ws, task.id, chat.of_task(ws, task.id))
    now = caller._time(runs.read_state(folder)["started"])
    with chat._log(SESSION).open("a", encoding="utf-8") as file:
        file.write("".join(said(now + n, f"message {n}") for n in range(1, 9)))
    plan = runs.folder(ws) / "99991231-000000-plan-aaaa"
    plan.mkdir()

    def save(status):
        clock = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(now + 8))
        runs.Run(plan, {"id": plan.name, "flow": "plan", "task": "Plan it", "status": status, "reason": "", "started": clock, "nodes": {}, "seq": 0,
                        "calls": [], "caller": {"tool": "claude", "session": SESSION}}).save()
    save("waiting")
    made, key = caller.view(ws.root, folder)["map"], "run:" + plan.name
    assert [n["id"] for n in made["nodes"]] == ["start", "chat:1", key]   # the chat is one node until a flow starts
    assert len(made["info"]["chat:1"]["texts"]) == 8 and made["info"][key]["label"] == "plan flow"
    assert made["states"][key] == "waiting" and {"from": "chat:1", "to": key} in made["edges"]
    save("done")
    made = caller.view(ws.root, folder)["map"]
    assert made["states"][key] == "done" and {"from": key, "to": "end"} in made["edges"] or "end" not in made["states"]


def test_a_run_belongs_to_the_chat_or_the_run_that_started_it():
    from mush import chatmap
    mine, other = {"caller": {"tool": "claude", "session": SESSION}}, {"caller": {"tool": "claude", "session": "x"}}
    assert chatmap.parents({
        "20260101-090000-plan-a": {"flow": "plan", **mine},      # before the first Continue
        "20260101-100000-chat-a": {"flow": "chat", **mine}, "20260101-110000-plan-b": {"flow": "plan", **mine},
        "20260101-120000-chat-b": {"flow": "chat", **mine}, "20260101-130000-do-a": {"flow": "do", **mine},
        "20260101-140000-do-b": {"flow": "do", **other}, "20260101-150000-review-a": {"flow": "review", "trigger_of": "20260101-130000-do-a", **mine},
    }) == {"20260101-110000-plan-b": "20260101-100000-chat-a", "20260101-130000-do-a": "20260101-120000-chat-b",
           "20260101-150000-review-a": "20260101-130000-do-a"}


def test_the_first_chat_of_a_task_from_the_inbox_gets_a_handoff_and_starts_by_itself(ws, tmp_path):
    from mush import inbox
    task = tasks.new(ws, "Review the design", "slack", "")
    with inbox.change(ws, "slack") as data:
        data["items"].append({"id": "slack:C1/1.0", "source": "slack", "channel": "#dev", "title": "Design", "summary": "Bo wants a review.", "people": ["Bo"], "link": "https://x",
                              "latest": "1796000000.0", "who": "me", "suggest": "task", "status": "done", "made": [{"kind": "task", "id": task.id}], "docs": []})
    chat.new_run(ws, task.id, chat.of_task(ws, task.id))   # the page makes the run before the app opens the terminal
    words = chat.of_task(ws, task.id).words
    assert words[-1].startswith(f"Read .mush/chats/{task.id}.md") and "starts the mush task" in words[5]
    assert "Bo wants a review." in (ws.state / "chats" / f"{task.id}.md").read_text(encoding="utf-8")
    plain = tasks.new(ws, "Something else", "ui", "")
    assert chat.of_task(ws, plain.id).words[-2] == "--append-system-prompt"   # no message: the person writes first
