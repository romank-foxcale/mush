"""Settings editor: catalog."""

from __future__ import annotations

import tomllib
from pathlib import Path
from typing import Any

def read_catalog(path: Path | None = None) -> tuple[dict[str, dict[str, list[str]]], str | None]:
    from mush.tomledit import CATALOG, PROVIDERS
    if path is None:
        defaults, error = read_catalog(CATALOG)
        local = Path.home() / '.mush' / 'models.toml'
        if not local.exists():
            return defaults, error
        extra, local_error = read_catalog(local)
        for kind, providers in extra.items():
            for provider, names in providers.items():
                defaults[kind][provider] = list(dict.fromkeys([*defaults[kind][provider], *names]))
        return defaults, local_error or error
    out: dict[str, dict[str, list[str]]] = {kind: {p: [] for p in provs} for kind, provs in PROVIDERS.items()}
    try:
        data = tomllib.loads(path.read_text("utf-8"))
    except FileNotFoundError:
        return out, f"no {path.name}: the model lists are empty"
    except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError) as error:
        return out, f"cannot read {path.name}: {error}"
    for kind, provs in PROVIDERS.items():
        table = data.get(kind)
        for provider in provs:
            models = table.get(provider) if isinstance(table, dict) else None
            if isinstance(models, list):
                out[kind][provider] = [m for m in models if isinstance(m, str) and m]
    return out, None


def load_catalog() -> dict[str, dict[str, list[str]]]:
    return read_catalog()[0]


def _texts(value: Any) -> list[str]:
    return [v for v in value if isinstance(v, str) and v] if isinstance(value, list) else []


def kind_of(entry: Any) -> tuple[str | None, str | None]:
    """("cli", "claude") or ("api", "openai"); (None, None) when the entry has no valid single provider."""
    from mush.tomledit import PROVIDERS
    if not isinstance(entry, dict) or ("cli" in entry) == ("api" in entry):
        return None, None
    kind = "cli" if "cli" in entry else "api"
    provider = entry[kind]
    return (kind, provider) if isinstance(provider, str) and provider in PROVIDERS[kind] else (None, None)


def models_for(data: dict[str, Any], catalog: dict[str, dict[str, list[str]]]) -> dict[str, dict[str, list[str]]]:
    """The catalog, plus every model that a model, a fallback entry or an escalate of the file already uses."""
    from mush.tomledit import PROVIDERS
    out = {kind: {p: list(catalog.get(kind, {}).get(p, [])) for p in provs} for kind, provs in PROVIDERS.items()}

    def add(entry: Any) -> None:
        kind, provider = kind_of(entry)
        model = entry.get("model") if kind else None
        if kind and isinstance(model, str) and model and model not in out[kind][provider]:
            out[kind][provider].append(model)

    models = data.get("models", {})
    for entry in (models.values() if isinstance(models, dict) else []):
        add(entry)
        if not isinstance(entry, dict):
            continue
        add(entry.get("escalate"))
        for fb in (entry["fallback"] if isinstance(entry.get("fallback"), list) else []):
            add(fb)
    return out


def model_list(models: dict[str, dict[str, list[str]]]) -> list[dict[str, str]]:
    """One list of every (kind, provider, model). When a CLI model name is listed by more than one provider,
    the first provider keeps the plain name and the others get `model (provider)`. An API entry is always
    `model (<provider> API)`."""
    from mush.tomledit import PROVIDERS
    out: list[dict[str, str]] = []
    seen: set[str] = set()
    for kind, provs in PROVIDERS.items():
        for provider in provs:
            for model in models[kind][provider]:
                if kind == "api":
                    label = f"{model} ({provider} API)"
                else:
                    label = f"{model} ({provider})" if model in seen else model
                    seen.add(model)
                out.append({"kind": kind, "provider": provider, "model": model, "label": label})
    return out


def with_cursor_list(items: list[dict[str, str]], cached: list[str]) -> list[dict[str, str]]:
    """Use the saved Cursor list in place of unverified Cursor catalog entries."""
    if not cached:
        return items
    saved = [{"kind": "cli", "provider": "cursor", "model": name, "label": name + " (Cursor, saved list)"}
             for name in cached]
    return saved + [item for item in items if not (item["kind"] == "cli" and item["provider"] == "cursor")]


def with_codex_list(items: list[dict[str, str]], cached: list[str]) -> list[dict[str, str]]:
    if not cached:
        return items
    saved = [{"kind": "cli", "provider": "codex", "model": name, "label": name + " (Codex, saved list)"}
             for name in cached]
    return saved + [item for item in items if not (item["kind"] == "cli" and item["provider"] == "codex")]


def with_claude_list(items: list[dict[str, str]], cached: list[str]) -> list[dict[str, str]]:
    if not cached:
        return items
    saved = [{"kind": "cli", "provider": "claude", "model": name, "label": name + " (Claude CLI)"}
             for name in cached]
    return saved + [item for item in items if not (item["kind"] == "cli" and item["provider"] == "claude")]

