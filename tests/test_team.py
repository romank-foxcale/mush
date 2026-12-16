import json
import tomllib
from pathlib import Path

import pytest

from mush import cli, team
from mush import config as cfg

PV = """
[repos]
backend = { url = "github.com/acme/backend" }
web     = { url = "github.com/acme/web" }
infra   = { url = "github.com/acme/infra" }

[workspace]
lead = "roman"

[mushers]
roman = { github = "romank-foxcale" }
a     = { github = "alice-gh" }
b     = { github = "bob-gh" }
c     = {}

[areas]
backend    = { repo = "backend", lead = "a" }
db         = { in = "backend", paths = ["db/", "migrations/"], lead = "roman" }
migrations = { in = "db", paths = ["migrations/old/"], lead = "b" }
fe         = { repo = "web", lead = "b" }
infra      = { repo = "infra", lead = "c" }
"""


def pv() -> team.Team:
    data = tomllib.loads(PV)
    assert cfg.validate(data) == []
    return team.Team(data, git_name=lambda: None)


def nobody() -> None:
    return None


@pytest.mark.parametrize("repo, path, area", [
    ("backend", "db/schema.sql", "db"),
    ("backend", "db", "db"),
    ("backend", "dbx/file.py", "backend"),  # a prefix is a folder, not a string start
    ("backend", "api/views.py", "backend"),
    ("backend", "migrations/old/0001.sql", "migrations"),  # the longest prefix wins
    ("backend", "migrations/0002.sql", "db"),
    ("backend", "migrations\\0002.sql", "db"),  # Windows separators
    ("web", "src/app.ts", "fe"),
    ("web", "db/x", "fe"),  # db/ is a backend path only
    (None, "notes/rule.md", None),  # the hub's own files belong to the workspace
])
def test_owner_is_the_most_specific_area(repo, path, area):
    assert pv().owner(repo, path) == area


def test_hierarchy_and_escalation():
    t = pv()
    assert t.chain("migrations") == ["migrations", "db", "backend", None]
    assert t.children(None) == ["backend", "fe", "infra"]
    # SPEC: a change to db that also touches backend/api/ needs a
    assert t.approver([("backend", "db/x.sql"), ("backend", "api/v.py")]) == ("backend", "a")
    assert t.approver([("backend", "db/x.sql"), ("backend", "migrations/old/1.sql")]) == ("db", "roman")
    assert t.approver([("backend", "db/x.sql"), ("web", "src/a.ts")]) == (None, "roman")
    assert t.approver([("infra", "main.tf")]) == ("infra", "c")


def test_single_repo_ignores_the_repo_part():
    data = tomllib.loads('[mushers]\nr = { github = "r" }\ns = { github = "s" }\n'
                        '[workspace]\nlead = "r"\n[areas]\ndb = { paths = ["db/"], lead = "s" }\n')
    t = team.Team(data, git_name=nobody)
    assert t.owner(None, "db/a.sql") == "db"
    assert t.owner(None, "src/a.py") is None
    assert t.lead(None) == "r"


@pytest.mark.parametrize("data, lead", [
    ({"mushers": {"x": {}}}, "x"),  # the only musher
    ({"mushers": {"x": {}, "y": {}}}, None),  # several and no [workspace] lead: unresolved
    ({}, "Git Name"),  # no mushers: the git user
])
def test_workspace_lead(data, lead):
    assert team.Team(data, git_name=lambda: "Git Name").workspace_lead() == lead


MUSHERS = {"mushers": {"roman": {"github": "romank-foxcale"}, "rina": {"github": "rina-gh"}}}


@pytest.mark.parametrize("env, login, name, expected", [
    ({"MUSH_ME": "rina"}, "romank-foxcale", "Roman Kozyrev", ("rina", "MUSH_ME")),
    ({"MUSH_ME": "ghost"}, None, None, (None, "MUSH_ME 'ghost' is not in [mushers]")),
    ({}, "ROMANK-FOXCALE", None, ("roman", "gh login ROMANK-FOXCALE")),
    ({}, "stranger", "Roman Kozyrev", ("roman", "git user.name 'Roman Kozyrev'")),
    ({}, None, "rina", ("rina", "git user.name 'rina'")),
    ({}, None, "Rina Roman", (None, "git user.name 'Rina Roman' matches several mushers: rina, roman")),
    ({}, None, "Someone Else", (None, "no musher matches MUSH_ME, the gh login or git user.name; set MUSH_ME")),
])
def test_whoami(env, login, name, expected):
    me = team.whoami(MUSHERS, env=env, gh_login=lambda: login, git_name=lambda: name)
    assert (me.name, me.how) == expected


def test_whoami_without_mushers_is_the_git_user():
    me = team.whoami({}, env={}, gh_login=lambda: "x", git_name=lambda: "Roman Kozyrev")
    assert (me.name, me.how) == ("Roman Kozyrev", "git user.name")


def test_unknown_identity_is_shown_not_dropped():
    t = pv()
    me = team.Identity(None, "no musher matches")
    assert "problem: who am I: unresolved (no musher matches)" in t.tree("pv", me)
    assert t.as_json(me)["problems"] == ["who am I: unresolved (no musher matches)"]


