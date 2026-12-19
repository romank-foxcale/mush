"""Graph scheduling, branching, waiting, snapshots, and agent contracts with scripted calls."""

import threading
from pathlib import Path

import pytest

from helpers import MODELS, config_text, set_flow
from mush import cli
from mush import tomledit as te
from mush import workspace as ws
from mush.agents import Reply
from mush.flows import engine, nodes, runs
from mush.flows.engine import GateRun, Options, Runtime, Stop


def space(tmp_path, graph, agents=None, hooks=None, extra=''):
    (tmp_path / 'reader.md').write_text('# Reader\n\nRead the inputs.', encoding='utf-8')
    text = config_text(MODELS) + extra
    text += '\n[agents.reader]\nprompt = "reader.md"\noutput = "ANSWER:"\nmodel = ["a", "b"]\n'
    text += '\n[style]\nto_agents = "none"\nto_user = "none"\n'
    for name, spec in (hooks or {}).items():
        text += f'\n[hooks.{name}]\nrun = "{spec.get("run", name)}"\n'
        text += ''.join(f'{k} = {v!r}\n' for k, v in spec.items() if k != 'run')
    (tmp_path / 'mush.toml').write_text(text, encoding='utf-8')
    if agents:
        parsed = te.parse(text)
        for name, spec in agents.items():
            parsed.blocks = [b for b in parsed.blocks if b.path != ('agents', name)]
            parsed.blocks.append(te.new_block(('agents', name), list(spec.items())))
        (tmp_path / 'mush.toml').write_text(parsed.render(), encoding='utf-8')
    result = ws.load(tmp_path)
    return set_flow(result, 'plan', graph)


def line(*middle):
    values = [{'id': 'start', 'start': True}, *middle, {'id': 'end', 'end': True}]
    return {'nodes': values, 'edges': [{'from': a['id'], 'to': b['id']} for a, b in zip(values, values[1:])]}


def test_gate_expected_failure_rejects_infrastructure_errors():
    from types import SimpleNamespace
    from mush.gates.check import RepoOutcome
    node = {'expect': 'failed'}
    outcome = RepoOutcome('app', 'tree', results={'linux': 'failed'}, reasons=['linux: failed'])
    flow = SimpleNamespace(label=lambda _: '1', gate_run=lambda *a, **kw: GateRun(False, 'test failed', [outcome]))
    assert engine.Flow.gate(flow, 'gate', node)['gate_status'] == 'failed'
    outcome.results['linux'] = 'error'
    with pytest.raises(Stop, match='could not verify'):
        engine.Flow.gate(flow, 'gate', node)
    flow.gate_run = lambda *a, **kw: GateRun(True, '')
    with pytest.raises(Stop, match='failure was expected'):
        engine.Flow.gate(flow, 'gate', node)


def runtime(workspace, call=None, ask=None, confirm=None, said=None):
    return Runtime(workspace, call or (lambda model, request: Reply(model, 'ANSWER: ok', '', None, 0, 0, [])),
                   lambda *a: GateRun(True, ''), confirm or (lambda q: None),
                   said.append if said is not None else lambda s: None, ask=ask)


def fork(left, right, join=None):
    values = [{'id': 'start', 'start': True}, left, right]
    if join:
        values.append(join)
    values.append({'id': 'end', 'end': True})
    dest = join['id'] if join else 'end'
    edges = [{'from': 'start', 'to': n['id']} for n in (left, right)]
    edges += [{'from': n['id'], 'to': dest} for n in (left, right)]
    if join:
        edges.append({'from': dest, 'to': 'end'})
    return {'nodes': values, 'edges': edges}


