"""The history from GitHub and Notion, the process of the code, and what a model writes about them
(mush.history, mush.flowmap, mush.explain)."""

import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from helpers_graph import hub, note
from mush import config as cfg
from mush import explain, flowmap, graph, history, know
from mush.workspace import Workspace, WorkspaceError

PR = {"number": 7, "title": "Fix the lost upload", "body": "The store wrote only once. See docs/limit.md", "state": "MERGED", "author": {"login": "ann"}, "createdAt": "2026-12-01T00:00:00Z",
      "mergedAt": "2026-12-02T00:00:00Z", "updatedAt": "2026-12-02T00:00:00Z", "url": "https://github.com/acme/api/pull/7", "headRefName": "fix/upload", "files": [{"path": "src/store.py"}]}
TALK = {"number": 7, "comments": [{"author": {"login": "bob"}, "body": "LGTM", "createdAt": "2026-12-01"}, {"author": {"login": "ci[bot]"}, "body": "Coverage went down by a lot of percent in this file.", "createdAt": "2026-12-01"},
                                  {"author": {"login": "bob"}, "body": "We keep the first write, because a retry is safe here.", "createdAt": "2026-12-01", "url": "https://github.com/acme/api/pull/7#issuecomment-9"}]}
LINES = [{"id": 6, "in_reply_to_id": 5, "user": {"login": "ann"}, "body": "It tries again.", "created_at": "2026-12-02", "html_url": "u6", "path": "src/store.py", "line": 3, "pull_request_url": "x/pulls/7"},
         {"id": 5, "user": {"login": "bob"}, "body": "What happens when the second write fails here?", "created_at": "2026-12-01", "html_url": "u5", "path": "src/store.py", "line": 3, "pull_request_url": "x/pulls/7"}]
ROUTES = '"""Routes."""\nfrom src import service\n\n@app.post("/api/uploads/{id}")\ndef upload(id, data):\n    """Take one file."""\n    return service.save(id, data)\n'
SERVICE = 'from src import store\n\ndef save(id, data):\n    """Check and keep a file."""\n    check_size(data)\n    tiny(id)\n    return store.put(id, data)\n\ndef check_size(data):\n    limit = 5\n    parts = len(data)\n    return parts > limit\n\ndef tiny(x):\n    return x\n'
STORE = '"""Storage."""\ndef put(id, data):\n    a = 1\n    b = 2\n    s3.put_object(id, data)\n    return a\n'
WEB = "export async function send(id: string) {\n  return fetch(`/api/uploads/${id}`)\n}\n"


@pytest.fixture
def ws(tmp_path):
    made = hub(tmp_path, {"api": {"src/routes.py": ROUTES, "src/service.py": SERVICE, "src/store.py": STORE}, "web": {"src/client.ts": WEB}},
               {"docs/limit.md": "# Upload limit\n\n" + "Larger files time out in the proxy. " * 40, "memory/queue.md": note("decision", "The queue is in Postgres.")})
    made.config.data.update(repos={n: {"url": f"https://github.com/acme/{n}", "branch": "main"} for n in ("api", "web")}, areas={n: {"repo": n} for n in ("api", "web")})
    return made


def github(asked, rows=(PR,), fail=0):
    left = [fail]

    def gh(args, cwd):
        asked.append(args)
        if left[0]:
            left[0] -= 1
            raise WorkspaceError("HTTP 504")
        if "acme/web" in " ".join(args):
            return "[]"
        if args[0] == "api":
            return json.dumps(LINES[:1]) + json.dumps(LINES[1:])   # one list for each page
        return json.dumps([*rows] if "title" in args[-1] or "title" in " ".join(args) else [TALK] if "comments" in " ".join(args) else [])
    return gh


