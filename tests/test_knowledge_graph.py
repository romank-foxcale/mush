"""The code map, the knowledge graph and what an agent gets from them (mush.codemap, mush.graph, mush.know)."""

from contextlib import closing

import pytest

from helpers_graph import commit, hub, note, project, write
from mush import codemap, graph, know

JAVA_APP = '''package a;
public class App {
  void routes() { ApiBuilder.path("/api/docs", documentController.getRoutes()); }
}
'''
JAVA_CONTROLLER = '''package a;
/** Serves the documents. */
public class DocumentController {
  EndpointGroup getRoutes() { return () -> { get("/{doc_id}", this::getDocument); post("/search", this::search); }; }
  void getDocument(Context context) { store.load(); }
  private DocumentStore store;
}
'''
JAVA_STORE = "package a;\npublic interface DocumentStore { void load(); }\n"
TS = '''import { apiUrl } from '@/api/base'
/** Loads one document. */
export async function loadDocument(id: string): Promise<Doc> { return fetch(apiUrl(`/api/docs/${encodeURIComponent(id)}?x=1`)) }
export const useSearch = (text: string) => fetch('/api/docs/search')
'''
VUE = '''<template><div/></template>
<script setup lang="ts">
import { loadDocument } from '../api/documents'
function open(id: string) { loadDocument(id) }
</script>
'''


def edges(ws):
    with closing(graph.refresh(ws)) as db:
        return {tuple(r) for r in db.execute("SELECT src, kind, dst FROM edge")}


def node(ws, id):
    with closing(graph.refresh(ws)) as db:
        row = db.execute("SELECT * FROM node WHERE id=?", (id,)).fetchone()
        return dict(row) if row else None


def test_each_language_gives_its_classes_functions_and_first_comment_line():
    java = codemap.read("a/DocumentController.java", JAVA_CONTROLLER.encode())
    assert [(s["name"], s["kind"]) for s in java["symbols"]] == [("DocumentController", "class"), ("DocumentController.getRoutes", "method"),
                                                              ("DocumentController.getDocument", "method")]
    assert java["symbols"][0]["doc"] == "Serves the documents." and "DocumentStore" in java["types"]
    ts = codemap.read("src/api/documents.ts", TS.encode())
    assert [(s["name"], s["kind"], s["sig"], s["doc"]) for s in ts["symbols"]] == [
        ("loadDocument", "function", "(id: string)", "Loads one document."), ("useSearch", "function", "(text: string)", "")]
    vue = codemap.read("src/views/List.vue", VUE.encode())
    assert vue["symbols"][0]["name"] == "open" and vue["symbols"][0]["line"] == 4
    cs = codemap.read("src/Up.cs", b"/// <summary>Sends files.</summary>\npublic sealed class Uploader { public Task Send(string path) => x; }\n"
                                   b"// app.MapPost(\"/v1/files\", Send);\n")
    assert [s["name"] for s in cs["symbols"]] == ["Uploader", "Uploader.Send"] and cs["symbols"][0]["doc"] == "Sends files."
    assert codemap.read("x.py", b"def broken(:\n")["lang"] == "python"   # a file with an error does not stop the map


def test_a_page_in_one_repo_is_linked_to_the_route_in_another(tmp_path):
    ws = hub(tmp_path, {"back": {"App.java": JAVA_APP, "DocumentController.java": JAVA_CONTROLLER, "DocumentStore.java": JAVA_STORE},
                        "front": {"src/api/documents.ts": TS, "src/api/base.ts": "export const apiUrl = (p: string) => p\n",
                                  "src/views/List.vue": VUE}})
    found = edges(ws)
    assert ("code:back/DocumentController.java", "serves", "api:/api/docs/{}") in found
    assert ("code:front/src/api/documents.ts", "calls", "api:/api/docs/{}") in found
    assert ("code:front/src/api/documents.ts", "calls", "api:/api/docs/search") in found
    assert ("code:back/DocumentController.java", "uses", "code:back/DocumentStore.java") in found
    assert ("code:front/src/views/List.vue", "uses", "code:front/src/api/documents.ts") in found
    assert ("code:front/src/api/documents.ts", "uses", "code:front/src/api/base.ts") in found