def test_ready_branches_run_in_parallel_and_a_join_waits_for_both(tmp_path, monkeypatch):
    definition = fork({'id': 'left', 'agent': 'reader'}, {'id': 'right', 'agent': 'reader'},
                      {'id': 'join', 'agent': 'reader'})
    workspace = space(tmp_path, definition)
    barrier = threading.Barrier(2)
    completed = []

    def run(flow, node, upstream):
        if node['id'] != 'join':
            barrier.wait(timeout=10)  # A sequential scheduler cannot pass this barrier.
            completed.append(node['id'])
            return {node['id']: True}
        assert set(completed) == {'left', 'right'}
        assert set(upstream.results) == {'left', 'right'}
        return {'joined': True}

    monkeypatch.setitem(nodes.NODES, 'agent', run)
    result = engine.start(runtime(workspace), 'plan', 'x', Options())
    assert result.data['status'] == 'done', result.data['reason']
    states = result.data['nodes']
    assert states['join']['seq'] > max(states[n]['seq'] for n in ('left', 'right'))


@pytest.mark.parametrize('condition, live', [('group == C', 'yes'), ('group == NC', 'no')])
def test_a_dead_branch_does_not_block_a_join_or_run_its_descendants(tmp_path, condition, live):
    definition = {'nodes': [{'id': 'start', 'start': True}, {'id': 'choose', 'if': condition},
                            {'id': 'yes', 'agent': 'reader'}, {'id': 'no', 'agent': 'reader'},
                            {'id': 'tail', 'agent': 'reader'}, {'id': 'end', 'end': True}],
                  'edges': [{'from': 'start', 'to': 'choose'},
                            {'from': 'choose', 'to': 'yes', 'when': 'yes'},
                            {'from': 'choose', 'to': 'no', 'when': 'no'},
                            {'from': 'yes', 'to': 'tail'}, {'from': 'tail', 'to': 'end'},
                            {'from': 'no', 'to': 'end'}]}
    result = engine.start(runtime(space(tmp_path, definition)), 'plan', 'x', Options())
    assert result.data['status'] == 'done', result.data['reason']
    assert result.data['nodes'][live]['status'] == 'done'
    dead = 'no' if live == 'yes' else 'yes'
    assert result.data['nodes'][dead]['status'] == 'skipped'
    if live == 'no':
        assert result.data['nodes']['tail']['status'] == 'skipped'


def test_stop_drains_running_nodes_and_does_not_schedule_their_children(tmp_path, monkeypatch):
    definition = fork({'id': 'fail', 'agent': 'reader'}, {'id': 'other', 'agent': 'reader'},
                      {'id': 'join', 'agent': 'reader'})
    barrier = threading.Barrier(2)

    def run(flow, node, upstream):
        assert node['id'] != 'join'
        barrier.wait(timeout=10)
        if node['id'] == 'fail':
            raise Stop('failed', 'a scripted failure')
        return {'drained': True}

    monkeypatch.setitem(nodes.NODES, 'agent', run)
    result = engine.start(runtime(space(tmp_path, definition)), 'plan', 'x', Options())
    assert result.data['status'] == 'failed'
    assert result.data['nodes']['other']['result'] == {'drained': True}
    assert 'join' not in result.data['nodes']


def choice(default=None):
    node = {'id': 'pick', 'ask': 'Choose', 'answer': 'radio', 'options': ['one', 'two']}
    if default:
        node['default'] = default
    return {'nodes': [{'id': 'start', 'start': True}, node,
                      {'id': 'one', 'end': True}, {'id': 'two', 'end': True}],
            'edges': [{'from': 'start', 'to': 'pick'}, {'from': 'pick', 'to': 'one', 'when': 'one'},
                      {'from': 'pick', 'to': 'two', 'when': 'two'}]}


def test_pick_one_uses_only_its_option_arrow(tmp_path):
    result = engine.start(runtime(space(tmp_path, choice()), ask=lambda q: 'two'), 'plan', 'x', Options())
    assert result.data['status'] == 'done'
    assert result.data['nodes']['one']['status'] == 'skipped'
    assert result.data['nodes']['two']['status'] == 'done'


@pytest.mark.parametrize('default, status', [(None, 'waiting'), ('one', 'done')])
def test_yes_takes_an_ask_default_and_otherwise_waits(tmp_path, default, status):
    result = engine.start(runtime(space(tmp_path, choice(default)), ask=lambda q: pytest.fail('no prompt with --yes')),
                          'plan', 'x', Options(yes=True))
    assert result.data['status'] == status