def test_pull_requests_and_their_talks_are_in_the_graph(ws, monkeypatch):
    monkeypatch.setattr(history.time, "sleep", lambda s: None)
    asked = []
    done = history.update(ws, gh=github(asked, fail=1))   # one answer that fails is asked for again
    assert done["prs"] == 1 and done["errors"] == {} and not history.due(ws)
    db = graph.refresh(ws)
    nodes = {r["id"]: r for r in db.execute("SELECT * FROM node WHERE kind IN ('pr','talk')")}
    assert set(nodes) == {"pr:api#7", "talk:api#7/9", "talk:api#7/5"}   # not "LGTM", not the bot
    assert json.loads(nodes["pr:api#7"]["extra"])["fix"] and nodes["pr:api#7"]["state"] == "done" and nodes["pr:api#7"]["area"] == "api"
    assert nodes["talk:api#7/5"]["text"] == "bob: What happens when the second write fails here?\n\nann: It tries again."
    links = {tuple(r) for r in db.execute("SELECT src, kind, dst FROM edge")}
    assert {("pr:api#7", "changed", "code:api/src/store.py"), ("talk:api#7/5", "about", "code:api/src/store.py"), ("talk:api#7/5", "said in", "pr:api#7"), ("pr:api#7", "names", "docs/limit.md")} <= links
    assert any(h.id == "talk:api#7/5" for h in know.find(db, "second write fails", job="review", files=["api/src/store.py"]))
    db.close()
    asked.clear()
    history.update(ws, gh=github(asked, rows=()))
    assert any("updated:>=" in " ".join(a) for a in asked) and any("since=" in " ".join(a) for a in asked)
    assert "7" in history._read(history.folder(ws) / "github-api.json")["prs"]   # what did not change stays


def test_only_reads_and_one_bad_repo_does_not_stop_the_others(ws):
    asked = []

    def gh(args, cwd):
        asked.append(args)
        if "acme/api" in " ".join(args):
            raise WorkspaceError("HTTP 404: not found")
        return "[]"
    assert list(history.update(ws, gh=gh)["errors"]) == ["api"]
    assert all(a[:2] == ["pr", "list"] or a[0] == "api" and not {"-X", "--method", "-f", "-F", "--input"} & set(a) for a in asked)
    ws.config.data["memory"] = {"history": False}
    asked.clear()
    history.update(ws, gh=gh)
    assert not asked and not history.due(ws)


def test_a_key_in_a_comment_is_masked():
    assert "ghp_" not in history._text("use ghp_" + "a" * 36 + " here")


class Notion:
    def __init__(self, pages, stop=99):
        self.pages, self.stop, self.read = pages, stop, []

    def everything(self, url):
        return self.pages

    def changed(self, url, since):
        return []

    def text(self, page):
        self.read.append(page["id"])
        if int(page["id"], 16) > self.stop:   # by page, not by count: three threads read at once
            raise KeyboardInterrupt
        return "The team decided that uploads go to the storage. " * 20, []


def test_meetings_are_read_and_a_stopped_read_goes_on(ws):
    pages = [{"id": f"{n:032x}", "url": f"https://www.notion.so/{n}", "last_edited_time": "2026-12-10T00:00:00Z", "created_time": "2026-12-09T00:00:00Z",
              "properties": {"Name": {"type": "title", "title": [{"plain_text": f"Weekly 2026-12-{n:02}"}]}}} for n in range(1, 26)]
    spec, first = {"meetings": "https://notion.so/x-mtg-1"}, Notion(pages, stop=22)
    with pytest.raises(KeyboardInterrupt):
        history.notion(ws, "notes", spec, first, lambda t: None)
    second = Notion(pages)
    history.notion(ws, "notes", spec, second, lambda t: None)
    assert 0 < len(second.read) <= 15   # not all 25 again
    with graph.refresh(ws) as db:
        rows = db.execute("SELECT * FROM node WHERE id LIKE 'notion:%' ORDER BY date").fetchall()
        assert len(rows) == 25 and {r["kind"] for r in rows} == {"meeting"} and rows[0]["date"] == "2026-12-01" and rows[0]["source"] == "https://www.notion.so/1"
        assert db.execute("SELECT COUNT(DISTINCT src) FROM edge WHERE kind='similar'").fetchone()[0] == 25   # none is alone


