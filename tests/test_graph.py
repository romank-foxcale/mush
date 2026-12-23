"""The graph checks of a flow (`mush.flows.graph`, called by `mush.config`): ported from the spike, plus the node kinds
approve and check, the keys interview, red, keep_test and solo, and the cycle check."""

import tomllib

import pytest

from mush import config as cfg

BASE = """
[models.a]
cli = "claude"
model = "m"
[models.b]
cli = "codex"
model = "m"
[models.c]
cli = "cursor"
model = "m"
[agents.draft]
prompt = "builtin:draft"
[agents.critique]
prompt = "builtin:critique"
[agents.writer]
prompt = "builtin:write"
tools = "write"
model = "winner"
[agents.check]
prompt = "builtin:check"
[agents.check-judge]
prompt = "builtin:check-judge"
[hooks.fmt]
run = "ruff format ."
"""
START = '  { id = "start", start = true },\n'
END = '  { id = "end", end = true },\n'


def flow(nodes: str, edges: str, extra: str = "") -> str:
    return BASE + f"[flows.f]\n{extra}nodes = [\n{nodes}]\nedges = [\n{edges}]\n"


def errors(text: str) -> list[str]:
    return cfg.validate(tomllib.loads(text))


def test_a_minimal_flow_is_valid():
    text = flow(START + '  { id = "w", agent = "writer", gate = true },\n' + END,
                '  { from = "start", to = "w" },\n  { from = "w", to = "end" },\n')
    assert errors(text) == []


def test_slack_connection_accepts_multiple_channels():
    edges = '  { from = "start", to = "s" },\n  { from = "s", to = "end" },\n'
    node = '  { id = "s", connect = "slack", access = "read", read = ["channel"], channels = ["#one", "#two"] },\n'
    assert errors(flow(START + node + END, edges)) == []
    assert any("channels" in e for e in errors(flow(START + node.replace('["#one", "#two"]', '[""]') + END, edges)))


def test_the_whole_build_graph_is_valid():
    nodes = START + (
        '  { id = "plan", agent = "draft", model = "b" },\n'
        '  { id = "big", if = "group == C" },\n'
        '  { id = "crit", agent = "critique", model = ["a", "c"], jobs = ["critique", ""], merge = "all", solo = "skip" },\n'
        '  { id = "ok", approve = true },\n'
        '  { id = "w", agent = "writer", model = "a", gate = true, after = ["fmt"], loop = 3 },\n'
        '  { id = "rev", agent = "check", model = ["b", "b", "c"], jobs = ["break", "", ""], min_ok = 2, '
        'merge = "judge", judge = "check-judge", judge_model = "b", loop = 3 },\n') + END
    edges = ('  { from = "start", to = "plan" },\n  { from = "plan", to = "big" },\n'
             '  { from = "big", to = "crit", when = "yes" },\n  { from = "big", to = "ok", when = "no" },\n'
             '  { from = "crit", to = "ok" },\n  { from = "ok", to = "w" },\n  { from = "w", to = "rev" },\n'
             '  { from = "rev", to = "end" },\n')
    assert errors(flow(nodes, edges, 'council = true\non_end = "fmt"\non_wait = { hook = "fmt", remind_every = 15 }\n')) == []


def test_the_fix_flow_kinds_are_valid():
    nodes = START + (
        '  { id = "g", check = true, evidence = true },\n'
        '  { id = "inv", agent = "check", model = ["a", "b"], judge = "check-judge", judge_model = "a" },\n'
        '  { id = "ok", approve = true },\n'
        '  { id = "t", agent = "writer", red = true },\n'
        '  { id = "w", agent = "writer", keep_test = true, gate = true, loop = 3 },\n'
        '  { id = "ask", agent = "draft", interview = 2 },\n') + END
    edges = ('  { from = "start", to = "g" },\n  { from = "g", to = "inv" },\n  { from = "inv", to = "ok" },\n'
             '  { from = "ok", to = "t" },\n  { from = "t", to = "w" },\n  { from = "w", to = "ask" },\n'
             '  { from = "ask", to = "end" },\n')
    assert errors(flow(nodes, edges)) == []


