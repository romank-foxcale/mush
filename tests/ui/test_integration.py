"""Phase 3 contracts: disk conflicts, built-in flows, packaged helpers and CLI."""

import json
import time
import tomllib
from pathlib import Path

import pytest

from mush import agents, cli, config, tomledit as te
from mush.ui import adapt, assist, catalog, server, state
from tests.ui.test_agent_ui import live, toml_file


def test_flow_panel_does_not_offer_global_model_or_language_settings():
    page = (Path(__file__).parents[2] / 'mush' / 'ui' / 'static' / 'index.html').read_text(encoding='utf-8')
    assert 'function drawFlowSettings()' not in page
    assert 'Click a node to see its settings here.' not in page
    assert 'id="npanel"' in page and 'npanel hidden' in page


def test_adapted_flow_can_be_saved_without_overriding_builtin(live):
    call, path = live
    view = call('GET', '/api/state')[1]
    original = next(f for f in view['flows'] if f['name'] == 'fix' and f.get('builtin'))
    status, result = call('POST', '/api/flows', {
        'base': view['base'], 'name': 'fix-test-adapted', 'spec': original['spec']})
    assert status == 200, result
    flows = result['state']['flows']
    assert next(f for f in flows if f['name'] == 'fix')['builtin']
    assert next(f for f in flows if f['name'] == 'fix-test-adapted')['spec'] == original['spec']
    assert 'fix' not in tomllib.loads(path.read_text(encoding='utf-8')).get('flows', {})


@pytest.mark.parametrize('method,url,body', [
    ('POST', '/api/models', {}), ('PUT', '/api/agents/writer', {}),
    ('DELETE', '/api/models/claude', None), ('PUT', '/api/style', {}),
    ('PUT', '/api/skills', {}), ('POST', '/api/hooks', {}),
    ('POST', '/api/repos', {}), ('POST', '/api/mushers', {}),
    ('PUT', '/api/gates/app', {}), ('POST', '/api/prompts', {}),
    ('PUT', '/api/prompts/debugger', {}), ('DELETE', '/api/prompts/debugger', None),
    ('POST', '/api/skill/new', {}), ('POST', '/api/skill/customize', {}),
    ('PUT', '/api/skill?ref=project:debug', {}),
    ('DELETE', '/api/skill?ref=project:debug', None),
    ('POST', '/api/flows/fix/customize', {}), ('PUT', '/api/mushers/roman', {}),
    ('DELETE', '/api/mushers/roman', None), ('PUT', '/api/workspace', {}), ('POST', '/api/flows/fix/builtin', {}),
    ('POST', '/api/agent-design/diagnose', {}), ('POST', '/api/agent-design/prompt-author', {}),
    ('POST', '/api/agent-design/agent-review', {}), ('POST', '/api/agent-design/agent-evaluate', {}),
])
def test_every_write_requires_base(live, method, url, body):
    call, path = live
    before = path.read_bytes()
    status, reply = call(method, url, body)
    assert status == 400 and 'base is required' in reply['errors'][0]['message']
    assert path.read_bytes() == before


def test_changed_file_refuses_api_write(live):
    call, path = live
    base = call('GET', '/api/state')[1]['base']
    external = path.read_bytes() + b'\n# an external edit\n'
    path.write_bytes(external)
    status, reply = call('POST', '/api/models', {'base': base, 'name': 'new', 'spec': {'cli': 'claude', 'model': 'm'}})
    assert status == 409 and 'reload the page' in reply['errors'][0]['message']
    assert path.read_bytes() == external


def test_save_rechecks_after_temp_file_is_written(tmp_path, monkeypatch):
    path = tmp_path / 'mush.toml'
    old = b'# original\n'
    path.write_bytes(old)
    external = b'# another editor\n'
    real_fsync = te.os.fsync
    def changed(fd):
        real_fsync(fd)
        path.write_bytes(external)
    monkeypatch.setattr(te.os, 'fsync', changed)
    with pytest.raises(te.WriteConflict) as error:
        te.save(path, old, False, '# UI edit\n')
    assert error.value.status == 409 and path.read_bytes() == external
    assert not list(tmp_path.glob('*.tmp'))


