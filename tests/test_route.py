"""The Route node: its conditions, its arrows, and the Gate node that names its repos."""

import copy
from types import SimpleNamespace

import pytest

from mush import config
from mush.flows import conditions, graph
from mush.flows.engine import Flow
from mush.team import Team

REPOS = {"ai": "ai", "backend": "backend", "frontend": "frontend"}
DATA = {"repos": {r: {"url": f"https://example.com/{r}.git"} for r in REPOS},
        "areas": {"web": {"repo": "frontend"}, "search": {"in": "web", "paths": ["src/search"]}, "rag": {"repo": "ai"}}}


def path(name, test):
    return {"name": name, "if": test}


def flow():
    edge = lambda a, b, when=None: {"from": a, "to": b, **({"when": when} if when else {})}  # noqa: E731
    return {"nodes": [{"id": "start", "start": True},
                      {"id": "route", "route": [path("ai", "repo ai"), path("web", "area web"), path("docs", "only *.md, docs/*")]},
                      {"id": "g1", "check": True, "repos": ["ai"]}, {"id": "g2", "check": True, "repos": ["frontend"]},
                      {"id": "end", "end": True}],
            "edges": [edge("start", "route"), edge("route", "g1", "ai"), edge("route", "g2", "web"), edge("route", "end", "docs"),
                      edge("route", "end", "else"), edge("g1", "end"), edge("g2", "end")]}


def paths(files, pick="all"):
    node = {**flow()["nodes"][1], "pick": pick}
    return conditions.route_paths(node, conditions.route_facts(files, REPOS, Team(DATA)), dict)


@pytest.mark.parametrize("files, expected", [
    (["ai/a.py"], ["ai"]),
    (["ai/a.py", "frontend/src/search/x.tsx"], ["ai", "web"]),   # an area counts its sub-areas
    (["ai/docs/a.txt", "backend/README.md"], ["ai", "docs"]),    # the pattern matches the path in the repo
    (["backend/a.java"], ["else"]),
    ([], ["else"]),
])
def test_the_paths_follow_the_changed_files(files, expected):
    assert paths(files) == expected


def test_pick_first_takes_one_path():
    assert paths(["ai/docs/a.txt"], "first") == ["ai"]


def test_the_if_tests_are_read_only_when_a_path_uses_one():
    facts = conditions.route_facts(["ai/a.py"], REPOS, Team(DATA))
    assert conditions.route_paths({"route": [path("big", "diff_files > 0")]}, facts, lambda: {"diff_files": 1}) == ["big"]
    assert conditions.route_paths({"route": [path("ai", "repo ai")]}, facts, lambda: pytest.fail("not needed")) == ["ai"]


def test_two_paths_run_and_the_others_are_skipped():
    g = graph.Graph(flow())
    states = {"start": {"status": "done", "result": {}}, "route": {"status": "done", "result": {"branch": ["ai", "docs"]}}}
    assert g.ready(states, set()) == (["g1"], ["g2"])   # End waits for g1
    assert "took 'ai', 'docs'" in g.dead_reason("g2", states)


def test_a_right_flow_has_no_problem_and_each_mistake_has_one():
    assert graph.flow_problems(flow(), {}) == []

    def broken(change):
        f = copy.deepcopy(flow())
        change(f)
        return " ".join(m for m, _ in graph.flow_problems(f, {}))

    assert "'else' needs exactly one arrow" in broken(lambda f: f["edges"].pop(4))
    assert "is not a path" in broken(lambda f: f["edges"].append({"from": "route", "to": "g1", "when": "zz"}))
    assert "not a known test" in broken(lambda f: f["nodes"][1]["route"].append(path("x", "repoo ai")))
    assert "used twice" in broken(lambda f: f["nodes"][1]["route"].append(path("AI", "repo ai")))
    assert "pick is" in broken(lambda f: f["nodes"][1].update(pick="some"))
    assert "repos is a list" in broken(lambda f: f["nodes"][2].update(repos=[]))


def test_the_config_check_names_an_unknown_repo():
    data = {**copy.deepcopy(DATA), "flows": {"mine": flow()}}
    assert not [p for p in config.problems(data) if "is not in [" in str(p)]
    data["flows"]["mine"]["nodes"][2]["repos"] = ["nope"]
    assert [p for p in config.problems(data) if "'nope' is not in [repos]" in str(p)]


def fake(**data):
    return SimpleNamespace(data={"repos": {"ai": "x"}, **data}, label=str, event=lambda *a: None,
                           gate_run=lambda label, block, only=None: SimpleNamespace(ok=True, outcomes=[], output=""))


def test_a_gate_with_none_of_its_repos_is_skipped_not_passed():
    assert Flow.gate(fake(), "g", {"repos": ["ai"]})["gate_status"] == "passed"
    assert Flow.gate(fake(), "g", {"repos": ["backend"]}) == {"gate_status": "skipped"}


def test_the_stamps_use_the_last_outcome_of_each_repo():
    done = lambda seq, *gate: {"status": "done", "seq": seq, "result": {"gate": list(gate)}}  # noqa: E731
    nodes = {"write": done(1, {"repo": "ai", "tree": "old"}), "g1": done(3, {"repo": "ai", "tree": "new"}),
             "g2": done(2, {"repo": "frontend", "tree": "f"})}
    assert {o["repo"]: o["tree"] for o in Flow.gate_outcomes(fake(nodes=nodes))} == {"ai": "new", "frontend": "f"}
