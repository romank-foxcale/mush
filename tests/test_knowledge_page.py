"""The Knowledge page's requests (mush/ui/knowledge_api.py)."""

import json
import subprocess
import sys
import time
from types import SimpleNamespace

import pytest

from helpers_graph import hub, note
from mush import debts, inbox, keep, napkin, notes, recall, tasks
from mush.ui import knowledge_api as page
from mush.ui import storage_api

REPOS = "".join(f'[repos.{n}]\nurl = "github.com/acme/{n}"\nbranch = "main"\n\n[areas.{n}]\nrepo = "{n}"\n\n' for n in ("api", "web"))


@pytest.fixture
def ws(tmp_path):
    space = hub(tmp_path, {"api": {"src/up.py": '"""Uploads."""\nfrom src import store\n\ndef send(data):\n    return store.put(data)\n',
                                   "src/store.py": "def put(data):\n    return data\n"}, "web": {"app.ts": "export function show() { return 1 }\n"}}, {
        "docs/decisions/0001-limit.md": "---\ntitle: Upload limit\nstatus: accepted\nsummary: At most 100 MB.\n---\n\n# Upload limit\n\n100 MB.\n",
        "memory/queue.md": note("decision", "The queue is in Postgres.", evidence="[api/src/up.py]", checked="2026-01-01")})
    (tmp_path / "mush.toml").write_text(REPOS, encoding="utf-8")
    return space


@pytest.fixture
def config(ws):
    return ws.root / "mush.toml"


def item(body, id):
    return next((i for i in body["items"] if i["id"] == id), None)


def test_the_page_shows_what_is_current_and_what_must_be_checked(ws, config):
    recall.record(ws.root, "r1", "write", ["memory/queue.md"])
    status, body = page.report(config)
    assert status == 200 and item(body, "memory/queue.md")["state"] == "check" and item(body, "memory/queue.md")["uses"] == 1
    assert item(body, "docs/decisions/0001-limit.md")["state"] == "current" and body["waiting"] == []
    one = page.item(config, "memory/queue.md")[1]
    assert one["note"] and one["runs"][0]["run"] == "r1" and ("evidence", "code:api/src/up.py", False) in {(x["how"], x["id"], x["back"]) for x in one["links"]}
    assert "Why." in one["text"] and "status:" not in one["text"] and "status:" in one["raw"]
    assert page.item(config, "memory/none.md")[0] == 404
    assert page.run(config, "r1")[1]["steps"] == [{"step": "write", "items": [{k: item(body, "memory/queue.md")[k] for k in ("id", "kind", "title", "state", "area", "date", "path")}]}]
    assert page.act(config, {"action": "confirm", "id": "memory/queue.md"})[0] == 200
    assert item(page.report(config)[1], "memory/queue.md")["state"] == "current"


def test_the_person_writes_changes_and_drops_knowledge(ws, config):
    made = page.act(config, {"action": "write", "summary": "The worker  runs once.", "area": "api"})[1]["made"]
    new = page.act(config, {"action": "write", "id": made, "summary": "The worker runs twice."})[1]
    assert item(new, made)["state"] == "replaced" and item(new, new["made"])["state"] == "current"
    assert page.act(config, {"action": "write", "summary": " "})[0] == 422 and page.act(config, {"action": "write", "summary": "x", "area": "none"})[0] == 422
    doc = "docs/decisions/0001-limit.md"
    assert item(page.act(config, {"action": "retire", "id": doc})[1], doc)["state"] == "replaced" and page.item(config, doc)[1]["marked"]
    assert item(page.act(config, {"action": "restore", "id": doc})[1], doc)["state"] == "current"
    task = page.act(config, {"action": "task", "id": doc, "title": "Raise the limit"})[1]["made"]
    assert tasks.get(ws, task).title == "Raise the limit"
    napkin.add(ws, ["Run the migration before the tests."], task)
    lesson = "napkin:" + napkin.load(ws)[0].id
    page.act(config, {"action": "write", "id": lesson, "summary": "Run the migration first."})
    assert not napkin.load(ws) and any(n.get("summary") == "Run the migration first." for n in notes.load(ws))
    assert page.act(config, {"action": "retire", "id": lesson})[0] == 404 and page.act(config, {"action": "drop table"})[0] == 422


def test_problems_are_closed_or_carried(ws, config):
    task = tasks.new(ws, "Uploads").id
    issue = debts.add(ws, "issue", debts.Item("Two uploads at once overwrite each other", ["api/src/up.py"], ""), task)
    body = page.act(config, {"action": "debt", "number": issue})[1]
    assert {(i["number"], i["state"]) for i in body["items"] if i["kind"] in ("issue", "debt")} == {(issue, "replaced"), (body["made"], "current")}
    page.act(config, {"action": "close", "number": body["made"], "how": "fixed"})
    assert page.act(config, {"action": "close", "number": body["made"], "how": "fixed"})[0] == 422