LINE = '  { from = "start", to = "w" },\n  { from = "w", to = "end" },\n'
W = '  { id = "w", agent = "writer" },\n'


@pytest.mark.parametrize("nodes, edges, error", [
    (START + W, '  { from = "start", to = "w" },\n', "the flow needs at least one End node"),
    (W + END, '  { from = "w", to = "end" },\n', "the flow needs exactly one Start node; found none"),
    (START + '  { id = "s2", start = true },\n' + W + END, LINE + '  { from = "s2", to = "w" },\n',
     "the flow needs exactly one Start node; found start, s2"),
    (START + W + END + '  { id = "lost", agent = "writer" },\n', LINE, "not connected: lost"),
    (START + W + END + '  { id = "x", agent = "writer" },\n  { id = "y", agent = "writer" },\n',
     LINE + '  { from = "x", to = "y" },\n  { from = "y", to = "x" },\n', "not reachable from Start"),
    (START + W + END, LINE + '  { from = "w", to = "end" },\n', "two arrows between the same two nodes"),
    (START + W + END, LINE + '  { from = "end", to = "w" },\n', "the End node has no outgoing edge"),
    (START + W + END, LINE + '  { from = "w", to = "nowhere" },\n', "a node does not exist"),
    (START + W + END, '  { from = "w", to = "end" },\n  { from = "w", to = "start" },\n  { from = "start", to = "w" },\n',
     "the Start node has no incoming edge"),
    (START + W + END, '  { from = "w", to = "end" },\n', "the Start node needs at least one outgoing edge"),
    (START + '  { id = "w", agent = "writer" },\n  { id = "w", agent = "writer" },\n' + END, LINE, "the id is used twice"),
    (START + '  { id = "w w", agent = "writer" },\n' + END, LINE, "a node id is letters, digits"),
    (START + '  { id = "w" },\n' + END, LINE, "set exactly one of start, agent, if, route, ask, approve, check, connect, end"),
    (START + '  { id = "w", agent = "writer", end = true },\n' + END, LINE, "set exactly one of"),
    (START + '  { id = "w", agent = "ghost" },\n' + END, LINE, "no agent 'ghost'"),
    (START + '  { id = "w", agent = "writer", shape = "x" },\n' + END, LINE, "unknown key 'shape'"),
    (START + '  { id = "w", agent = "writer", x = "1" },\n' + END, LINE, "x must be a whole number"),
    (START + '  { id = "w", agent = "writer", gate = "yes" },\n' + END, LINE, "gate must be true or false"),
    (START + '  { id = "w", agent = "writer", loop = 0 },\n' + END, LINE, "loop must be a whole number from 1 to 100"),
    (START + '  { id = "w", agent = "writer", after = ["nope"] },\n' + END, LINE, "no hook 'nope'"),
    (START + '  { id = "w", agent = "writer", after = ["fmt", "fmt"] },\n' + END, LINE, "a hook is listed twice"),
    (START + '  { id = "w", agent = "writer", model = "c" },\n' + END, LINE,
     "a Read and write agent needs a claude or codex model; 'c' cannot write"),
    (START + '  { id = "w", agent = "writer", model = ["a", "b"] },\n' + END, LINE, "cannot be a council"),
    (START + '  { id = "w", agent = "writer", model = "zz" },\n' + END, LINE, "unknown model 'zz'"),
    (START + '  { id = "w", agent = "check", model = "winner" },\n' + END, LINE, "only for a Read and write agent"),
    (START + '  { id = "w", agent = "check", min_ok = 1 },\n' + END, LINE, ""),
    (START + '  { id = "w", agent = "check", model = "a", merge = "all" },\n' + END, LINE,
     "'merge' is only for a council"),
    (START + '  { id = "w", agent = "check", model = ["a"] },\n' + END, LINE, "a council 'model' is a list of 2 to 8"),
    (START + '  { id = "w", agent = "check", model = ["a", "b"], jobs = ["break"] },\n' + END, LINE,
     "'jobs' is a list of text, one per member (2)"),
    (START + '  { id = "w", agent = "check", model = ["a", "b"], jobs = ["break", "ghost"], merge = "all" },\n' + END,
     LINE, "unknown job 'ghost'"),
    (START + '  { id = "w", agent = "check", model = ["a", "b"], min_ok = 3, merge = "all" },\n' + END, LINE,
     "min_ok is a whole number from 1 to 2"),
    (START + '  { id = "w", agent = "check", model = ["a", "b"], merge = "best" },\n' + END, LINE, "merge is one of"),
    (START + '  { id = "w", agent = "check", model = ["a", "b"] },\n' + END, LINE,
     "merge = \"judge\" needs 'judge': an agent"),
    (START + '  { id = "w", agent = "check", model = ["a", "b"], judge = "ghost", judge_model = "a" },\n' + END, LINE,
     "no judge agent 'ghost'"),
    (START + '  { id = "w", agent = "check", model = ["a", "b"], judge = "check-judge", judge_model = "zz" },\n' + END,
     LINE, "unknown judge model 'zz'"),
    (START + '  { id = "w", agent = "check", model = ["a", "b"], merge = "vote", judge = "check-judge" },\n' + END, LINE,
     "'judge' is only for merge = \"judge\""),
    (START + '  { id = "w", agent = "writer", solo = "yes" },\n' + END, LINE, "solo is \"skip\""),
    (START + '  { id = "w", agent = "check", interview = 11 },\n' + END, LINE, "interview is the number of question rounds"),
    (START + '  { id = "w", agent = "check", red = true },\n' + END, LINE, "'red' is only for a node of a Read and write agent"),
    (START + '  { id = "w", approve = true, gate = true },\n' + END, LINE, "'gate' is only for an agent node"),
    (START + '  { id = "w", approve = true, evidence = true },\n' + END, LINE, "'evidence' is only for a check node"),
    (START + '  { id = "w", approve = false },\n' + END, LINE, "approve must be true"),
    (START + '  { id = "w", check = true, outcome = "done" },\n' + END, LINE, "'outcome' is only for an End node"),
    (START + '  { id = "w", agent = "writer", on = "trello" },\n' + END, LINE, "'on' is only for the Start node"),
    (START + W + '  { id = "end2", end = true, outcome = "bad" },\n' + END, LINE + '  { from = "w", to = "end2" },\n',
     "outcome is one of"),
])
def test_flow_checks(nodes, edges, error):
    found = errors(flow(nodes, edges))
    if error:
        assert any(error in e for e in found), found
    else:
        assert found == [], found


