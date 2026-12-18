"""The skill map on the Skills tab (U4-U6): usage, the check state, the draft check, a new job, the agent review."""

from __future__ import annotations

import time

import pytest

from mush import skillcheck
from mush.agents.skills import SKILLS
from mush.ui import adapt, skillfiles, skills
from tests.ui.test_agent_ui import live, toml_file  # noqa: F401  (fixtures)

SKILL = "---\nname: demo\ndescription: Use when you test the map.\n---\n\n# Demo\n\nThe demo skill.\n"


@pytest.fixture
def api(live):
    """`live` with the base of mush.toml in every write, as the page sends it."""
    call, path = live

    def send(method, url, body=None):
        if method != "GET":
            body = {"base": call("GET", "/api/state")[1]["base"], **(body or {})}
        return call(method, url, body)
    return send, path


def project_skill(path, text=SKILL):
    folder = path.parent / "skills" / "demo"
    folder.mkdir(parents=True)
    (folder / "SKILL.md").write_text(text, encoding="utf-8")
    return folder


def test_the_state_has_jobs_check_and_usage(live):
    call, _ = live
    items = {k["ref"]: k for k in call("GET", "/api/state")[1]["skill_items"]}
    review = items["review"]
    jobs = {j["name"]: j for j in review["jobs"]}
    assert jobs["break"]["when"] and jobs["break"]["input"] and jobs["break"]["returns"]
    # the mock's build flow picks the short jobs break and task on its review step; the engine uses them too
    assert "step build/review" in jobs["break"]["used_by"] and "built-in engine" in jobs["break"]["used_by"]
    assert "built-in role review" in jobs["pr"]["used_by"]
    assert review["check"] == {"state": "ok", "summary": "ok"}
    assert "agent debugger" in items["debug"]["used_by"] and "agent writer" in items["lean-code"]["used_by"]


def test_a_skill_and_a_job_nothing_uses_have_no_users(toml_file):
    folder = project_skill(toml_file)
    assert skillfiles.new_job(folder, "solo", {"when": "nothing picks it", "returns": "nothing"})[0] == 200
    usage = skills.skill_usage({"agents": {}}, [], toml_file.parent)
    assert "project:demo" not in usage
    usage = skills.skill_usage({"agents": {}}, [("f", {"nodes": [{"id": "s", "agent": "x", "skills": ["project:demo"],
                                                              "jobs": ["project:demo#solo"]}]})], toml_file.parent)
    assert usage["project:demo"] == {"users": ["step f/s"], "jobs": {"solo": ["step f/s"]}}


def test_skill_info_has_the_part_1_check_and_the_jobs(api):
    call, path = api
    project_skill(path, SKILL.replace("name: demo", "name: other"))
    status, info = call("GET", "/api/skill?ref=project:demo")
    assert status == 200 and info["skill_check"]["state"] == "errors" and info["jobs"] == []
    assert any("not the folder name" in p["message"] and p["level"] == "error" for p in info["skill_check"]["problems"])


def test_the_draft_check_sees_the_changes_and_writes_nothing(api):
    call, path = api
    folder = project_skill(path)
    status, body = call("POST", "/api/skill/check?ref=project:demo", {"files": {"SKILL.md": SKILL + "\nYou MUST do it.\n"}})
    assert status == 200 and body["state"] == "warnings" and "MUST" in body["problems"][0]["message"]
    assert (folder / "SKILL.md").read_text(encoding="utf-8") == SKILL
    status, body = call("POST", "/api/skill/check?ref=project:demo",
                        {"files": {"jobs/x.md": "---\nwhen: a\n---\n"}, "deleted": []})
    assert body["state"] == "errors" and not (folder / "jobs").exists()
    assert call("POST", "/api/skill/check?ref=project:demo", {"files": {"../x.md": "x"}})[0] == 422
    # a built-in skill is saved as a project copy: it is checked under the copy name, so the name stays ok
    text = (skills.skill_dir("review", path.parent)[0] / "SKILL.md").read_text(encoding="utf-8")
    status, body = call("POST", "/api/skill/check?ref=review", {"files": {"SKILL.md": text}})
    assert status == 200 and body["state"] == "ok"


def test_new_job_makes_the_file_and_the_line(api):
    call, path = api
    folder = project_skill(path)
    status, body = call("POST", "/api/skill/file/job?ref=project:demo", {"name": "find-cause", "when": "a test fails.", "returns": "the cause"})
    assert status == 200 and body["file"] == "jobs/find-cause.md"
    assert "- find-cause: use when a test fails. Returns the cause.\n" in (folder / "SKILL.md").read_text(encoding="utf-8")
    # the template passes the script check; only its flow is missing (Draw flow makes it)
    assert [p.message for p in skillcheck.check(folder)] == [
        "no flow file jobs/find-cause.flow.json: the Skills tab cannot draw its logic; make one with the skill#flow job "
        "(Draw flow on the Skills tab)"]
    assert call("POST", "/api/skill/file/job?ref=project:demo", {"name": "find-cause"})[0] == 409
    assert call("POST", "/api/skill/file/job?ref=project:demo", {"name": "Bad Name"})[0] == 422
    status, _ = call("POST", "/api/skill/file/job?ref=project:demo", {"name": "second", "when": "b", "returns": "c"})
    text = (folder / "SKILL.md").read_text(encoding="utf-8")
    assert status == 200 and text.index("- find-cause:") < text.index("- second:") and text.count("## Jobs") == 1
    assert call("POST", "/api/skill/file/job?ref=review", {"name": "x"})[0] == 403   # a built-in skill: dev mode only