def test_sidecar_replace_rechecks_the_config(tmp_path, monkeypatch):
    path, prompt = tmp_path / 'mush.toml', tmp_path / 'prompt.md'
    path.write_bytes(b'# config\n')
    prompt.write_bytes(b'old')
    real_fsync = te.os.fsync
    def changed(fd):
        real_fsync(fd)
        path.write_bytes(b'# changed\n')
    monkeypatch.setattr(te.os, 'fsync', changed)
    with pytest.raises(te.WriteConflict), te.write_guard(path, {'base': te.digest(path.read_bytes())}):
        te.atomic_write(prompt, b'new')
    assert prompt.read_bytes() == b'old'


@pytest.mark.parametrize('old', [
    '[agents]\na = {cli="claude", model="m"}\n',
    '[roles]\nwrite="a"\n', '[style]\nfile="plain"\n',
    '[flows.build]\nagent="a"\n',
])
def test_old_format_refused_with_migrate(live, old):
    call, path = live
    path.write_text(old, encoding='utf-8')
    reply = call('GET', '/api/state')[1]
    assert 'mush migrate' in reply['problem']
    status, body = call('POST', '/api/models', {'base': reply['base'], 'name': 'x', 'spec': {'cli': 'claude', 'model': 'm'}})
    assert status == 422 and 'mush migrate' in body['errors'][0]['message']
    assert path.read_text(encoding='utf-8') == old


def test_builtin_customize_preserves_settings_and_other_blocks(live):
    call, path = live
    before = path.read_bytes() + b'\n[flows.fix]\ncouncil = false\nsolo_model = "claude"\n'
    path.write_bytes(before)
    view = call('GET', '/api/state')[1]
    built = next(f for f in view['flows'] if f['name'] == 'fix')
    assert built['builtin'] and built['spec']['council'] is False
    assert built['spec']['solo_model'] == 'claude' and path.read_bytes() == before
    status, reply = call('POST', '/api/flows/fix/customize', {'base': view['base']})
    assert status == 200, reply
    after = tomllib.loads(path.read_text(encoding='utf-8'))
    assert after['flows']['fix']['council'] is False
    assert config.problems(after, path.parent) == []
    assert path.read_bytes().startswith(before.split(b'[flows.fix]')[0])
    assert not next(f for f in reply['state']['flows'] if f['name'] == 'fix').get('builtin')


def test_active_runs_are_listed_without_changing_them(toml_file):
    folder = toml_file.parent / '.mush' / 'runs' / 'run1'
    folder.mkdir(parents=True)
    raw = json.dumps({'id': 'run1', 'flow': 'build', 'status': 'waiting'})
    (folder / 'state.json').write_text(raw, encoding='utf-8')
    view = state.state(toml_file)
    assert view['active_runs'] == [{'id': 'run1', 'flow': 'build', 'status': 'waiting'}]
    assert (folder / 'state.json').read_text(encoding='utf-8') == raw


@pytest.mark.parametrize('name', ['build', 'fix', 'plan', 'review'])
def test_every_builtin_can_be_customized_and_edited(live, name):
    call, path = live
    path.write_text('[models.a]\ncli="claude"\nmodel="m"\n', encoding='utf-8')
    view = call('GET', '/api/state')[1]
    status, reply = call('POST', f'/api/flows/{name}/customize', {'base': view['base']})
    assert status == 200, reply
    selected = next(f for f in reply['state']['flows'] if f['name'] == name)
    selected['spec'].update(council=False, solo_model='a', comments='Japanese')
    status, reply = call('PUT', f'/api/flows/{name}', {'base': reply['state']['base'], 'spec': selected['spec']})
    assert status == 200, reply
    assert config.problems(tomllib.loads(path.read_text(encoding='utf-8')), path.parent) == []