def test_answer_resumes_an_ask_and_skips_completed_nodes(tmp_path):
    definition = line({'id': 'read', 'agent': 'reader', 'model': 'a'},
                      {'id': 'q', 'ask': 'Name?', 'answer': 'text'})
    workspace = space(tmp_path, definition)
    calls = []

    def call(model, request):
        calls.append(model)
        return Reply(model, 'ANSWER: ok', '', None, 0, 0, [])

    result = engine.start(runtime(workspace, call), 'plan', 'x', Options())
    before = result.data['nodes']['read']['seq']
    result = engine.resume(runtime(workspace, call), 'plan', result.id, Options(answer=['Ada']))
    assert result.data['status'] == 'done', result.data['reason']
    assert calls == ['a'] and result.data['nodes']['read']['seq'] == before
    assert result.data['nodes']['q']['result']['answer'] == 'Ada'
    assert not result.data['pending']


def test_two_parallel_asks_are_saved_and_require_named_answers(tmp_path):
    definition = fork({'id': 'a', 'ask': 'First?', 'answer': 'text'},
                      {'id': 'b', 'ask': 'Second?', 'answer': 'check', 'options': ['x', 'y']})
    workspace = space(tmp_path, definition)
    result = engine.start(runtime(workspace), 'plan', 'x', Options())
    assert result.data['status'] == 'waiting'
    assert set(result.data['pending']) == {'a', 'b'}
    assert {result.data['nodes'][n]['status'] for n in ('a', 'b')} == {'waiting'}
    with pytest.raises(engine.FlowError, match='name the node'):
        engine.resume(runtime(workspace), 'plan', result.id, Options(answer=['unnamed']))
    result = engine.resume(runtime(workspace), 'plan', result.id, Options(answer=['a=hello', 'b=x', 'b=y']))
    assert result.data['status'] == 'done', result.data['reason']
    assert result.data['nodes']['b']['result']['answer'] == ['x', 'y']


def test_from_clears_only_the_node_and_its_descendants_and_retry_state(tmp_path):
    definition = line({'id': 'before', 'agent': 'reader', 'model': 'a'},
                      {'id': 'after', 'agent': 'reader', 'model': 'b'})
    workspace = space(tmp_path, definition)
    result = engine.start(runtime(workspace), 'plan', 'x', Options())
    before = result.data['nodes']['before']['seq']
    result.data.update({'attempts': {'before': [1], 'after': [2], 'after-fix1': [3]},
                        'interview': {'after': [4]}, 'loops': {'after': {'rounds': [5]}}})
    result.save()
    result = engine.resume(runtime(workspace), 'plan', result.id, Options(from_node='after'))
    assert result.data['status'] == 'done', result.data['reason']
    assert result.data['nodes']['before']['seq'] == before
    assert result.data['attempts'] == {'before': [1]}
    assert not result.data['interview'] and not result.data['loops']
    assert [c['node'] for c in result.data['calls']] == ['before', 'after', 'after']


