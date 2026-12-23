"""Phase 4 runtime contracts, with real git trees and scripted external calls."""

import json
import subprocess
import threading
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import pytest

from mush import agents, cli, hooks, review, sources
from mush.flows import engine, nodes
from mush.flows.engine import GateRun, Options, Stop
from mush.flows.poll import poll
from mush.workspace import git
from test_graph_engine import choice, fork, line, runtime, space


def repo(tmp_path, definition, hooks=None):
    workspace = space(tmp_path, definition, hooks=hooks)
    git(tmp_path, 'init', '--quiet')
    (tmp_path / '.gitignore').write_text('.mush/\n', encoding='utf-8')
    (tmp_path / 'locked.txt').write_text('before', encoding='utf-8')
    git(tmp_path, 'add', '-A')
    git(tmp_path, 'commit', '--quiet', '-m', 'initial')
    return workspace


def writer(model, request):
    (request.trail / 'feature.txt').write_text('done', encoding='utf-8')
    return agents.Reply(model, 'RESULT: DONE', '', None, 0, 0, [])


def test_hooks_order_retry_and_formatted_diff_reaches_gate(tmp_path, monkeypatch):
    definition = line({'id': 'write', 'agent': 'writer', 'loop': 2, 'after': ['first', 'second'], 'gate': True})
    workspace = repo(tmp_path, definition, hooks=dict(first={}, second={}))
    seen = []

    def command(command, **kwargs):
        seen.append(command)
        assert Path(kwargs['cwd']) == tmp_path
        assert kwargs['timeout'] == 300
        if seen.count('first') == 1:
            return SimpleNamespace(returncode=1, stdout='retry this hook', stderr='')
        (tmp_path / 'feature.txt').write_text('formatted', encoding='utf-8')
        return SimpleNamespace(returncode=0, stdout='ok', stderr='')

    def gate(*args, **kwargs):
        seen.append('gate')
        assert (tmp_path / 'feature.txt').read_text() == 'formatted'
        return GateRun(True, 'ok')

    def write(model, request):
        seen.append('writer')
        (request.trail / 'feature.txt').write_text('draft' + str(seen.count('writer')), encoding='utf-8')
        return agents.Reply(model, 'RESULT: DONE', '', None, 0, 0, [])

    # Patch only the hook subprocess call, not git's shared subprocess module.
    monkeypatch.setattr(hooks, 'subprocess', SimpleNamespace(run=command, TimeoutExpired=subprocess.TimeoutExpired))
    rt = replace(runtime(workspace, write, confirm=lambda q: True), gate=gate)
    result = engine.start(rt, 'plan', 'x', Options())
    assert result.data['status'] == 'done', result.data['reason']
    assert seen == ['writer', 'first', 'writer', 'first', 'second', 'gate']
    assert 'retry this hook' in result.data['attempts']['write'][0]['gate']
    assert '+formatted' in result.data['nodes']['write']['result']['diff']


@pytest.mark.parametrize('status', ['done', 'failed', 'stopped', 'rejected', 'blocked', 'crash'])
def test_on_end_runs_once_for_every_terminal_outcome(tmp_path, monkeypatch, status):
    definition = line({'id': 'read', 'agent': 'reader'})
    definition['on_end'] = 'notify'
    workspace = space(tmp_path, definition, hooks=dict(notify={}))
    calls = []

    def invoke(*args):
        if status == 'crash':
            raise RuntimeError('scripted crash')
        if status != 'done':
            raise Stop(status, 'scripted stop')
        return {}

    def hook(flow, names, **kwargs):
        calls.append((names, flow.data['status']))
        return False, 'notification failed'

    monkeypatch.setitem(nodes.NODES, 'agent', invoke)
    monkeypatch.setattr(hooks, 'run', hook)
    result = engine.start(runtime(workspace), 'plan', 'x', Options())
    expected = 'failed' if status == 'crash' else status
    assert result.data['status'] == expected
    assert calls == [(['notify'], expected)]


def test_on_wait_once_after_two_parallel_questions_and_again_at_next_stop(tmp_path, monkeypatch):
    definition = fork({'id': 'a', 'ask': 'A?', 'answer': 'text'}, {'id': 'b', 'ask': 'B?', 'answer': 'text'})
    definition.update(on_wait='notify', on_end='finish')
    workspace = space(tmp_path, definition, hooks=dict(notify={}, finish={}))
    calls = []
    monkeypatch.setattr(hooks, 'run', lambda flow, names, **kw: (calls.append(names) or True, ''))
    result = engine.start(runtime(workspace), 'plan', 'x', Options())
    assert calls == [['notify']]
    result = engine.resume(runtime(workspace), 'plan', result.id, Options(answer=['a=ok']))
    assert calls == [['notify'], ['notify']]
    result = engine.resume(runtime(workspace), 'plan', result.id, Options(answer=['b=ok']))
    assert result.data['status'] == 'done'
    assert calls == [['notify'], ['notify'], ['finish']]


