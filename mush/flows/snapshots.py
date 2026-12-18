"""Settings and call assets frozen for the life of a graph run."""

from copy import deepcopy
import json
import re
import shutil

from mush import style
from mush.agents import skills
from mush.config import Config
from mush.flows import prompts, runs
from mush.workspace import Workspace


def create(workspace: Workspace, run: runs.Run, graph: dict) -> Workspace:
    folder = run.folder / 'snapshot'
    folder.mkdir()
    config = workspace.config
    data = deepcopy(config.data)
    data['agents'] = prompts.defaults(config)
    used = {n[k] for n in graph['nodes'] for k in ('agent', 'judge') if k in n}
    for node in graph['nodes']:
        if node.get('agent') and 'loop' in node:
            if (node.get('type') or prompts.agent_role(Config(config.path, data), node['agent'])) == 'check':
                used.add('check-judge')
    refs = {}

    def frozen_refs(own: list[str]) -> list[str]:
        """A project or global skill is copied into the snapshot and named `project:<folder>` there; a project skill
        keeps its name when it can. A built-in skill ships with mush and keeps its name (as the skills of a node
        type do), so one skill never has two names in a prompt and a short job name stays unique."""
        for ref in own:
            if ':' in ref and ref not in refs:
                base = ref[8:] if ref.startswith('project:') else skills.slug(ref)
                target, count = base, 1
                while target in refs.values():
                    count += 1
                    target = f'{base}-{count}'
                refs[ref] = target
        return [f'project:{refs[ref]}' if ':' in ref else ref for ref in own]

    def frozen_job(ref: str) -> str:
        """A job reference `skill#job` names the frozen skill."""
        skill, _, job = ref.rpartition('#')
        return f'{frozen_refs([skill])[0]}#{job}' if skill else ref

    for name in sorted(used):
        agent = data['agents'][name]
        path = prompts.agent_prompt(Config(config.path, data), name)
        meta, _ = skills.split(path) if path else ({}, '')
        agent['skills'] = frozen_refs(agent.get('skills', re.findall(r'[\w:./-]+', meta.get('skills', ''))))
        if path:
            target = folder / 'prompts' / f'{name}.md'
            target.parent.mkdir(exist_ok=True)
            shutil.copyfile(path, target)
            agent['prompt'] = f'prompts/{name}.md'
    graph = deepcopy(graph)
    for node in graph['nodes']:
        if node.get('skills'):
            node['skills'] = frozen_refs(node['skills'])
        if isinstance(node.get('jobs'), list):
            node['jobs'] = [frozen_job(j) if isinstance(j, str) else j for j in node['jobs']]
    for ref, target in refs.items():
        shutil.copytree(skills.folder_of(ref, workspace.root), folder / 'skills' / target)
    data['style'] = {}
    for slot in style.SLOTS:
        text = style.safe(config, slot)
        target = folder / f'style-{slot}.md'
        target.write_text(text, encoding='utf-8', newline='\n')
        data['style'][slot] = f'./{target.name}' if text else 'none'
    frozen = {'config': data, 'graph': graph}
    (folder / 'config.json').write_text(json.dumps(frozen, indent=2), encoding='utf-8', newline='\n')
    original = config.path.read_text(encoding='utf-8-sig') if config.path else ''
    run.data['settings_hash'] = runs.digest(original)
    run.save()
    return load(workspace, run)[0]


def load(workspace: Workspace, run: runs.Run) -> tuple[Workspace, dict]:
    path = run.folder / 'snapshot' / 'config.json'
    frozen = json.loads(path.read_text(encoding='utf-8'))
    return Workspace(workspace.root, Config(path, frozen['config'])), frozen['graph']
