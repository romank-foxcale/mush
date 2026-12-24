"""Graph node handlers. A node's contract comes from its `type`, else from the front matter of its agent's prompt,
never from the agent's name."""

from collections import Counter
from copy import copy, deepcopy
import re

from mush import agents, triggers
from mush.config import BUILTIN_AGENTS, ROLE_AGENT, role_agent
from mush.flows import conditions, graph, inputs, prompts, scan
from mush.flows.engine import FlowError, Stop, risky


def reads_pr(flow):
    """A flow about a pull request: the run has one, or a node reads `pr`. Its reviews are PR reviews."""
    nodes = getattr(getattr(flow, 'graph', None), 'nodes', {}) or {}
    return bool(flow.data.get('pr')) or any(
        'pr' in [s for v in inputs.mapping(n).values() for s in (v if isinstance(v, list) else [v])]
        for n in nodes.values())


def holder(agents, name, role):
    """An agent of the earlier shape that holds this role (`agents.check` for a review), when the node names a
    built-in container: the file keeps its settings until it is migrated. None otherwise."""
    if name not in BUILTIN_AGENTS or not role:
        return None
    found = role_agent(agents, role)
    # the blank agent takes the role's settings: an agent of the earlier shape named by this role, or a container that
    # no earlier node of this run typed; never an old agent of another role (the writer for a test-first node)
    if found == name or found not in agents or agents[found].get(prompts.TYPED):
        return None
    own = {'write': 'writer', 'security': 'review'}.get(role, role)
    return found if found == own or not agents[found].get('prompt') else None


def bind(flow, node, name=None, model=None):
    name = name or node['agent']
    flow.config = deepcopy(flow.config)
    spec = deepcopy(flow.config.agents[name])
    if node.get('type'):  # the node's type is the contract: its prompt, its reply format and its handler
        role = prompts.type_role(node['type'], node.get('judges'), reads_pr(flow))
        legacy = holder(flow.config.agents, name, role)
        spec = deepcopy(flow.config.agents[legacy]) if legacy else spec
        if not legacy or 'prompt' not in spec:
            spec['prompt'], spec[prompts.TYPED] = f"builtin:{role}", 'prompt' not in flow.config.agents[name]
    for key in ('role', 'tools', 'style'):   # the node's own settings win over its agent (the preset)
        if node.get(key):
            spec[key] = node[key]
    flow.config.agents[name] = spec
    spec.pop(prompts.JOB, None)
    job = node.get(prompts.JOB) or (prompts.JUDGE_JOB.get(node.get('judges', 'proposals'))
                                    if node.get('type') == 'judge' else None)
    if job:   # what a judge judges picks its job (`prompts.role_jobs`)
        spec[prompts.JOB] = job
    added = list(node.get('skills') or [])
    if added:
        base = spec['skills'] if 'skills' in spec else prompts.front_skills(flow.config, name)
        spec['skills'] = list(dict.fromkeys([*base, *added]))
    role = prompts.agent_role(flow.config, name)
    if model is not None or 'model' in node:
        spec['model'] = model if model is not None else node['model']
    flow.config.agents[role_agent(flow.config.agents, role) if role else name] = spec
    flow.agent_name, flow.role = name, role
    if node.get('judge'):
        judge_name = node['judge']
        judge_role = prompts.agent_role(flow.config, judge_name) or prompts.JUDGE_OF.get(role)
        # only the built-in judge gives way to an agent of the earlier shape; any other named agent keeps its settings
        legacy = holder(flow.config.agents, judge_name, judge_role) if judge_name == ROLE_AGENT.get(judge_role) else None
        judge_spec = deepcopy(flow.config.agents[legacy or judge_name])
        if node.get('judge_model'):
            judge_spec['model'] = node['judge_model']
        flow.config.agents[role_agent(flow.config.agents, judge_role) if judge_role else judge_name] = judge_spec
        flow.judge_name = judge_name
    return role