def test_model_rename_updates_agent_defaults_and_flow_settings(toml_file):
    from mush.ui.forms import run_op, used_by
    original = ('[models.a]\ncli="claude"\nmodel="m"\n\n'
                '[agents.critique]\nprompt="builtin:critique"\nmodel=["a", "a"]\n\n'
                '[flows.review]\ncouncil=false\nsolo_model="a"\ncomments="Japanese"\n')
    data = tomllib.loads(original)
    assert used_by(data, 'models', 'a') == {'agents': ['critique'], 'flows': ['review']}
    result = run_op(original, 'models', 'edit', 'a', {'new_name': 'b', 'spec': data['models']['a']}, toml_file.parent)
    assert result.ok, result.errors
    after = tomllib.loads(result.text)
    assert after['agents']['critique']['model'] == ['b', 'b']
    assert after['flows']['review']['solo_model'] == 'b'
    assert after['flows']['review']['comments'] == 'Japanese'


def test_gate_assistant_checks_its_draft_with_config(tmp_path):
    reply = json.dumps({'targets': [{'target': 'linux', 'env': 'none', 'check': ['pytest -q']}], 'notes': 'Run tests'})
    draft = assist.assist_draft(reply, '', tmp_path)
    assert draft['targets'][0]['check'] == ['pytest -q']
    bad = reply.replace('"none"', '"unknown"')
    with pytest.raises(adapt.AdaptError, match='gate rules'):
        assist.assist_draft(bad, '', tmp_path)


@pytest.mark.parametrize('helper', ['adapt', 'gate'])
def test_ui_helpers_use_host_subscription_cli(toml_file, monkeypatch, helper):
    seen = []
    monkeypatch.setattr(adapt, 'run_job', lambda job, work: work('unused'))
    monkeypatch.setattr(adapt, 'fetch_content', lambda url: 'Source text')
    def host_run(job, spec, prompt, timeout):
        seen.append((spec, prompt, timeout))
        return '---\nname: adapted\n---\nBody'
    monkeypatch.setattr('mush.ui.host_text.run', host_run)
    monkeypatch.setattr(agents, 'call', lambda *args: pytest.fail('UI helper used the container agent runner'))
    monkeypatch.setattr(assist, 'assist_draft', lambda answer, repo, root: {'answer': answer})
    job = {'state': 'running'}
    if helper == 'adapt':
        adapt.adapt_job(job, toml_file, 'https://example.com', {}, 'claude', 'Write skills', 'adapted')
    else:
        assist.assist_job(job, toml_file, '', {}, 'claude', 'Draft a gate')
    assert job['state'] == 'done' and len(seen) == 1
    spec, prompt, timeout = seen[0]
    assert spec['cli'] == 'claude' and spec['model'] == 'claude-opus-5-5'
    assert prompt and timeout == adapt.ADAPT_TIMEOUT


def test_cancelled_call_cannot_publish_a_draft(toml_file, monkeypatch):
    job = {'state': 'running'}
    def call(*args):
        job['state'] = 'cancelled'
        return 'late result'
    monkeypatch.setattr('mush.ui.host_text.run', call)
    assert adapt.model_run(job, toml_file, 'claude', 'Prompt') is None
    assert job['state'] == 'cancelled'


def test_catalog_combines_defaults_and_user_models(tmp_path, monkeypatch):
    local = tmp_path / '.mush'
    local.mkdir()
    (local / 'models.toml').write_text('[cli]\nclaude=["my-model"]\n', encoding='utf-8')
    monkeypatch.setattr(Path, 'home', lambda: tmp_path)
    data, error = catalog.read_catalog()
    assert not error and 'my-model' in data['cli']['claude']
    assert 'claude-opus-5-5' in data['cli']['claude']


