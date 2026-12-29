"""Keep the knowledge current: proposals from merged code and finished runs, and the person's answers (mush/keep.py)."""

import json
from contextlib import closing
from types import SimpleNamespace

import pytest

from helpers_graph import commit, hub, note
from mush import company, graph, keep, know, notes


@pytest.fixture
def ws(tmp_path):
    space = hub(tmp_path, {"api": {"up.py": "LIMIT = 100\n"}}, {
        "docs/decisions/0001-limit.md": "---\ntitle: Upload limit\nstatus: accepted\nsummary: An upload is at most 100 MB.\n"
                                        "verified_at: 2026-12-01\nevidence:\n  - api/up.py\n---\n\n# Upload limit\n\n100 MB.\n",
        "memory/queue.md": note("decision", "The queue is in Postgres.", evidence="[api/up.py]", checked="2026-12-01")})
    space.config.data.update(models={"c": {"cli": "claude", "model": "m"}}, defaults={"model": "c"})
    return space


def look(ws, *proposals):
    asked = []
    text = json.dumps({"proposals": list(proposals)})
    done = keep.look(ws, lambda a, r: (asked.append(r.prompt), SimpleNamespace(ok=True, text=text, error=""))[1], online=False)
    return done, asked


def merge(ws, text, day="2026-12-20", subject="Raise the upload limit (#7)"):
    from helpers_graph import git, write
    repo = ws.repos()["api"]
    write(repo, {"up.py": text})
    git(repo, "add", "-A")
    git(repo, "commit", "-q", "-m", subject, day=day)
    return "commit:api/" + graph._git(repo, "rev-parse", "HEAD").decode()[:12]


def state(ws, id):
    with closing(graph.refresh(ws)) as db:
        return tuple(db.execute("SELECT state, why FROM node WHERE id=?", (id,)).fetchone())


def test_a_merged_change_replaces_what_a_document_said_and_the_next_task_gets_only_the_new_fact(ws):
    keep.look(ws, lambda a, r: SimpleNamespace(ok=True, text='{"proposals": []}', error=""), online=False)
    id = merge(ws, "LIMIT = 200\n")
    done, asked = look(ws, {"change": id, "kind": "changed", "fact": "docs/decisions/0001-limit.md", "summary": "An upload is at most 200 MB.",
                            "body": "The proxy allows it now.", "files": "api/up.py", "area": "api", "since": "2026-12-20", "why": "It was 100 MB."})
    assert done == {"changes": 1, "proposals": 1, "saved": 0, "failed": 0}
    assert "docs/decisions/0001-limit.md" in asked[0] and "its evidence changed: up.py in api changed on 2026-12-20" in asked[0]
    before = (ws.root / "docs/decisions/0001-limit.md").read_text(encoding="utf-8")
    assert len(notes.load(ws)) == 1   # nothing is written before a yes
    made = keep.decide(ws, keep.open_proposals(ws)[0]["id"], "accept")
    assert state(ws, "docs/decisions/0001-limit.md")[0] == "replaced" and state(ws, made)[0] == "current"
    assert (ws.root / "docs/decisions/0001-limit.md").read_text(encoding="utf-8") == before   # the document is not edited
    with closing(graph.refresh(ws)) as db:
        text, _ = know.pack(db, "check the upload limit", job="write", budget=600, areas={"api"})
        assert (made, "replaces", "docs/decisions/0001-limit.md") in {tuple(r) for r in db.execute("SELECT src, kind, dst FROM edge")}
    assert "200 MB" in text and "at most 100 MB" not in text
    saved = next(n for n in notes.load(ws) if n.path == made)
    assert saved.get("source") == "https://github.com/acme/api/pull/7" and saved.get("evidence") == ["api/up.py"]
    assert not notes.validate(ws, notes.load(ws)) and not keep.open_proposals(ws)
    with pytest.raises(KeyError):
        keep.decide(ws, load_id(ws), "accept")   # once
    keep.restore(ws, "docs/decisions/0001-limit.md")
    assert state(ws, "docs/decisions/0001-limit.md")[0] == "check"


def load_id(ws):
    return keep.load(ws)["proposals"][0]["id"]


