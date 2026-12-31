"""The flow eval (plans/flows.md step 1): a hub copy at the base commit with no real remote, the memory as it was
before task start, the person simulated from the task's answers, the hidden checks from the merge commit."""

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


def test_legacy_tasks_conservatively_use_the_base_date(hub, tmp_path):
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


def test_a_plain_agent_gets_only_the_task_and_the_same_hidden_check(hub, tmp_path):
    root, base, merge = hub
    item = task(base, merge, answers=["the word is done"])
    prompts = []

    def runtime_of(space):
        def agent(name, request):
            prompts.append(request)
            if len(prompts) > 1:
                (request.trail / "feature.txt").write_text("done", encoding="utf-8")
            return flow_eval_reply(name, "which word?" if len(prompts) == 1 else "ready")
        return runtime(space, agent)
    result, = flow_eval.run_set(root, [item], ["plain"], tmp_path / "out", say=lambda s: None, runtime=runtime_of)
    assert (result["status"], result["passed"], result["asks"], result["calls"]) == ("done", True, 1, 2)
    assert prompts[0].bare and prompts[0].prompt == item.text + flow_eval.PLAIN_END
    assert "The answer: the word is done" in prompts[1].prompt


def flow_eval_reply(name, text):
    from mush.agents import Reply
    from mush.agents.events import Usage
    return Reply(name, text, "", Usage(10, 2, 5), 1, 0.1, [])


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


def test_the_gate_snapshot_is_the_base_and_the_live_env_is_never_linked(hub, tmp_path):
    root, base, merge = hub
    (root / "gates" / "app").mkdir(parents=True)
    (root / "gates" / "app" / "src.tar").write_bytes(b"today")
    (root / ".mush" / "env" / "venv").mkdir(parents=True)
    (root / ".mush" / "env" / "venv" / "python").write_text("py", encoding="utf-8")
    copy = flow_eval.prepare(root, task(base, merge), tmp_path / "out")
    import tarfile

    with tarfile.open(copy / "gates" / "app" / "src.tar") as tar:
        assert tar.getnames() == ["README.md"]  # the base commit, without the PR's files
    assert not (copy / ".mush" / "env").exists()
    flow_eval.prepare(root, task(base, merge), tmp_path / "out")  # a second prepare starts in a fresh copy
    assert (root / ".mush" / "env" / "venv" / "python").is_file()  # never the hub's environment


def test_a_stopped_set_goes_on_from_its_saved_results(hub, tmp_path):
    root, base, merge = hub
    sink = tmp_path / "set.partial.jsonl"
    first = flow_eval.run_set(root, [task(base, merge)], ["reference"], tmp_path / "out", say=lambda s: None, sink=sink)
    assert first[0]["passed"] and len(sink.read_text(encoding="utf-8").splitlines()) == 1
    said = []
    again = flow_eval.run_set(root, [task(base, merge)], ["reference"], tmp_path / "out", say=said.append, sink=sink)
    assert len(again) == 1 and any("already done" in s for s in said)


def test_cutoff_stops_between_base_and_solution_and_hides_objects(hub, tmp_path):
    root, base, merge = hub
    repo = root / ".mush/repos/app"
    git(repo, "tag", "answer", merge)
    git(root, "checkout", "--detach", "HEAD~1")
    pinned = commit(root, {".gitignore": ".mush/\n", "skills/project/SKILL.md": "original",
                           "memory/dictionary.md": "original", "prompts/test.md": "original",
                           "mush.lock": f'[repos.app]\ncommit = "{base}"\n'}, "inputs", "2026-10-01T11:00:00Z")
    commit(root, {"skills/project/SKILL.md": "solution", "memory/dictionary.md": "solution",
                  "prompts/test.md": "solution", "memory/leak.md": "solution"}, "future", "2026-10-02T00:00:00Z")
    (root / "AGENTS.md").write_text("current", encoding="utf-8")
    item = task(base, merge, started="2026-10-02T09:00:00+09:00")
    copy = flow_eval.prepare(root, item, tmp_path / "out")
    assert item._snapshot["hub_revision"] == pinned
    assert (copy / "AGENTS.md").read_text() == "rules\n"
    for path in ("skills/project/SKILL.md", "memory/dictionary.md", "prompts/test.md"):
        assert (copy / path).read_text() == "original"
    assert not (copy / "memory/leak.md").exists()
    for path in (copy.parent / "origin.git", copy / ".mush/repos/app"):
        assert git(path, "cat-file", "-e", merge, check=False).returncode != 0
        assert not git_out(path, "tag")
        assert not (path / git_out(path, "rev-parse", "--git-path", "objects/info/alternates")).exists()
    with pytest.raises(ValueError, match="base commit"):
        flow_eval.prepare(root, task(base, merge, started="2026-08-01T00:00:00Z"), tmp_path / "other")