def test_if_nodes_need_one_yes_and_one_no_and_a_known_test():
    nodes = START + '  { id = "i", if = "group == C" },\n' + W + END
    edges = '  { from = "start", to = "i" },\n  { from = "i", to = "w", when = "yes" },\n  { from = "w", to = "end" },\n'
    assert any("exactly one yes arrow and exactly one no arrow" in e for e in errors(flow(nodes, edges)))
    edges += '  { from = "i", to = "end", when = "no" },\n'
    assert errors(flow(nodes, edges)) == []
    edges = edges.replace('when = "no"', 'when = "maybe"')
    assert any('when is "yes" or "no"' in e for e in errors(flow(nodes, edges)))
    for test, error in [("group C", "the condition is '<test> <op> <value>'"), ("mood == C", "is not a known test"),
                        ("group > C", "the op is one of ['==', '!=']"), ("group == X", "the value is one of ['NC', 'C']"),
                        ("diff_lines > many", "the value is a whole number"),
                        ("diff_lines != 3", "the op is one of ['>', '<', '==']")]:
        bad = flow(START + f'  {{ id = "i", if = "{test}" }},\n' + W + END, edges.replace('when = "maybe"', 'when = "no"'))
        assert any(error in e for e in errors(bad)), (test, errors(bad))
    assert errors(flow(START + '  { id = "i", if = "diff_lines > 800" },\n' + W + END,
                       edges.replace('when = "maybe"', 'when = "no"'))) == []


