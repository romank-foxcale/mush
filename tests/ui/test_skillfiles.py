import pytest

from mush.ui import devmode, skillfiles

SKILL = "---\nname: demo\ndescription: A demo.\n---\n\n# Demo\n\nFor mocks, see `mocks.md`. Also [old](gone.md) and `x.Delay`.\n"


@pytest.fixture
def ws(tmp_path):
    folder = tmp_path / "skills" / "demo"
    folder.mkdir(parents=True)
    (folder / "SKILL.md").write_text(SKILL, encoding="utf-8")
    (folder / "mocks.md").write_text("# Mocks\n", encoding="utf-8")
    (folder / "orphan.md").write_text("# Orphan\n", encoding="utf-8")
    return tmp_path


def test_links_takes_only_relative_text_files():
    assert skillfiles.links(SKILL) == ["mocks.md", "gone.md"]
    assert skillfiles.links("see `../x.md`, `/abs.md`, `SKILL.md`, `https://a.b/c.md`, `ref/deep.md`") == ["ref/deep.md"]


def test_check_lists_missing_links_and_files_nothing_links_to(ws):
    assert skillfiles.check(ws / "skills" / "demo") == {"missing": ["gone.md (in SKILL.md)"], "orphans": ["orphan.md"]}


def test_project_skill_files_can_be_created_renamed_and_deleted(ws):
    route = lambda method, rel, payload=None, action="": skillfiles.route(method, action, "project:demo", rel, payload or {}, ws)  # noqa: E731
    assert route("GET", "mocks.md")[1]["text"] == "# Mocks\n"
    status, body = route("PUT", "ref/props.md", {"text": "# Props\n", "create": True})
    assert status == 200 and "ref/props.md" in body["check"]["orphans"]
    assert route("PUT", "ref/props.md", {"text": "x", "create": True})[0] == 409
    status, body = route("POST", "mocks.md", {"to": "test-doubles.md"}, "rename")
    assert status == 200 and "see `test-doubles.md`" in (ws / "skills" / "demo" / "SKILL.md").read_text(encoding="utf-8")
    assert route("DELETE", "ref/props.md")[0] == 200 and not (ws / "skills" / "demo" / "ref").exists()
    assert route("DELETE", "SKILL.md")[0] == 422


def test_bad_names_and_bad_skill_text_are_refused(ws):
    route = lambda method, rel, payload=None: skillfiles.route(method, "", "project:demo", rel, payload or {}, ws)  # noqa: E731
    for rel in ("../x.md", "a/b/c.md", "/x.md", "run.exe", "C:x.md", ".hidden/.md"):
        assert route("PUT", rel, {"text": "x"})[0] == 422, rel
    assert route("PUT", "SKILL.md", {"text": " "})[0] == 422
    assert route("PUT", "mocks.md", {"text": "new", "expected_text": "not the saved text"})[0] == 409


def test_builtin_skills_change_only_in_dev_mode(monkeypatch, tmp_path):
    assert skillfiles.route("PUT", "", "lean-code", "SKILL.md", {"text": "x"}, tmp_path)[0] == 403
    assert skillfiles.route("GET", "", "lean-code", "SKILL.md", {}, tmp_path)[0] == 200
    monkeypatch.setitem(devmode.MODE, "on", True)
    monkeypatch.setattr(devmode, "available", lambda: True)
    assert skillfiles.writable("mush") and not skillfiles.writable("global")


def test_a_text_only_call_is_told_the_reference_files_are_not_there():
    from mush.agents import skills
    text = skills.inline(["tdd"])
    assert "honest-tests.md, mocks.md, mutation-check.md) are not available" in text
    assert "not available" not in skills.inline(["writing-skills-from-sources"])