def start(flow, node, upstream):
    if node.get('on', 'manual') != 'manual' and not flow.data.get('trigger'):
        raise Stop('failed', f"use mush poll {flow.data['flow']} for this trigger")
    event = flow.data.get('event')
    if isinstance(node.get('on'), list) and isinstance(event, dict):   # an event trigger: the event is the input
        from mush import triggers
        return {'trigger': event.get('event'), 'event': event, 'files': event.get('files', []),
                'text': (triggers.summary(event['event'], event) + "\n\n" + str(event.get('text') or '')).strip()}
    return {'trigger': node.get('on', 'manual')}


def tests(flow, diff):
    """The values of the If tests for this change."""
    group = flow.change_group(diff, floor=flow.group())
    return {'group': group, 'gate': flow.latest('gate_status', 'failed'),
              'review': flow.latest('review', 'findings'),
              'risky': 'yes' if any(risky(p) for p in scan.files(diff)) else 'no',
              'diff_files': len(scan.files(diff)),
              'diff_lines': sum(line[:1] in '+-' and not line.startswith(('+++', '---'))
                                for line in diff.splitlines() if line)}


def branch(flow, node, upstream):
    values = tests(flow, flow.latest('diff') or flow.data.get('diff', ''))
    return {'branch': 'yes' if conditions.evaluate(node['if'], values) else 'no'}


def route(flow, node, upstream):
    """Code decides: every path whose condition is true runs (or only the first), else the `else` path."""
    repos = flow.data.get('repos') or {}
    diff = flow.latest('diff') or flow.data.get('diff') or (agents.diff(flow.folder) if repos else '')
    facts = conditions.route_facts(scan.files(diff), triggers.prefixes(repos, flow.folder) if repos else {}, flow.team)
    paths = conditions.route_paths(node, facts, lambda: tests(flow, diff))
    flow.event(flow.label(node['id']), f"route: {', '.join(paths)}")
    return {'branch': paths}


def validate_answer(node, value):
    kind = node['answer']
    if kind == 'radio':
        if value not in node['options']:
            raise FlowError(f"node {node['id']}: answer must be one of {node['options']}")
    elif kind == 'check':
        if not isinstance(value, list):
            value = [part.strip() for part in value.split(',') if part.strip()]
        if any(v not in node['options'] for v in value) or len(set(value)) != len(value):
            raise FlowError(f"node {node['id']}: answer must list its options once each")
    elif not isinstance(value, str) or not value.strip():
        raise FlowError(f"node {node['id']}: answer must be non-empty text")
    return value


def apply_answers(flow):
    pending = flow.data.get('pending', {})
    supplied = {}
    asking = (flow.data.get('free') or {}).get('ask')   # a free agent waits for an answer: `--answer [node=]text`
    free_nodes = {nid for nid, n in flow.graph.nodes.items() if n.get('free')}
    for answer in flow.opts.answer:
        nid, sep, value = answer.partition('=')
        if asking and ((sep and nid in free_nodes) or (not sep and not pending)):
            continue   # the free node reads it (Flow.free_answer)
        if not sep:
            if len(pending) != 1:
                raise FlowError('name the node in --answer node=value when several Asks are waiting')
            nid, value = next(iter(pending)), answer
        if nid not in pending:
            raise FlowError(f"node '{nid}' is not a waiting Ask")
        supplied.setdefault(nid, []).append(value)
    checked = {}
    for nid, values in supplied.items():
        node = flow.graph.nodes.get(nid, {'id': nid, **pending[nid]})
        if node['answer'] != 'check' and len(values) != 1:
            raise FlowError(f"node '{nid}' takes one answer")
        value = [part.strip() for v in values for part in v.split(',') if part.strip()] if node['answer'] == 'check' else values[0]
        checked[nid] = validate_answer(node, value)
    flow.data.setdefault('answers', {}).update(checked)
    if checked:
        flow.run.save()


