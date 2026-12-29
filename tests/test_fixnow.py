"""Fix now (mush/fixnow.py): where a fix goes, what the agent gets, and when an item counts as fixed."""

import pytest

from mush import debts, fixnow, tasks
from mush.flows import engine, runs
from mush.flows.engine import Options
from mush.workspace import git
from test_flows import Agents, feature_done, gate_on, runtime
from test_free import DONE, free, make
from test_team_build import LGTM


def begin(tmp_path, *summaries, trail="work"):
    """A task with a done run on a branch, and issues that this run found."""
    space = make(tmp_path)
    agents = Agents(free=free(("a.txt", "a", DONE)), check=LGTM)
    run = engine.start(runtime(space, agents, gate=gate_on(lambda f: (True, "ok"))), "do", "write a", Options(yes=True, trail=trail))
    assert run.data["status"] == "done", run.data["reason"]
    task = run.data["task_id"]
    return space, task, [debts.add(space, "issue", debts.Item(s), task, "agent", "", "Seen in the import.", [f"run:{run.id}"]) for s in summaries]


def fix(space, ids, reply, path="feature.txt", state=("", "")):
    agents = Agents(free=free((path, "done", reply)), check=LGTM)
    rt = runtime(space, agents, gate=gate_on(feature_done if path else lambda f: (True, "ok")))
    rt.confirm = lambda text: True
    return fixnow.start(rt, ids, lambda ws, pr: state), agents


def test_an_issue_is_fixed_in_its_task_and_on_its_branch(tmp_path):
    space, task, [one, two] = begin(tmp_path, "The import loses a line", "The log is too long")
    run, agents = fix(space, [one, two], DONE + f"\n## Fixes\n\n- {one}\n\n## Not a problem\n\n- {two} -- why: the limit is set in app.toml\n")
    assert run.data["status"] == "done", run.data["reason"]
    assert run.data["task_id"] == task and run.data["trail"] == "work" and len(tasks.load_all(space)) == 1
    prompt = agents.calls[0][2].prompt
    assert "> The import loses a line" in prompt and "> Seen in the import." in prompt and "- a.txt" in prompt
    assert debts.load(space, one).get("closed").startswith("fixed") and debts.load(space, one).get("fixed_by") == task
    left = debts.load(space, two)
    assert left.get("status") == "active" and left.get("refuted") == "the limit is set in app.toml"


def test_fixed_without_a_change_stays_open(tmp_path):
    space, _, [one] = begin(tmp_path, "The import loses a line")
    run, _ = fix(space, [one], DONE + f"\n## Fixes\n\n- {one}\n", path="")
    assert run.data["status"] == "done", run.data["reason"]
    assert debts.load(space, one).get("status") == "active"


def test_a_merged_branch_and_a_debt_get_a_new_task(tmp_path):
    space, task, [one] = begin(tmp_path, "The import loses a line")
    owner = tasks.get(space, task)
    owner.add("prs", "app#3")
    tasks.save(space, owner)
    found = fixnow.load(space, [one])
    assert fixnow.place(space, found, lambda ws, pr: ("OPEN", "work")) == fixnow.Place(task, "work")
    assert fixnow.place(space, found, lambda ws, pr: ("MERGED", "work")).task == ""
    debt = debts.add(space, "debt", debts.Item("No paging"), task)
    run, _ = fix(space, [debt], DONE + f"\n## Fixes\n\n- {debt}\n")
    made = tasks.get(space, run.data["task_id"])
    assert made.id != task and made.get("from") == [debt] and made.get("related") == [task]
    assert debts.load(space, debt).get("fixed_by") == made.id


def test_what_cannot_start(tmp_path):
    space, task, [one] = begin(tmp_path, "The import loses a line")
    debt = debts.add(space, "debt", debts.Item("No paging"), task)
    away = debts.add(space, "issue", debts.Item("The clone is broken", ["app/.git"]), task)
    with pytest.raises(debts.DebtError, match="separate runs"):
        fixnow.load(space, [one, debt])
    with pytest.raises(debts.DebtError, match="not in a repo"):
        fix(space, [away], DONE)
    busy = runs.new(space, "do", "x", "work", {"fix_items": [one]})
    assert fixnow.fixing(space) == {one: busy.id}
    with pytest.raises(debts.DebtError, match="already"):
        fix(space, [one], DONE)
    busy.data["fix_items"] = []
    busy.save()
    with pytest.raises(debts.DebtError, match="works on the branch"):
        fix(space, [one], DONE)


def test_a_task_made_for_an_item_always_gets_it(tmp_path):
    from mush import context
    space, task, [one] = begin(tmp_path, "The import loses a line")
    made = fixnow.make_task(space, fixnow.load(space, [one]), "Something else")
    assert fixnow.make_task(space, fixnow.load(space, [one])) == made   # not twice
    assert [n.get("id") for n in context.open_items(space, made, [], [], "zzz")] == [one]
    assert git(space.repos()["app"], "branch", "--list", "work").stdout.strip()
