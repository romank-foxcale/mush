"""The agent session that started a run (mush.caller): only its id is stored, its log is read live."""

import json
import os

import pytest

from mush import caller
from mush.flows import runs
from mush.ui import activity

SESSION = "71f5464b-0000-4000-8000-000000000001"
RUN = "20260102-100030-review-ab12"


def said(clock, text, **extra):
    return {"type": "assistant", "timestamp": f"2026-01-02T{clock}Z",
            "message": {"model": "opus", "content": [{"type": "text", "text": text}]}, **extra}


def called(clock, id_, command):
    return {"type": "assistant", "timestamp": f"2026-01-02T{clock}Z", "message": {"content": [
        {"type": "tool_use", "id": id_, "name": "Bash", "input": {"command": command}}]}}


def returned(clock, id_, text):
    return {"type": "user", "timestamp": f"2026-01-02T{clock}Z", "message": {"content": [
        {"type": "tool_result", "tool_use_id": id_, "content": text}]}}


def asked(clock, text, **extra):
    return {"type": "user", "timestamp": f"2026-01-02T{clock}Z", "message": {"content": text}, **extra}


LOG = [
    asked("09:00:00.000", "an earlier question"),
    said("09:00:05.000", "an earlier answer"),
    asked("10:00:00.000", "review this PR<system-reminder>injected</system-reminder>"),
    asked("10:00:01.000", "skill text", isMeta=True),
    said("10:00:02.000", "a subagent", isSidechain=True),
    called("10:00:25.000", "t1", "mush review 27"),
    returned("10:00:31.500", "t1", f"run {RUN} token=abcdefghijklmnop1234"),
    said("10:01:00.000", "I read the code in parallel"),
    asked("10:05:01.000", "<task-notification>the command finished</task-notification>"),
    said("10:05:10.000", "x" * (runs.INLINE + 50)),
    said("10:05:20.000", "the final answer"),
    asked("10:09:00.000", "a new question"),
    said("10:09:05.000", "another answer"),
]


@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / "claude"))
    monkeypatch.delenv(caller.VARIABLE, raising=False)
    from mush.plugins import sessions
    monkeypatch.setattr(sessions, "encoded", lambda path: "C--" + path.name)   # the real name doubles a long temp path
    monkeypatch.setattr(caller, "_PARSED", {})
    monkeypatch.setattr(caller, "_MATCHED", {})
    return tmp_path


def write_log(home, session=SESSION, lines=LOG):
    from mush.plugins import sessions
    folder = home / "claude" / "projects" / sessions.encoded((home / "space").resolve())
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{session}.jsonl"
    path.write_text("\n".join(json.dumps(x) for x in lines) + "\n{\"type\": \"user\", half a line", encoding="utf-8")
    return path


def make_run(home, status="done", **extra):
    base = home / "space"
    folder = base / ".mush" / "runs" / RUN
    folder.mkdir(parents=True)
    state = {"id": RUN, "flow": "review", "task": "t", "status": status, "nodes": {}, "calls": [],
             "started": "2026-01-02T10:00:30Z", "updated": "2026-01-02T11:00:00Z", **extra}
    (folder / "state.json").write_text(json.dumps(state), encoding="utf-8")
    (folder / "events.jsonl").write_text('{"time": "2026-01-02T10:05:00Z", "step": "event", "text": "run.end: done"}\n',
                                         encoding="utf-8")
    return base, folder


CALLER = {"caller": {"tool": "claude", "session": SESSION}}


def titles(view, phase):
    return [s["title"][:30] for s in view["steps"] if s["phase"] == phase]


def test_a_new_run_stores_only_the_session_id(home, monkeypatch):
    from types import SimpleNamespace
    space = SimpleNamespace(root=home, state=home / ".mush", config=SimpleNamespace(data={}))
    assert "caller" not in runs.new(space, "plan", "t", None, {}).data
    monkeypatch.setenv(caller.VARIABLE, "../../not-an-id")
    assert caller.here() is None
    monkeypatch.setenv(caller.VARIABLE, SESSION)
    assert runs.new(space, "plan", "t", None, {}).data["caller"] == CALLER["caller"]


def test_the_session_is_split_at_the_start_and_the_end_of_the_run(home):
    write_log(home)
    status, view = activity.caller_steps(*_ids(make_run(home, **CALLER)))
    assert status == 200 and not view["matched"] and view["why"] == ""
    assert titles(view, "before") == ["review this PR", "Bash mush review 27"]   # not the earlier turn, no injected text
    assert titles(view, "during") == ["I read the code in parallel"]
    assert titles(view, "after") == ["x" * 30, "the final answer"]               # up to the person's next message
    call = view["steps"][1]
    assert RUN in call["output"] and "abcdefghijklmnop1234" not in call["output"]   # joined to its call, masked


def _ids(made):
    return made[0], made[1].name


def test_a_long_step_is_a_preview_and_loads_in_full_and_no_other_step_can_be_read(home):
    write_log(home)
    base, run_id = _ids(make_run(home, **CALLER))
    long = next(s for s in activity.caller_steps(base, run_id)[1]["steps"] if s.get("more"))
    assert len(activity.caller_steps(base, run_id, long["n"])[1]["output"]) == runs.INLINE + 50
    assert "more characters" in long["output"]
    assert activity.caller_steps(base, run_id, "c1-0")[0] == 404    # the earlier question is not part of this run
    assert activity.caller_steps(base, "no-run")[0] == 404


def test_a_running_run_has_no_after_and_stays_live(home):
    path = write_log(home)
    base, folder = make_run(home, status="waiting", **CALLER)
    os.utime(path, (1, 1))
    view = caller.view(base, folder)
    assert view["live"] and titles(view, "after") == [] and "the final answer" in titles(view, "during")


def test_an_older_run_is_matched_only_when_one_session_fits(home):
    write_log(home)
    base, folder = make_run(home)
    view = caller.view(base, folder)
    assert view["matched"] and titles(view, "before")[0] == "review this PR"
    caller._MATCHED.clear()
    write_log(home, session=SESSION[:-1] + "2")
    assert caller.view(base, folder)["why"] == "no agent session is known for this run"


def test_a_deleted_log_says_so(home):
    base, folder = make_run(home, **CALLER)
    assert caller.view(base, folder) == {"steps": [], "live": False, "matched": False,
                                         "why": "the log of the session that started this run is gone"}