def ask(flow, node, upstream):
    nid = node['id']
    with flow.lock:
        flow.data.setdefault('pending', {})[nid] = {'question': node['ask'], 'answer': node['answer'],
                                                  'options': node.get('options', [])}
        value = flow.data.get('answers', {}).get(nid)
        flow.run.save()
    if value is None and flow.opts.yes:
        value = node.get('default')
    elif value is None and flow.rt.ask:
        with flow.question_lock:
            value = flow.prompt(flow.rt.ask, node['ask'] + (f"\nOptions: {', '.join(node['options'])}" if 'options' in node else ''))
    if value is None:
        raise Stop('waiting', f"node {nid}: {node['ask']}; resume with --answer {nid}=<value>")
    try:
        value = validate_answer(node, value)
    except FlowError as error:
        raise Stop('waiting', str(error)) from None
    with flow.lock:
        flow.data['pending'].pop(nid, None)
        flow.run.save()
    return {'answer': value, **({'branch': value} if node['answer'] == 'radio' else {})}


def approve(flow, node, upstream):
    with flow.question_lock:
        return flow.approve(node['id'], node)


def check(flow, node, upstream):
    return flow.gate(node['id'], node)


def end(flow, node, upstream):
    outcome = node.get('outcome', 'done')
    if outcome != 'done':
        raise Stop('failed' if outcome == 'failed' else 'waiting', f"node {node['id']}: outcome {outcome}")
    # finish runs once, after every live branch has completed, so stamps cannot precede a running writer.
    return {'outcome': outcome}


def requests(flow, role, prompt):
    names = flow.agents_for(role)
    jobs = flow.node.get('jobs')
    if jobs is None:
        return [(m, prompt, None) for m in names]
    if role == 'review':   # a PR review (plans/flows.md): each focus is its own fresh call, council or not
        diff = flow.latest('diff') or flow.data.get('diff') or ''
        if flow.change_group(diff) == 'NC':   # the security focus only for a risky change
            jobs = [j for j in jobs if j.rpartition('#')[2] != 'security'] or jobs[:1]
    elif not flow.council:
        jobs = jobs[:1]
    offset = 0 if isinstance(flow.node.get('model'), list) else flow.offset()
    full = [flow.find_job(j, prompt) if j else None for j in jobs]
    return [(names[(offset + k) % len(names)], prompt + (f"\n\n## Your job\n\n{flow.job_text(j)}\n" if j else ""), j)
            for k, j in enumerate(full)]


def minimum(flow, node, replies):
    count = node.get('min_ok', 1) if flow.council else 1
    if len(replies) < count:
        raise Stop('failed', f"node {node['id']}: {len(replies)} valid replies; min_ok = {count}")


def generic(flow, node, role):
    name = flow.agent_name
    spec = flow.config.agents[name]
    prompt = flow.build(role or name, flow.base_sections())
    asks = requests(flow, role or name, prompt)
    if node.get('jobs'):
        replies, _ = flow.gather_jobs(node['id'], role or name, asks)
    else:
        replies = flow.gather(node['id'], role or name, asks)
    minimum(flow, node, replies)
    return {'role': role or name, 'replies': replies}


