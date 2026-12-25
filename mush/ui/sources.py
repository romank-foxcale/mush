"""Edit source locations while preserving other source settings."""

import tomllib
from pathlib import Path

from mush.tomledit import LOCK, NAME, _err, kv_lines, new_block, parse, parse_text, read_file, require_base, save
from mush.ui.common import write_result


@write_result
def save_source(path: Path, payload: dict) -> tuple[int, dict]:
    from mush.ui.state import state

    def error(message):
        return 422, {"ok": False, "errors": [_err("source", message)]}

    name, kind, via, location = (payload.get(k) for k in ("name", "kind", "via", "location"))
    via = via or "auto"
    if not isinstance(name, str) or not NAME.fullmatch(name):
        return error("Name must contain only letters, digits, hyphens and underscores.")
    if kind not in ("trello", "slack", "notion"):
        return error("Unknown source type.")
    if payload.get("delete") is True:
        with LOCK:
            require_base(path, payload)
            raw, bom, text = read_file(path)
            data = parse_text(text)
            old = data.data.get("sources", {}).get(name)
            if not isinstance(old, dict) or old.get("kind", name) != kind:
                return error("This source no longer exists.")
            doc = parse(text)
            block = doc.find("sources", name)
            if block is None or any(b.path and len(b.path) > 2 and b.path[:2] == ("sources", name) for b in doc.blocks):
                return error("This source uses a TOML layout that this editor cannot change.")
            doc.blocks.remove(block)
            new = doc.render()
            try:
                tomllib.loads(new)
            except tomllib.TOMLDecodeError:
                return error("Cannot update this TOML layout.")
            save(path, raw, bom, new)
            return 200, {"ok": True, "state": state(path)}
    if not isinstance(via, str) or not via.strip():
        return error("Choose a model for this source.")
    if not isinstance(location, str) or not location.strip():
        return error("Enter a location.")
    location = location.strip()
    with LOCK:
        require_base(path, payload)
        raw, bom, text = read_file(path)
        parsed = parse_text(text)
        if parsed.problem:
            return error(parsed.problem)
        old = parsed.data.get("sources", {}).get(name)
        if payload.get("create") is True and old is not None:
            return error("A source with that name already exists.")
        if old is not None and (not isinstance(old, dict) or old.get("kind", name) != kind):
            return error("A source with that name already exists.")
        from mush.config import problems, with_shared
        models = with_shared(parsed.data, path.parent, strict=False).get("models", {})
        if via != "auto" and via not in models:
            return error("Choose an existing model.")
        if via != "auto" and models[via].get("cli") != "claude":
            return error("Sources currently require a Claude model.")
        doc = parse(text)
        block = doc.find("sources", name)
        if old is not None and (block is None or any(b.path and len(b.path) > 2 and b.path[:2] == ("sources", name) for b in doc.blocks)):
            return error("This source uses a TOML layout that this editor cannot change.")
        key = {"trello": "board", "slack": "channels", "notion": "meetings"}[kind]
        if kind == "slack":
            previous = old.get("channels", {}) if old else {}
            if previous and not isinstance(previous, dict):
                return error("This source's channels are not a channel-to-area table.")
            value = {v.strip(): previous.get(v.strip(), "") for v in location.splitlines() if v.strip()}
            if not value:
                return error("Enter at least one channel.")
            me, teams = payload.get("me", ""), payload.get("teams", [])
            if not isinstance(me, str) or not isinstance(teams, list) or not all(isinstance(t, str) for t in teams):
                return error("Your Slack name is text, and your teams are a list of texts.")
        else:
            value = location
        updates = {"kind": kind, "via": via, key: value}
        label = payload.get("label")
        if kind in ("trello", "notion") and isinstance(label, str) and label.strip():
            updates["label"] = label.strip()
        gone = []
        if kind == "trello" and "labels" in payload:
            labels = payload["labels"]
            if not isinstance(labels, list) or not all(isinstance(x, str) for x in labels):
                return error("The labels are a list of texts.")
            if found := list(dict.fromkeys(x.strip() for x in labels if x.strip())):
                updates["labels"] = found
            else:
                gone.append("labels")
        if kind == "slack":   # a key that the page did not send stays as it is; an empty one is removed
            for k, v in (("me", " ".join(me.split())), ("teams", list(dict.fromkeys(t.strip() for t in teams if t.strip())))):
                if k in payload and v:
                    updates[k] = v
                elif k in payload:
                    gone.append(k)
        if block is None:
            if text and not text.endswith("\n"):
                doc.blocks[-1].lines[-1].text += doc.newline
            doc.blocks.append(new_block(("sources", name), list(updates.items()), doc.newline))
        else:
            for line in [block.get(k) for k in gone]:
                if line is not None:
                    block.lines.remove(line)
            for k, v in updates.items():
                line = block.get(k)
                replacement = kv_lines([(k, v)], doc.newline, {k: line.comment} if line and line.comment else None)[0]
                if line is None:
                    block.lines.append(replacement)
                else:
                    block.lines[block.lines.index(line)] = replacement
        new = doc.render()
        try:
            data = tomllib.loads(new)
        except tomllib.TOMLDecodeError:
            return error("Cannot update this TOML layout.")
        errors = [str(p) for p in problems(data, path.parent)]
        if errors:
            return error("; ".join(errors))
        save(path, raw, bom, new)
        return 200, {"ok": True, "state": state(path)}