def test_pages_inside_pages_are_read_also_for_a_file_of_an_older_mush(ws):
    page = lambda n: {"id": f"{n:032x}", "url": f"https://www.notion.so/{n}", "last_edited_time": "2026-12-10T00:00:00Z",  # noqa: E731
                      "properties": {"Name": {"type": "title", "title": [{"plain_text": f"Design {n}"}]}}}

    class Nested(Notion):
        def text(self, p):
            n = int(p["id"], 16)
            self.read.append(n)
            return f"Text {n}", {1: [("child_page", f"{2:032x}")], 2: [("child_database", "d")], 3: [("child_page", f"{1:032x}")]}.get(n, [])

        def get(self, path):
            return page(int(path.partition("/")[2], 16))

        def post(self, path):
            return [page(3), page(4)]
    spec, file = {"meetings": "https://notion.so/x-1"}, history.folder(ws) / "notion-docs.json"
    old = {"title": "Design 1", "text": "Text 1", "url": "", "edited": "2026-12-10T00:00:00Z", "date": "", "meeting": False}
    history._write(file, {"url": spec["meetings"], "since": 5, "more": 0, "pages": {f"{1:032x}": old}})
    client = Nested([page(1)])
    assert history.notion(ws, "docs", spec, client, lambda t: None) == 4 and sorted(client.read) == [1, 2, 3, 4]   # a circle ends
    assert history._read(file)["deep"] and history.notion(ws, "docs", spec, client, lambda t: None) == 0


def test_the_process_goes_through_the_repos(ws):
    db = graph.refresh(ws)
    code = flowmap.Code(ws, db)
    made = flowmap.flow(code, "web/src/client.ts#send")
    assert [n["id"] for n in made["nodes"]] == ["web/src/client.ts#send", "api:/api/uploads/{}", "api/src/routes.py#upload", "api/src/service.py#save", "api/src/service.py#check_size", "api/src/store.py#put"]
    by = {n["id"]: n for n in made["nodes"]}
    assert by["api/src/service.py#save"]["helpers"] == ["tiny"] and by["api/src/store.py#put"]["outside"] == ["s3.put_object"] and by["api:/api/uploads/{}"]["methods"] == ["POST"]
    assert "api/src/service.py#tiny" in {n["id"] for n in flowmap.flow(code, "api:/api/uploads/{}", small=True)["nodes"]}
    assert [s["id"] for s in flowmap.starts(code)] == ["api:/api/uploads/{}"] and flowmap.find(code, "check")[0]["name"] == "check_size"
    with pytest.raises(KeyError):
        flowmap.flow(code, "api/src/none.py#x")


def test_a_call_behind_an_interface_and_a_circle(tmp_path):
    ws = hub(tmp_path, {"back": {"Upload.java": "class Upload {\n  private Store store;\n  void run() {\n    store.save(1);\n    this.run();\n  }\n}\n", "Store.java": "interface Store {\n  void save(int x);\n}\n",
                                 "StoreImpl.java": "class StoreImpl implements Store {\n  private Upload upload;\n  public void save(int x) {\n    int a = 1;\n    int b = 2;\n    upload.run();\n  }\n}\n"}})
    code = flowmap.Code(ws, graph.refresh(ws))
    made = flowmap.flow(code, "back/Upload.java#Upload.run")
    assert [n["name"] for n in made["nodes"]] == ["Upload.run", "StoreImpl.save"] and [(e["a"][-3:], e["b"][-3:]) for e in made["edges"]] == [("run", "ave"), ("ave", "run")]


def model(ws, *replies):
    """A call that gives these replies in turn and keeps the prompts."""
    ws.config = cfg.Config(ws.config.path if hasattr(ws.config, "path") else ws.root / "mush.toml", {**ws.config.data, "models": {"m": {"cli": "claude", "model": "x"}}})
    asked, left = [], list(replies)

    def call(name, request):
        asked.append(request.prompt)
        return SimpleNamespace(ok=True, text=json.dumps(left.pop(0)), error="")
    return call, asked