def test_one_list_for_the_proposals_of_the_update_and_of_the_inbox(ws, config, monkeypatch):
    fact = {"summary": "The team is in Osaka.", "body": "", "area": "", "since": "2026-12-02", "why": "w", "doc": "", "replaces": "", "old": "", "state": "open", "decided": True, "ask": "Is it so?"}
    topic = {"id": "slack:1", "title": "Move", "summary": "The team moves.", "area": "", "who": "me", "channel": "#x", "link": "https://s.example/1", "latest": "2", "status": "new", "docs": [], "facts": [fact]}
    data = {"items": [topic]}

    class Change:
        def __init__(self, *_): pass
        def __enter__(self): return data
        def __exit__(self, *_): pass
    monkeypatch.setattr(inbox, "load", lambda space, app: data if app == "slack" else {"items": []})
    monkeypatch.setattr(inbox, "change", Change)
    with keep.change(ws) as saved:
        saved["proposals"].append({"id": "p1", "kind": "new", "summary": "Uploads use the store.", "body": "", "area": "", "since": "2026-12-20", "why": "w", "old": "", "old_text": "",
                                   "from": {"id": "c", "title": "Uploads", "link": "https://g.example/1"}, "files": [], "state": "open", "when": "2026-12-20T00:00:00Z", "ask": "It is risky."})
    assert [w["id"] for w in page.report(config)[1]["waiting"]] == ["p1", "slack:1#0"]
    old = {k: fact.pop(k) for k in ("decided", "ask")}   # a fact from before: the model judges it, not the person
    body = page.report(config)[1]
    assert [w["id"] for w in body["waiting"]] == ["p1"] and body["unjudged"] == 1 and body["later"] == []
    fact.update(decided=True, ask="")
    assert [w["id"] for w in page.report(config)[1]["later"]] == ["slack:1#0"]   # mush saves it by itself
    fact.update(old)
    body = page.answer(config, {"ids": ["p1", "slack:1#0", "gone"], "action": "accept"})[1]
    assert body["answered"] == 2 and len(body["failed"]) == 1 and body["waiting"] == []
    assert {"The team is in Osaka.", "Uploads use the store."} <= {i["title"] for i in body["items"]}
    assert page.answer(config, {"ids": ["p1"], "action": "accept"})[0] == 422 and page.answer(config, {"ids": [], "action": "accept"})[0] == 422


def test_the_graph_and_the_code_map(ws, config):
    whole = page.whole(config)[1]
    at = {n[0]: i for i, n in enumerate(whole["nodes"])}
    assert [at["memory/queue.md"], at["code:api/src/up.py"], whole["hows"].index("evidence")] in whole["edges"]
    assert whole["states"][whole["nodes"][at["memory/queue.md"]][3]] == "check" and not whole["history"]["running"]
    code = page.codemap(config)[1]
    paths = [f[0] for f in code["files"]]
    assert paths == ["api/src/store.py", "api/src/up.py", "web/app.ts"] and code["uses"] == [[1, 0]] and code["files"][1][4] == 1
    made = page.flow(config, "api/src/up.py#send")[1]
    assert [n["name"] for n in made["nodes"]] == ["send", "put"] or made["nodes"][0]["helpers"] == ["put"]
    assert page.flow(config, "api/none.py#x")[0] == 404 and page.source(config, "api/none.py#x")[0] == 404
    assert "store.put" in page.source(config, "api/src/up.py#send")[1]["code"] and page.functions(config, "send")[1]["found"][0]["name"] == "send"
    assert [s["name"] for s in page.item(config, "code:api/src/up.py")[1]["symbols"]] == ["send"]
    assert page.find(config, "queue in postgres")[1]["hits"][0]["id"] == "memory/queue.md" and page.find(config, " ")[0] == 422


def test_a_question_is_answered_in_the_background(ws, config):
    (ws.root / "mush.toml").write_text(REPOS + '[models.m]\ncli = "claude"\nmodel = "x"\n', encoding="utf-8")
    call = lambda name, request: SimpleNamespace(ok=True, text=json.dumps({"answer": "In Postgres [1].", "sources": [1], "enough": True, "summaries": []}), error="")   # noqa: E731
    id = page.talk(config, "ask", {"question": "Where is the queue in Postgres?"}, call)[1]["id"]
    for _ in range(200):
        got = page.talked(id)[1]
        if not got["running"]:
            break
        time.sleep(.05)
    assert got["error"] == "" and got["result"]["answer"] == "In Postgres [1]." and got["result"]["sources"][0]["id"] == "memory/queue.md"
    assert page.talk(config, "ask", {"question": " "}, call)[0] == 422 and page.talked("none")[0] == 404


def wait():
    page.JOB["thread"].join(20)
    return page.job()


def test_the_update_and_the_rebuild_run_in_the_background(ws, config):
    assert page.start(config, "update")[0] == 422   # no model yet
    config.write_text(REPOS + '[models.c]\ncli = "claude"\nmodel = "m"\n\n[defaults]\nmodel = "c"\n', encoding="utf-8")
    reply = lambda a, r: SimpleNamespace(ok=True, text=json.dumps({"proposals": []}), error="")   # noqa: E731
    real, keep.fetch = keep.fetch, lambda *a: None
    try:
        assert page.start(config, "update", reply)[0] == 200 and "0 update(s) saved, 0 need your answer" in wait()["done"]
        slow = lambda a, r: (time.sleep(.3), reply(a, r))[1]   # noqa: E731
        assert page.start(config, "rebuild", slow)[0] == 200
    finally:
        wait()
        keep.fetch = real
    graph = storage_api.report(config)[1]["graph"]
    assert graph["exists"] and graph["kinds"]["code"] == 3 and not graph["job"]["running"]


def test_a_program_that_the_page_process_starts_does_not_get_its_input_pipe():
    """On Windows `git` waited for ever on the pipe that the page process reads."""
    code = ("import subprocess, sys, threading, os\nfrom mush.app.pages import own_input\npipe = own_input()\n"
            "threading.Thread(target=os.read, args=(pipe, 1), daemon=True).start()\n"
            "print(subprocess.run([sys.executable, '-c', 'import sys; print(len(sys.stdin.read()))'], capture_output=True, text=True, timeout=20).stdout.strip(), flush=True)\nos._exit(0)")
    with subprocess.Popen([sys.executable, "-c", code], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True) as child:
        assert child.stdout.readline().strip() == "0"