def ask(extra: str) -> str:
    return START + f'  {{ id = "q", ask = "Post it?"{extra} }},\n' + END


def test_ask_nodes():
    radio = ask(', answer = "radio", options = ["yes", "no"], default = "no"')
    edges = ('  { from = "start", to = "q" },\n  { from = "q", to = "end", when = "yes" },\n'
             '  { from = "q", to = "end2", when = "no" },\n')
    nodes = radio + '  { id = "end2", end = true },\n'
    assert errors(flow(nodes, edges)) == []
    assert any("needs exactly one arrow with when" in e for e in errors(flow(nodes, edges.replace(
        'to = "end2", when = "no"', 'to = "end", when = "yes"'))))
    one = '  { from = "start", to = "q" },\n  { from = "q", to = "end" },\n'
    for extra, error in [(', answer = "text"', ""), (', answer = "text", options = ["a"]', "a Free answer (text) has no 'options'"),
                         (', answer = "text", default = " "', "default of a Free answer"),
                         (', answer = "check", options = ["a", "b"], default = ["a"]', ""),
                         (', answer = "check", options = ["a"], default = ["a", "a"]', "each at most once"),
                         (', answer = "check", options = ["a"], default = ["z"]', "each at most once"),
                         (', answer = "check", options = []', "needs at least 1 option"),
                         (', answer = "radio", options = ["a"]', "needs at least 2 options"),
                         (', answer = "radio", options = ["a", "A"]', "used twice"),
                         (', answer = "radio", options = ["a", " "]', "an option is empty"),
                         (', answer = "radio", options = ["a", "' + "x" * 41 + '"]', "at most 40 characters"),
                         (', answer = "radio", options = ["a", "b"], default = "z"', "default is one of the options"),
                         (', answer = "pick"', "answer is one of"), (', options = ["a"]', "answer is one of")]:
        found = errors(flow(ask(extra), one))
        if error:
            assert any(error in e for e in found), (extra, found)
        elif "radio" not in extra:
            assert found == [], (extra, found)
    assert any("exactly one arrow out; found 2" in e for e in errors(flow(
        ask(', answer = "text"') + '  { id = "end2", end = true },\n', one + '  { from = "q", to = "end2" },\n')))
    assert any("only for a Pick one (radio) Ask node" in e for e in errors(flow(
        ask(', answer = "text"'), one.replace('to = "end" }', 'to = "end", when = "x" }'))))
    assert any("'when' is only for an edge from an if node" in e for e in errors(flow(
        START + W + END, LINE.replace('to = "end" }', 'to = "end", when = "x" }'))))
    assert any("answer" in e and "only for an Ask node" in e for e in errors(flow(
        START + '  { id = "w", agent = "writer", answer = "text" },\n' + END, LINE)))


def test_a_loop_of_ask_options_is_refused():
    """An Ask whose option leads back to an earlier node is a cycle; a repeat is the `loop` key of a node."""
    nodes = START + '  { id = "w", agent = "writer" },\n  { id = "q", ask = "Again?", answer = "radio", options = ["again", "stop"] },\n' + END
    edges = ('  { from = "start", to = "w" },\n  { from = "w", to = "q" },\n  { from = "q", to = "w", when = "again" },\n'
             '  { from = "q", to = "end", when = "stop" },\n')
    found = errors(flow(nodes, edges))
    assert found == ["flows.f: a cycle: w -> q -> w; a flow has no back arrows (a repeat is the `loop` key of a node)"]


def test_a_node_with_no_way_to_an_end_is_still_valid_but_an_unreachable_one_is_not():
    nodes = START + W + END + '  { id = "island", agent = "writer" },\n  { id = "island2", agent = "writer" },\n'
    edges = LINE + '  { from = "island", to = "island2" },\n'
    found = errors(flow(nodes, edges))
    assert any("not connected: island" in e for e in found) is True
    assert any("island2': not reachable from Start" in e for e in found)