def test_only_what_changed_is_read_again(tmp_path):
    ws = hub(tmp_path, {"back": {"a.py": "def one(): pass\n", "b.py": "def two(): pass\n"}})
    graph.refresh(ws).close()
    said = []
    graph.refresh(ws, said.append).close()
    assert said == []
    commit(tmp_path / ".mush" / "repos" / "back", {"a.py": "def three(): pass\n"}, "2026-12-02")
    read, real = [], codemap.read
    codemap.read = lambda path, data: (read.append(path), real(path, data))[1]
    try:
        graph.refresh(ws, said.append).close()
    finally:
        codemap.read = real
    assert read == ["a.py"] and said == ["reading the code of back", "linking"]
    with closing(graph.connect(ws)) as db:
        assert [r[0] for r in db.execute("SELECT name FROM symbol ORDER BY name")] == ["three", "two"]


def test_a_fact_is_to_check_when_its_evidence_changed_and_a_confirmation_ends_it(tmp_path):
    ws = hub(tmp_path, {"back": {"up.py": "LIMIT = 3\n"}}, {
        "memory/limit.md": note("company", "The upload limit is 3 MB.", evidence="[back/up.py]", since="2026-12-01", source="x")})
    assert node(ws, "memory/limit.md")["state"] == "current"
    commit(tmp_path / ".mush" / "repos" / "back", {"up.py": "LIMIT = 9\n"}, "2026-12-05")
    found = node(ws, "memory/limit.md")
    assert (found["state"], found["why"]) == ("check", "up.py in back changed on 2026-12-05")
    write(tmp_path, {"memory/limit.md": note("company", "The upload limit is 9 MB.", evidence="[back/up.py]", since="2026-12-01", source="x",
                                             checked="2026-12-06")})
    assert node(ws, "memory/limit.md")["state"] == "current"


def test_an_agent_gets_the_newer_fact_never_the_replaced_one(tmp_path):
    ws = project(tmp_path / "app", {
        "memory/old.md": note("decision", "The upload limit is 3 MB.", status="superseded", superseded_by="memory/new.md"),
        "memory/new.md": note("decision", "Files up to 9 MB are fine.", "The limit for an upload was raised."),
        "memory/other.md": note("decision", "Buttons are blue.")})
    with closing(graph.refresh(ws)) as db:
        text, hits = know.pack(db, "what is the upload limit", job="plan", budget=500)
        assert "9 MB" in text and "3 MB" not in text and "Buttons" not in text
        assert "3 MB" in know.pack(db, "what is the upload limit", job="plan", budget=500, old=True)[0]


def test_a_review_gets_the_decision_about_a_changed_file_even_with_no_word_in_common(tmp_path):
    ws = hub(tmp_path, {"back": {"up.py": "LIMIT = 3\n"}}, {
        "memory/x.md": note("decision", "Customers with the small plan come first.", evidence="[back/up.py]")})
    with closing(graph.refresh(ws)) as db:
        text, hits = know.pack(db, "tidy the module", job="review", budget=500, files=["back/up.py"])
    assert "small plan" in text and any("up.py" in w for h in hits for w in h.why)


def test_the_budget_holds_and_what_the_prompt_has_is_not_given_twice(tmp_path):
    ws = project(tmp_path / "app", {f"memory/n{n}.md": note("decision", f"Queue rule {n}: retry the queue with backoff.") for n in range(9)})
    with closing(graph.refresh(ws)) as db:
        text, hits = know.pack(db, "queue retry", job="plan", budget=60, skip={"memory/n0.md"})
    assert 0 < len(text) <= 60 * 4 and "memory/n0.md" not in {h.id for h in hits}


def test_documents_give_their_summary_and_japanese_text_is_found(tmp_path):
    ws = hub(tmp_path, {"back": {"README.md": "# 使い方\n\n圧縮は gzip を使います。\n"}}, {
        "docs/decisions/0001-db.md": "---\ntitle: The database\nstatus: accepted\nsummary: We run PostgreSQL.\n"
                                     "evidence:\n  - back/README.md\n---\n\n# The database\n\n## Why\n\nMySQL was a placeholder.\n",
        "docs/decisions/0002-old.md": "---\ntitle: MySQL\nstatus: superseded\nsummary: We run MySQL.\n---\n\nold\n"})
    with closing(graph.refresh(ws)) as db:
        text, _ = know.pack(db, "is it mysql", job="plan", budget=500)
        assert "decision: The database — We run PostgreSQL." in text and "0002" not in text
        assert any(h.id == "code:back/README.md" for h in know.find(db, "圧縮"))
    assert ("docs/decisions/0001-db.md", "evidence", "code:back/README.md") in edges(ws)


