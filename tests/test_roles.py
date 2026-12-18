import shutil
import subprocess
import zipfile
from pathlib import Path

import pytest

ROLES = Path(__file__).parents[1] / "mush" / "roles"
SKILLS = {"lean-code": "LICENSE-ponytail", "test": "LICENSE-superpowers", "debug": "LICENSE-superpowers",
          "plan": "LICENSE-grilling", "design": "LICENSE-codebase-design"}
WRITERS = {"write", "test-first"}


def frontmatter(path: Path) -> dict[str, str]:
    lines = path.read_text(encoding="utf-8").splitlines()
    assert lines[0] == "---", path
    end = lines.index("---", 1)
    return dict(line.split(": ", 1) for line in lines[1:end])


def role_files() -> list[Path]:
    return sorted(ROLES.glob("*.md"))


def test_roles_exist():
    names = {path.stem for path in role_files()}
    assert {"propose", "judge", "write", "investigate", "test-first", "security", "review", "review-judge",
            "assess", "assess-judge", "triage", "collect", "sceptic", "sceptic-judge", "learn", "note"} <= names


@pytest.mark.parametrize("path", role_files(), ids=lambda p: p.stem)
def test_role_frontmatter(path: Path):
    meta = frontmatter(path)
    assert meta["role"] == path.stem
    assert meta["access"] == ("write" if path.stem in WRITERS else meta["access"])
    assert meta["access"] in {"read", "write", "none"}
    assert meta["summary"]
    skills = [s.strip() for s in meta["skills"].strip("[]").split(",") if s.strip()]
    assert set(skills) <= {d.name for d in (ROLES / 'skills').iterdir() if d.is_dir()}, skills


@pytest.mark.parametrize("skill,licence", SKILLS.items())
def test_skill_keeps_credit_and_licence(skill: str, licence: str):
    text = (ROLES / "skills" / skill / "SKILL.md").read_text(encoding="utf-8")
    assert "Adapted from" in text
    assert "MIT" in (ROLES / "skills" / skill / licence).read_text(encoding="utf-8")


@pytest.mark.skipif(shutil.which("uv") is None, reason="uv not on PATH")
def test_wheel_ships_roles_and_licences(tmp_path: Path):
    subprocess.run(["uv", "build", "--wheel", "--out-dir", str(tmp_path)], cwd=ROLES.parents[1], check=True,
                   capture_output=True)
    names = set(zipfile.ZipFile(next(tmp_path.glob("*.whl"))).namelist())
    assert "mush/roles/judge.md" in names
    for skill, licence in SKILLS.items():
        assert f"mush/roles/skills/{skill}/{licence}" in names