def test_snapshot_keeps_config_prompt_skill_and_style_after_a_save(tmp_path):
    definition = line({'id': 'q', 'ask': 'Proceed?', 'answer': 'text'},
                      {'id': 'read', 'agent': 'reader', 'model': 'a'})
    workspace = space(tmp_path, definition)
    (tmp_path / 'skills' / 'local').mkdir(parents=True)
    (tmp_path / 'skills' / 'local' / 'SKILL.md').write_text('old skill', encoding='utf-8')
    (tmp_path / 'style.md').write_text('old style', encoding='utf-8')
    workspace.config.data['agents']['reader']['skills'] = ['project:local']
    workspace.config.data['skills'] = {'use': ['project:local']}
    workspace.config.data['style']['to_agents'] = './style.md'
    # set_flow writes the table settings; write these extra settings through tomledit too.
    from mush import tomledit as te
    parsed = te.parse(workspace.config.path.read_text(encoding='utf-8'))
    for path, items in [(('agents', 'reader'), workspace.config.agents['reader']),
                        (('skills',), workspace.config.data['skills']), (('style',), workspace.config.data['style'])]:
        parsed.blocks = [b for b in parsed.blocks if b.path != path] + [te.new_block(path, list(items.items()))]
    workspace.config.path.write_text(parsed.render(), encoding='utf-8')
    workspace = ws.load(tmp_path)
    result = engine.start(runtime(workspace), 'plan', 'x', Options())
    (tmp_path / 'reader.md').write_text('new prompt', encoding='utf-8')
    (tmp_path / 'style.md').write_text('new style', encoding='utf-8')
    (tmp_path / 'skills' / 'local' / 'SKILL.md').write_text('new skill', encoding='utf-8')
    workspace.config.path.write_text(config_text({'b': MODELS['b']}), encoding='utf-8')
    workspace = ws.load(tmp_path)
    said, seen = [], []

    def call(model, request):
        seen.append((model, request.prompt))
        return Reply(model, 'ANSWER: old', '', None, 0, 0, [])

    result = engine.resume(runtime(workspace, call, said=said), 'plan', result.id, Options(answer=['q=yes']))
    assert result.data['status'] == 'done', result.data['reason']
    assert seen[0][0] == 'a' and '# Reader' in seen[0][1] and 'new prompt' not in seen[0][1]
    snapshot = result.folder / 'snapshot'
    assert (snapshot / 'skills' / 'local' / 'SKILL.md').read_text() == 'old skill'
    assert (snapshot / 'style-to_agents.md').read_text() == 'old style'
    assert any('settings changed since the run started' in s for s in said)


@pytest.mark.parametrize('merge, expected', [('all', 'ANSWER: yes\n\nANSWER: no'), ('vote', 'ANSWER: no')])
def test_council_all_and_vote_keep_both_calls_and_vote_ties_are_no(tmp_path, merge, expected):
    definition = line({'id': 'c', 'agent': 'reader', 'model': ['a', 'b'], 'merge': merge})
    workspace = space(tmp_path, definition)

    def call(model, request):
        return Reply(model, 'ANSWER: ' + ('yes' if model == 'a' else 'no'), '', None, 0, 0, [])

    result = engine.start(runtime(workspace, call), 'plan', 'x', Options())
    assert result.data['status'] == 'done', result.data['reason']
    assert result.data['nodes']['c']['result']['text'] == expected
    assert {c['as'] for c in result.data['calls']} == {'reader'}


def test_generic_output_is_a_line_prefix_and_minimum_fails_below_the_count(tmp_path):
    definition = line({'id': 'c', 'agent': 'reader', 'model': ['a', 'b'], 'min_ok': 2, 'merge': 'all'})
    workspace = space(tmp_path, definition)

    def call(model, request):
        return Reply(model, 'preface\nANSWER: yes' if model == 'a' else 'unusable', '', None, 0, 0, [])

    result = engine.start(runtime(workspace, call), 'plan', 'x', Options())
    assert result.data['status'] == 'failed' and 'min_ok = 2' in result.data['reason']
    assert len(result.data['calls']) == 3  # One format reminder for the failed member.


def test_cli_accepts_resume_node_and_answers():
    parsed = cli.parser().parse_args(['plan', '--resume', 'run-id', '--from', 'q', '--answer', 'q=value'])
    assert parsed.from_node == 'q' and parsed.answer == ['q=value']


def test_latest_uses_completion_sequence_not_node_order(tmp_path):
    run = runs.Run(tmp_path, {'nodes': {'z': {'status': 'done', 'seq': 1, 'result': {'x': 'old'}},
                                      'a': {'status': 'done', 'seq': 2, 'result': {'x': 'new'}}}})
    assert run.latest('x') == 'new'