def test_review_only_receives_the_permitted_diff(hub, tmp_path):
    root, base, merge = hub
    repo = root / ".mush/repos/app"
    git(repo, "checkout", "--detach", base)
    head = commit(repo, {"README.md": "seen during review\n"}, "private discussion", "2026-10-03T01:00:00Z")
    item = task(base, merge, kind="review", head=head, findings=[{"file": "README.md", "line": 1}],
                started="2026-10-04T00:00:00Z")
    copy = flow_eval.prepare(root, item, tmp_path / "review")
    target = copy / ".mush/repos/app"
    diff = flow_eval.replay.apply_review(item, target)
    assert "private discussion" not in diff and "seen during review" in (target / "README.md").read_text()
    assert not (target / "check.sh").exists()
    assert git(target, "cat-file", "-e", head, check=False).returncode != 0


def test_invalid_hidden_control_never_starts_an_agent(hub, tmp_path):
    root, base, merge = hub
    for change in (dict(check="true"), dict(setup="false")):
        item = task(base, merge, **change)
        result, = flow_eval.run_set(root, [item], ["do"], tmp_path / "work",
                                    runtime=lambda space: pytest.fail("agent started"))
        assert "invalid_hidden_control" in result["exclusions"] and "no_task_start" in result["exclusions"]
        assert result["partial"] and not result["eligible"] and not result["passed"]
        assert "output" not in result and "folder" not in result


def test_trials_and_split_boundaries():
    a = task("base", "one", family="one", started="2026-10-01T00:00:00Z")
    b = task("base", "two", id="F2", text="another", family="two", started="2026-10-02T00:00:00Z", split="holdout")
    flow_eval.validate_split([a, b])
    assert [f for _, f, _, _ in flow_eval.trials([a, b], ["do", "fix"], 2)] == [
        "do", "fix", "fix", "do", "fix", "do", "do", "fix"]
    b.family = a.family
    with pytest.raises(ValueError, match="related"):
        flow_eval.validate_split([a, b])
    b.family, b.started = "two", a.started
    with pytest.raises(ValueError, match="later"):
        flow_eval.validate_split([a, b])


def test_budget_preflight_is_offline(hub, monkeypatch, capsys):
    from mush import cli

    root, base, merge = hub
    monkeypatch.chdir(root)
    path = root / flow_eval.FILE
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f'[[task]]\nid="F1"\nrepo="app"\nkind="feature"\ntext="x"\nbase="{base}"\n'
                    f'merge="{merge}"\nhidden=["check.sh"]\ncheck="bash check.sh"\n', encoding="utf-8")
    args = ["eval", "flows", "--trials", "3", "--flow", "do", "--flow", "fix", "--estimate-usd", "2"]
    assert cli.main([*args, "--dry-run"]) == 0
    assert "6 planned model-backed trials, estimated USD 12.00" in capsys.readouterr().out
    assert cli.main([*args, "--budget-usd", "10"]) == 2
    assert not (path.parent / "work").exists()


def test_holdout_needs_both_completed_arms_with_matching_models():
    rows = [dict(task="test", flow=f, trial=1, pair="same", model_settings="settings", models=["alpha"],
                 status="done", kind="bug", split="holdout", partial=False, exclusions=[]) for f in ("do", "fix")]
    flow_eval._verify_pairs(rows, ["do", "fix"])
    assert all(r["eligible"] for r in rows)
    rows[1]["models"] = ["beta"]
    flow_eval._verify_pairs(rows, ["do", "fix"])
    assert all(not r["eligible"] and "different_inputs_or_models" in r["exclusions"] for r in rows)


def test_unavailable_project_skill_cannot_fall_back_to_today(hub, tmp_path):
    root, base, merge = hub
    git(root, "checkout", "--detach", "HEAD~1")
    config = (root / "mush.toml").read_text(encoding="utf-8")
    commit(root, {".gitignore": ".mush/\n", "mush.toml": config + '\n[agents.custom]\nskills=["project:missing"]\n'},
           "missing skill", "2026-10-01T11:00:00Z")
    skill = root / "skills/missing/SKILL.md"
    skill.parent.mkdir(parents=True, exist_ok=True)
    skill.write_text("later answer")
    item = task(base, merge, started="2026-10-02T00:00:00Z")
    with pytest.raises(ValueError, match="unavailable historical skill"):
        flow_eval.prepare(root, item, tmp_path / "no-fallback")
