"""The deliberately small set of Connect operations supported without a polling process."""

from mush import review, sources, team
from mush.flows.engine import Stop


def only_new(flow, node, result):
    """`since = "last run"`: only the items this node did not see in an earlier run of the flow. The seen ids are kept
    in `.mush/routines/<flow>-<node>.json` (ids only, never the text)."""
    import json
    folder = flow.ws.state / 'routines'
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / f"{flow.data['flow']}-{node['id']}.json"
    seen = set(json.loads(path.read_text(encoding='utf-8'))) if path.is_file() else set()
    new = [i for i in result['items'] if str(i.get('id')) not in seen]
    tmp = path.with_suffix('.tmp')
    tmp.write_text(json.dumps(sorted(seen | {str(i.get('id')) for i in result['items']})), encoding='utf-8', newline='\n')
    tmp.replace(path)
    text = "\n".join(f"- {i.get('title')} ({i.get('link')})" for i in new) or "Nothing new since the last run."
    return {**result, 'items': new, 'text': text, 'seen_before': len(result['items']) - len(new)}


def slack_source(flow, node):
    """The configured Slack source a node uses: its `target`, else the only Slack source of the workspace."""
    table = flow.config.data.get('sources', {})
    target = node.get('target')
    if target:
        spec = table.get(target)
        if not spec or sources.kind_of(target, spec) != 'slack':
            raise Stop('failed', f'Connect target {target!r} must name a configured Slack source')
        return target, spec
    found = [(n, s) for n, s in table.items() if sources.kind_of(n, s) == 'slack']
    if len(found) != 1:
        raise Stop('failed', 'set the Connect target to the Slack source to use: the workspace has '
                             f'{len(found)} Slack source(s)')
    return found[0]


def slack_write(flow, node):
    """Post the latest text of the run to each channel of the node, each after the person's yes (never --yes)."""
    if node.get('write') != ['message']:
        raise Stop('failed', f"node {node['id']}: only a Slack message can be posted; a reply has no runtime")
    name, spec = slack_source(flow, node)
    body = flow.latest('text') or flow.latest('verdict') or flow.latest('summary') or flow.data['task']
    links = {}
    for channel in node.get('channels') or []:
        flow.rt.say(f'Slack message to {channel}:\n\n{body}')
        with flow.question_lock:
            flow.ask_person(node['id'], f'post this exact message to {channel}?', False)
        try:
            links[channel] = sources.post_message(flow.ws, flow.rt.call, name, spec, channel, body)
        except sources.SourceError as error:
            raise Stop('failed', str(error)) from None
    return {'links': links, 'text': '\n'.join(f'{c}: {u}' for c, u in links.items())}


def slack_read(flow, node):
    """Read a configured Slack source (`slack_source`); only ids, titles and links are kept."""
    target, spec = slack_source(flow, node)
    result = sources.collect(flow.ws, flow.rt.call, target, spec, team.whoami(flow.config.data))
    items = [{'id': i.id, 'title': i.title, 'link': i.link} for i in result.items]
    return {'items': items, 'errors': result.errors,
            'text': "\n".join(f"- {i['title']} ({i['link']})" for i in items) or "Nothing new."}


def run(flow, node):
    target = node.get('target', '')
    writes = node.get('write', [])
    service = node['connect']
    if service == 'trello':
        spec = flow.config.data.get('sources', {}).get(target)
        if not spec or sources.kind_of(target, spec) != 'trello':
            raise Stop('failed', f'Connect target {target!r} must name a configured Trello source')
        if writes and writes != ['card']:
            raise Stop('failed', 'only Trello card creation is supported in phase 2')
        if writes:
            task = sources.Task('flow:' + flow.run.id, flow.data['task'][:100], 'local', 'open', [], None, [])
            flow.rt.say(sources.card_prompt(target, spec, task))
            with flow.question_lock:
                flow.ask_person(node['id'], 'create this exact Trello card?', False)
            return {'link': sources.write_card(flow.ws, flow.rt.call, target, spec, task)}
        result = sources.collect(flow.ws, flow.rt.call, target, spec, team.whoami(flow.config.data))
        # Keep only the same identifiers that mush next stores; never collected conversation bodies.
        return {'items': [{'id': i.id, 'title': i.title, 'link': i.link} for i in result.items],
                'errors': result.errors}
    if not target or target.startswith('-'):
        raise Stop('failed', 'a GitHub Connect needs a repo or PR target')
    result = {}
    for item in node.get('read', []):
        commands = {'PR': ['pr', 'view', target, '--json', 'number,title,url'],
                    'PR comments': ['pr', 'view', target, '--json', 'comments'],
                    'issues': ['issue', 'list', '--repo', target, '--json', 'number,title,url'],
                    'CI status': ['pr', 'checks', target]}
        # Read bodies may be used in this call, but are not saved into run state.
        text = review.gh(commands[item], flow.folder)
        if item != 'PR comments':
            result[item] = text
    for item in writes:
        body = flow.latest('text') or flow.latest('verdict') or flow.latest('instructions') or flow.data['task']
        flow.rt.say(f'GitHub {item}: {target}\nTitle: {flow.data["task"]}\n\n{body}')
        with flow.question_lock:
            flow.ask_person(node['id'], f'publish this GitHub {item}?', False)
        path = flow.run.folder / f"connect-{node['id']}.md"
        path.write_text(body, encoding='utf-8', newline='\n')
        commands = {'open PR': ['pr', 'create', '--repo', target, '--title', flow.data['task'], '--body-file', str(path)],
                    'comment': ['pr', 'comment', target, '--body-file', str(path)],
                    'review': ['pr', 'review', target, '--comment', '--body-file', str(path)]}
        result[item] = review.gh(commands[item], flow.folder).strip()
    return result