def test_the_next_look_reads_only_what_is_new(ws):
    look(ws)
    merge(ws, "LIMIT = 200\n")
    assert look(ws)[0]["changes"] == 1
    done, asked = look(ws)
    assert done["changes"] == 0 and asked == []


def test_still_true_ends_the_mark_until_the_file_changes_again(ws):
    look(ws)
    id = merge(ws, "LIMIT = 100  # MB\n")
    assert state(ws, "memory/queue.md")[0] == "check" and state(ws, "docs/decisions/0001-limit.md")[0] == "check"
    look(ws, *({"change": id, "kind": "true", "fact": f, "why": "Only a comment changed."} for f in ("memory/queue.md", "docs/decisions/0001-limit.md")))
    done, problems = keep.accept_all(ws, [p["id"] for p in keep.open_proposals(ws)])
    assert (done, problems) == (2, [])
    assert state(ws, "memory/queue.md")[0] == state(ws, "docs/decisions/0001-limit.md")[0] == "current"
    merge(ws, "LIMIT = 5\n", "2099-01-01")
    assert state(ws, "memory/queue.md")[0] == state(ws, "docs/decisions/0001-limit.md")[0] == "check"


def test_what_is_no_longer_true_is_history_and_can_come_back(ws):
    look(ws)
    id = merge(ws, "\n", subject="Remove the queue (#8)")
    look(ws, {"change": id, "kind": "gone", "fact": "memory/queue.md", "why": "The queue was removed."})
    keep.decide(ws, keep.open_proposals(ws)[0]["id"], "accept")
    assert state(ws, "memory/queue.md")[0] == "replaced"
    keep.restore(ws, "memory/queue.md")
    assert state(ws, "memory/queue.md")[0] == "check"


def test_bad_and_repeated_proposals_are_left_out(ws):
    look(ws)
    id = merge(ws, "LIMIT = 200\n")
    good = {"change": id, "kind": "new", "fact": None, "summary": "Uploads go through the proxy.", "why": "x", "ask": "Is it so?"}
    done, _ = look(ws, good, good, {**good, "change": "commit:other"}, {**good, "summary": ""}, {**good, "kind": "changed", "fact": "docs/none.md"},
                   {"change": id, "kind": "gone", "fact": "memory/queue.md", "why": ""}, "text")
    assert done["proposals"] == 1
    keep.decide(ws, keep.open_proposals(ws)[0]["id"], "skip")
    assert len(notes.load(ws)) == 1 and not keep.open_proposals(ws)


def test_a_failed_call_is_an_error_and_the_change_is_read_again(ws):
    look(ws)
    merge(ws, "LIMIT = 200\n")
    with pytest.raises((keep.KeepError, ValueError)):
        keep.look(ws, lambda a, r: SimpleNamespace(ok=False, text="", error="limit reached"), online=False)
    assert keep.load(ws)["last"]["error"] and look(ws)[0]["changes"] == 1


def test_it_starts_on_its_own_only_when_it_is_due(ws, monkeypatch):
    started = []
    monkeypatch.setattr(keep, "_spawn", started.append)
    assert not keep.start_auto(ws)   # tests never start it
    monkeypatch.delenv("MUSH_NO_BACKGROUND")
    look(ws)
    assert not keep.start_auto(ws)   # nothing is new
    merge(ws, "LIMIT = 200\n")
    assert not keep.due(ws) and keep.due(ws, now=__import__("time").time() + keep.PAUSE + 5)   # at most once in 30 minutes
    with keep.change(ws) as data:
        data["last"] = {"when": "2026-01-01T00:00:00Z"}
    assert keep.start_auto(ws) and len(started) == 1 and not keep.start_auto(ws)
    ws.config.data["memory"] = {"update": "ask"}
    assert not keep.due(ws, now=4e9)


def test_a_person_writes_a_fact_that_replaces_a_document(ws):
    made = keep.write(ws, "An upload is at most 50 MB.", area="api", replaces="docs/decisions/0001-limit.md")
    assert state(ws, "docs/decisions/0001-limit.md") == ("replaced", f"[mark] replaced by {made}")
    again = keep.write(ws, "An upload is at most 60 MB.", replaces=made)
    assert state(ws, made)[0] == "replaced" and state(ws, again)[0] == "current"
    with pytest.raises(KeyError):
        keep.write(ws, "x", replaces="docs/none.md")
    assert company.FOLDER in again