def merge(flow, node, result):
    replies = result.get('replies', [])
    minimum(flow, node, replies)
    mode = node.get('merge', 'judge' if node.get('judge') else 'all')
    if mode == 'judge' and flow.council:
        name = node.get('judge')
        if name:
            judge = copy(flow)
            judge._local_result = result
            judged = prompts.JUDGE_JOB.get(prompts.JUDGES_OF.get(flow.role, ''))
            role = (bind(judge, {prompts.JOB: judged} if judged else {}, name, node.get('judge_model'))
                    or prompts.JUDGE_OF.get(flow.role))
            if role in ('judge', 'plan-judge', 'assess-judge', 'review-judge', 'check-judge'):
                return result | judge.judge(node['id'], {'judge': role})
            labelled = judge.labelled(replies)
            text = '\n\n'.join(prompts.block('REPLY', letter, r['text']) for letter, r in labelled)
            model = judge.agents_for(role or name)[0]
            reply = judge.one_reply(node['id'], role or name, model, judge.build(
                role or name, [*judge.base_sections(), ('Replies', text)]))
            if not reply:
                raise Stop('failed', f"node {node['id']}: the judge gave no valid reply")
            return result | {'text': reply['text'], 'verdict': reply['text'],
                             'labels': {letter: r['id'] for letter, r in labelled}}
    texts = [r['text'] for r in replies]
    if mode == 'vote':
        counts = Counter(t.splitlines()[0] for t in texts)
        tied = [h for h, n in counts.items() if n == max(counts.values())]
        negative = lambda h: bool(re.search(r'\b(NO|REJECT|NO-GO|CHANGES|STOPPED|high)\b', h, re.I))
        selected = next((h for h in tied if negative(h)), tied[0])
        if len(tied) > 1 and not any(negative(h) for h in tied):
            selected = flow.config.agents[flow.agent_name].get('output', '') + ' NO'
        return result | {'text': selected, 'vote': len(tied) == 1 and not negative(selected)}
    return result | {'text': '\n\n'.join(texts)}


def agent(flow, node, upstream):
    role = bind(flow, node)
    if node.get('solo') == 'skip' and not flow.council:
        return graph.skip(graph.SOLO_SKIP)
    nid = node['id']
    if role == 'draft':
        return flow.draft(nid, node)
    if role == 'planner' and 'interview' in node:
        return flow.interview(nid, {'interview': role, 'rounds': node['interview']})
    if role == 'goals':   # the test goals, fixed before the code (plans/proof.md)
        from mush import goals as goal_files
        if not goal_files.step_on(flow.config.data):
            return graph.skip("the goals step is off; [proof] goals = true turns it on")
        return flow.goals_step(nid, node)
    if node.get('free'):   # free mode: one agent session does the whole task; mush checks at the borders
        return flow.free(nid, {'turns': node.get('turns', 30), 'loop': node.get('loop', 2)})
    if role in ('write', 'test-first') or flow.config.agents[flow.agent_name].get('tools') == 'write':
        return flow.write(nid, {'write': role or flow.agent_name, 'retries': node.get('loop', 1) - 1,
                                **{k: node[k] for k in ('gate', 'red', 'keep_test') if k in node}})
    if role == 'check' and 'loop' in node:
        return flow.loop(nid, {'rounds': node['loop']})
    if role in ('judge', 'plan-judge', 'assess-judge', 'review-judge', 'check-judge'):
        return flow.judge(nid, {'judge': role})
    if (role == 'critique' and 'jobs' not in node and not isinstance(node.get('model'), list)
            and not any(k in node for k in ('merge', 'judge', 'min_ok'))):
        return flow.critique(f'{flow.label(nid)} critique')
    if role in ('propose', 'investigate', 'assess', 'review', 'security', 'critique', 'check'):
        result = flow.ask(nid, {'ask': role, **({'judge': node['judge']} if node.get('judge') and role == 'security' else {})})
        if role == 'security':
            return result
    else:
        result = generic(flow, node, role)
    return merge(flow, node, result)


def writer_fix(flow, write_id, instructions, key, model):
    worker = copy(flow)
    node = flow.graph.nodes[write_id]
    worker.node = node
    role = bind(worker, node)
    return worker.write(write_id, {'write': role, 'retries': node.get('loop', 1) - 1, 'gate': node.get('gate', False),
                                    'keep_test': node.get('keep_test', False)}, instructions, key, model)


def connect(flow, node, upstream):
    result = _connect(flow, node)
    if node.get('since') == 'last run' and isinstance(result.get('items'), list):
        from mush.flows.connections import only_new
        result = only_new(flow, node, result)
    return result