@pytest.mark.parametrize("node, error", [
    ('{ id = "start", start = true, on = "trello", board = "Sprint", list = "Ready" }', ""),
    ('{ id = "start", start = true, on = "github", repo = "app", event = "label added", label = "mush" }', ""),
    ('{ id = "start", start = true, on = "github", repo = "app", event = "PR opened" }', ""),
    ('{ id = "start", start = true, on = "manual" }', ""),
    ('{ id = "start", start = true, on = "email" }', "on is one of"),
    ('{ id = "start", start = true, on = "trello", board = "Sprint" }', "'list' is required for the trello trigger"),
    ('{ id = "start", start = true, board = "Sprint" }', "'board' is not for the manual trigger"),
    ('{ id = "start", start = true, on = "github", repo = "app", event = "PR opened", label = "x" }',
     "'label' is only for the event"),
    ('{ id = "start", start = true, on = "github", repo = "app", event = "label added" }', "'label' is required"),
    ('{ id = "start", start = true, on = "github", repo = "app", event = "deleted" }', "event is one of"),
])
def test_start_triggers(node, error):
    text = flow(f"  {node},\n" + W + END, LINE)
    found = errors(text)
    assert (any(error in e for e in found) if error else found == []), found


@pytest.mark.parametrize("node, error", [
    ('{ id = "c", connect = "trello", access = "write", read = ["card"], write = ["card"], target = "sprint" }', ""),
    ('{ id = "c", connect = "docker", access = "write", write = ["run gate"] }', ""),
    ('{ id = "c", connect = "fax", access = "read", read = ["x"] }', "no connection 'fax'"),
    ('{ id = "c", connect = "trello", access = "rw", read = ["card"] }', 'access is "read" or "write"'),
    ('{ id = "c", connect = "trello", access = "read", read = ["card"], write = ["card"] }', "write items need access"),
    ('{ id = "c", connect = "trello", access = "read", read = ["wing"] }', "'wing' is not in the read list of trello"),
    ('{ id = "c", connect = "trello", access = "read" }', "tick at least one read or write item"),
    ('{ id = "c", connect = "trello", access = "read", read = ["card"], target = " " }', "target is text"),
])
def test_connect_nodes(node, error):
    text = flow(START + f"  {node},\n" + END, '  { from = "start", to = "c" },\n  { from = "c", to = "end" },\n')
    found = errors(text)
    assert (any(error in e for e in found) if error else found == []), found


@pytest.mark.parametrize("extra, error", [
    ('on_wait = "ping"\n', "on_wait: no hook 'ping'"), ('on_wait = { hook = "fmt", remind_every = 0 }\n', "remind_every"),
    ('on_wait = { hook = "fmt", every = 3 }\n', "unknown key 'every'"), ('on_wait = 3\n', "on_wait is a hook name"),
    ('on_end = "nope"\n', "on_end: no hook 'nope'"), ('on_end = 5\n', "on_end is the name of a hook"),
    ('on_wait = { remind_every = 5 }\n', "hook is the name of a hook"), ('flavour = "x"\n', "unknown key 'flavour'"),
])
def test_flow_hooks(extra, error):
    found = errors(flow(START + W + END, LINE, extra))
    assert any(error in e for e in found), found


def test_nodes_and_edges_must_be_lists_of_tables():
    assert any("nodes must be a list of tables" in e for e in errors(BASE + '[flows.f]\nnodes = ["a"]\n'))
    assert any("edges must be a list of tables" in e for e in errors(BASE + '[flows.f]\nnodes = []\nedges = ["a"]\n'))
    assert any("edge: unknown key 'colour'" in e for e in errors(flow(START + W + END, LINE.replace(
        'to = "w" }', 'to = "w", colour = "red" }'))))


