"""The flow eval (plans/flows.md step 1): a hub copy at the base commit with no real remote, the memory as it was
at the merge date, the person simulated from the task's answers, the hidden checks from the merge commit."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from helpers import MODELS, by_role, config_text
from mush import flow_eval
from mush import workspace as ws
from mush.workspace import git, git_out
from test_flows import Agents, gate_on, feature_done, runtime
from test_team_build import LGTM, ROLES

DONE = "DONE\n\n## Changes\n\n- feature.txt\n\n## Lesson\n\nNone\n"
CHECK = 'test "$(cat feature.txt)" = done'


def commit(work: Path, files: dict[str, str], message: str, when: str) -> str:
    for name, text in files.items():
        (work / name).parent.mkdir(parents=True, exist_ok=True)
        (work / name).write_text(text, encoding="utf-8")
    git(work, "add", "-A")
    env_date = {"GIT_COMMITTER_DATE": when, "GIT_AUTHOR_DATE": when}
    import os
    import subprocess

    subprocess.run(["git", "-C", str(work), "commit", "--quiet", "-m", message], check=True,
                   env={**os.environ, **env_date})
    return git_out(work, "rev-parse", "HEAD")


@pytest.fixture
def hub(tmp_path: Path):
    """A hub with the repo `app` (base: README; merge: feature.txt + its test) and a memory with history."""
    work = tmp_path / "app-work"
    work.mkdir()
    git(work, "init", "--quiet")
    base = commit(work, {"README.md": "hi\n"}, "base", "2026-10-01T10:00:00Z")
    merge = commit(work, {"feature.txt": "done", "check.sh": CHECK + "\n"}, "the feature", "2026-10-05T10:00:00Z")
    remote = tmp_path / "app.git"
    git(tmp_path, "clone", "--quiet", "--bare", str(work), str(remote))
    root = tmp_path / "hub"
    root.mkdir()
    git(root, "init", "--quiet")
    other = tmp_path / "other.git"
    git(tmp_path, "clone", "--quiet", "--bare", str(work), str(other))
    text = config_text(MODELS, by_role(ROLES), f'[repos]\napp = {{ url = "{remote.as_posix()}" }}\n'
                                                f'other = {{ url = "{other.as_posix()}" }}\n\n'
                                                '[areas]\nweb = { repo = "other" }\napi = { repo = "app" }\n'
                                                'db = { in = "web", paths = ["db/"] }\n\n'
                                                '[gates.other]\ncheck = "true"\n')
    (root / "mush.toml").write_text(text, encoding="utf-8")
    (root / "AGENTS.md").write_text("rules\n", encoding="utf-8")
    commit(root, {"memory/old.md": "old fact\n"}, "old memory", "2026-09-01T10:00:00Z")
    commit(root, {"memory/later.md": "the answer\n"}, "later memory", "2026-11-01T10:00:00Z")
    ws.clone_missing(ws.load(root), [])
    return root, base, merge


def task(base: str, merge: str, **more) -> flow_eval.Task:
    return flow_eval.Task(**{"id": "F1", "kind": "feature", "repo": "app", "base": base, "merge": merge,
                             "text": "write done into feature.txt", "hidden": ["check.sh"],
                             "check": "bash check.sh", **more})


def test_load_checks_each_task(tmp_path):
    path = tmp_path / "tasks.toml"
    path.write_text('[[task]]\nid = "F1"\nkind = "feature"\nrepo = "app"\nbase = "a"\nmerge = "b"\ntext = "x"\n'
                    'hidden = ["t.py"]\ncheck = "pytest t.py"\n\n'
                    '[[task]]\nid = "R1"\nkind = "review"\nrepo = "app"\nbase = "a"\nhead = "c"\ntext = "x"\n'
                    'findings = [{ file = "a.py", line = 3, what = "off by one" }]\n', encoding="utf-8")
    assert [t.id for t in flow_eval.load(path)] == ["F1", "R1"]
    path.write_text('[[task]]\nid = "F1"\nkind = "chore"\nrepo = "app"\nbase = "a"\ntext = "x"\n', encoding="utf-8")
    with pytest.raises(ValueError, match="kind must be one of"):
        flow_eval.load(path)
    path.write_text('[[task]]\nid = "R1"\nkind = "review"\nrepo = "app"\nbase = "a"\ntext = "x"\n', encoding="utf-8")
    with pytest.raises(ValueError, match="needs head and findings"):
        flow_eval.load(path)


def test_the_copy_has_only_the_task_repo_at_base_and_no_real_remote(hub, tmp_path):
    root, base, merge = hub
    copy = flow_eval.prepare(root, task(base, merge), tmp_path / "out")
    config = (copy / "mush.toml").read_text(encoding="utf-8")
    assert "other" not in config and "web =" not in config and "db =" not in config and "api =" in config and 'branch = "eval-base"' in config
    clone = copy / ".mush" / "repos" / "app"
    assert git_out(clone, "rev-parse", "origin/eval-base") == base
    assert git_out(clone, "remote", "get-url", "origin").endswith("out/origin.git")
    assert (copy / "AGENTS.md").read_text(encoding="utf-8") == "rules\n"


def test_the_memory_is_the_one_from_the_merge_date(hub, tmp_path):
    root, base, merge = hub
    copy = flow_eval.prepare(root, task(base, merge), tmp_path / "out")
    assert (copy / "memory" / "old.md").is_file()
    assert not (copy / "memory" / "later.md").exists()  # written after the PR: it could hold the answer


def test_the_person_says_yes_and_answers_in_order():
    person = flow_eval.Person(["use the v2 API"])
    assert person.confirm("push?") is True
    assert person.ask("which API?") == "use the v2 API"
    assert person.ask("anything else?") == flow_eval.NO_MORE
    assert person.asked == ["which API?", "anything else?"]


def test_a_run_then_the_hidden_check_on_its_result(hub, tmp_path):
    root, base, merge = hub
    item = task(base, merge)
    copy = flow_eval.prepare(root, item, tmp_path / "out")
    free = lambda agent, request, n: ((request.trail / "app" / "feature.txt").write_text("done", encoding="utf-8"), DONE)[1]
    agents = Agents(free=free, check=LGTM)
    result = flow_eval.run_one(copy, item, "do", say=lambda s: None,
                               runtime=lambda space: runtime(space, agents, gate=gate_on(feature_done)))
    assert result["status"] == "done", result["reason"]
    assert not (Path(result["folder"]) / "check.sh").exists()  # the agent never saw the hidden test
    check = flow_eval.hidden_check(copy, item, Path(result["folder"]))
    assert check["passed"], check["output"]


def test_the_hidden_check_fails_on_a_wrong_result(hub, tmp_path):
    root, base, merge = hub
    item = task(base, merge)
    copy = flow_eval.prepare(root, item, tmp_path / "out")
    folder = tmp_path / "result"
    folder.mkdir()
    (folder / "feature.txt").write_text("not done", encoding="utf-8")
    assert not flow_eval.hidden_check(copy, item, folder)["passed"]


def test_review_score_counts_real_findings_near_their_line(tmp_path):
    (tmp_path / "review.md").write_text("### [BREAK] src/app/rate.py:42 · rounding\n### [WARN] web/x.ts:9 · style\n",
                                        encoding="utf-8")
    item = flow_eval.Task(id="R1", kind="review", repo="app", base="a", head="b", text="x",
                          findings=[{"file": "src/app/rate.py", "line": 50}, {"file": "src/app/db.py", "line": 3}])
    score = flow_eval.review_score(item, tmp_path)
    assert (score["caught"], score["of"], score["drafted"]) == (1, 2, 2)


def test_the_table_and_the_saved_lines(tmp_path):
    results = [{"task": "F1", "kind": "feature", "flow": "do", "status": "done", "passed": True, "seconds": 40,
                "calls": 2, "tokens": {"input": 1000, "output": 200}, "asks": 0, "output": "long"},
               {"task": "R1", "kind": "review", "flow": "do", "status": "done", "caught": 1, "of": 2, "seconds": 60,
                "calls": 4, "tokens": {"input": 3000}, "asks": 0}]
    rows = flow_eval.table(results)
    assert rows[2] == "| do | 2/2 | 1/1 | 1/2 | 50 | 3.0 | 2,100 | 0 |"
    saved = flow_eval.save(tmp_path, results, "baseline")
    assert saved.name.endswith("-baseline.jsonl")
    assert "output" not in json.loads(saved.read_text(encoding="utf-8").splitlines()[0])


def test_reference_runs_the_hidden_checks_on_the_merge_commit(hub, tmp_path):
    root, base, merge = hub
    results = flow_eval.run_set(root, [task(base, merge)], ["reference"], tmp_path / "out", say=lambda s: None)
    assert [(r["flow"], r["passed"]) for r in results] == [("reference", True)], results


def test_the_simulated_person_answers_the_agent_question(hub, tmp_path):
    root, base, merge = hub
    item = task(base, merge, kind="unclear", answers=["write done"])
    copy = flow_eval.prepare(root, item, tmp_path / "out")
    seen = []

    def free(agent, request, n):
        if n == 1:
            return "ASK: what should feature.txt hold?\n"
        seen.append(request.prompt)
        (request.trail / "app" / "feature.txt").write_text("done", encoding="utf-8")
        return DONE
    agents = Agents(free=free, check=LGTM)
    result = flow_eval.run_one(copy, item, "do", say=lambda s: None,
                               runtime=lambda space: runtime(space, agents, gate=gate_on(feature_done)))
    assert result["status"] == "done", result["reason"]
    assert result["asks"] == 1 and "write done" in seen[0]


def test_the_person_stays_when_mush_rebuilds_the_runtime():
    from mush.flows.engine import Runtime

    def build(frozen):
        return Runtime(frozen, None, None, lambda q: None, print, None, lambda q: None, rebind=build)
    rt = build("space")
    person = flow_eval.Person(["an answer"])
    flow_eval.seat(rt, person)
    again = rt.rebind("frozen").rebind("frozen again")
    assert again.ask("q?") == "an answer" and again.confirm("ok?") is True and again.terminal is False


def test_the_gate_snapshot_is_the_base_and_the_env_is_linked_not_copied(hub, tmp_path):
    root, base, merge = hub
    (root / "gates" / "app").mkdir(parents=True)
    (root / "gates" / "app" / "src.tar").write_bytes(b"today")
    (root / ".mush" / "env" / "venv").mkdir(parents=True)
    (root / ".mush" / "env" / "venv" / "python").write_text("py", encoding="utf-8")
    copy = flow_eval.prepare(root, task(base, merge), tmp_path / "out")
    import tarfile

    with tarfile.open(copy / "gates" / "app" / "src.tar") as tar:
        assert tar.getnames() == ["README.md"]  # the base commit, without the PR's files
    assert (copy / ".mush" / "env" / "venv" / "python").read_text(encoding="utf-8") == "py"
    flow_eval.prepare(root, task(base, merge), tmp_path / "out")  # a second prepare deletes the old copy
    assert (root / ".mush" / "env" / "venv" / "python").is_file()  # never the hub's environment


def test_a_stopped_set_goes_on_from_its_saved_results(hub, tmp_path):
    root, base, merge = hub
    sink = tmp_path / "set.partial.jsonl"
    first = flow_eval.run_set(root, [task(base, merge)], ["reference"], tmp_path / "out", say=lambda s: None, sink=sink)
    assert first[0]["passed"] and len(sink.read_text(encoding="utf-8").splitlines()) == 1
    said = []
    again = flow_eval.run_set(root, [task(base, merge)], ["reference"], tmp_path / "out", say=said.append, sink=sink)
    assert len(again) == 1 and any("already done" in s for s in said)
