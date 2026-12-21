"""plans/flows.md step 5: one agent per role by default; an approved plan's tickets become tasks; `mush build` of
such a task starts from the plan and its ticket, with no draft call; the plan review goes into the plan."""

from __future__ import annotations

from pathlib import Path

from mush import plans, tasks
from mush.flows import engine
from mush.flows.engine import Options
from test_flows import Agents, PLAN, feature_done, gate_on, runtime, space, writer  # noqa: F401  (space: a fixture)
from test_free import make
from test_team_build import LGTM

TICKETS = PLAN + ("\n## Tickets\n\n01 Add the column [task]\n   Delivers: the column\n   Accept: a test\n"
                  "   Blocked by: none\n02 Move the data [migrate]\n   Delivers: the rows\n   Accept: a count\n"
                  "   Blocked by: 01\n03 Which index? [question]\n   Blocked by: none\n")


def test_tickets_are_parsed_from_the_tickets_section():
    found = plans.tickets(TICKETS.split("\n", 1)[1])
    assert [(t["n"], t["title"], t["kind"]) for t in found] == [("01", "Add the column", "task"),
                                                                ("02", "Move the data", "migrate"),
                                                                ("03", "Which index?", "question")]
    assert "Blocked by: 01" in found[1]["block"]


def test_no_council_by_default(tmp_path):
    plain = make(tmp_path)   # a hub with no [flows.*] settings
    assert engine.council_for(plain, "fix", Options()) is False
    assert engine.council_for(plain, "build", Options()) is False
    assert engine.council_for(plain, "fix", Options(council=True)) is True


def test_an_approved_plans_tickets_become_tasks_and_build_starts_from_one(tmp_path):
    space = make(tmp_path)   # the built-in flows
    agents = Agents(planner=TICKETS, critique="CRITIQUE: AGREE\n")
    run = engine.start(runtime(space, agents), "plan", "move the db", Options(yes=True))
    assert run.data["status"] == "done", run.data["reason"]
    saved = Path(run.data["saved_plan"])
    made = sorted((t for t in tasks.load_all(space) if any(s.startswith("plan:") for s in t.get("from"))), key=lambda t: t.id)
    assert [t.title for t in made] == ["Add the column", "Move the data"]   # the question stays in the plan
    assert "## Tasks\n\n- 01: " in saved.read_text(encoding="utf-8")

    team = Agents(write=writer("done"), check=LGTM)
    built = engine.start(runtime(space, team, gate=gate_on(feature_done)), "build", "Add the column",
                         Options(yes=True, task=made[0].id))
    assert built.data["status"] == "done", built.data["reason"]
    assert "draft" not in team.roles()
    write = next(r.prompt for role, _, r in team.calls if role == "write")
    assert "## Your ticket (build only this one)" in write and "01 Add the column [task]" in write


def test_the_plan_review_problems_go_into_the_plan(space):
    critique = "CRITIQUE: CHANGES 1\n\n## Problems\n\n- the plan has no rollback step\n"
    agents = Agents(planner=PLAN, critique=critique)
    run = engine.start(runtime(space, agents), "plan", "move the db", Options(yes=True))
    assert run.data["status"] == "done", run.data["reason"]
    assert "## Plan review\n\n- the plan has no rollback step" in Path(run.data["saved_plan"]).read_text(encoding="utf-8")