def _connect(flow, node):
    # No connector may turn --yes into consent to publish.
    service = node['connect']
    if service == 'slack':   # through the configured Slack source, as `mush next` reads it
        from mush.flows.connections import slack_read, slack_write
        return slack_write(flow, node) if node.get('write') else slack_read(flow, node)
    if service not in ('trello', 'github'):
        raise Stop('failed', f"node {node['id']}: {service} has no runtime in phase 2")
    from mush.flows.connections import run

    return run(flow, node)


NODES = {'start': start, 'agent': agent, 'if': branch, 'route': route, 'ask': ask, 'approve': approve,
         'check': check, 'connect': connect, 'end': end}


def exclusive_reviews(g, first, second):
    review = lambda n: n.get('type') == 'review' or n.get('agent') == 'check'
    if not review(first) or not review(second) or first.get('loop') != second.get('loop'):
        return False
    return any(a['from'] == b['from'] and graph.kind(g.nodes[a['from']]) == 'if'
               and {a.get('when'), b.get('when')} == {'yes', 'no'}
               for a in g.incoming[first['id']] for b in g.incoming[second['id']])


def visible(definition):
    """Control nodes do not add calls. Two exclusive review variants have one description."""
    out = []
    g = graph.Graph(definition)
    for node in definition['nodes']:
        if graph.kind(node) in ('start', 'if', 'route', 'end'):
            continue
        if 'loop' in node and any(exclusive_reviews(g, n, node) for n in out):
            continue
        out.append(node)
    return out


def describe_agent(flow, node):
    role = bind(flow, node)
    if role == 'draft':
        return f'draft (the plan): {flow.planner()}'
    focuses = max((len(n.get('jobs') or []) for n in flow.graph.nodes.values()), default=0)
    if node.get('solo') == 'skip' and not flow.council or role and role.endswith('judge') and not flow.council \
            and focuses < 2:   # a solo judge runs only when there is more than one reply to merge
        return f'{role}: skipped (solo)'
    if role == 'check' and 'loop' in node:
        judge = f", judge {flow.agents_for('check-judge')[0]}" if flow.council else ''
        return f"review loop: {', '.join(flow.agents_for(role))}{judge}, up to {node['loop']} round(s)"
    if role in ('write', 'test-first'):
        extra = []
        if 'loop' in node:   # the repair ladder (plans/flows.md step 3)
            extra.append(f"ladder: {node['loop']} tries, {node['loop']} on a stronger model, 1 premise check")
        extra += [f'{k} = {node[k]}' for k in ('gate', 'red', 'keep_test') if k in node]
        return f'write {role}' + (f" ({', '.join(extra)})" if extra else '')
    if role == 'goals':
        from mush import goals as goal_files
        if not goal_files.step_on(flow.config.data):
            return 'goals: skipped (off; [proof] goals = true turns it on)'
        return 'goals (the test goals and a failing test for each, before the code): the writer'
    if role == 'planner' and 'interview' in node:
        return f"interview planner (rounds = {node['interview']})"
    jobs = node.get('jobs') or []
    if role == 'review' and len(jobs) > 1:   # each focus is its own fresh call, council or not
        return f"review: {', '.join(flow.agents_for(role))}; focuses {', '.join(jobs)} (security only when risky)"
    return f"{role or node['agent']}: {', '.join(flow.agents_for(role or node['agent']))}"


def only_when(g, node):
    """The conditions of a step that only the paths of a Route lead to, for the dry run."""
    tests = []
    for e in g.incoming[node['id']]:
        source = g.nodes[e['from']]
        if graph.kind(source) != 'route' or e.get('when') == conditions.ELSE:
            return ''
        tests += [p['if'] for p in source['route'] if p['name'] == e.get('when')]
    return f" (only when: {'; '.join(tests)})" if tests else ''


DESCRIBE = {'agent': describe_agent, 'approve': lambda f, n: 'approve',
            'check': lambda f, n: 'gate' + (f" of {', '.join(n['repos'])}" if n.get('repos') else '')
            + (' (evidence = True)' if n.get('evidence') else ''),
            'ask': lambda f, n: f"ask {n['ask']}", 'connect': lambda f, n: f"connect {n['connect']}"}