def test_tree_matches_the_spec_shape():
    assert pv().tree("pv", team.Identity("roman", "MUSH_ME")) == "\n".join([
        "pv ─ roman (you)",
        "├── backend ─ a",
        "│   └── db ─ roman (you)",
        "│       └── migrations ─ b",
        "├── fe ─ b",
        "└── infra ─ c",
        "you: roman (MUSH_ME)",
    ])


def test_json_for_agents():
    out = pv().as_json(team.Identity("roman", "MUSH_ME"))
    assert out["me"] == {"name": "roman", "how": "MUSH_ME", "github": "romank-foxcale"}
    assert out["areas"]["db"] == {"lead": "roman", "github": "romank-foxcale", "parent": "backend",
                                  "repo": "backend", "paths": ["db", "migrations"], "areas": ["migrations"],
                                  "leads_chain": ["roman", "a", "roman"]}


@pytest.mark.parametrize("areas, error", [
    ('x = { paths = ["db/"], lead = "r" }\ny = { paths = ["db"], lead = "r" }',
     "areas.y: path 'db' is already in area 'x'; one path belongs to one area"),
    ('x = { paths = ["db/"], lead = "r" }\ny = { paths = ["db/sub"], lead = "r" }', None),  # nested is fine
])
def test_same_path_in_two_areas_is_an_error(areas, error):
    errors = cfg.validate(tomllib.loads(f'[mushers]\nr = {{}}\n[areas]\n{areas}\n'))
    assert errors == ([error] if error else [])


def test_same_path_in_two_repos_is_fine():
    data = tomllib.loads(PV)
    data["areas"]["web-db"] = {"repo": "web", "paths": ["db/"], "lead": "b"}
    assert cfg.validate(data) == []


def test_repo_area_twice_is_an_error():
    data = tomllib.loads(PV)
    data["areas"]["fe2"] = {"repo": "web", "lead": "b"}
    assert cfg.validate(data) == ["areas.fe2: path '(whole repo)' is already in area 'fe'; one path belongs to one area"]


def test_codeowners_per_repo_wider_first():
    assert pv().codeowners("backend").splitlines()[1:] == [
        "* @romank-foxcale",
        "* @alice-gh",
        "/db/ @romank-foxcale",
        "/migrations/ @romank-foxcale",
        "/migrations/old/ @bob-gh",
    ]
    assert pv().codeowners("infra").splitlines()[1:] == [
        "* @romank-foxcale", "# *: area infra, lead c has no github login"]


ONE_REPO = '[mushers]\nr = { github = "r-gh" }\ns = { github = "s-gh" }\n[workspace]\nlead = "r"\n' \
           '[areas]\ndb = { paths = ["db/"], lead = "s" }\n'


@pytest.fixture
def one_repo(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    (tmp_path / "mush.toml").write_text(ONE_REPO, encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("MUSH_ME", "r")
    return tmp_path


def test_cli_codeowners_needs_confirmation(one_repo: Path, capsys, monkeypatch):
    monkeypatch.setattr("sys.stdin.isatty", lambda: False)
    assert cli.main(["team", "--codeowners"]) == 1
    out = capsys.readouterr()
    assert "+/db/ @s-gh" in out.out and "--yes" in out.err
    assert not (one_repo / ".github" / "CODEOWNERS").exists()


def test_cli_codeowners_writes_existing_location(one_repo: Path, capsys):
    (one_repo / "CODEOWNERS").write_text("* @old\n", encoding="utf-8")
    assert cli.main(["--dry-run", "team", "--codeowners"]) == 0
    assert "-* @old" in capsys.readouterr().out
    assert cli.main(["team", "--codeowners", "--yes"]) == 0
    assert (one_repo / "CODEOWNERS").read_text(encoding="utf-8").endswith("* @r-gh\n/db/ @s-gh\n")
    assert not (one_repo / ".github").exists()
    assert cli.main(["team", "--codeowners"]) == 0
    assert "is up to date" in capsys.readouterr().out


def test_cli_codeowners_in_a_hub_only_prints(tmp_path: Path, monkeypatch, capsys):
    (tmp_path / "mush.toml").write_text(PV, encoding="utf-8")
    monkeypatch.chdir(tmp_path)
    assert cli.main(["team", "--codeowners", "--yes"]) == 0
    assert "== backend: commit this as .github/CODEOWNERS through a trail" in capsys.readouterr().out
    assert list(tmp_path.iterdir()) == [tmp_path / "mush.toml"]


def test_cli_team_json(one_repo: Path, capsys):
    assert cli.main(["team", "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["me"]["name"] == "r"


def test_area_without_lead_takes_the_parent_lead():
    data = tomllib.loads(PV.replace('db         = { in = "backend", paths = ["db/", "migrations/"], lead = "roman" }',
                                    'db         = { in = "backend", paths = ["db/", "migrations/"] }')
                         .replace('fe         = { repo = "web", lead = "b" }', 'fe         = { repo = "web" }'))
    assert cfg.validate(data) == []
    t = team.Team(data, git_name=lambda: None)
    assert t.lead("db") == "a"  # the parent area
    assert t.lead("migrations") == "b"  # its own lead still wins
    assert t.lead("fe") == "roman"  # no parent area: the workspace lead
    assert "/ @romank-foxcale" not in t.codeowners("web") and "* @romank-foxcale" in t.codeowners("web")
