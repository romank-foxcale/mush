"""Trusted host commands used by flow nodes and lifecycle notifications."""

import hashlib
import json
import subprocess
import threading

from mush.flows import scan

TRUST_LOCK = threading.Lock()


def key(spec):
    value = {name: spec.get(name, 300 if name == 'timeout' else '') for name in ('run', 'repo', 'timeout')}
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode('utf-8')).hexdigest()


def run(flow, names, diff=None, allow_prompt=True):
    """Return (ok, output). A missing terminal skips even an approved command."""
    output = []
    for name in names:
        spec = flow.config.data['hooks'][name]
        if not flow.rt.terminal:
            message = f'hook {name} skipped: no terminal; the command did not run'
            flow.event('hook', message)
            output.append(message)
            continue
        trust = flow.ws.state / 'hooks-ok'
        with TRUST_LOCK:
            approved = set(trust.read_text(encoding='utf-8').splitlines()) if trust.is_file() else set()
            digest = key(spec)
            if digest not in approved:
                if not allow_prompt:
                    flow.event('hook', f'hook {name} skipped: reminder has no stored trust')
                    continue
                with flow.question_lock:
                    answer = flow.rt.confirm(f"Trust host hook {name}? repo={spec.get('repo', 'changed repos')}, "
                                             f"timeout={spec.get('timeout', 300)}s\n{spec['run']}")
                if answer is not True:
                    message = f'hook {name} skipped: trust was not approved'
                    flow.event('hook', message)
                    output.append(message)
                    return False, '\n'.join(output)
                trust.parent.mkdir(parents=True, exist_ok=True)
                with trust.open('a', encoding='utf-8', newline='\n') as file:
                    file.write(digest + '\n')
        repos = flow.data['repos']
        changed = {flow.split(path)[0] for path in scan.files(diff)} if diff is not None else set(repos)
        if diff is not None and not flow.ws.hub and changed:
            changed = set(repos)
        chosen = [spec['repo']] if spec.get('repo') else [r for r in repos if r in changed]
        # A read-only flow can have no git repos, but still has a workspace for notifications.
        folders = [(r, repos[r]) for r in chosen]
        if diff is None and not repos and not spec.get('repo'):
            folders = [('workspace', flow.folder)]
        for repo, folder in folders:
            flow.event('hook', f'{name}: running in {repo}')
            try:
                result = subprocess.run(spec['run'], shell=True, cwd=folder, timeout=spec.get('timeout', 300),
                                        capture_output=True, text=True, encoding='utf-8', errors='replace')
                ok = result.returncode == 0
                message = f'hook {name} ({repo}): exit {result.returncode}\n' + (result.stdout + result.stderr)[-6000:]
            except (OSError, subprocess.TimeoutExpired) as error:
                ok, message = False, f'hook {name} ({repo}): {type(error).__name__}: {error}'
            flow.event('hook', message)
            output.append(message)
            if not ok:
                return False, '\n'.join(output)
    return True, '\n'.join(output)
