"""The deliberately small set of Connect operations supported without a polling process."""

from mush import review, sources, team
from mush.flows.engine import Stop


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