def test_an_answer_names_only_real_sources(ws):
    call, asked = model(ws, {"answer": "Not known.", "sources": [], "enough": False, "search": "queue postgres"}, {"answer": "In Postgres [1].", "sources": [1, 99, 1, "x"], "enough": True})
    got = explain.answer(ws, "Which store has the queue?", call, before=[{"question": "Hi", "answer": "Hello"}])
    assert len(asked) == 2 and got["answer"] == "In Postgres [1]." and len(got["sources"]) == 1 and got["enough"]
    assert "The queue is in Postgres." in asked[1] and "Hello" in asked[0] and "# Second try\n\nyes" in asked[1]
    with pytest.raises(explain.ExplainError):
        explain.answer(ws, " ", call)


def test_a_question_about_one_item_puts_it_first(ws):
    call, asked = model(ws, {"answer": "It times out [1].", "sources": [1], "enough": True})
    got = explain.answer(ws, "Why?", call, about="docs/limit.md")
    assert got["sources"][0]["id"] == "docs/limit.md" and "The question is about source [1]." in asked[0]


def test_a_summary_stays_until_the_text_changes(ws):
    call, asked = model(ws, {"summaries": [{"n": 1, "summary": "At most 100 MB, because of the proxy."}, {"n": 5, "summary": "no such text"}]})
    assert explain.summarize(ws, ["docs/limit.md", "memory/queue.md"], call) == 1 and len(asked) == 1
    said = lambda: graph.refresh(ws).execute("SELECT text FROM node WHERE id='docs/limit.md'").fetchone()[0]   # noqa: E731
    assert said() == "At most 100 MB, because of the proxy."
    graph.rebuild(ws)
    assert said() == "At most 100 MB, because of the proxy." and explain.summarize(ws, None, call) == 0
    db = graph.refresh(ws)
    assert explain.full(db, "docs/limit.md").count("At most 100 MB") == 0 and "Larger files time out" in explain.full(db, "docs/limit.md")
    assert know.find(db, "proxy limit at most")[0].id == "docs/limit.md"
    (ws.root / "docs/limit.md").write_text("# Upload limit\n\n" + "No limit any more. " * 60, encoding="utf-8")
    assert said().startswith("No limit") and explain.missing(graph.refresh(ws)) == ["docs/limit.md"]


def test_the_steps_are_explained_once(ws):
    code = flowmap.Code(ws, graph.refresh(ws))
    made = flowmap.flow(code, "api:/api/uploads/{}")
    call, asked = model(ws, {"steps": [{"n": n, "say": f"Step {n}.", "formula": "too large = parts > 5" if n == 3 else ""} for n in (1, 2, 3, 4, 9)]})
    got = explain.steps(ws, code, made, call)
    assert len(got) == 4 and got["api/src/service.py#check_size"]["formula"] == "too large = parts > 5" and "return parts > limit" in asked[0]
    assert explain.steps(ws, code, made, call) == got and len(asked) == 1
    saved = json.loads(Path(ws.state / explain.STEPS).read_text(encoding="utf-8"))
    saved["api/src/service.py#save"]["sig"] = "old"
    history._write(ws.state / explain.STEPS, saved)
    assert "api/src/service.py#save" not in explain.known_steps(ws, code, made)   # the code changed: explain it again


def test_summary_cannot_overwrite_a_newer_document(ws):
    call, asked = model(ws, {"summaries": [{"n": 1, "summary": "Obsolete proxy limit."}]})

    def change_during_call(name, request):
        (ws.root / "docs/limit.md").write_text("# Upload limit\n\n" + "New policy applies. " * 60, encoding="utf-8")
        graph.refresh(ws).close()
        return call(name, request)

    assert explain.summarize(ws, ["docs/limit.md"], change_during_call) == 0
    assert len(asked) == 1
    graph.rebuild(ws)
    db = graph.refresh(ws)
    try:
        assert db.execute("SELECT text FROM node WHERE id='docs/limit.md'").fetchone()[0].startswith("New policy")
        assert explain.missing(db) == ["docs/limit.md"]
    finally:
        db.close()
