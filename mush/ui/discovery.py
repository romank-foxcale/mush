"""Discover model IDs without running a provider CLI on the host."""

from __future__ import annotations

import re
import json
import os
from pathlib import Path


def login_status() -> dict[str, bool | None]:
    """Report credential presence, not whether a provider accepts the credentials."""
    from mush.sandbox.logins import FILES, TOKENS
    result: dict[str, bool | None] = {}
    for cli, location in FILES.items():
        try:
            result[cli] = bool(os.environ.get(TOKENS.get(cli, ""))) or (Path.home() / location).is_file()
        except OSError:
            result[cli] = None
    return result


def cached_cursor_models(path: Path) -> list[str]:
    try:
        data = json.loads((path.parent / ".mush" / "ui-cursor-models.json").read_text(encoding="utf-8"))
        if isinstance(data, list) and all(isinstance(x, str) and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*", x) for x in data):
            return data
    except (OSError, ValueError):
        pass
    return []


def cached_codex_models(path: Path) -> list[str]:
    try:
        data = json.loads((path.parent / ".mush" / "ui-codex-models.json").read_text(encoding="utf-8"))
        if isinstance(data, list) and all(isinstance(x, str) and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*", x) for x in data):
            return data
    except (OSError, ValueError):
        pass
    return []


def cached_claude_models(path: Path) -> list[str]:
    try:
        data = json.loads((path.parent / ".mush" / "ui-claude-models.json").read_text(encoding="utf-8"))
        if isinstance(data, list) and all(isinstance(x, str) and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*", x) for x in data):
            return data
    except (OSError, ValueError):
        pass
    return []


def parse_cursor_models(output: str) -> list[str]:
    lines = output.splitlines()
    if not any(line.strip() == "Available models" for line in lines):
        raise ValueError("Cursor returned an unrecognized model list")
    names = [m.group(1) for line in lines if (m := re.match(r"^([A-Za-z0-9][A-Za-z0-9._-]*)\s+-\s+\S", line))]
    if not names:
        raise ValueError("Cursor returned no model IDs")
    return list(dict.fromkeys(names))


CODEX_MODELS_SCRIPT = r'''
const cp = require('child_process');
const p = cp.spawn('codex', ['app-server'], {stdio:['pipe','pipe','ignore']});
let buf = '', models = [], cursor = null;
const send = x => p.stdin.write(JSON.stringify(x) + '\n');
const timer = setTimeout(() => { p.kill(); process.exit(1); }, 45000);
p.on('error', () => process.exit(1));
p.on('exit', () => process.exit(1));
p.stdout.on('data', chunk => {
  buf += chunk;
  let n;
  while ((n = buf.indexOf('\n')) >= 0) {
    const line = buf.slice(0,n); buf = buf.slice(n+1);
    let msg; try { msg = JSON.parse(line); } catch (_) { continue; }
    if (msg.id === 1 && msg.result) {
      send({method:'initialized',params:{}});
      send({id:2,method:'model/list',params:{limit:100}});
    } else if (msg.id === 2) {
      if (!msg.result || !Array.isArray(msg.result.data)) process.exit(1);
      models.push(...msg.result.data.map(x => x.model).filter(x => typeof x === 'string'));
      cursor = msg.result.nextCursor;
      if (cursor) send({id:2,method:'model/list',params:{limit:100,cursor}});
      else { clearTimeout(timer); console.log(JSON.stringify(models)); p.kill(); process.exit(0); }
    }
  }
});
send({id:1,method:'initialize',params:{clientInfo:{name:'mush',version:'1'}}});
'''

CLAUDE_MODELS_SCRIPT = r'''
const cp = require('child_process');
const p = cp.spawn('claude', ['--print','--input-format','stream-json','--output-format','stream-json','--verbose'], {stdio:['pipe','pipe','ignore']});
let buf = '';
const timer = setTimeout(() => { p.kill(); process.exit(1); }, 45000);
p.on('error', () => process.exit(1));
p.on('exit', () => process.exit(1));
p.stdout.on('data', chunk => {
  buf += chunk;
  let n;
  while ((n = buf.indexOf('\n')) >= 0) {
    const line = buf.slice(0,n); buf = buf.slice(n+1);
    let msg; try { msg = JSON.parse(line); } catch (_) { continue; }
    if (msg.type !== 'control_response') continue;
    const response = msg.response;
    if (response?.subtype !== 'success' || !Array.isArray(response.response?.models)) process.exit(1);
    const models = response.response.models.map(x => x.value).filter(x => typeof x === 'string');
    clearTimeout(timer); console.log(JSON.stringify(models)); p.kill(); process.exit(0);
  }
});
p.stdin.write(JSON.stringify({type:'control_request',request_id:'mush-models',request:{subtype:'initialize'}}) + '\n');
'''


def discover_claude(path: Path) -> tuple[int, dict]:
    from mush.sandbox import Call, Kind, SandboxError, ensure_image, find_engine, run
    from mush.sandbox.logins import LoginError
    from mush.tomledit import parse_text, read_file
    try:
        data = parse_text(read_file(path)[2]).data
        eng = find_engine(data.get("sandbox", {}).get("engine", "docker"))
        result = run(Call(kind=Kind.COLLECT, command=["node", "-e", CLAUDE_MODELS_SCRIPT], image=ensure_image(eng),
                          cli="claude", hosts=["api.anthropic.com", ".claude.ai", ".anthropic.com"], timeout=60), eng)
        if result.killed or result.returncode != 0:
            raise ValueError("Claude model query failed")
        models = json.loads(result.stdout)
        if not isinstance(models, list) or not models or not all(isinstance(m, str) and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*", m) for m in models):
            raise ValueError("Invalid Claude model list")
        models = list(dict.fromkeys(models))
        cache = path.parent / ".mush" / "ui-claude-models.json"
        cache.parent.mkdir(parents=True, exist_ok=True)
        cache.write_text(json.dumps(models), encoding="utf-8")
        return 200, {"ok": True, "models": models}
    except (SandboxError, LoginError, ValueError, OSError):
        return 422, {"ok": False, "errors": [{"message": "Could not load Claude models. Check the login, container, and network."}]}


def discover_codex(path: Path) -> tuple[int, dict]:
    from mush.sandbox import Call, Kind, SandboxError, ensure_image, find_engine, run
    from mush.sandbox.logins import LoginError
    from mush.tomledit import parse_text, read_file
    try:
        data = parse_text(read_file(path)[2]).data
        eng = find_engine(data.get("sandbox", {}).get("engine", "docker"))
        result = run(Call(kind=Kind.COLLECT, command=["node", "-e", CODEX_MODELS_SCRIPT], image=ensure_image(eng),
                          cli="codex", hosts=["chatgpt.com", ".openai.com"], timeout=60), eng)
        if result.killed or result.returncode != 0:
            raise ValueError("Codex model query failed")
        models = json.loads(result.stdout)
        if not isinstance(models, list) or not models or not all(isinstance(m, str) and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*", m) for m in models):
            raise ValueError("Invalid Codex model list")
        cache = path.parent / ".mush" / "ui-codex-models.json"
        cache.parent.mkdir(parents=True, exist_ok=True)
        cache.write_text(json.dumps(list(dict.fromkeys(models))), encoding="utf-8")
        return 200, {"ok": True, "models": models}
    except (SandboxError, LoginError, ValueError, OSError):
        return 422, {"ok": False, "errors": [{"message": "Could not load Codex models. Check the login, container, and network."}]}


def discover_cursor(path: Path, login: str) -> tuple[int, dict]:
    from mush.sandbox import Call, Kind, SandboxError, ensure_image, find_engine, run
    from mush.sandbox.call import CURSOR_HOSTS
    from mush.sandbox.logins import LoginError
    from mush.tomledit import parse_text, read_file

    try:
        data = parse_text(read_file(path)[2]).data
        engine_name = data.get("sandbox", {}).get("engine", "docker")
        eng = find_engine(engine_name)
        result = run(Call(kind=Kind.COLLECT, command=["cursor-agent", "models"], image=ensure_image(eng),
                          cli="cursor", login=login or None, hosts=list(CURSOR_HOSTS), timeout=60), eng)
        if result.killed or result.returncode != 0:
            raise ValueError("Cursor could not list models. Check the login and container network.")
        models = parse_cursor_models(result.stdout)
        if not login:
            cache = path.parent / ".mush" / "ui-cursor-models.json"
            cache.parent.mkdir(parents=True, exist_ok=True)
            cache.write_text(json.dumps(models), encoding="utf-8")
        return 200, {"ok": True, "models": models}
    except (SandboxError, LoginError, ValueError, OSError):
        return 422, {"ok": False, "errors": [{"message": "Could not load Cursor models. Check the login, container, and network."}]}