def test_a_graph_flow_is_loaded_from_the_config(tmp_path):
    from helpers import write_config
    from mush import workspace as ws
    from mush.flows import engine

    nodes = START + W + END
    write_config(tmp_path, agents={"writer": "winner"}, extra=f"[flows.build]\nnodes = [\n{nodes}]\nedges = [\n{LINE}]\n")
    (tmp_path / ".gitignore").write_text(".mush/\n", encoding="utf-8")
    ws.git(tmp_path, "init", "--quiet")
    space = ws.load(tmp_path)
    assert engine.load_graph(space, "build")["nodes"][1]["id"] == "w"


def one_node(node: str) -> str:
    return flow(START + node + END, '  { from = "start", to = "w" },\n  { from = "w", to = "end" },\n')


@pytest.mark.parametrize("node, error", [
    ('{ id = "w", agent = "check", model = ["a", "b"], jobs = ["review#break", "task"], merge = "all" }', None),
    ('{ id = "w", agent = "check", model = "a", jobs = ["recheck"] }', None),
    ('{ id = "w", agent = "check", model = "a", jobs = ["break", "task"] }', "with one model, 'jobs' is a list of one job"),
    ('{ id = "w", agent = "check", model = ["a", "b"], jobs = ["plan#critique", ""], merge = "all" }',
     "unknown job 'plan#critique' (jobs of the skills of this step: review#blast, review#break, review#gates, "
     "review#pr, review#recheck, review#reuse, review#security, review#task, review#ui)"),
    ('{ id = "w", agent = "check", skills = ["plan"], model = ["a", "b"], jobs = ["plan#critique", '
     '"break"], merge = "all" }', None),   # the step's own skills add their jobs
    ('{ id = "w", agent = "agent", type = "review", model = ["a", "b"], jobs = ["break", "task"], merge = "all" }', None),
])
def test_step_jobs_are_resolved_against_the_skills_of_the_step(node, error):
    found = errors(one_node(f"  {node},\n"))
    assert (found == []) if error is None else any(error in e for e in found), found


def test_a_short_job_in_two_skills_must_name_its_skill(tmp_path, monkeypatch):
    for name in ("one", "two"):
        (tmp_path / "skills" / name / "jobs").mkdir(parents=True)
        (tmp_path / "skills" / name / "SKILL.md").write_text(f"---\nname: {name}\ndescription: x\n---\n", encoding="utf-8")
        (tmp_path / "skills" / name / "jobs" / "go.md").write_text("---\nwhen: w\n---\n\nGo.\n", encoding="utf-8")
    monkeypatch.setenv("MUSH_GLOBAL_SKILLS", str(tmp_path / "skills"))
    text = one_node('  { id = "w", agent = "agent", skills = ["global:one", "global:two"], model = ["a", "b"], '
                    'jobs = ["go", "global:two#go"], merge = "all" },\n')
    found = [str(p) for p in cfg.problems(tomllib.loads(text), tmp_path)]
    assert any("job 'go' is in more than one skill; name one of global:one#go, global:two#go" in e for e in found), found


def test_the_jobs_of_a_project_skill_are_checked_with_the_folder_of_the_file(tmp_path):
    (tmp_path / "skills" / "mine" / "jobs").mkdir(parents=True)
    (tmp_path / "skills" / "mine" / "SKILL.md").write_text("---\nname: mine\ndescription: x\n---\n", encoding="utf-8")
    (tmp_path / "skills" / "mine" / "jobs" / "go.md").write_text("---\nwhen: w\n---\n\nGo.\n", encoding="utf-8")
    text = '[skills]\nuse = ["project:mine"]\n' + one_node(
        '  { id = "w", agent = "agent", skills = ["project:mine"], model = ["a", "b"], jobs = ["go", "stop"], '
        'merge = "all" },\n')
    assert errors(text) == []   # validate reads no project file
    found = [str(p) for p in cfg.problems(tomllib.loads(text), tmp_path)]
    assert found == ["flows.f: node 'w': unknown job 'stop' (jobs of the skills of this step: project:mine#go)"], found
