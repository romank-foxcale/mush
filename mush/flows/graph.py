"""A flow as a graph of nodes and edges: the checks (pure; no disk, no model call).

`flow_problems` returns `(message, field)` pairs for one `[flows.<name>]` table that has `nodes`. `mush.config`
turns them into problems with the flow's name. The rules are in SPEC (Flows): one Start, at least one End, every
node reachable, an If with one yes and one no arrow, an Ask with one arrow per option, a Route with one per path, a join that waits for the
branches that run.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from collections.abc import Callable
from typing import Any

from mush.flows.conditions import (CONNECTIONS, ELSE, LABEL_ADDED, PICKS, ROUTE_TESTS, TRIGGER_KEYS, TRIGGERS,
                                   condition_problem, route_problem)

NAME = re.compile(r"[A-Za-z0-9_-]+")
NODE_KINDS = ("start", "agent", "if", "route", "ask", "approve", "check", "connect", "end")
NODE_ORDER = ("id", "start", "on", "match", "board", "list", "repo", "event", "label", "agent", "type", "judges", "task", "inputs", "skills", "memory", "role", "tools", "style", "model", "jobs", "min_ok",
              "merge", "judge", "judge_model", "solo", "interview", "red", "keep_test", "approve", "check", "repos", "evidence", "expect",
              "connect", "access", "read", "write", "target", "channels", "since", "if", "route", "pick", "ask", "answer", "options", "default", "end",
              "outcome", "after", "gate", "loop", "free", "turns", "x", "y")
EDGE_ORDER = ("from", "to", "when")
FLOW_KEYS = ("council", "solo_model", "comments", "on_wait", "on_end", "nodes", "edges")
GRAPH_KEYS = ("on_wait", "on_end", "nodes", "edges")
ASK_ANSWERS = ("radio", "check", "text")
ASK_MIN = {"radio": 2, "check": 1}
OPTION_MAX = 40
COUNCIL_KEYS = ("jobs", "min_ok", "merge", "judge", "judge_model")
MERGES = ("judge", "all", "vote")
MEMBERS = (2, 8)
OUTCOMES = ("done", "failed", "person")
ACCESS = ("read", "write")
ON_WAIT_KEYS = ("hook", "remind_every")
REMIND_RANGE = (1, 1440)
INTERVIEW_RANGE = (1, 10)  # rounds of the planner's interview (plan#interview)
WINNER = "winner"  # the model of a write agent: the council winner, else the least-used writer

Problems = list[tuple[str, str | None]]


SOLO_SKIP = "solo: the flow runs with one model"


def skip(reason: str) -> dict:
    """The result of a skipped step (S9): every skip says why."""
    return {"skipped": True, "reason": reason}


def kind(node: dict) -> str:
    return next(k for k in NODE_KINDS if k in node)


@dataclass
class Upstream:
    results: dict[str, dict]
    latest: Callable


class Graph:
    """An already validated DAG. An edge is live, dead, or unresolved (None)."""

    def __init__(self, flow: dict):
        self.flow = flow
        self.nodes = {n['id']: n for n in flow['nodes']}
        self.edges = flow.get('edges', [])
        self.incoming = {nid: [e for e in self.edges if e['to'] == nid] for nid in self.nodes}
        self.outgoing = {nid: [e for e in self.edges if e['from'] == nid] for nid in self.nodes}

    def edge(self, edge: dict, states: dict) -> bool | None:
        state = states.get(edge['from'], {})
        if state.get('status') == 'skipped':
            return False
        if state.get('status') != 'done':
            return None
        if 'when' not in edge:
            return True
        branch = state['result'].get('branch')   # a Route node takes a list of paths
        return edge['when'] in branch if isinstance(branch, list) else edge['when'] == branch

    def ready(self, states: dict, running: set[str]) -> tuple[list[str], list[str]]:
        ready, dead = [], []
        for nid in self.nodes:
            if nid in running or states.get(nid, {}).get('status') in ('done', 'skipped'):
                continue
            edges = [self.edge(e, states) for e in self.incoming[nid]]
            if any(e is None for e in edges):
                continue
            (ready if not edges or any(edges) else dead).append(nid)
        return ready, dead

    def dead_reason(self, nid: str, states: dict) -> str:
        """Why a dead node is skipped: the branch that a step before it took, or the skip of the step before it."""
        for e in self.incoming[nid]:
            state = states.get(e['from'], {})
            if state.get('status') == 'done' and 'when' in e:
                branch = state['result'].get('branch')
                took = "', '".join(branch) if isinstance(branch, list) else branch
                return f"the {kind(self.nodes[e['from']])} step '{e['from']}' took '{took}'"
        for e in self.incoming[nid]:
            reason = (states.get(e['from'], {}).get('result') or {}).get('reason')
            if reason:
                return reason
        return f"no arrow into it was taken (from {', '.join(e['from'] for e in self.incoming[nid])})"

    def descendants(self, nid: str) -> set[str]:
        found, todo = {nid}, [nid]
        while todo:
            for e in self.outgoing[todo.pop()]:
                if e['to'] not in found:
                    found.add(e['to'])
                    todo.append(e['to'])
        return found

    def ancestors(self, nid: str) -> set[str]:
        found, todo = set(), [nid]
        while todo:
            for e in self.incoming[todo.pop()]:
                if e['from'] not in found:
                    found.add(e['from'])
                    todo.append(e['from'])
        return found

    def upstream_distances(self, nid: str) -> dict[str, int]:
        """Shortest edge distance to each upstream node, for review fixes."""
        distances, todo = {}, [(nid, 0)]
        for current, distance in todo:
            for edge in self.incoming[current]:
                source = edge['from']
                if source not in distances:
                    distances[source] = distance + 1
                    todo.append((source, distance + 1))
        return distances


def node_tools(n: dict[str, Any], agents: dict[str, Any]) -> str | None:
    """The tools of an agent node: its own `tools`, else those of its agent (the preset)."""
    if n.get("tools") in ACCESS:
        return n["tools"]
    agent = agents.get(n.get("agent")) if isinstance(n.get("agent"), str) else None
    return agent.get("tools") if isinstance(agent, dict) else None


def _whole(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def job_problems(n: dict[str, Any], agents: dict[str, Any], root: Any = None) -> list[str] | None:
    """The `jobs` of an agent node, each resolved against the skills of the step (SPEC: Skills): an unknown job
    lists the valid ones. None when the step has a project or global skill and `root` (the folder of mush.toml) is
    not known: `validate` reads no such file, so `mush.config.disk_problems` checks it."""
    given = n.get("jobs")
    if not isinstance(given, list) or not all(isinstance(j, str) for j in given) or not any(given):
        return []
    from mush.agents import skills
    from mush.config import old_skill
    from mush.flows import prompts
    names = prompts.step_skills(n, agents, root)
    if root is None and any(":" in s for s in names):
        return None
    out = []
    for j in given:
        if j and old_skill(j):
            out.append(str(old_skill(j)))
        elif j:
            try:
                skills.find_job(j, names, root)
            except ValueError as error:
                out.append(str(error))
    return out


def flow_problems(flow: dict[str, Any], agents: dict[str, Any], models: dict[str, Any] | None = None,
                  hooks: dict[str, Any] | None = None, writing: set[str] | None = None, root: Any = None) -> Problems:
    """`root` is the folder of mush.toml: with it, the jobs of a step with a project or global skill are checked too."""
    writing = {"claude", "codex"} if writing is None else writing
    out: Problems = []

    def bad(message: str, field: str | None = None) -> None:
        out.append((message, field))

    hook_names = hooks if isinstance(hooks, dict) else {}
    _flow_hooks(flow, hook_names, bad)
    nodes, edges = flow.get("nodes"), flow.get("edges", [])
    if not isinstance(nodes, list) or not all(isinstance(n, dict) for n in nodes):
        return out + [("nodes must be a list of tables", "nodes")]
    if not isinstance(edges, list) or not all(isinstance(e, dict) for e in edges):
        return out + [("edges must be a list of tables", "edges")]
    ids: set[str] = set()
    kinds: dict[str, str] = {}
    asks: dict[str, tuple[str, list[Any]]] = {}
    routes: dict[str, list[str]] = {}
    for n in nodes:
        nid = n.get("id")
        label = f"node '{nid}'"
        if not isinstance(nid, str) or not NAME.fullmatch(nid):
            bad("a node id is letters, digits, '-' and '_'")
            continue
        if nid in ids:
            bad(f"{label}: the id is used twice")
        ids.add(nid)
        for key in sorted(set(n) - set(NODE_ORDER)):
            bad(f"{label}: unknown key '{key}'")
        if "free" in n and (n["free"] is not True or "agent" not in n or node_tools(n, agents or {}) != "write"):
            bad(f"{label}: free = true is only for a write agent node (tools = \"write\")")
        if "turns" in n and ("free" not in n or type(n["turns"]) is not int or not 1 <= n["turns"] <= 200):
            bad(f"{label}: turns is a whole number from 1 to 200, only with free = true")
        kind = [k for k in NODE_KINDS if k in n]
        if len(kind) != 1:
            bad(f"{label}: set exactly one of {', '.join(NODE_KINDS)}")
            continue
        kinds[nid] = kind[0]
        _node(n, kind[0], label, agents, models, hook_names, writing, bad)
        if kind[0] == "agent":
            for message in job_problems(n, agents, root) or []:
                bad(f"{label}: {message}")
        if kind[0] == "ask" and n.get("answer") in ASK_ANSWERS:
            asks[nid] = (n["answer"], n.get("options") if isinstance(n.get("options"), list) else [])
        if kind[0] == "route":
            routes[nid] = [*(p["name"] for p in _paths(n) if isinstance(p.get("name"), str)), ELSE]
    incoming: set[str] = set()
    outgoing: dict[str, list[str]] = {}
    whens: dict[str, list[Any]] = {}
    pairs: set[tuple[Any, ...]] = set()
    for e in edges:
        for key in sorted(set(e) - set(EDGE_ORDER)):
            bad(f"edge: unknown key '{key}'")
        a, b = e.get("from"), e.get("to")
        if a not in ids or b not in ids:
            bad(f"edge {a} -> {b}: a node does not exist")
            continue
        pair = (a, b, str(e.get("when"))) if a in routes else (a, b)   # two paths of a Route can lead to one node
        if pair in pairs:
            bad(f"edge {a} -> {b}: two arrows between the same two nodes")
        pairs.add(pair)
        if kinds.get(a) == "end":
            bad(f"edge {a} -> {b}: the End node has no outgoing edge")
        incoming.add(b)
        outgoing.setdefault(a, []).append(b)
        if "when" in e:
            if kinds.get(a) == "if":
                if e["when"] not in ("yes", "no"):
                    bad(f"edge {a} -> {b}: when is \"yes\" or \"no\"")
            elif a in routes:
                if e["when"] not in routes[a]:
                    bad(f"edge {a} -> {b}: when = {e['when']!r} is not a path of the Route node")
            elif a in asks and asks[a][0] == "radio":
                if e["when"] not in asks[a][1]:
                    bad(f"edge {a} -> {b}: when = {e['when']!r} is not an option of the Ask node")
            elif a in asks:
                bad(f"edge {a} -> {b}: 'when' is only for a Pick one (radio) Ask node")
            else:
                bad(f"edge {a} -> {b}: 'when' is only for an edge from an if node, a Route node or a Pick one Ask node")
        if kinds.get(a) == "if" or a in asks or a in routes:
            whens.setdefault(a, []).append(e.get("when"))
    for nid, kind in kinds.items():
        if kind == "if" and sorted(map(str, whens.get(nid, []))) != ["no", "yes"]:
            bad(f"node '{nid}': an if node needs exactly one yes arrow and exactly one no arrow")
    for nid, names in routes.items():
        given = whens.get(nid, [])
        if None in given:
            bad(f"node '{nid}': every arrow out of a Route node needs a 'when' (the name of a path, or \"{ELSE}\")")
        for name in dict.fromkeys(names):
            if given.count(name) != 1:
                bad(f"node '{nid}': the path '{name}' needs exactly one arrow with when = \"{name}\"; "
                    f"found {given.count(name)}")
    for nid, (answer, options) in asks.items():
        given = whens.get(nid, [])
        if answer == "radio":
            if None in given:
                bad(f"node '{nid}': every arrow out of a Pick one Ask node needs a 'when' (one of its options)")
            for opt in options:
                if isinstance(opt, str) and given.count(opt) != 1:
                    bad(f"node '{nid}': the option '{opt}' needs exactly one arrow with when = \"{opt}\"; "
                        f"found {given.count(opt)}")
        elif len(outgoing.get(nid, [])) != 1:
            what = "Check list" if answer == "check" else "Free answer"
            bad(f"node '{nid}': an Ask node with a {what} needs exactly one arrow out; found {len(outgoing.get(nid, []))}")
    starts = [nid for nid, kind in kinds.items() if kind == "start"]
    if len(starts) != 1:
        bad("the flow needs exactly one Start node; found " + (", ".join(starts) or "none"))
    if kinds and not any(kind == "end" for kind in kinds.values()):
        bad("the flow needs at least one End node")
    for nid in starts:
        if nid in incoming:
            bad(f"node '{nid}': the Start node has no incoming edge")
        if not outgoing.get(nid):
            bad(f"node '{nid}': the Start node needs at least one outgoing edge")
    for nid, kind in kinds.items():
        if kind != "start" and nid not in incoming:
            bad(f"not connected: {nid}")
    if len(starts) == 1:
        seen, todo = {starts[0]}, [starts[0]]
        while todo:
            for nxt in outgoing.get(todo.pop(), []):
                if nxt not in seen:
                    seen.add(nxt)
                    todo.append(nxt)
        for nid in kinds:
            if nid not in seen and nid in incoming:
                bad(f"node '{nid}': not reachable from Start")
    cycle = _cycle(outgoing)
    if cycle:
        bad("a cycle: " + " -> ".join(cycle) + "; a flow has no back arrows (a repeat is the `loop` key of a node)")
    else:
        _tasks(nodes, kinds, outgoing, bad)
    return out


def _tasks(nodes: list[dict[str, Any]], kinds: dict[str, str], outgoing: dict[str, list[str]], bad: Any) -> None:
    """The node keys of the task on the node: `type` (the contract), `task`, `inputs` and `skills`."""
    from mush.flows import inputs, prompts

    incoming: dict[str, list[str]] = {}
    for a, targets in outgoing.items():
        for b in targets:
            incoming.setdefault(b, []).append(a)
    from mush.flows.system import SYSTEM
    types = [*prompts.types(), *SYSTEM]   # the system types only in their own flows (note, ..., skill-check)
    for n in nodes:
        nid = n.get("id")
        if nid not in kinds:
            continue
        label = f"node '{nid}'"
        if kinds[nid] != "agent":
            for key in ("type", "judges", "task", "inputs", "skills", "memory", "role", "tools", "style"):
                if key in n:
                    bad(f"{label}: '{key}' is only for an agent node")
            continue
        if "type" in n and n["type"] not in types:
            bad(f"{label}: type is one of {', '.join(types)}")
        if "tools" in n and n["tools"] not in ACCESS:
            bad(f"{label}: tools is \"read\" or \"write\"")
        if "style" in n and n["style"] not in ("agents", "user"):
            bad(f"{label}: style is \"agents\" or \"user\"")
        if "role" in n and (not isinstance(n["role"], str) or not n["role"].strip() or "\n" in n["role"].strip()
                            or len(n["role"]) > 300):
            bad(f"{label}: role is one line of text (at most 300 characters): who this agent is")
        if "judges" in n and (n.get("type") != "judge" or n["judges"] not in prompts.JUDGES):
            bad(f"{label}: judges is for a node of type judge: one of {', '.join(prompts.JUDGES)}")
        if "skills" in n and (not isinstance(n["skills"], list) or not all(isinstance(s, str) and s for s in n["skills"])):
            bad(f"{label}: skills is a list of skill names, added to the skills of the agent")
        before, todo = set(), list(incoming.get(nid, []))
        while todo:
            up = todo.pop()
            if up not in before:
                before.add(up)
                todo += incoming.get(up, [])
        for problem in inputs.problems(n, before, label):
            bad(problem)
        from mush import memory
        for problem in memory.problems(n, label):
            bad(problem)


def _cycle(outgoing: dict[str, list[str]]) -> list[str]:
    """One directed cycle as a list of node ids that starts and ends at the same node, or []."""
    state: dict[str, int] = {}  # 1: on the path, 2: done
    path: list[str] = []

    def walk(node: str) -> list[str]:
        state[node] = 1
        path.append(node)
        for nxt in outgoing.get(node, []):
            if state.get(nxt) == 1:
                return [*path[path.index(nxt):], nxt]
            if nxt not in state:
                found = walk(nxt)
                if found:
                    return found
        path.pop()
        state[node] = 2
        return []

    for node in list(outgoing):
        if node not in state:
            found = walk(node)
            if found:
                return found
    return []


def _node(n: dict[str, Any], kind: str, label: str, agents: dict[str, Any], models: dict[str, Any] | None,
          hook_names: dict[str, Any], writing: set[str], bad: Any) -> None:
    if kind == "agent":
        if not isinstance(n["agent"], str) or n["agent"] not in agents:
            bad(f"{label}: no agent '{n['agent']}'")
        _agent_node(n, label, agents, models, writing, bad)
        if "after" in n:
            after = n["after"]
            if not isinstance(after, list) or not all(isinstance(h, str) for h in after):
                bad(f"{label}: after is a list of hook names")
            else:
                for h in after:
                    if h not in hook_names:
                        bad(f"{label}: no hook '{h}'")
                if len(set(after)) != len(after):
                    bad(f"{label}: a hook is listed twice in after")
    elif kind == "connect":
        _connect(n, bad, label)
    elif kind == "if":
        problem = condition_problem(n["if"]) if isinstance(n["if"], str) else "the condition must be text"
        if problem:
            bad(f"{label}: {problem}")
    elif kind == "route":
        _route(n, bad, label)
    elif kind == "ask":
        _ask(n, bad, label)
    elif kind in ("end", "start", "approve", "check") and n[kind] is not True:
        bad(f"{label}: {kind} must be true")
    if kind == "start":
        _trigger(n, bad, label)
    else:
        for key in ("on", "match", *TRIGGER_KEYS):
            if key in n:
                bad(f"{label}: '{key}' is only for the Start node")
    if kind == "end":
        if "outcome" in n and n["outcome"] not in OUTCOMES:
            bad(f"{label}: outcome is one of {list(OUTCOMES)}")
    elif "outcome" in n:
        bad(f"{label}: 'outcome' is only for an End node")
    if kind != "ask":
        for key in ("answer", "options", "default"):
            if key in n:
                bad(f"{label}: '{key}' is only for an Ask node")
    if kind != "connect":
        for key in ("access", "read", "write", "target"):
            if key in n:
                bad(f"{label}: '{key}' is only for a connect node")
    if kind != "agent":
        for key in ("model", "after", "gate", "loop", "solo", "interview", "red", "keep_test", *COUNCIL_KEYS):
            if key in n:
                bad(f"{label}: '{key}' is only for an agent node")
    if kind != "route" and "pick" in n:
        bad(f"{label}: 'pick' is only for a Route node")
    if "repos" in n:
        if kind != "check":
            bad(f"{label}: 'repos' is only for a check node")
        elif not isinstance(n["repos"], list) or not n["repos"] or not all(isinstance(r, str) and r for r in n["repos"]):
            bad(f"{label}: repos is a list of repo names; without it, the gate checks the repos that changed")
    if kind != "check" and "evidence" in n:
        bad(f"{label}: 'evidence' is only for a check node")
    if "expect" in n and (kind != "check" or n["expect"] not in ("passed", "failed")):
        bad(f"{label}: expect is 'passed' or 'failed' on a check node")
    if n.get("evidence") and "expect" in n:
        bad(f"{label}: evidence cannot be combined with expect")
    if "evidence" in n and not isinstance(n["evidence"], bool):
        bad(f"{label}: evidence must be true or false")
    for key in ("gate", "red", "keep_test"):
        if key in n and not isinstance(n[key], bool):
            bad(f"{label}: {key} must be true or false")
    if "loop" in n and (not _whole(n["loop"]) or not 1 <= n["loop"] <= 100):
        bad(f"{label}: loop must be a whole number from 1 to 100")
    if "interview" in n:
        low, high = INTERVIEW_RANGE
        if not _whole(n["interview"]) or not low <= n["interview"] <= high:
            bad(f"{label}: interview is the number of question rounds, from {low} to {high}")
    if "solo" in n and n["solo"] != "skip":
        bad(f"{label}: solo is \"skip\" (the node is skipped in a solo run)")
    writes = node_tools(n, agents) == "write"
    for key in ("red", "keep_test"):
        if n.get(key) is True and not writes:
            bad(f"{label}: '{key}' is only for a node of a Read and write agent")
    for key in ("x", "y"):
        if key in n and not _whole(n[key]):
            bad(f"{label}: {key} must be a whole number")


def _flow_hooks(flow: dict[str, Any], names: dict[str, Any], bad: Any) -> None:
    """The flow-level hooks: `on_wait` (a hook name, or { hook, remind_every }) and `on_end` (a hook name)."""
    if "on_wait" in flow:
        value = flow["on_wait"]
        hook: Any = value
        if isinstance(value, dict):
            for key in sorted(set(value) - set(ON_WAIT_KEYS)):
                bad(f"on_wait: unknown key '{key}'", "on_wait")
            hook = value.get("hook")
            if "remind_every" in value:
                every, (low, high) = value["remind_every"], REMIND_RANGE
                if not _whole(every) or not low <= every <= high:
                    bad(f"on_wait: remind_every is a whole number of minutes from {low} to {high}", "on_wait")
        elif not isinstance(value, str):
            bad("on_wait is a hook name, or a table with hook and remind_every", "on_wait")
            hook = None
        if not isinstance(hook, str) or not hook:
            if isinstance(value, (str, dict)):
                bad("on_wait: hook is the name of a hook", "on_wait")
        elif hook not in names:
            bad(f"on_wait: no hook '{hook}'", "on_wait")
    if "on_end" in flow:
        value = flow["on_end"]
        if not isinstance(value, str) or not value:
            bad("on_end is the name of a hook", "on_end")
        elif value not in names:
            bad(f"on_end: no hook '{value}'", "on_end")


def _paths(n: dict[str, Any]) -> list[dict[str, Any]]:
    value = n.get("route")
    return [p for p in value if isinstance(p, dict)] if isinstance(value, list) else []


def _route(n: dict[str, Any], bad: Any, label: str) -> None:
    value = n["route"]
    if not isinstance(value, list) or not value or not all(isinstance(p, dict) for p in value):
        bad(f"{label}: route is a list of paths, each {{ name = \"...\", if = \"...\" }}")
        return
    if "pick" in n and n["pick"] not in PICKS:
        bad(f"{label}: pick is \"all\" (every path that matches) or \"first\"")
    seen: set[str] = set()
    for path in value:
        for key in sorted(set(path) - {"name", "if"}):
            bad(f"{label}: a path has a name and an if; unknown key '{key}'")
        name, test = path.get("name"), path.get("if")
        if not isinstance(name, str) or not name.strip() or name != name.strip() or len(name) > OPTION_MAX or "\n" in name:
            bad(f"{label}: the name of a path is one line of text, at most {OPTION_MAX} characters")
            continue
        if name.lower() == ELSE:
            bad(f"{label}: \"{ELSE}\" is the path for no match; give this path another name")
        if name.lower() in seen:
            bad(f"{label}: the path '{name}' is used twice")
        seen.add(name.lower())
        problem = route_problem(test) if isinstance(test, str) else "the condition must be text"
        if problem:
            bad(f"{label}: path '{name}': {problem}")


def node_problems(n: dict[str, Any]) -> list[str]:
    """The problems of one Route node, for the editor."""
    out: list[str] = []
    _route(n, out.append, "this step")
    return out


def named(flow: dict[str, Any]) -> list[tuple[str, str, str]]:
    """(node id, "repos" or "areas", name): each repo and area that a Route or a Gate node of the flow names."""
    out = []
    for n in flow.get("nodes") if isinstance(flow.get("nodes"), list) else []:
        if not isinstance(n, dict):
            continue
        out += [(str(n.get("id")), "repos", r) for r in (n["repos"] if isinstance(n.get("repos"), list) else [])
                if isinstance(r, str)]
        for path in _paths(n):
            test, _, value = str(path.get("if", "")).strip().partition(" ")
            if "of" in ROUTE_TESTS.get(test, {}) and value.strip():
                out.append((str(n.get("id")), ROUTE_TESTS[test]["of"], value.strip()))
    return out


def _ask(n: dict[str, Any], bad: Any, label: str) -> None:
    if not isinstance(n["ask"], str) or not n["ask"].strip():
        bad(f"{label}: ask is the question and is required")
    answer = n.get("answer")
    if answer not in ASK_ANSWERS:
        bad(f"{label}: answer is one of {list(ASK_ANSWERS)}")
        return
    default = n.get("default")
    if answer == "text":
        if "options" in n:
            bad(f"{label}: a Free answer (text) has no 'options'")
        if default is not None and (not isinstance(default, str) or not default.strip()):
            bad(f"{label}: default of a Free answer is text, not empty")
        return
    options = n.get("options")
    if not isinstance(options, list) or not all(isinstance(o, str) for o in options):
        bad(f"{label}: 'options' is a list of text (at least {ASK_MIN[answer]})")
        return
    if len(options) < ASK_MIN[answer]:
        bad(f"{label}: a {'Pick one' if answer == 'radio' else 'Check list'} needs at least {ASK_MIN[answer]} "
            f"option" + ("s" if ASK_MIN[answer] > 1 else ""))
    seen: set[str] = set()
    for opt in options:
        if not opt.strip():
            bad(f"{label}: an option is empty")
        elif len(opt) > OPTION_MAX or "\n" in opt or "\r" in opt:
            bad(f"{label}: option '{opt[:20]}': at most {OPTION_MAX} characters, one line")
        if opt.strip().lower() in seen:
            bad(f"{label}: the option '{opt}' is used twice")
        seen.add(opt.strip().lower())
    if default is None:
        return
    if answer == "radio" and default not in options:
        bad(f"{label}: default is one of the options")
    if answer == "check" and (not isinstance(default, list) or not all(d in options for d in default)
                              or len(set(default)) != len(default)):
        bad(f"{label}: default is a list of options, each at most once")


def _agent_node(n: dict[str, Any], label: str, agents: dict[str, Any], models: dict[str, Any] | None,
                writing: set[str], bad: Any) -> None:
    """The model of an agent node (plan U5): none (the agent's own `model` or the built-in default), one name or
    "winner" (solo), or a list of 2..8 names (a council). A write agent needs a claude or codex model and cannot be a
    council."""
    model = n.get("model")
    if model == "auto":  # mush picks the model or the council (mush.pick): checked like a node with no model
        n, model = {k: v for k, v in n.items() if k != "model"}, None
    agent = agents.get(n.get("agent")) if isinstance(n.get("agent"), str) else None
    writes = node_tools(n, agents) == "write"
    if model is None or not isinstance(model, list):
        if isinstance(model, str) and model:
            for key in COUNCIL_KEYS:
                if key in n and key != "jobs":
                    bad(f"{label}: '{key}' is only for a council (model is a list, or not set)")
            jobs = n.get("jobs", [""])
            if not isinstance(jobs, list) or len(jobs) != 1 or not isinstance(jobs[0], str):
                bad(f"{label}: with one model, 'jobs' is a list of one job")
        elif model is not None:
            bad(f"{label}: 'model' is one name of [models.*], \"winner\" or a list of 2 to 8 names")
            return
        if model == WINNER:
            if not writes:
                bad(f"{label}: model = \"winner\" is only for a Read and write agent")
            return
        if isinstance(model, str) and models is not None:
            entry = models.get(model)
            if entry is None:
                bad(f"{label}: unknown model '{model}'")
                return
            cli = entry.get("cli") if isinstance(entry, dict) else None
            if writes and cli not in writing:
                bad(f"{label}: a Read and write agent needs a claude or codex model; '{model}' cannot write")
        if model is None:
            if writes and any(key in n for key in COUNCIL_KEYS):
                bad(f"{label}: a Read and write agent cannot be a council: only one writer changes files")
            _council_rest(n, label, agent, agents, models, None, bad)
        return
    low, high = MEMBERS
    if not all(isinstance(m, str) and m for m in model) or not low <= len(model) <= high:
        bad(f"{label}: a council 'model' is a list of {low} to {high} model names (the same name may repeat)")
        return
    if writes:
        bad(f"{label}: a Read and write agent cannot be a council: only one writer changes files")
    for m in model:
        if models is not None and m not in models:
            bad(f"{label}: unknown model '{m}'")
    _council_rest(n, label, agent, agents, models, len(model), bad)


def _council_rest(n: dict[str, Any], label: str, agent: Any, agents: dict[str, Any], models: dict[str, Any] | None,
                  members: int | None, bad: Any) -> None:
    """`jobs`, `min_ok`, `merge`, `judge`, `judge_model`. With no model list (members is None) the members come from
    the agent's pool: the count is not known here."""
    if "jobs" in n:
        given = n["jobs"]
        if not isinstance(given, list) or not all(isinstance(j, str) for j in given) or (
                members is not None and len(given) != members):
            bad(f"{label}: 'jobs' is a list of text" + (f", one per member ({members})" if members else "")
                + "; \"\" means no job")
    if "min_ok" in n:
        v = n["min_ok"]
        high = members if members is not None else 8
        if not _whole(v) or not 1 <= v <= high:
            bad(f"{label}: min_ok is a whole number from 1 to {high}")
    if members is None and not any(key in n for key in COUNCIL_KEYS):
        return
    merge = n.get("merge", "judge")
    if merge not in MERGES:
        bad(f"{label}: merge is one of {list(MERGES)}")
    elif merge != "judge":
        for key in ("judge", "judge_model"):
            if key in n:
                bad(f"{label}: '{key}' is only for merge = \"judge\"")
    else:
        if "judge" in n or members is not None:
            if not isinstance(n.get("judge"), str) or not n.get("judge"):
                bad(f"{label}: merge = \"judge\" needs 'judge': an agent")
            elif n["judge"] not in agents:
                bad(f"{label}: no judge agent '{n['judge']}'")
            if "judge_model" in n and (not isinstance(n["judge_model"], str) or not n["judge_model"]):
                bad(f"{label}: judge_model is one name of [models.*]")
            elif isinstance(n.get("judge_model"), str) and models is not None and n["judge_model"] not in models:
                bad(f"{label}: unknown judge model '{n['judge_model']}'")


def _trigger(n: dict[str, Any], bad: Any, label: str) -> None:
    on = n.get("on", "manual")
    if isinstance(on, list):  # events (mush.triggers): the flow runs when an event of a run matches
        from mush import triggers
        for problem in triggers.problems(n):
            bad(f"{label}: {problem}")
        for key in TRIGGER_KEYS:
            if key in n:
                bad(f"{label}: '{key}' is not for an event trigger")
        return
    if "match" in n:
        bad(f"{label}: 'match' is only for an event trigger (on is a list of events)")
    if not isinstance(on, str) or on not in TRIGGERS:
        bad(f"{label}: on is one of {list(TRIGGERS)}")
        return
    keys = TRIGGERS[on]["keys"]
    for key in TRIGGER_KEYS:
        if key in n and key not in keys:
            bad(f"{label}: '{key}' is not for the {on} trigger")
    for key in keys:
        if key == "label" and n.get("event") != LABEL_ADDED:
            if key in n:
                bad(f"{label}: 'label' is only for the event \"{LABEL_ADDED}\"")
            continue
        if key not in n or not isinstance(n[key], str) or not n[key].strip():
            bad(f"{label}: '{key}' is required for the {on} trigger (text)")
        elif key == "event" and n[key] not in TRIGGERS[on]["events"]:
            bad(f"{label}: event is one of {TRIGGERS[on]['events']}")


def _connect(n: dict[str, Any], bad: Any, label: str) -> None:
    service = CONNECTIONS.get(n["connect"]) if isinstance(n["connect"], str) else None
    if service is None:
        bad(f"{label}: no connection '{n['connect']}'; connections are {sorted(CONNECTIONS)}")
    access = n.get("access")
    if access not in ACCESS:
        bad(f"{label}: access is \"read\" or \"write\"")
    if "target" in n and (not isinstance(n["target"], str) or not n["target"].strip()):
        bad(f"{label}: target is text")
    if "since" in n and (n["since"] != "last run" or access != "read"):
        bad(f"{label}: since = \"last run\" is only for a read (only the items an earlier run did not see)")
    if "channels" in n:
        channels = n["channels"]
        if n["connect"] != "slack":
            bad(f"{label}: channels are only for Slack")
        if not isinstance(channels, list) or not channels or not all(isinstance(c, str) and c.strip() for c in channels):
            bad(f"{label}: channels must be a non-empty list of names")
    ticked = 0
    for key in ("read", "write"):
        items = n.get(key, [])
        if not isinstance(items, list) or not all(isinstance(i, str) for i in items):
            bad(f"{label}: {key} is a list of names")
            continue
        ticked += len(items)
        if key == "write" and items and access != "write":
            bad(f"{label}: write items need access = \"write\"")
        if service is not None:
            for item in items:
                if item not in service[key]:
                    bad(f"{label}: '{item}' is not in the {key} list of {n['connect']}: {service[key]}")
    if not ticked:
        bad(f"{label}: tick at least one read or write item")