def test_on_end_exception_does_not_replace_node_failure(tmp_path, monkeypatch):
    definition = line({'id': 'bad', 'end': True, 'outcome': 'failed'})
    # Use one End, because End nodes have no outgoing edges.
    definition = {'nodes': definition['nodes'][:2], 'edges': definition['edges'][:1], 'on_end': 'notify'}
    workspace = space(tmp_path, definition, hooks=dict(notify={}))
    monkeypatch.setattr(hooks, 'run', lambda *a, **kw: (_ for _ in ()).throw(OSError('notify crashed')))
    result = engine.start(runtime(workspace), 'plan', 'x', Options())
    assert result.data['status'] == 'failed' and 'outcome failed' in result.data['reason']
    assert any('notify crashed' in e['text'] for e in result.events())


@pytest.mark.parametrize('change', ['edit', 'delete', 'rename'])
def test_default_protect_restores_only_config_to_pre_writer_bytes(tmp_path, change):
    workspace = repo(tmp_path, line({'id': 'write', 'agent': 'writer'}))
    # Existing edits belong to the person, including an unstaged config edit.
    path = tmp_path / 'mush.toml'
    path.write_text(path.read_text() + '\n# personal edit\n', encoding='utf-8')
    original = path.read_bytes()

    def write(model, request):
        if change == 'edit':
            path.write_text('broken', encoding='utf-8')
        elif change == 'delete':
            path.unlink()
        else:
            path.rename(tmp_path / 'moved.toml')
        return writer(model, request)

    result = engine.start(runtime(workspace, write), 'plan', 'x', Options())
    assert result.data['status'] == 'failed'
    assert 'protected paths changed: mush.toml' in result.data['attempts']['write'][0]['gate']
    assert path.read_bytes() == original
    assert (tmp_path / 'feature.txt').read_text() == 'done'


def test_selective_restore_handles_added_paths_hubs_and_keeps_real_index(tmp_path):
    root = tmp_path / 'hub'
    root.mkdir()
    for name in ('api', 'web'):
        folder = root / name
        folder.mkdir()
        git(folder, 'init', '--quiet')
        (folder / 'locked.txt').write_text('before', encoding='utf-8')
        git(folder, 'add', '-A')
        git(folder, 'commit', '--quiet', '-m', 'initial')
    before = agents.snapshot(root)
    for name in ('api', 'web'):
        (root / name / 'locked.txt').write_text('after', encoding='utf-8')
        (root / name / 'new.txt').write_text('new', encoding='utf-8')
    agents.restore(root, before, paths=['api/locked.txt', 'api/new.txt'])
    assert (root / 'api' / 'locked.txt').read_text() == 'before'
    assert not (root / 'api' / 'new.txt').exists()
    assert (root / 'web' / 'locked.txt').read_text() == 'after'
    assert git(root / 'api', 'diff', '--cached').stdout == ''


@pytest.mark.parametrize('kind, answers, expected', [('radio', ['two'], 'two'), ('text', ['a=b'], 'a=b'),
    ('check', ['q=x', 'q=y'], ['x', 'y']), ('check', ['q=x,y'], ['x', 'y']), ('check', ['q='], [])])
def test_answer_types(tmp_path, kind, answers, expected):
    definition = choice() if kind == 'radio' else line({'id': 'q', 'ask': 'Q?', 'answer': kind,
                                  **({'options': ['x', 'y']} if kind == 'check' else {})})
    # A text value containing '=' needs the node prefix.
    if kind == 'text':
        answers = ['q=' + answers[0]]
    workspace = space(tmp_path, definition)
    result = engine.start(runtime(workspace), 'plan', 'x', Options())
    result = engine.resume(runtime(workspace), 'plan', result.id, Options(answer=answers))
    assert result.data['status'] == 'done', result.data['reason']
    assert result.data['nodes']['pick' if kind == 'radio' else 'q']['result']['answer'] == expected


def hook_flow(tmp_path):
    definition = line({'id': 'reader', 'agent': 'reader', 'after': ['notify']})
    workspace = space(tmp_path, definition, hooks=dict(notify={'run': 'echo hello'}))
    return workspace


def test_trust_is_stored_once_and_invalidated_by_each_command_setting(tmp_path, monkeypatch):
    workspace = hook_flow(tmp_path)
    questions, commands = [], []
    monkeypatch.setattr(hooks, 'subprocess', SimpleNamespace(
        run=lambda cmd, **kw: (commands.append(cmd) or SimpleNamespace(returncode=0, stdout='', stderr='')),
        TimeoutExpired=subprocess.TimeoutExpired))
    rt = runtime(workspace, confirm=lambda q: questions.append(q) or True)
    for _ in range(2):
        assert engine.start(rt, 'plan', 'x', Options(new=True, yes=True)).data['status'] == 'done'
    assert len(questions) == 1 and len(commands) == 2
    trust = workspace.state / 'hooks-ok'
    spec = workspace.config.data['hooks']['notify']
    original = hooks.key(spec)
    assert trust.read_text().splitlines() == [original]
    assert all(hooks.key(spec | {k: v}) != original for k, v in [('run', 'echo other'), ('repo', 'api'), ('timeout', 1)])
    spec['timeout'] = 1
    engine.start(rt, 'plan', 'x', Options(new=True))
    assert len(questions) == 2 and len(trust.read_text().splitlines()) == 2


