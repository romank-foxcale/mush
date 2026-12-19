"""One polling pass for a configured Start trigger. No background process."""

import hashlib
import json
from dataclasses import replace

from mush import review, sources, team
from mush.flows import engine, runs


def trello(rt, node):
    table = rt.workspace.config.data.get('sources', {})
    matches = [(name, spec) for name, spec in table.items() if sources.kind_of(name, spec) == 'trello'
               and (name == node['board'] or spec.get('board') == node['board'])]
    if len(matches) != 1:
        raise engine.FlowError('the Trello trigger board must match exactly one configured Trello source')
    name, spec = matches[0]
    # Keep the source's privacy and model restrictions; the trigger narrows its list.
    result = sources.collect(rt.workspace, rt.call, name, {**spec, 'list': node['list']},
                             team.whoami(rt.workspace.config.data))
    if result.errors:
        raise engine.FlowError('; '.join(result.errors))
    return [{'id': item.id, 'title': item.title, 'link': item.link} for item in result.items
            if item.status in ('open', 'doing', 'unknown')]


def github(rt, node):
    repo = node['repo']
    if not repo or repo.startswith('-') or len(repo.split('/')) != 2 or any(p in ('', '.', '..') for p in repo.split('/')):
        raise engine.FlowError('a GitHub trigger repo must be owner/repo')
    event = node['event']
    endpoint = 'pulls?state=open' if event == 'PR opened' else 'issues/comments' if event == 'PR comment' else 'issues/events'
    raw = review.gh(['api', '--paginate', '--slurp', f'repos/{repo}/{endpoint}'], rt.workspace.root)
    try:
        pages = json.loads(raw)
        items = [item for page in pages for item in page]
        result = []
        for item in items:
            if event == 'PR opened':
                title, link = item['title'], item['html_url']
            elif event == 'PR comment':
                link = item['html_url']
                if '/pull/' not in link:
                    continue
                title = f"PR comment in {repo} ({item['id']})"
            else:
                if (item.get('event') != 'labeled' or item.get('label', {}).get('name') != node['label']
                        or not item.get('issue', {}).get('pull_request')):
                    continue
                title, link = item['issue']['title'], item['issue']['html_url']
            result.append({'id': str(item['id']), 'title': title, 'link': link})
        return result
    except (ValueError, KeyError, TypeError) as error:
        raise engine.FlowError(f'invalid GitHub trigger reply: {type(error).__name__}') from None


def resolve(rt, name):
    """A routine by its hook name or its flow name -> (flow, hook name or None)."""
    hook = rt.workspace.config.data.get('hooks', {}).get(name)
    if isinstance(hook, dict) and hook.get('flow'):
        return hook['flow'], name
    return name, None


def routine(rt, flow, event, text, opts=None):
    """Start a routine (plans/hooks-ui.md): a hook with `flow` on routine.manual or routine.timer. `flow` is the
    hook's name or its flow's name. Only the person (`mush run`) or a timer (`mush poll`) starts it; an agent never does."""
    from datetime import datetime
    from mush import triggers
    flow, hook = resolve(rt, flow)
    names = [hook] if hook else triggers.routine_hooks(rt.workspace.config, flow, event)
    if hook and hook not in triggers.routine_hooks(rt.workspace.config, flow, event):
        raise engine.FlowError(f"hook {hook} is off or does not listen to {event}")
    if not names:
        raise engine.FlowError(f"{flow} is not a routine for {event}: add a hook with flow = \"{flow}\" and "
                               f"on = [\"{event}\"]")
    when = datetime.now().isoformat(timespec='minutes')
    task = text.strip() or f"routine {flow} ({event}, {when})"
    return engine.start(rt, flow, task, replace(opts or engine.Options(), new=True),
                        {'trigger': event, 'hook': names[0], 'event': {'event': event, 'text': text.strip(), 'time': when}})


def poll(rt, flow, opts=None, dry_run=False):
    from mush import triggers
    name = flow
    flow, hook = resolve(rt, flow)
    definition = engine.load_graph(rt.workspace, flow)
    node = next(n for n in definition['nodes'] if 'start' in n)
    service = node.get('on', 'manual')
    timer = triggers.routine_hooks(rt.workspace.config, flow, 'routine.timer')
    if hook or timer or isinstance(service, list):   # a routine on a timer: each pass starts one run (cron or Task Scheduler calls it)
        if not (hook in timer if hook else timer):
            raise engine.FlowError(f"mush poll {name}: no hook starts it on routine.timer")
        flow = name if hook else flow
        if dry_run:
            rt.say(f'would start the routine {flow} once (routine.timer)')
            return []
        return [routine(rt, flow, 'routine.timer', '', opts)]
    if service == 'manual':
        raise engine.FlowError('mush poll needs a Trello, GitHub or routine.timer Start trigger')
    if dry_run:
        rt.say(f'would poll {flow}: {service}; one pass, no writes or model calls')
        return []
    fingerprint = hashlib.sha256(json.dumps(node, sort_keys=True).encode('utf-8')).hexdigest()[:16]
    folder = rt.workspace.state / 'poll'
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f'{flow}-{fingerprint}.json'
    # Concurrent scheduler invocations must not start two runs for one event.
    guard = folder / f'{flow}.lock'
    try:
        lock = guard.open('x', encoding='utf-8')
    except FileExistsError:
        raise engine.FlowError(f'{flow} is already being polled; remove {guard} only if its process ended') from None
    try:
        with lock:
            seen = set(json.loads(path.read_text(encoding='utf-8'))) if path.is_file() else set()
            items = trello(rt, node) if service == 'trello' else github(rt, node)
            # Run state closes the gap between starting a run and saving the poll cursor.
            known = {r.data['trigger']['id'] for r in runs.all_runs(rt.workspace)
                     if r.data.get('trigger', {}).get('key') == fingerprint and r.data['flow'] == flow}
            started = []
            for item in items:
                if item['id'] in seen:
                    continue
                if item['id'] not in known:
                    trigger = {'on': service, 'key': fingerprint, 'id': item['id']}
                    task = item['title'] + '\n' + item['link']
                    started.append(engine.start(rt, flow, task, replace(opts or engine.Options(), new=True),
                                                {'trigger': trigger}))
                seen.add(item['id'])
                tmp = path.with_suffix('.tmp')
                tmp.write_text(json.dumps(sorted(seen)), encoding='utf-8', newline='\n')
                tmp.replace(path)
            rt.say(f'{flow}: polled {service} once; {len(started)} run(s) started')
            return started
    finally:
        guard.unlink(missing_ok=True)
