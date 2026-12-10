import pytest

from mush.ui.discovery import cached_claude_models, cached_cursor_models, discover_claude, login_status, parse_cursor_models
from mush.ui.catalog import with_claude_list, with_cursor_list


def test_cursor_models_parse_ids_and_ignore_hints():
    output = "Available models\n\nauto - Auto (default)\ngpt-5.3-codex - Codex\n\nTip: use --model <id>\n"
    assert parse_cursor_models(output) == ["auto", "gpt-5.3-codex"]


@pytest.mark.parametrize("output", ["", "login required", "Available models\nno models"])
def test_cursor_errors_are_not_empty_model_lists(output):
    with pytest.raises(ValueError):
        parse_cursor_models(output)


def test_saved_list_is_read_and_malformed_data_is_ignored(tmp_path):
    cache = tmp_path / ".mush" / "ui-cursor-models.json"
    cache.parent.mkdir()
    cache.write_text('["auto", "gpt-5.3-codex"]', encoding="utf-8")
    assert cached_cursor_models(tmp_path / "mush.toml") == ["auto", "gpt-5.3-codex"]
    cache.write_text('["auto", 3]', encoding="utf-8")
    assert cached_cursor_models(tmp_path / "mush.toml") == []


def test_login_status_reports_presence_without_reading_secrets(tmp_path, monkeypatch):
    monkeypatch.setattr("pathlib.Path.home", lambda: tmp_path)
    monkeypatch.delenv("CLAUDE_CODE_OAUTH_TOKEN", raising=False)
    monkeypatch.delenv("CURSOR_API_KEY", raising=False)
    (tmp_path / ".codex").mkdir()
    (tmp_path / ".codex" / "auth.json").touch()
    assert login_status() == {"claude": False, "codex": True, "cursor": False}


def test_saved_cursor_list_replaces_stale_catalog_but_keeps_other_providers():
    cursor = {"kind": "cli", "provider": "cursor", "model": "old", "label": "old"}
    claude = {"kind": "cli", "provider": "claude", "model": "old", "label": "old"}
    assert with_cursor_list([cursor, claude], []) == [cursor, claude]
    result = with_cursor_list([cursor, claude], ["new"])
    assert [(item["provider"], item["model"]) for item in result] == [("cursor", "new"), ("claude", "old")]


def test_claude_discovery_saves_supported_aliases(tmp_path, monkeypatch):
    from types import SimpleNamespace
    import mush.sandbox

    path = tmp_path / "mush.toml"
    path.write_text("", encoding="utf-8")
    monkeypatch.setattr(mush.sandbox, "find_engine", lambda *_: object())
    monkeypatch.setattr(mush.sandbox, "ensure_image", lambda _: "image")
    monkeypatch.setattr(mush.sandbox, "run", lambda *_: SimpleNamespace(killed=False, returncode=0, stdout='["opus", "sonnet"]'))
    status, body = discover_claude(path)
    assert status == 200 and body["models"] == ["opus", "sonnet"]
    assert cached_claude_models(path) == ["opus", "sonnet"]
    assert [m["model"] for m in with_claude_list([], body["models"])] == ["opus", "sonnet"]


def test_claude_discovery_does_not_replace_saved_list_on_error(tmp_path, monkeypatch):
    from types import SimpleNamespace
    import mush.sandbox

    path = tmp_path / "mush.toml"
    path.write_text("", encoding="utf-8")
    cache = tmp_path / ".mush" / "ui-claude-models.json"
    cache.parent.mkdir()
    cache.write_text('["opus"]', encoding="utf-8")
    monkeypatch.setattr(mush.sandbox, "find_engine", lambda *_: object())
    monkeypatch.setattr(mush.sandbox, "ensure_image", lambda _: "image")
    monkeypatch.setattr(mush.sandbox, "run", lambda *_: SimpleNamespace(killed=False, returncode=1, stdout=""))
    assert discover_claude(path)[0] == 422
    assert cached_claude_models(path) == ["opus"]