def test_no_terminal_skips_even_trusted_hooks_and_reports_it(tmp_path, monkeypatch):
    workspace = hook_flow(tmp_path)
    workspace.state.mkdir()
    (workspace.state / 'hooks-ok').write_text(hooks.key(workspace.config.data['hooks']['notify']) + '\n')
    monkeypatch.setattr(hooks, 'subprocess', SimpleNamespace(run=lambda *a, **kw: pytest.fail('host command ran')))
    result = engine.start(replace(runtime(workspace, confirm=lambda q: pytest.fail('prompted')), terminal=False),
                          'plan', 'x', Options(yes=True))
    assert result.data['status'] == 'done'
    assert any('no terminal' in e['text'] and 'did not run' in e['text'] for e in result.events())


def test_reminder_runs_only_during_a_terminal_prompt_and_stops_after_it(tmp_path, monkeypatch):
    definition = line()
    definition['on_wait'] = {'hook': 'notify', 'remind_every': 1}
    workspace = space(tmp_path, definition, hooks=dict(notify={}))
    run = engine.runs.new(workspace, 'plan', 'x', None, {'folder': str(tmp_path), 'repos': {}})
    flow = engine.Flow(runtime(workspace), run, definition, Options())
    notified = threading.Event()
    calls = []
    original_event = threading.Event

    class FastEvent(original_event):
        def wait(self, timeout=None):
            return super().wait(0.01 if timeout and timeout >= 60 else timeout)


    monkeypatch.setattr(engine.threading, 'Event', FastEvent)
    monkeypatch.setattr(hooks, 'run', lambda *a, **kw: (calls.append(kw) or notified.set() or True, ''))
    assert flow.prompt(lambda q: notified.wait(2) and 'answer', 'Q?') == 'answer'
    count = len(calls)
    assert count and all(c['allow_prompt'] is False for c in calls)
    flow.rt = replace(flow.rt, terminal=False)
    assert flow.prompt(lambda q: None, 'Q?') is None
    assert len(calls) == count


def test_trello_poll_filters_list_deduplicates_and_rejects_direct_start(tmp_path, monkeypatch):
    definition = line()
    definition['nodes'][0].update(on='trello', board='board', list='ready')
    workspace = space(tmp_path, definition)
    workspace.config.data['sources'] = {'board': {'kind': 'trello', 'via': 'a', 'board': 'id', 'list': 'all'}}
    collected = []

    def collect(ws, call, name, spec, me):
        collected.append(spec)
        return sources.Collected(name, [sources.Item('card:1', 'Task', 'https://trello.com/c/1', name, 'open')])

    monkeypatch.setattr(sources, 'collect', collect)
    rt = runtime(workspace)
    with pytest.raises(engine.FlowError, match='mush poll'):
        engine.start(rt, 'plan', 'x', Options())
    result = poll(rt, 'plan')
    assert len(result) == 1 and result[0].data['status'] == 'done'
    assert poll(rt, 'plan') == []
    assert collected[0]['list'] == 'ready'
    assert 'text' not in result[0].data['trigger']


@pytest.mark.parametrize('event', ['PR opened', 'PR comment', 'label added'])
def test_github_poll_filters_events_and_does_not_store_bodies(tmp_path, monkeypatch, event):
    definition = line()
    definition['nodes'][0].update(on='github', repo='acme/app', event=event)
    if event == 'label added':
        definition['nodes'][0]['label'] = 'ready'
    workspace = space(tmp_path, definition)
    pr = {'id': 1, 'title': 'Task', 'html_url': 'https://github.com/acme/app/pull/1', 'body': 'private body'}
    if event == 'label added':
        pr = {'id': 1, 'event': 'labeled', 'label': {'name': 'ready'}, 'issue': pr | {'pull_request': {'url': 'u'}}}
    other = dict(pr, id=2)
    if event == 'PR comment':
        other['html_url'] = 'https://github.com/acme/app/issues/2#comment'
    elif event == 'label added':
        other['label'] = {'name': 'other'}
    else:
        other = None
    commands = []
    monkeypatch.setattr(review, 'gh', lambda args, cwd: commands.append(args) or json.dumps([[pr] + ([other] if other else [])]))
    result = poll(runtime(workspace), 'plan')
    assert len(result) == 1 and result[0].data['status'] == 'done'
    assert poll(runtime(workspace), 'plan') == []
    assert '--paginate' in commands[0]
    assert 'private body' not in json.dumps(result[0].data)


def test_poll_cli_dry_run_makes_no_calls(tmp_path, monkeypatch, capsys):
    definition = line()
    definition['nodes'][0].update(on='github', repo='acme/app', event='PR opened')
    space(tmp_path, definition)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(review, 'gh', lambda *a: pytest.fail('dry run read GitHub'))
    assert cli.main(['--dry-run', 'poll', 'plan']) == 0
    assert 'would poll plan' in capsys.readouterr().out