def test_the_agent_review_runs_the_skill_check_job_and_edits_nothing(api, monkeypatch):
    call, path = api
    folder = project_skill(path)
    seen = []

    def fake(job, p, model, prompt, spec=None):
        seen.append((model, prompt))
        return "FINDINGS: 0\nNo findings."
    monkeypatch.setattr(adapt, "model_run", fake)
    monkeypatch.setattr(adapt, "runnable", lambda spec: None)
    status, body = call("POST", "/api/skill/review", {"ref": "project:demo"})
    assert status == 200, body
    for _ in range(100):
        job = call("GET", "/api/adapt/" + body["id"])[1]
        if job["state"] != "running":
            break
        time.sleep(0.05)
    assert job["state"] == "done" and job["text"].startswith("FINDINGS: 0"), job
    assert "skill#check" in seen[0][1] and "The demo skill." in seen[0][1]
    assert (folder / "SKILL.md").read_text(encoding="utf-8") == SKILL
    assert call("POST", "/api/skill/review", {"ref": "project:nope"})[0] == 404


def test_steps_give_the_do_text_and_the_done_when_check():
    from mush.ui.skills import steps
    text = "---\nwhen: x\n---\n\n## Goal\n\nFind it.\n\n## Steps\n\n1. **Read the error.** Read all of it. Done when you can " \
           "quote the first bad line.\n2. Is it cached? Use the cache.\n\n## Stop\n\nStop.\n"
    assert steps(text) == [{"do": "Read the error. Read all of it.", "done": "you can quote the first bad line"},
                           {"do": "Is it cached? Use the cache.", "done": ""}]


def test_skill_info_gives_each_job_its_flow_and_steps(live):
    call, _ = live
    status, info = call("GET", "/api/skill?ref=debug")
    jobs = {j["name"]: j for j in info["jobs"]}
    folder = SKILLS / "debug" / "jobs"
    assert status == 200 and set(jobs) == {p.stem for p in folder.glob("*.md")} >= {"diagnose", "flaky", "harden", "trace"}
    for name, job in jobs.items():   # each job has its flow and one entry per step of its file
        count = len(skillcheck.steps((folder / f"{name}.md").read_text(encoding="utf-8")))
        assert job["flow"]["nodes"][0]["kind"] == "input" and any(n.get("step") == count for n in job["flow"]["nodes"])
        assert len(job["steps"]) == count >= 3 and all(step["done"] for step in job["steps"]), name
    assert info["flow"] is None and "logic" not in info
    lean = call("GET", "/api/skill?ref=lean-code")[1]
    assert lean["jobs"] == [] and lean["flow"]["nodes"][0]["kind"] == "input" and len(lean["steps"]) == 7
    state_jobs = {k["ref"]: k for k in call("GET", "/api/state")[1]["skill_items"]}["debug"]["jobs"]
    assert "flow" not in state_jobs[0]   # the state stays small: only the open skill has its flows


JOB = ("---\nwhen: a test fails\ninput: the output\nreturns: the cause\n---\n\n## Goal\n\nFind the cause.\n\n## Steps\n\n"
       "1. Read the output. Done when you quote the first bad line.\n2. Name the cause. Done when it has a path:line.\n\n"
       "## Stop\n\nStop at the cause.\n\n## Report\n\nThe cause.\n\nSkipped: none\n")
FLOW = ('{"nodes": [{"id": "in", "kind": "input", "label": "Test output"}, {"id": "s1", "kind": "step", "step": 1, '
        '"label": "Read the output"}, {"id": "s2", "kind": "step", "step": 2, "label": "Name the cause"}, '
        '{"id": "e1", "kind": "end", "label": "Report: the cause"}], "edges": [["in", "s1"], ["s1", "s2"], ["s2", "e1"]]}')


def run_flow(call, monkeypatch, reply, body):
    monkeypatch.setattr(adapt, "model_run", lambda job, p, model, prompt, spec=None: (body.setdefault("prompt", prompt), reply)[1])
    monkeypatch.setattr(adapt, "runnable", lambda spec: None)
    status, started = call("POST", "/api/skill/flow", {"ref": "project:demo", "job": "find"})
    assert status == 200, started
    for _ in range(100):
        job = call("GET", "/api/adapt/" + started["id"])[1]
        if job["state"] != "running":
            return job
        time.sleep(0.05)
    return job


def test_draw_flow_runs_the_flow_job_and_writes_a_valid_flow_file(api, monkeypatch):
    call, path = api
    folder = project_skill(path, SKILL + "\n## Jobs\n\n- find: use when a test fails. Returns the cause.\n")
    (folder / "jobs").mkdir()
    (folder / "jobs" / "find.md").write_text(JOB, encoding="utf-8")
    assert any("no flow file jobs/find.flow.json" in p.message for p in skillcheck.check(folder))
    seen: dict = {}
    job = run_flow(call, monkeypatch, "Here:\n```json\n" + FLOW + "\n```", seen)
    assert job["state"] == "done" and job["file"] == "jobs/find.flow.json", job
    assert "skill#flow" in seen["prompt"] and "BEGIN FILE jobs/find.md" in seen["prompt"] and "2. Name the cause." in seen["prompt"]
    assert skillcheck.check(folder) == []
    assert call("GET", "/api/skill?ref=project:demo")[1]["jobs"][0]["flow"]["nodes"][3]["label"] == "Report: the cause"
    (folder / "jobs" / "find.flow.json").unlink()
    job = run_flow(call, monkeypatch, FLOW.replace('"step": 2', '"step": 9'), {})   # not valid: nothing is written
    assert job["state"] == "failed" and "step 9" in job["error"] and not (folder / "jobs" / "find.flow.json").exists()
    assert call("POST", "/api/skill/flow", {"ref": "project:demo", "job": "nope"})[0] == 404
    assert call("POST", "/api/skill/flow", {"ref": "debug", "job": "trace"})[0] == 403   # a built-in skill: dev mode only
