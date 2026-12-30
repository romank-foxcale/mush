"""The Skills tab also decides which skills a Claude Code chat may choose (SPEC: Skills)."""

import json

from mush import guide
from mush.ui import skills


def test_hide_and_show_keep_the_other_settings(tmp_path):
    path = tmp_path / guide.SETTINGS
    path.parent.mkdir()
    path.write_text(json.dumps({"hooks": {"Stop": []}, "skillOverrides": {"mine": "off", "short": "name-only"}}), encoding="utf-8")
    assert guide.show_skills(tmp_path, {"news": False, "mine": False, "short": True})
    data = json.loads(path.read_text(encoding="utf-8"))
    assert data == {"hooks": {"Stop": []}, "skillOverrides": {"mine": "off", "short": "name-only", "news": "user-invocable-only"}}
    assert guide.hidden_skills(tmp_path) == {"mine", "news"}
    assert guide.show_skills(tmp_path, {"news": True, "mine": True, "short": True})
    assert json.loads(path.read_text(encoding="utf-8"))["skillOverrides"] == {"short": "name-only"}


def test_settings_that_mush_cannot_read_stay_as_they_are(tmp_path):
    path = tmp_path / guide.SETTINGS
    path.parent.mkdir()
    path.write_text("{ not json", encoding="utf-8")
    assert not guide.show_skills(tmp_path, {"news": False})
    assert path.read_text(encoding="utf-8") == "{ not json" and guide.hidden_skills(tmp_path) == set()


def test_only_skills_that_claude_loads_get_a_chat_setting(tmp_path, monkeypatch):
    monkeypatch.setattr("pathlib.Path.home", lambda: tmp_path)
    monkeypatch.delenv("MUSH_GLOBAL_SKILLS", raising=False)
    for folder in (".claude/skills/news", ".claude/skills/synced/a/pdf", ".agents/skills/other"):
        (tmp_path / folder).mkdir(parents=True)
        (tmp_path / folder / "SKILL.md").write_text("---\nname: x\ndescription: y\n---\n", encoding="utf-8")
    raw = {"global:news": False, "global:synced/a/pdf": True, "global:other": False, "plan": False}
    assert skills.chat_skills(raw, tmp_path) == {"news": False, "pdf": True}
    assert skills.chat_skills({"global:news": "no"}, tmp_path) is None
