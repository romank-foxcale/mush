import pytest

from mush import keys


class FakeRing:
    def __init__(self):
        self.data = {}

    def get_password(self, service, name):
        return self.data.get((service, name))

    def set_password(self, service, name, value):
        self.data[(service, name)] = value

    def delete_password(self, service, name):
        del self.data[(service, name)]


@pytest.fixture
def ring(monkeypatch):
    fake = FakeRing()
    monkeypatch.setattr(keys, "_ring", lambda: fake)
    return fake


def test_save_list_remove(ring, monkeypatch):
    monkeypatch.delenv("TEAM_KEY", raising=False)
    keys.save("TEAM_KEY", "sk-1")
    keys.save("TEAM_KEY", "sk-2")   # a replace keeps one name
    assert keys.stored("TEAM_KEY") == "sk-2" and keys.names() == ["TEAM_KEY"] and keys.value("TEAM_KEY") == "sk-2"
    monkeypatch.setenv("TEAM_KEY", "from-env")
    assert keys.value("TEAM_KEY") == "from-env"   # the environment wins
    assert keys.remove("TEAM_KEY") is True and keys.stored("TEAM_KEY") is None and keys.names() == []
    assert keys.remove("TEAM_KEY") is False


def test_save_refuses_a_bad_name_or_empty_key(ring):
    with pytest.raises(keys.KeyError_):
        keys.save("bad name", "x")
    with pytest.raises(keys.KeyError_):
        keys.save("OK_NAME", "")


def test_command_set_never_prints_the_key(ring, capsys, monkeypatch):
    from mush.ui import providers
    monkeypatch.setattr(providers, "probe", lambda api, key: (True, "HTTP 200"))
    assert keys.command(["set", "ANTHROPIC_API_KEY"], read=lambda prompt: "sk-secret") == 0
    out = capsys.readouterr()
    assert "sk-secret" not in out.out + out.err and "Check: works" in out.out
    assert keys.stored("ANTHROPIC_API_KEY") == "sk-secret"
    assert keys.command(["list"]) == 0 and capsys.readouterr().out.strip() == "ANTHROPIC_API_KEY"
    assert keys.command(["remove", "ANTHROPIC_API_KEY"]) == 0
    assert keys.command(["nope"]) == 2


def test_masked_input_shows_stars_once(monkeypatch):
    import sys
    if sys.platform != "win32":
        pytest.skip("the Windows console reader")
    import msvcrt
    typed = iter("sk-abc\b\b\b\b\b\bxy\r")
    monkeypatch.setattr(msvcrt, "getwch", lambda: next(typed))
    shown = []
    assert keys.read_masked("Paste: ", shown.append) == "xy"
    text = "".join(shown)
    assert "sk-abc" not in text and "xy" not in text and text.count("****") == 2   # shown, erased at empty, shown again


def test_engine_env_takes_a_missing_key_from_the_store(ring, monkeypatch):
    from mush.sandbox import call as sc
    monkeypatch.delenv("TEAM_KEY", raising=False)
    c = type("C", (), {"env": {"TEAM_KEY": None, "OTHER": "x"}})()
    assert sc.engine_env(c) is None   # nothing stored: the engine inherits the environment as before
    keys.save("TEAM_KEY", "sk-store")
    assert sc.engine_env(c)["TEAM_KEY"] == "sk-store"
    monkeypatch.setenv("TEAM_KEY", "env-wins")
    assert sc.engine_env(c) is None
