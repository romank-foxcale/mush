import io
import json
import urllib.error

from mush.ui import providers as prov


def test_parse_status():
    assert prov.parse_status('{\n  "loggedIn": true,\n  "authMethod": "claude.ai"\n}', 0) == "logged_in"
    assert prov.parse_status('{"loggedIn": false}', 0) == "disconnected"
    assert prov.parse_status("Logged in using ChatGPT", 0) == "logged_in"
    assert prov.parse_status("Not logged in", 0) == "disconnected"
    assert prov.parse_status("Logged in", 1) == "disconnected"


def test_key_names_has_the_default_and_every_key_env():
    data = {"models": {"a": {"api": "anthropic", "model": "x", "key_env": "TEAM_KEY",
                             "fallback": [{"api": "openai", "model": "y", "key_env": "OAI_2"}]},
                       "b": {"cli": "claude", "model": "opus"}}}
    assert prov.key_names(data, "anthropic") == ["ANTHROPIC_API_KEY", "TEAM_KEY"]
    assert prov.key_names(data, "openai") == ["OPENAI_API_KEY", "OAI_2"]


class Reply(io.BytesIO):
    status = 200

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def test_check_api_keeps_the_result_not_the_key(tmp_path, monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-secret-value")
    seen = {}

    def opener(request, timeout):
        seen["headers"] = dict(request.header_items())
        seen["url"] = request.full_url
        return Reply(b"{}")

    status, body = prov.check_api(tmp_path, {}, "anthropic", "ANTHROPIC_API_KEY", opener)
    assert status == 200 and body["check"]["ok"] is True
    assert seen["url"].startswith("https://api.anthropic.com/") and seen["headers"]["X-api-key"] == "sk-secret-value"
    saved = (tmp_path / ".mush" / prov.CHECKS).read_text(encoding="utf-8")
    assert "sk-secret-value" not in saved and json.loads(saved)["anthropic/ANTHROPIC_API_KEY"]["ok"] is True
    row = next(r for r in body["apis"] if r["env"] == "ANTHROPIC_API_KEY")
    assert row["set"] is True and row["check"]["ok"] is True


def test_check_api_bad_key_and_missing_key(tmp_path, monkeypatch):
    monkeypatch.setattr(prov.keys, "stored", lambda var: None)
    monkeypatch.setenv("OPENAI_API_KEY", "bad")

    def opener(request, timeout):
        raise urllib.error.HTTPError(request.full_url, 401, "Unauthorized", {}, None)

    status, body = prov.check_api(tmp_path, {}, "openai", "OPENAI_API_KEY", opener)
    assert status == 200 and body["check"] == {**body["check"], "ok": False, "message": "the key is not valid"}
    monkeypatch.delenv("OPENAI_API_KEY")
    status, body = prov.check_api(tmp_path, {}, "openai", "OPENAI_API_KEY", opener)
    assert body["check"]["ok"] is False and "not set" in body["check"]["message"]
    status, body = prov.check_api(tmp_path, {}, "openai", "SOME_OTHER_VAR", opener)
    assert status == 404   # only a key variable of the config can be sent


def test_open_login_refuses_an_unknown_provider():
    assert prov.open_login("nope")[0] == 404


def test_subscription_status_not_installed(monkeypatch):
    monkeypatch.setattr(prov.shutil, "which", lambda name: None)
    assert prov.subscription_status("codex") == {"cli": "codex", "login_command": "codex login", "status": "not_installed"}


def test_open_set_key_only_for_a_config_variable(tmp_path):
    assert prov.open_set_key(tmp_path, {}, "SOME_OTHER_VAR")[0] == 404
    assert prov.open_set_key(tmp_path, {}, "bad; rm")[0] == 404


def test_api_rows_show_a_stored_key(tmp_path, monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.setattr(prov.keys, "stored", lambda var: "sk" if var == "ANTHROPIC_API_KEY" else None)
    row = next(r for r in prov.api_rows(tmp_path, {}) if r["env"] == "ANTHROPIC_API_KEY")
    assert row["set"] is True and row["source"] == "store"


def test_add_edit_and_remove_an_api_key(tmp_path, monkeypatch):
    store = {}
    monkeypatch.setattr(prov.keys, "stored", lambda var: store.get(var))
    monkeypatch.setattr(prov.keys, "save", lambda var, key: store.__setitem__(var, key))
    monkeypatch.setattr(prov.keys, "remove", lambda var: store.pop(var, None) is not None)
    monkeypatch.delenv("TEAM_KEY", raising=False)
    add = {"name": "team key", "api": "anthropic", "env": "TEAM_KEY"}
    status, body = prov.save_api(tmp_path, {}, add)
    row = next(r for r in body["apis"] if r["env"] == "TEAM_KEY")
    assert status == 200 and row["added"] and row["name"] == "team key" and row["api"] == "anthropic"
    assert prov.save_api(tmp_path, {}, add)[0] == 422   # the same variable twice
    status, body = prov.save_api(tmp_path, {}, {"name": "", "api": "nope", "env": "bad name"})
    assert status == 422 and {e["field"] for e in body["errors"]} == {"name", "api", "env"}
    store["TEAM_KEY"] = "sk-1"
    status, body = prov.save_api(tmp_path, {}, {"name": "ops", "api": "openai", "env": "OPS_KEY", "was": "TEAM_KEY"})
    assert status == 200 and body["moved"] == "TEAM_KEY" and store == {"OPS_KEY": "sk-1"}   # the stored key moved
    row = next(r for r in body["apis"] if r["env"] == "OPS_KEY")
    assert row["name"] == "ops" and row["api"] == "openai" and row["source"] == "store"
    assert all(r["env"] != "TEAM_KEY" for r in body["apis"])
    assert prov.save_api(tmp_path, {}, {**add, "was": "ANTHROPIC_API_KEY"})[0] == 404   # a default cannot be edited
    names = {r["env"]: r["name"] for r in body["apis"]}
    assert names["ANTHROPIC_API_KEY"] == "default"
    status, body = prov.remove_api(tmp_path, {}, "OPS_KEY")
    assert status == 200 and store == {} and all(r["env"] != "OPS_KEY" for r in body["apis"])
    assert prov.remove_api(tmp_path, {}, "UNKNOWN_KEY")[0] == 404


def test_logout_command():
    assert prov.open_login("nope", logout=True)[0] == 404
    assert prov.LOGOUT == {"claude": "claude auth logout", "codex": "codex logout", "cursor": "cursor-agent logout"}