def test_ui_cli_uses_workspace_and_has_no_default_supervisor(toml_file, monkeypatch):
    nested = toml_file.parent / 'nested'
    nested.mkdir()
    monkeypatch.chdir(nested)
    seen = []
    monkeypatch.setattr(server, 'run', lambda *args, **kwargs: seen.append((args, kwargs)) or 0)
    assert cli.main(['ui', '--port', '18892']) == 0
    assert seen == [((toml_file, 18892, False), {'dry_run': False})]


def test_package_resources_are_readable():
    from importlib.resources import files
    root = files('mush.ui')
    assert root.joinpath('static/index.html').read_bytes().startswith(b'<!doctype html>')
    for name in server.ICONS:
        assert root.joinpath('static/icons', name).read_bytes().startswith(b'\x89PNG')
    assert tomllib.loads(root.joinpath('models.toml').read_text(encoding='utf-8'))['cli']


# --- mushers section and "back to built-in" -------------------------------------------------------------------
HUB = (
    '# hub\n[models.a]\ncli = "claude"\nmodel = "m"\n\n'
    '[repos]\napi = { url = "github.com/acme/api" }   # the api\n\n'
    '[mushers]\nroman = { github = "roman-x" }   # me\n\n'
    '[workspace]\nlead = "roman"\n\n'
    '[areas]\napi = { repo = "api", lead = "roman" }\n'
)


def view_base(call):
    return call('GET', '/api/state')[1]['base']


def test_delete_repo_anyway_resets_what_named_it(live):
    call, path = live
    path.write_bytes((HUB.replace('[repos]\napi = { url = "github.com/acme/api" }   # the api\n',
                                  '[repos]\napi = { url = "github.com/acme/api" }   # the api\n'
                                  'web = { url = "github.com/acme/web", after = ["api"] }\n')
                      + 'db  = { in = "api", paths = ["db/"] }\n'
                      + 'ui  = { repo = "web", lead = "roman" }\n'
                      + '\n[hooks.lint]\nrun = "make lint"\nrepo = "api"\n'
                      + '\n[gates.api]\nenv   = "docker"\nimage = "python:3.13"\ncheck = ["pytest"]\n'
                      + '\n[flows.ship]\nnodes = [\n'
                        '  { id = "start", start = true, on = "github", repo = "api", event = "PR opened" },\n'
                        '  { id = "done", end = true },\n]\nedges = [\n  { from = "start", to = "done" },\n]\n'
                      ).encode('utf-8'))
    status, reply = call('DELETE', '/api/repos/api', {'base': view_base(call)})
    assert status == 409 and reply['used_by']['areas'] == ['api'] and reply['used_by']['repos'] == ['web']
    assert reply['used_by']['hooks'] == ['lint'] and 'api = {' in path.read_text(encoding='utf-8')
    status, reply = call('DELETE', '/api/repos/api?force=1', {'base': view_base(call)})
    assert status == 200, reply
    text = path.read_text(encoding='utf-8')
    data = tomllib.loads(text)
    assert set(data['repos']) == {'web'} and 'after' not in data['repos']['web']
    assert set(data['areas']) == {'ui'}  # `api` and `db` inside it are gone
    assert data['hooks']['lint'] == {'run': 'make lint'}
    assert 'gates' not in data
    assert data['flows']['ship']['nodes'][0] == {'id': 'start', 'start': True}  # a manual start now
    assert config.problems(data, path.parent) == []


def hub(call, path):
    path.write_bytes(HUB.encode('utf-8'))
    return call('GET', '/api/state')[1]


