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


def test_a_text_only_call_is_told_the_reference_files_are_not_there(tmp_path):
    from mush.agents import skills
    (tmp_path / "skills" / "deep" / "references").mkdir(parents=True)
    (tmp_path / "skills" / "deep" / "SKILL.md").write_text("---\nname: deep\ndescription: d\n---\n\nBody\n")
    (tmp_path / "skills" / "deep" / "references" / "long.md").write_text("Long\n")
    text = skills.inline(["project:deep"], tmp_path)
    assert "(references/long.md) are not available" in text
    assert "not available" not in skills.inline(["test"])   # its job files are not reference files


def test_a_workspace_file_is_copied_in_recorded_and_refreshed(ws):
    route = lambda method, rel, payload=None, action="": skillfiles.route(method, action, "project:demo", rel, payload or {}, ws)  # noqa: E731
    repo_doc = ws / ".mush" / "repos" / "api" / "docs" / "api.md"
    repo_doc.parent.mkdir(parents=True)
    repo_doc.write_text("v1\n", encoding="utf-8")
    assert skillfiles.workspace_files(ws, "docs/API") == [".mush/repos/api/docs/api.md"]
    assert route("POST", "api.md", {"path": "../outside.md"}, "import")[0] == 404
    status, body = route("POST", "api.md", {"path": ".mush/repos/api/docs/api.md"}, "import")
    assert status == 200 and "api.md" in body["check"]["orphans"]
    folder = ws / "skills" / "demo"
    assert skillfiles.sources(folder)["api.md"]["path"] == ".mush/repos/api/docs/api.md"
    assert ".sources.json" not in skillfiles.files(folder)
    assert route("POST", "api.md", {"path": ".mush/repos/api/docs/api.md"}, "import")[0] == 409
    assert route("POST", "api.md", {}, "refresh")[1]["changed"] is False
    repo_doc.write_text("v2\n", encoding="utf-8")
    status, body = route("POST", "api.md", {}, "refresh")
    assert status == 200 and body["changed"] and (folder / "api.md").read_text(encoding="utf-8") == "v2\n"
    assert route("POST", "mocks.md", {}, "refresh")[0] == 404  # not a copy
    route("POST", "api.md", {"to": "ref/api.md"}, "rename")
    assert list(skillfiles.sources(folder)) == ["ref/api.md"]
    route("DELETE", "ref/api.md")
    assert skillfiles.sources(folder) == {} and not (folder / ".sources.json").exists()


def test_the_search_skips_git_and_build_folders(ws):
    for rel in (".git/x.md", "node_modules/y.md", "docs/z.md", "docs/pic.png"):
        (ws / rel).parent.mkdir(parents=True, exist_ok=True)
        (ws / rel).write_text("x", encoding="utf-8")
    assert skillfiles.workspace_files(ws, ".md") == ["docs/z.md", "skills/demo/SKILL.md", "skills/demo/mocks.md", "skills/demo/orphan.md"]