def test_same_command_resumes_the_snapshot_when_the_live_graph_was_removed(tmp_path):
    workspace = space(tmp_path, line({'id': 'q', 'ask': 'Name?', 'answer': 'text'}))
    # Use a custom flow so its removal would fail live graph loading.
    set_flow(workspace, 'custom', line({'id': 'q', 'ask': 'Name?', 'answer': 'text'}))
    result = engine.start(runtime(workspace), 'custom', 'x', Options())
    workspace.config.path.write_text(config_text(MODELS), encoding='utf-8')
    workspace = ws.load(tmp_path)
    resumed = engine.start(runtime(workspace), 'custom', 'x', Options(answer=['q=Ada']))
    assert resumed.id == result.id and resumed.data['status'] == 'done'


def test_new_uses_current_settings_instead_of_resuming(tmp_path):
    workspace = space(tmp_path, line({'id': 'q', 'ask': 'Name?', 'answer': 'text'}))
    first = engine.start(runtime(workspace), 'plan', 'x', Options())
    set_flow(workspace, 'plan', line())
    second = engine.start(runtime(workspace), 'plan', 'x', Options(new=True))
    assert first.id != second.id and second.data['status'] == 'done'


def test_named_custom_judge_receives_anonymous_replies_and_its_own_model(tmp_path):
    definition = line({'id': 'read', 'agent': 'reader', 'model': ['a', 'b'], 'merge': 'judge',
                       'judge': 'arbiter', 'judge_model': 'c'})
    (tmp_path / 'judge.md').write_text('# Arbiter\nChoose from the replies.', encoding='utf-8')
    workspace = space(tmp_path, definition, {'arbiter': {'prompt': 'judge.md', 'output': 'DECISION:', 'model': 'a'}})
    seen = []

    def call(model, request):
        seen.append((model, request.prompt))
        text = 'DECISION: yes' if '# Arbiter' in request.prompt else 'ANSWER: yes'
        return Reply(model, text, '', None, 0, 0, [])

    result = engine.start(runtime(workspace, call), 'plan', 'x', Options())
    assert result.data['status'] == 'done', result.data['reason']
    assert seen[-1][0] == 'c' and 'BEGIN REPLY A' in seen[-1][1] and 'BEGIN REPLY B' in seen[-1][1]
    assert result.data['calls'][-1]['as'] == 'arbiter'
    assert result.data['nodes']['read']['result']['verdict'] == 'DECISION: yes'


def test_a_built_in_agent_named_as_the_judge_keeps_its_own_settings(tmp_path):
    duo_skill(tmp_path)
    definition = line({'id': 'p', 'type': 'propose', 'agent': 'thinker', 'model': ['a', 'b'], 'merge': 'judge',
                       'judge': 'helper'})
    workspace = space(tmp_path, definition, {'helper': {'model': 'c', 'skills': ['project:duo']}, 'judge': {'model': 'a'}},
                      extra='[skills]\nuse = ["project:duo"]\n')
    seen = []

    def call(model, request):
        seen.append((model, request.prompt, request.style))
        text = 'VERDICT: PICK A\n\nUse A.' if 'BEGIN PROPOSAL A' in request.prompt else 'PROPOSAL: RUNG 1\n\nDo it.'
        return Reply(model, text, '', None, 0, 0, [])

    result = engine.start(runtime(workspace, call), 'plan', 'x', Options())
    assert result.data['status'] == 'done', result.data['reason']
    model, prompt, style = seen[-1]   # the helper's model, skills and style, not the built-in judge's
    assert 'BEGIN PROPOSAL A' in prompt and model == 'c' and 'project:duo' in prompt and style == 'to_user'
    assert result.data['calls'][-1]['as'] == 'helper'


def test_custom_prompt_role_keeps_the_contract_and_agent_name(tmp_path):
    (tmp_path / 'custom.md').write_text('---\nrole: draft\n---\n# Custom planner\nWrite a plan.', encoding='utf-8')
    workspace = space(tmp_path, line({'id': 'plan-it', 'agent': 'architect', 'model': 'a'}),
                      {'architect': {'prompt': 'custom.md', 'model': 'b'}})
    seen = []

    def call(model, request):
        seen.append(request.prompt)
        return Reply(model, 'PLAN: GROUP NC\n\nA custom plan.', '', None, 0, 0, [])

    result = engine.start(runtime(workspace, call), 'plan', 'x', Options())
    assert result.data['status'] == 'done', result.data['reason']
    assert '# Custom planner' in seen[0]
    assert (result.data['calls'][0]['agent'], result.data['calls'][0]['as']) == ('a', 'architect')


