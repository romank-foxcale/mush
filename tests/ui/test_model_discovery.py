import pytest

from mush.ui.discovery import cached_claude_models, cached_cursor_models, login_status, parse_cursor_models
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