def test_musher_add_edit_delete_and_refusals(live):
    call, path = live
    view = hub(call, path)
    row = view['mushers']['items'][0]
    assert row['id'] == 'roman' and row['workspace_lead'] and row['leads'][0]['area'] == 'api'
    status, reply = call('POST', '/api/mushers', {'base': view['base'], 'id': 'ana', 'github': 'ana-x'})
    assert status == 200, reply
    assert [m['id'] for m in reply['state']['mushers']['items']] == ['roman', 'ana']
    assert 'ana = { github = "ana-x" }' in path.read_text(encoding='utf-8')
    status, reply = call('PUT', '/api/mushers/ana', {'base': reply['state']['base'], 'github': 'ana-y', 'new_id': 'anna'})
    assert status == 200, reply
    assert 'anna = { github = "ana-y" }' in path.read_text(encoding='utf-8')
    base = reply['state']['base']
    status, reply = call('PUT', '/api/mushers/roman', {'base': base, 'github': 'roman-x', 'new_id': 'rom'})
    assert status == 409 and 'cannot rename' in reply['errors'][0]['message']
    status, reply = call('PUT', '/api/mushers/roman', {'base': base, 'github': 'rx'})   # a login change is fine
    assert status == 200 and '# me' in path.read_text(encoding='utf-8')
    status, reply = call('DELETE', '/api/mushers/anna', {'base': reply['state']['base']})
    assert status == 200, reply
    assert 'anna' not in path.read_text(encoding='utf-8')
    assert config.problems(tomllib.loads(path.read_text(encoding='utf-8')), path.parent) == []
    status, reply = call('DELETE', '/api/mushers/roman', {'base': reply['state']['base']})
    assert status == 409 and reply['used_by']['areas'] == ['api'] and reply['used_by']['workspace'] == ['lead']
    status, reply = call('DELETE', '/api/mushers/roman?force=1', {'base': view_base(call)})
    assert status == 200, reply   # the areas they led lose `lead`; the workspace lead goes back to the default
    text = path.read_text(encoding='utf-8')
    assert 'roman' not in text and 'api = { repo = "api" }' in text
    assert config.problems(tomllib.loads(text), path.parent) == []


def test_workspace_lead_change(live):
    call, path = live
    view = hub(call, path)
    status, reply = call('POST', '/api/mushers', {'base': view['base'], 'id': 'ana'})
    status, reply = call('PUT', '/api/workspace', {'base': reply['state']['base'], 'lead': 'ana'})
    assert status == 200, reply
    assert reply['state']['mushers']['workspace_lead'] == 'ana'
    assert 'lead = "ana"' in path.read_text(encoding='utf-8')
    status, bad = call('PUT', '/api/workspace', {'base': reply['state']['base'], 'lead': 'nobody'})
    assert status == 422 and 'unknown musher' in bad['errors'][0]['message']
    status, reply = call('PUT', '/api/workspace', {'base': reply['state']['base'], 'lead': ''})
    assert status == 200 and '[workspace]' not in path.read_text(encoding='utf-8')


def test_delete_workspace_lead_clears_it(live):
    call, path = live
    view = hub(call, path)
    status, reply = call('POST', '/api/mushers', {'base': view['base'], 'id': 'ana'})
    status, reply = call('PUT', '/api/workspace', {'base': reply['state']['base'], 'lead': 'ana'})
    assert status == 200 and 'lead = "ana"' in path.read_text(encoding='utf-8')
    status, reply = call('DELETE', '/api/mushers/ana', {'base': reply['state']['base']})
    assert status == 409 and reply['used_by']['workspace'] == ['lead'] and 'ana' in path.read_text(encoding='utf-8')
    status, reply = call('DELETE', '/api/mushers/ana?force=1', {'base': view_base(call)})
    assert status == 200, reply
    text = path.read_text(encoding='utf-8')
    assert 'ana' not in text and '[workspace]' not in text
    assert reply['state']['mushers']['workspace_set'] is False
    assert config.problems(tomllib.loads(text), path.parent) == []
    status, reply = call('PUT', '/api/workspace', {'base': reply['state']['base'], 'lead': 'roman'})
    assert status == 200 and 'lead = "roman"' in path.read_text(encoding='utf-8')
    assert config.problems(tomllib.loads(path.read_text(encoding='utf-8')), path.parent) == []