def duo_skill(root):
    """A project skill with two jobs, `first` and `second`."""
    folder = root / 'skills' / 'duo'
    (folder / 'jobs').mkdir(parents=True)
    (folder / 'SKILL.md').write_text('---\nname: duo\ndescription: Use when testing jobs.\n---\n\nThe rules.\n',
                                     encoding='utf-8')
    for job in ('first', 'second'):
        (folder / 'jobs' / f'{job}.md').write_text(f'---\nwhen: the {job} part\ninput: x\nreturns: y\n---\n\n'
                                                   f'Do the {job} part.\n', encoding='utf-8')


def test_explicit_members_pair_jobs_by_position_even_when_a_model_repeats(tmp_path):
    """A short job and a full `skill#job` reference both resolve; the job file text is inline under `## Your job`."""
    duo_skill(tmp_path)
    definition = line({'id': 'c', 'agent': 'reader', 'model': ['b', 'b'], 'jobs': ['first', 'project:duo#second'],
                       'merge': 'all'})
    workspace = space(tmp_path, definition, {'reader': {'prompt': 'reader.md', 'output': 'ANSWER:',
                                                       'skills': ['project:duo']}}, extra='[skills]\nuse = ["project:duo"]\n')
    prompts = []

    def call(model, request):
        prompts.append(request.prompt)
        return Reply(model, 'ANSWER: ok', '', None, 0, 0, [])

    result = engine.start(runtime(workspace, call), 'plan', 'x', Options())
    assert result.data['status'] == 'done', result.data['reason']
    assert sorted((c['agent'], c['job']) for c in result.data['calls']) == [
        ('b', 'project:duo#first'), ('b', 'project:duo#second')]
    assert len({c['id'] for c in result.data['calls']}) == 2
    assert sorted(p.split('## Your job\n\n', 1)[1].strip() for p in prompts) == [
        'project:duo#first\n\nDo the first part.', 'project:duo#second\n\nDo the second part.']


def test_an_unknown_job_stops_the_run_before_any_call(tmp_path):
    duo_skill(tmp_path)
    definition = line({'id': 'c', 'agent': 'reader', 'model': ['b', 'b'], 'jobs': ['first', 'third'], 'merge': 'all'})
    workspace = space(tmp_path, definition, {'reader': {'prompt': 'reader.md', 'output': 'ANSWER:',
                                                       'skills': ['project:duo']}}, extra='[skills]\nuse = ["project:duo"]\n')
    with pytest.raises(engine.FlowError, match=r"unknown job 'third' \(jobs of the skills of this step: "
                                               r"project:duo#first, project:duo#second\)"):
        engine.start(runtime(workspace), 'plan', 'x', Options())


@pytest.mark.parametrize('outcome, status', [('failed', 'failed'), ('person', 'waiting')])
def test_end_outcomes(tmp_path, outcome, status):
    definition = line()
    definition['nodes'][-1]['outcome'] = outcome
    result = engine.start(runtime(space(tmp_path, definition)), 'plan', 'x', Options())
    assert result.data['status'] == status


@pytest.mark.parametrize('service, item, reason', [('notion', 'page', 'no runtime in phase 2'),
                                                  ('docker', 'run gate', 'no runtime in phase 2'),
                                                  ('slack', 'reply', 'a reply has no runtime'),
                                                  ('slack', 'message', 'Slack source')])
def test_unsupported_connections_are_validated_but_never_run(tmp_path, service, item, reason):
    definition = line({'id': 'publish', 'connect': service, 'access': 'write', 'write': [item]})
    result = engine.start(runtime(space(tmp_path, definition), call=lambda *a: pytest.fail('no agent call')),
                          'plan', 'x', Options(yes=True))
    assert result.data['status'] == 'failed' and reason in result.data['reason']