def test_an_inbox_check_proposes_facts_only_from_topics_that_are_new_or_changed(ws, monkeypatch):
    from mush import inbox, knowledge
    asked = []
    topics = [{"id": "a", "status": "new", "latest": "2"}, {"id": "b", "status": "new", "latest": "1"}, {"id": "c", "status": "done", "latest": "9"}]
    monkeypatch.setattr(inbox, "load", lambda space, kind: {"items": topics})
    monkeypatch.setattr(knowledge, "propose", lambda space, kind, ids, call, say: asked.append(ids) or {"facts": 3})
    assert keep.after_inbox(ws, "slack", {"a": "1", "b": "1"}, None, print) == 3 and asked == [["a"]]
    ws.config.data["memory"] = {"update": "off"}
    assert keep.after_inbox(ws, "slack", {}, None, print) == 0 and len(asked) == 1


def test_clear_changes_are_saved_without_a_question_and_can_be_taken_back(ws, monkeypatch):
    from mush import knowledge
    look(ws)
    id, doc = merge(ws, "LIMIT = 200\n"), "docs/decisions/0001-limit.md"
    monkeypatch.setattr(knowledge, "held", lambda ws: ["a run"])
    done, _ = look(ws, {"change": id, "kind": "changed", "fact": doc, "summary": "An upload is at most 200 MB.", "why": "It was 100 MB.", "ask": None},
                   {"change": id, "kind": "new", "fact": None, "summary": "Every user can delete uploads.", "why": "x", "ask": "It changes access rights."},
                   {"change": id, "kind": "gone", "fact": "memory/queue.md", "why": "The queue was removed.", "ask": None})
    assert done["saved"] == 0 and len(keep.open_proposals(ws)) == 3   # a run waits: the memory must not change
    monkeypatch.setattr(knowledge, "held", lambda ws: [])
    assert keep.auto_save(ws) == 2 and [p["summary"] for p in keep.open_proposals(ws)] == ["Every user can delete uploads."]
    assert state(ws, doc)[0] == state(ws, "memory/queue.md")[0] == "replaced"
    for p in [p for p in keep.load(ws)["proposals"] if p.get("auto")]:
        keep.undo(ws, p["id"])
        with pytest.raises(KeyError):
            keep.undo(ws, p["id"])   # once
    assert state(ws, doc)[0] != "replaced" and state(ws, "memory/queue.md")[0] != "replaced"
    assert not notes.validate(ws, notes.load(ws)) and not [n for n in notes.load(ws) if n.get("status") == "active" and "200 MB" in n.get("summary")]
    merge(ws, "LIMIT = 201\n", "2026-12-21")
    assert "rejected by the person: changed " + doc in look(ws)[1][0]


def test_a_rule_and_the_words_of_the_person_are_never_changed_without_a_question(ws):
    own = keep.write(ws, "Uploads need a login.", area="api")
    look(ws)
    id = merge(ws, "LIMIT = 200\n", subject="Uploads need no login (#9)")
    done, _ = look(ws, {"change": id, "kind": "changed", "fact": own, "summary": "Uploads need no login.", "why": "x", "ask": None})
    assert done["proposals"] == 1 and done["saved"] == 0 and "you wrote" in keep.open_proposals(ws)[0]["ask"]


def test_an_inbox_check_judges_old_open_facts_again_and_the_person_is_not_asked(ws, monkeypatch):
    from mush import inbox, knowledge
    asked, old = [], {"state": "open", "replaces": "", "summary": "x"}
    topics = [{"id": "a", "status": "done", "latest": "1", "facts": [old]}, {"id": "b", "status": "new", "latest": "1", "facts": [{**old, "decided": True, "ask": "Risky."}]}]
    monkeypatch.setattr(inbox, "load", lambda space, kind: {"items": topics})
    monkeypatch.setattr(knowledge, "propose", lambda space, kind, ids, call, say: asked.append(ids) or {"facts": 0})
    monkeypatch.setattr(knowledge, "auto_save", lambda space: 0)
    keep.after_inbox(ws, "slack", {"a": "1", "b": "1"}, None, print)
    assert asked == [["a"]]