def test_back_to_builtin_removes_only_that_block(live):
    call, path = live
    view = hub(call, path)
    status, reply = call('POST', '/api/flows/fix/customize', {'base': view['base']})
    assert status == 200, reply
    customized = path.read_bytes()
    assert b'[flows.fix]' in customized
    status, reply = call('POST', '/api/flows/fix/builtin', {'base': reply['state']['base']})
    assert status == 200, reply
    assert path.read_bytes() == HUB.encode('utf-8')   # the rest is byte for byte
    fix = next(f for f in reply['state']['flows'] if f['name'] == 'fix')
    assert fix['builtin']


def test_back_to_builtin_refusals(live):
    call, path = live
    view = hub(call, path)
    status, reply = call('POST', '/api/flows/nope/builtin', {'base': view['base']})
    assert status == 404 and 'not a built-in' in reply['errors'][0]['message']
    status, reply = call('POST', '/api/flows/fix/builtin', {'base': view['base']})   # built-in, not customized
    assert status == 409
    custom = HUB + '\n[flows.mine]\nnodes = []\n'
    path.write_bytes(custom.encode('utf-8'))
    base = call('GET', '/api/state')[1]['base']
    status, reply = call('POST', '/api/flows/mine/builtin', {'base': base})
    assert status == 404 and path.read_bytes() == custom.encode('utf-8')
    status, reply = call('POST', '/api/flows/build/customize', {'base': base})
    assert status == 200
    run = path.parent / '.mush' / 'runs' / 'r1'
    run.mkdir(parents=True)
    (run / 'state.json').write_text(json.dumps({'id': 'r1', 'flow': 'build', 'status': 'waiting'}), encoding='utf-8')
    before = path.read_bytes()
    status, reply = call('POST', '/api/flows/build/builtin', {'base': reply['state']['base']})
    assert status == 409 and reply['used_by']['runs'] == ['r1'] and 'waiting or running' in reply['errors'][0]['message']
    assert path.read_bytes() == before


def test_page_menu_splits_setup_into_pages(live):
    call, _ = live
    page = call('GET', '/')[1].decode('utf-8')
    assert 'data-tab="gates"' not in page and '>Connections<' not in page
    for tab in ('models', 'sources', 'team', 'flow'):
        assert f'data-tab="{tab}"' in page and f'id="tab-{tab}"' in page
    for tab in ('hooks', 'accounts', 'usage', 'repos'):   # hooks: Flows tab; accounts and usage: Models tab; repos: Sources tab
        assert f'data-tab="{tab}"' not in page and f'id="tab-{tab}"' not in page
    for section in ('sec-github', 'sec-repos', 'sec-gates', 'sec-mushers', 'id="f-back"', 'id="f-mode"'):
        assert section in page
    sources = page.split('id="tab-sources"')[1].split('</section>')[0]
    assert all(f'id="sec-{s}"' in sources for s in ('repos', 'gates', 'trello', 'slack', 'notion'))
    assert 'repos: "sources", gates: "sources"' in page   # the old links #repos and #gates still open their section
    assert page.count('id="h-add"') == 1 and 'id="m-add"' not in page


def test_agents_are_containers_and_prompts_are_dev_only_contracts(live):
    """Phase 4: no Prompts page in the menu (only Contracts in dev mode); the agent has a role line and its own prompt
    sits in a fold for the earlier shape; the node panel has the type, its judges, the task and the inputs."""
    call, _ = live
    page = call('GET', '/')[1].decode('utf-8')
    assert 'data-tab="prompts" class="devonly"' in page and '>Prompts<' not in page
    assert 'id="a-role"' in page and 'id="a-legacy"' in page and 'id="a-ports"' in page
    assert page.index('id="a-legacy"') < page.index('id="a-prompt"') < page.index('id="a-output"')
    assert 'group("Presets"' not in page and 'Save as preset' not in page   # no presets
    for part in ('function taskFields', 'Judges (what the members wrote', '+ Input', 'const JUDGE_TASK', 'id="f-showinputs"',
                 'function drawInputs', 'function subPop', '"Hooks and repeat"', 'id="n-dup"', 'Detach: copy its settings'):
        assert part in page, part
    state = call('GET', '/api/state')[1]
    assert state['types'][:2] == ['plan', 'draft'] and 'diagnoses' in state['judges']
    assert state['type_skills']['judge:diagnoses'] == ['judge'] and state['type_skills']['review'] == ['review']
    assert state['default_agents']['agent'] == {'tools': 'read'}   # the blank Agent of the palette