@pytest.mark.parametrize('service, target, item', [('github', 'https://github.com/acme/app/pull/7', 'comment'),
                                                  ('trello', 'board', 'card')])
def test_connect_writes_require_a_person_even_with_yes(tmp_path, monkeypatch, service, target, item):
    from mush import review, sources

    definition = line({'id': 'publish', 'connect': service, 'target': target, 'access': 'write', 'write': [item]})
    workspace = space(tmp_path, definition)
    workspace.config.data['sources'] = {'board': {'kind': 'trello', 'via': 'a', 'board': 'board-id', 'list': 'inbox'}}
    writes = []
    monkeypatch.setattr(review, 'gh', lambda args, cwd: writes.append(args) or 'https://github.com/result')
    monkeypatch.setattr(sources, 'write_card', lambda *args: writes.append('card') or 'https://trello.com/c/result')
    result = engine.start(runtime(workspace), 'plan', 'Publish the result', Options(yes=True))
    assert result.data['status'] == 'waiting' and not writes
    result = engine.resume(runtime(workspace, confirm=lambda q: True), 'plan', result.id, Options(yes=True))
    assert result.data['status'] == 'done', result.data['reason']
    assert len(writes) == 1


def test_nearest_upstream_distance_and_independent_review_descriptions():
    from mush.flows.graph import Graph

    definition = fork({'id': 'left', 'agent': 'check', 'loop': 3},
                      {'id': 'right', 'agent': 'check', 'loop': 3})
    assert [n['id'] for n in nodes.visible(definition)] == ['left', 'right']
    definition = line({'id': 'far', 'agent': 'writer'}, {'id': 'near', 'agent': 'writer'},
                      {'id': 'review', 'agent': 'check', 'loop': 3})
    assert Graph(definition).upstream_distances('review') == {'near': 1, 'far': 2, 'start': 3}


def test_four_builtin_descriptions_match_the_head_golden(tmp_path, monkeypatch, capsys):
    from test_flows import CONFIG

    (tmp_path / 'mush.toml').write_text(CONFIG, encoding='utf-8')
    workspace = ws.load(tmp_path)
    monkeypatch.chdir(tmp_path)
    assert cli.main(['--dry-run', 'build', 'golden task']) == 0
    actual = capsys.readouterr().out
    for flow in ('build', 'fix', 'plan', 'review'):
        for mode in (Options(), Options(council=False, model='b')):
            actual += '\n'.join(engine.describe(workspace, flow, mode)) + '\n'
    golden = Path(__file__).parent / 'fixtures' / 'flows-describe.txt'
    assert actual.rstrip() == golden.read_text(encoding='utf-8').rstrip()


def test_custom_flow_cli_and_review_resume_flags(tmp_path, monkeypatch, capsys):
    workspace = space(tmp_path, line())
    set_flow(workspace, 'custom', line({'id': 'q', 'ask': 'Name?', 'answer': 'text'}))
    monkeypatch.chdir(tmp_path)
    assert cli.main(['--dry-run', 'custom', 'x']) == 0
    assert '1. ask Name?' in capsys.readouterr().out
    args = cli.parser().parse_args(['review', '--resume', 'run-id', '--from', 'review', '--answer', 'q=yes'])
    assert args.resume == 'run-id' and args.from_node == 'review' and args.answer == ['q=yes']


def test_parallel_block_keeps_priority_over_a_failure(tmp_path, monkeypatch):
    definition = fork({'id': 'fail', 'agent': 'reader'}, {'id': 'block', 'agent': 'reader'})
    barrier = threading.Barrier(2)

    def run(flow, node, upstream):
        barrier.wait(timeout=10)
        raise Stop('blocked' if node['id'] == 'block' else 'failed', node['id'])

    monkeypatch.setitem(nodes.NODES, 'agent', run)
    result = engine.start(runtime(space(tmp_path, definition)), 'plan', 'x', Options())
    assert result.data['status'] == 'blocked' and result.data['reason'] == 'block'