def test_a_broken_index_is_built_again(tmp_path):
    ws = project(tmp_path / "app", {"memory/a.md": note("rule", "Never push on Friday.")})
    graph.path(ws).parent.mkdir(exist_ok=True)
    graph.path(ws).write_bytes(b"not a database" * 100)
    assert node(ws, "memory/a.md")["title"] == "Never push on Friday."
    assert graph.rebuild(ws)["kinds"]["rule"] == 1


def test_mush_know_answers_in_a_terminal(tmp_path, monkeypatch, capsys):
    from mush import cli
    ws = project(tmp_path / "app", {"memory/a.md": note("decision", "We use Postgres for the queue.")})
    monkeypatch.chdir(ws.root)
    assert cli.main(["know", "which", "database", "has", "the", "queue?"]) == 0
    assert "We use Postgres for the queue." in capsys.readouterr().out
    assert cli.main(["know", "zzzz"]) == 0 and "knows nothing" in capsys.readouterr().out
    assert cli.main(["know"]) == 2


def test_a_run_gets_the_knowledge_and_can_turn_it_off(tmp_path):
    from mush import recall
    from mush.agents import Reply
    from mush.flows import engine
    from mush.flows.engine import Options
    from test_graph_engine import line, runtime, space
    for on in (True, False):
        (tmp_path / str(on)).mkdir()
        ws = space(tmp_path / str(on), line({"id": "a", "agent": "reader", "role": "propose"}))
        commit(ws.root, {"docs/queue.md": "# The queue\n\nThe `queue_table` lives in Postgres since 2026.\n"})
        ws.config.data["memory"] = {"graph": on}
        seen = []
        run = engine.start(runtime(ws, lambda m, r: (seen.append(r.prompt), Reply(m, "ANSWER: ok", "", None, 0, 0, []))[1], confirm=lambda q: True),
                           "plan", "move the queue to Postgres", Options())
        assert run.data["status"] == "done", run.data.get("reason")
        assert any("What mush knows about this" in p and "queue_table" in p for p in seen) is on
        assert any(k.endswith("docs/queue.md") for k in recall.uses(ws.root)) is on


@pytest.mark.parametrize("table", [{"graph": "yes"}, {"graph_budget": 0}, {"update": "always"}])
def test_bad_settings_are_reported(table):
    from mush import config
    assert config.problems({"memory": table})


def test_every_role_has_the_right_job():
    assert [know.job_of(r, "plan") for r in ("propose", "write", "investigate", "check", "reader")] == ["plan", "write", "debug", "review", "plan"]
    assert know.job_of("check-judge", "review") == know.job_of("my-judge", "plan") == know.job_of("digest", "plan") == know.job_of("reader", "note") == ""


def test_finished_work_is_marked_as_history_and_ranks_below_what_is_true_now(tmp_path):
    ws = hub(tmp_path, {"back": {"up.py": "LIMIT = 9\n"}}, {
        "plans/completed/limit.md": "# Upload limit\n\n## Goal\n\nThe upload limit is 3 MB.\n",
        "memory/new.md": note("decision", "The upload limit is 9 MB.")})
    with closing(graph.refresh(ws)) as db:
        text, hits = know.pack(db, "what is the upload limit", job="plan", budget=500)
    assert hits[0].id == "memory/new.md" and "- history, plan: Upload limit" in text and "- decision: The upload limit is 9 MB." in text


def test_a_message_is_left_out_when_a_newer_fact_replaced_all_that_it_said(tmp_path):
    ws = project(tmp_path / "app", {
        "memory/old.md": note("decision", "The upload limit is 3 MB.", status="superseded", superseded_by="memory/new.md"),
        "memory/new.md": note("decision", "The upload limit is 9 MB.")})
    with closing(graph.refresh(ws)) as db:
        db.execute("INSERT INTO node VALUES ('topic:x','inbox','topic','Upload limit','The upload limit is 3 MB.','current','','','2026-12-01','','','{}')")
        db.execute("INSERT INTO find VALUES ('topic:x','inbox','','','upload limit','the upload limit is 3 mb')")
        ids = lambda **kw: {h.id for h in know.find(db, "upload limit", **kw)}   # noqa: E731
        assert "topic:x" in ids()
        db.execute("INSERT INTO edge (src, kind, dst) VALUES ('memory/old.md','comes from','topic:x')")
        assert "topic:x" not in ids() and "topic:x" in ids(old=True)
        db.execute("INSERT INTO edge (src, kind, dst) VALUES ('memory/new.md','comes from','topic:x')")
        assert "topic:x" in ids()
        db.rollback()