def test_reply_style_has_its_own_page(live):
    call, _ = live
    page = call('GET', '/')[1].decode('utf-8')
    assert 'data-tab="prompts"' in page and 'data-tab="style"' in page
    assert page.index('id="tab-style"') < page.index('id="sec-style"') < page.index('id="tab-models"')
    assert 'id="sec-prompts"' in page
    assert '#p-list { overflow-y:auto;' in page


def test_source_editor_saves_locations_and_preserves_other_fields(live):
    call, path = live
    path.write_text(path.read_text(encoding='utf-8') +
                    '\n[sources.chat]\nkind = "slack"\nvia = "claude"\nchannels = { "#old" = "api" }\nsince = "7d"\n',
                    encoding='utf-8')
    base = call('GET', '/api/state')[1]['base']
    status, result = call('POST', '/api/sources', {'base': base, 'name': 'chat', 'kind': 'slack',
                                                    'via': 'claude', 'location': '#old\n#new'})
    assert status == 200, result
    saved = tomllib.loads(path.read_text(encoding='utf-8'))['sources']['chat']
    assert saved['channels'] == {'#old': 'api', '#new': ''}
    assert saved['since'] == '7d'
    base = result['state']['base']
    status, result = call('POST', '/api/sources', {'base': base, 'name': 'board', 'kind': 'trello',
                                                    'label': 'Project board', 'via': 'claude', 'location': 'https://trello.com/b/example'})
    assert status == 200, result
    assert tomllib.loads(path.read_text(encoding='utf-8'))['sources']['board']['board'] == 'https://trello.com/b/example'
    assert next(s for s in result['state']['sources'] if s['name'] == 'board')['label'] == 'Project board'
    status, result = call('POST', '/api/sources', {'base': result['state']['base'], 'name': 'notes',
                              'kind': 'notion', 'label': 'Team notes', 'via': 'claude', 'location': 'https://notion.so/example'})
    assert status == 200, result
    assert next(s for s in result['state']['sources'] if s['name'] == 'notes')['label'] == 'Team notes'
    status, duplicate = call('POST', '/api/sources', {'base': result['state']['base'], 'name': 'board',
                            'kind': 'trello', 'create': True, 'via': 'claude', 'location': 'https://trello.com/b/other'})
    assert status == 422 and not duplicate['ok']
    status, result = call('POST', '/api/sources', {'base': result['state']['base'], 'name': 'board',
                                                    'kind': 'trello', 'delete': True})
    assert status == 200, result
    assert 'board' not in tomllib.loads(path.read_text(encoding='utf-8'))['sources']
    assert 'chat' in tomllib.loads(path.read_text(encoding='utf-8'))['sources']


def test_the_task_template_and_skip_reasons_reach_the_page(live):
    """S9 and S10 in the UI: the 5 parts of the task template in the state, the template editor of a step task, the
    skip reasons and the Skipped list of the run view."""
    call, _ = live
    page = call('GET', '/')[1].decode('utf-8')
    for part in ('function taskTemplateParts', '...taskTemplateParts(task, check)', 'function skippedList',
                 'id="act-task"', 'id="act-skips"', 'Skipped steps of the job', 'run.skips'):
        assert part in page, part
    state = call('GET', '/api/state')[1]
    assert [f[0] for f in state['task_template']] == ['Goal', 'Known', 'Constraints', 'Done when', 'Proof']
