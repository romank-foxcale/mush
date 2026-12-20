import json
import os
import time
from pathlib import Path

import pytest

from conftest import make_remote
from mush import cli, guide, notes, trails
from mush import workspace as ws
from mush.team import Team
from mush.workspace import git

AREAS = """
[mushers]
roman = { github = "romank-foxcale" }
a     = { github = "alice-gh" }

[workspace]
lead = "roman"

[areas]
backend = { paths = ["backend/"], lead = "a" }
db      = { in = "backend", paths = ["backend/db/"], lead = "roman" }
fe      = { paths = ["web/"], lead = "a" }
"""


def note(kind="rule", area=None, status="active", summary="Do the thing.", evidence="[]", extra="", body="Why."):
    area_line = f"area: {area}\n" if area else ""
    return f"---\nkind: {kind}\n{area_line}status: {status}\nsummary: {summary}\nevidence: {evidence}\n{extra}---\n\n{body}\n"


def space(tmp_path: Path, files: dict[str, str], config: str = AREAS) -> ws.Workspace:
    root = tmp_path / "ws"
    root.mkdir()
    ws.init(root, [])
    (root / "mush.toml").write_text(config, encoding="utf-8")
    for name, text in files.items():
        (root / name).parent.mkdir(parents=True, exist_ok=True)
        (root / name).write_text(text, encoding="utf-8")
    return ws.load(root)


RULES = {
    "notes/ws-rule.md": note(summary="WS-RULE-MARKER: never store secrets."),
    "notes/backend-rule.md": note(area="backend", summary="BACKEND-RULE-MARKER: log every error."),
    "notes/db-rule.md": note(area="db", summary="DB-RULE-MARKER: every migration is reversible."),
    "notes/fe-rule.md": note(area="fe", summary="FE-RULE-MARKER: no inline styles."),
    "notes/db-decision.md": note(kind="decision", area="db", summary="We use Postgres."),
    "notes/old-rule.md": note(area="db", status="superseded", summary="OLD-MARKER", extra="superseded_by: notes/db-rule.md\n"),
}


def test_valid_notes_have_no_errors(tmp_path: Path):
    w = space(tmp_path, RULES)
    assert notes.validate(w, notes.load(w)) == []


def test_spec_example_note_parses_with_comments_and_bom():
    text = "﻿---\r\nkind: rule                # rule | decision | debt\r\narea: db                  # omit\r\n" \
           "status: active\r\nsummary: Use #pragma once.\r\nevidence: [backend/migrations/README.md]\r\n---\r\n\r\nWhy.\r\n"
    parsed = notes.parse("notes/x.md", text)
    assert parsed.fields == {"kind": "rule", "area": "db", "status": "active", "summary": "Use #pragma once.",
                             "evidence": ["backend/migrations/README.md"]}
    assert parsed.body == "Why."


@pytest.mark.parametrize("text, error", [
    ("no frontmatter", "notes/x.md: no frontmatter between '---' lines"),
    (note(kind="idea"), "notes/x.md: kind must be one of ['company', 'debt', 'decision', 'issue', 'rule']"),
    (note(status="done"), "notes/x.md: status must be one of ['active', 'retired', 'superseded']"),
    (note(summary=""), "notes/x.md: 'summary' is required"),
    (note(area="ops"), "notes/x.md: unknown area 'ops'"),
    (note(evidence="[missing.txt, https://example.com/x]"), "notes/x.md: evidence 'missing.txt' does not exist"),
    (note(evidence="mush.toml"), "notes/x.md: evidence must be a list, e.g. [path, URL]"),
    (note(status="superseded"), "notes/x.md: a superseded note needs 'superseded_by'"),
    (note(extra="superseded_by: notes/gone.md\n"), "notes/x.md: superseded_by 'notes/gone.md' is not a note"),
    (note(kind="debt", body=""), "notes/x.md: a debt note names its removal condition in the body"),
    (note(extra="verified_at: 2026-01-01\n"), "notes/x.md: unknown key 'verified_at'"),
    (note(extra="kind: rule\n"), "notes/x.md: 'kind' is set twice"),
])
def test_each_problem_is_reported(tmp_path: Path, text: str, error: str):
    w = space(tmp_path, {"notes/x.md": text})
    assert notes.validate(w, notes.load(w)) == [error]


LINKED = {
    "notes/db-engine.md": note(kind="decision", area="db", summary="DB-ENGINE-MARKER: we use Postgres.",
                               body="LINKED-BODY-MARKER"),
    "notes/db-rule.md": note(area="db", summary="DB-RULE-MARKER: every migration is reversible.",
                             extra="related: [notes/db-engine.md]\n"),
    "notes/old.md": note(kind="decision", status="superseded", summary="OLD",
                         extra="superseded_by: notes/db-engine.md\nrelated: [notes/db-rule.md]\n"),
}


@pytest.mark.parametrize("related, error", [
    ("[notes/gone.md]", "notes/x.md: related 'notes/gone.md' is not a note"),
    ("[notes/x.md]", "notes/x.md: related names the note itself"),
    ("notes/x.md", "notes/x.md: related must be a list of note paths, e.g. [notes/x.md]"),
])
def test_a_broken_link_is_an_error(tmp_path: Path, related: str, error: str):
    w = space(tmp_path, {"notes/x.md": note(extra=f"related: {related}\n")})
    assert notes.validate(w, notes.load(w)) == [error]


def test_one_link_shows_on_both_notes_without_a_write(tmp_path: Path):
    w = space(tmp_path, LINKED)
    before = (w.root / "notes" / "db-engine.md").read_text(encoding="utf-8")
    by_path = {n.path: n for n in notes.load(w)}
    assert notes.validate(w, list(by_path.values())) == []
    assert by_path["notes/db-rule.md"].links == ["notes/db-engine.md"]
    assert by_path["notes/db-engine.md"].linked_from == ["notes/db-rule.md"]
    assert by_path["notes/db-engine.md"].links == ["notes/db-rule.md"]
    assert (w.root / "notes" / "db-engine.md").read_text(encoding="utf-8") == before


def test_a_rule_names_its_links_but_the_prompt_never_holds_their_text(tmp_path: Path):
    w = space(tmp_path, LINKED)
    block = notes.prompt_block(Team(w.config.data), notes.load(w), [(None, "backend/db/m.sql")])
    assert "(`notes/db-rule.md`; see also: notes/db-engine.md)" in block
    # the linked decision is in the prompt only as its own line (decisions of the area reach role prompts); a link
    # never pulls in the text of the note it names
    assert block.count("DB-ENGINE-MARKER") == 1 and "- Decision: DB-ENGINE-MARKER" in block
    assert "LINKED-BODY-MARKER" not in block


def test_a_link_to_a_superseded_note_and_long_notes_warn_but_sync_still_writes(tmp_path: Path):
    files = {**LINKED,
             "notes/a.md": note(summary="x" * 161, extra="related: [notes/old.md]\n", body="y" * 2049)}
    w = space(tmp_path, files)
    all_notes = notes.load(w)
    assert notes.validate(w, all_notes) == []
    warned = notes.warnings_for(w, all_notes)
    assert warned == [
        "notes/a.md: related 'notes/old.md' is superseded; link 'notes/db-engine.md' instead",
        "notes/a.md: summary has 161 characters, more than 160 ([notes] max_summary_chars); it goes into every "
        "prompt of its area, so shorten it",
        "notes/a.md: body has 2049 bytes, more than 2048 ([notes] max_body_bytes); split it into linked notes or "
        "shorten it"]
    result = notes.sync(w, Team(w.config.data), all_notes)
    assert result.errors == [] and result.warnings[:3] == warned and (w.root / "AGENTS.md").is_file()


def test_the_limits_come_from_the_config(tmp_path: Path):
    w = space(tmp_path, {"notes/a.md": note(summary="x" * 20, body="y" * 20)},
              AREAS + "\n[notes]\nmax_summary_chars = 10\nmax_body_bytes = 10\n")
    assert [line.split(":")[1].split()[0] for line in notes.warnings_for(w, notes.load(w))] == ["summary", "body"]


def test_mush_notes_shows_one_note_with_its_links(tmp_path: Path, monkeypatch, capsys):
    w = space(tmp_path, LINKED)
    monkeypatch.chdir(w.root)
    assert cli.main(["notes", "notes/db-engine.md"]) == 0
    out = capsys.readouterr().out
    assert out.startswith("notes/db-engine.md\n  kind: decision\n") and "LINKED-BODY-MARKER" in out
    assert "  <- notes/db-rule.md  DB-RULE-MARKER: every migration is reversible." in out
    assert cli.main(["notes", "notes/db-rule.md"]) == 0
    assert "  -> notes/db-engine.md  DB-ENGINE-MARKER: we use Postgres." in capsys.readouterr().out
    assert cli.main(["notes", "notes/gone.md"]) == 1
    assert "no note 'notes/gone.md'" in capsys.readouterr().err
    assert cli.main(["notes", "db"]) == 0  # an area still lists the index
    assert capsys.readouterr().out.splitlines()[0].startswith("notes/db-engine.md  decision  db")


def test_hub_evidence_points_into_the_repo_clone(tmp_path: Path):
    remote = make_remote(tmp_path / "remotes" / "backend.git", {"db/README.md": "x\n"})
    (tmp_path / "hub").mkdir()
    ws.init(tmp_path / "hub", [str(remote)])
    w = ws.load(tmp_path / "hub")
    (w.root / "notes").mkdir()
    (w.root / "notes" / "a.md").write_text(note(evidence="[backend/db/README.md]"), encoding="utf-8")
    (w.root / "notes" / "b.md").write_text(note(evidence="[backend/db/GONE.md]"), encoding="utf-8")
    assert notes.validate(w, notes.load(w)) == ["notes/b.md: evidence 'backend/db/GONE.md' does not exist"]


def test_record_references_in_evidence_are_not_files(tmp_path: Path):
    """An issue that mush writes during a run names the run (`run:<id>`); the notes check must not fail on it, or the
    gate fails on mush's own note and the agent cannot fix it."""
    remote = make_remote(tmp_path / "remotes" / "backend.git", {"db/README.md": "x\n"})
    (tmp_path / "hub").mkdir()
    ws.init(tmp_path / "hub", [str(remote)])
    w = ws.load(tmp_path / "hub")
    (w.root / "notes").mkdir()
    (w.root / "notes" / "a.md").write_text(note(evidence="[run:20261220-201940-do-88b0, task:T001, pr:api#3]"),
                                           encoding="utf-8")
    assert notes.validate(w, notes.load(w)) == []


def summaries(rules) -> list[str]:
    return [str(n.get("summary")).split(":")[0] for n in rules]


def test_rules_of_touched_areas_and_their_parents(tmp_path: Path):
    w = space(tmp_path, RULES)
    t, all_notes = Team(w.config.data), notes.load(w)
    # SPEC: a change in backend/db/ gets db, backend and workspace rules, not fe rules
    assert summaries(notes.rules_for_files(t, all_notes, [(None, "backend/db/m.sql")])) == [
        "WS-RULE-MARKER", "BACKEND-RULE-MARKER", "DB-RULE-MARKER"]
    assert summaries(notes.rules_for_files(t, all_notes, [(None, "web/a.ts"), (None, "README.md")])) == [
        "WS-RULE-MARKER", "FE-RULE-MARKER"]
    block = notes.prompt_block(t, all_notes, [(None, "backend/api/v.py")])
    assert "BACKEND-RULE-MARKER" in block and "DB-RULE-MARKER" not in block and "OLD-MARKER" not in block
    assert "### Area backend (lead: a)" in block and "(`notes/backend-rule.md`)" in block
    # a role prompt also gets the decisions and debts of its areas; AGENTS.md (the default kinds) lists rules only
    db_block = notes.prompt_block(t, all_notes, [(None, "backend/db/m.sql")])
    assert "- Decision: We use Postgres. (`notes/db-decision.md`)" in db_block and "DB-RULE-MARKER" in db_block
    assert "We use Postgres." not in summaries(notes.rules_for_files(t, all_notes, [(None, "backend/db/m.sql")]))


def test_index_by_area(tmp_path: Path):
    w = space(tmp_path, RULES)
    lines = notes.index(Team(w.config.data), notes.load(w), "db")
    assert [l.split()[0] for l in lines] == ["notes/backend-rule.md", "notes/db-decision.md", "notes/db-rule.md",
                                              "notes/old-rule.md", "notes/ws-rule.md"]
    assert lines[2] == "notes/db-rule.md  rule  db  active  DB-RULE-MARKER: every migration is reversible."


def test_sync_writes_the_block_and_keeps_the_rest(tmp_path: Path):
    w = space(tmp_path, {**RULES, "AGENTS.md": "# Project rules\n\nHand-written.\n"})
    t = Team(w.config.data)
    result = notes.sync(w, t, notes.load(w))
    assert result.errors == [] and w.root / "AGENTS.md" in result.written
    text = (w.root / "AGENTS.md").read_text(encoding="utf-8")
    assert text.startswith("# Project rules\n\nHand-written.\n\n" + notes.BEGIN)
    assert all(m in text for m in ("WS-RULE-MARKER", "DB-RULE-MARKER", "FE-RULE-MARKER"))
    assert "OLD-MARKER" not in text and "We use Postgres" not in text
    assert (w.root / "CLAUDE.md").read_text(encoding="utf-8") == "@AGENTS.md\n"
    (w.root / "notes" / "fe-rule.md").unlink()
    notes.sync(w, t, notes.load(w))
    again = (w.root / "AGENTS.md").read_text(encoding="utf-8")
    assert again.count(notes.BEGIN) == 1 and "FE-RULE-MARKER" not in again and "Hand-written." in again
    assert notes.sync(w, t, notes.load(w)).written == []  # nothing changed


def test_sync_sends_agents_to_the_mush_verbs(tmp_path: Path):
    """A chat agent asked to review a PR or for its tasks used other skills and never mush (2026-12-02): AGENTS.md
    and a Claude Code skill now name the verb for each job."""
    w = space(tmp_path, {}, AREAS + '\n[plugins]\nuse = ["threads"]\n')
    result = notes.sync(w, Team(w.config.data), [])
    assert result.errors == []
    agents = (w.root / "AGENTS.md").read_text(encoding="utf-8")
    use, rules = agents.index("## Use mush first"), agents.index("## Rules")
    assert agents.index(notes.BEGIN) < use < rules < agents.index(notes.END)
    for command in ("`mush review <pr>`", "`mush next [area]`", "`mush check [trail]`", "`mush build", "`mush fix",
                    "`mush plan", "`mush threads`"):
        assert command in agents, command
    assert "`mush data`" not in agents  # only the plugins this workspace turned on

    skill = (w.root / guide.SKILL).read_text(encoding="utf-8")
    front = skill.split("---")[1]
    assert "name: mush" in front and all(w_ in front for w_ in ("review", "tasks", "check", "fix a bug"))
    assert guide.MARKER in skill and "`mush review <pr>`" in skill
    assert notes.sync(w, Team(w.config.data), []).written == []  # nothing changed


def test_sync_keeps_a_skill_it_did_not_write(tmp_path: Path):
    w = space(tmp_path, {".claude/skills/mush/SKILL.md": "my own skill\n"})
    notes.sync(w, Team(w.config.data), [])
    assert (w.root / guide.SKILL).read_text(encoding="utf-8") == "my own skill\n"


def test_cli_init_writes_the_guide(tmp_path: Path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    assert cli.main(["init"]) == 0
    assert "## Use mush first" in (tmp_path / "AGENTS.md").read_text(encoding="utf-8")
    assert (tmp_path / guide.SKILL).is_file()


def test_existing_claude_md_is_not_touched(tmp_path: Path):
    w = space(tmp_path, {"CLAUDE.md": "my own\n"})
    notes.sync(w, Team(w.config.data), [])
    assert (w.root / "CLAUDE.md").read_text(encoding="utf-8") == "my own\n"


def test_trail_session_gets_workspace_and_area_rules(tmp_path: Path):
    """Plan WP9 check: a trail session gets the workspace and area rule markers, and the trail stays clean."""
    remotes = {r: make_remote(tmp_path / "remotes" / f"{r}.git") for r in ("backend", "web")}
    hub_config = AREAS.replace('paths = ["backend/"]', 'repo = "backend"').replace(
        'paths = ["backend/db/"]', 'paths = ["db/"]').replace('paths = ["web/"]', 'repo = "web"')
    (tmp_path / "hub").mkdir()
    ws.init(tmp_path / "hub", [str(r) for r in remotes.values()])
    config = (tmp_path / "hub" / "mush.toml").read_text(encoding="utf-8") + hub_config
    (tmp_path / "hub" / "mush.toml").write_text(config, encoding="utf-8")
    w = ws.load(tmp_path / "hub")
    for name, text in RULES.items():
        (w.root / name).parent.mkdir(parents=True, exist_ok=True)
        (w.root / name).write_text(text, encoding="utf-8")
    opened = trails.open_trail(w, "feat")
    assert notes.validate(w, notes.load(w)) == []
    assert notes.sync(w, Team(w.config.data), notes.load(w)).errors == []

    trail_md = (trails.root(w, "feat") / "AGENTS.md").read_text(encoding="utf-8")
    backend_part, web_part = trail_md.split("## Rules for web/")
    assert all(m in backend_part for m in ("WS-RULE-MARKER", "BACKEND-RULE-MARKER", "DB-RULE-MARKER"))
    assert "FE-RULE-MARKER" not in backend_part
    assert "WS-RULE-MARKER" in web_part and "FE-RULE-MARKER" in web_part and "DB-RULE-MARKER" not in web_part
    assert "## Use mush first" in trail_md.split("## Rules for backend/")[0]  # trail sessions find the verbs too
    assert (trails.root(w, "feat") / "CLAUDE.md").read_text(encoding="utf-8") == "@AGENTS.md\n"
    backend_rules = (opened["backend"] / notes.TRAIL_RULES).read_text(encoding="utf-8")
    assert "DB-RULE-MARKER" in backend_rules and "FE-RULE-MARKER" not in backend_rules
    for worktree in opened.values():
        assert git(worktree, "status", "--porcelain").stdout == ""  # the rules file is excluded, not dirt
    assert trails.remove_trail(w, "feat", ["web"])


def test_size_check_refuses_and_writes_nothing(tmp_path: Path):
    w = space(tmp_path, {f"notes/r{i}.md": note(summary="x" * 400) for i in range(100)})
    result = notes.sync(w, Team(w.config.data), notes.load(w))
    assert len(result.errors) == 1 and "AGENTS.md" in result.errors[0] and "at most 32768" in result.errors[0]
    assert not (w.root / "AGENTS.md").exists()


def test_evidence_changed_after_the_note(tmp_path: Path):
    w = space(tmp_path, {"src/a.py": "x = 1\n", "src/b.py": "y = 1\n",
                         "notes/a.md": note(evidence="[src/a.py, src/b.py]")})
    git(w.root, "add", "-A")
    git(w.root, "commit", "--quiet", "-m", "one")
    assert notes.evidence_changed(w, notes.load(w)) == []
    (w.root / "src" / "a.py").write_text("x = 2\n", encoding="utf-8")
    assert notes.evidence_changed(w, notes.load(w)) == [
        "notes/a.md: evidence 'src/a.py' changed after the note; check the note still holds"]
    future = str(int(time.time()) + 100)
    env = {**os.environ, "GIT_COMMITTER_DATE": f"{future} +0000"}
    import subprocess
    subprocess.run(["git", "commit", "--quiet", "-am", "two"], cwd=w.root, env=env, check=True)
    assert len(notes.evidence_changed(w, notes.load(w))) == 1  # still newer than the note after the commit


DRAFT = """```
NOTE: notes/db-down-steps.md
SUPERSEDES: notes/db-rule.md
OTHER: The CI cache is slow.

---
kind: rule
area: db
status: active
summary: Every migration has a down step.
evidence: []
---

Why: rollbacks.
```"""


def test_note_flow_writes_only_after_yes(tmp_path: Path):
    w = space(tmp_path, RULES)
    prompts, shown = [], []
    drafter = lambda prompt: prompts.append(prompt) or DRAFT
    assert notes.note_flow(w, "we need down steps", drafter, confirm=lambda q: False, show=shown.append) == []
    assert not (w.root / "notes" / "db-down-steps.md").exists()
    assert "BEGIN TEXT\nwe need down steps\nEND TEXT" in prompts[0]
    assert "- notes/db-rule.md: rule, db, active: DB-RULE-MARKER" in prompts[0]
    assert "also learned (not recorded): The CI cache is slow." in shown

    written = notes.note_flow(w, "we need down steps", drafter, confirm=lambda q: True, show=shown.append)
    assert [p.name for p in written] == ["db-down-steps.md", "db-rule.md"]
    old = notes.parse("notes/db-rule.md", (w.root / "notes" / "db-rule.md").read_text(encoding="utf-8"))
    assert old.get("status") == "superseded" and old.get("superseded_by") == "notes/db-down-steps.md"
    assert notes.validate(w, notes.load(w)) == []


def test_note_flow_nothing_to_record(tmp_path: Path):
    w = space(tmp_path, RULES)
    shown = []
    assert notes.note_flow(w, "x", lambda p: "NOTE: NONE\nnotes/db-rule.md holds it.", confirm=lambda q: True,
                           show=shown.append) == []
    assert shown == ["nothing to record: notes/db-rule.md holds it."]


@pytest.mark.parametrize("reply, error", [
    ("Here is a note", "the draft must start with 'NOTE: '"),
    ("NOTE: notes/x.md\nAUTHOR: me\n\n" + note(), "unexpected header line"),
    ("NOTE: notes/Bad_Name.md\n\n" + note(), "a new note is notes/<kebab-name>.md"),
    ("NOTE: notes/db-rule.md\n\n" + note(), "a note with this name exists"),
    ("NOTE: notes/new.md\n\n" + note(area="ops"), "unknown area 'ops'"),
    ("NOTE: notes/new.md\nSUPERSEDES: notes/gone.md\n\n" + note(), "SUPERSEDES 'notes/gone.md' is not a note"),
    ("NOTE: notes/new.md\n\n" + note(status="superseded", extra="superseded_by: notes/db-rule.md\n"), "a new note is active"),
])
def test_bad_drafts_are_refused_and_nothing_written(tmp_path: Path, reply: str, error: str):
    w = space(tmp_path, RULES)
    before = sorted(p.name for p in (w.root / "notes").iterdir())
    with pytest.raises(ValueError, match=error.replace("(", r"\(").replace(")", r"\)").replace(".", r"\.")):
        notes.note_flow(w, "x", lambda p: reply, confirm=lambda q: True, show=lambda s: None)
    assert sorted(p.name for p in (w.root / "notes").iterdir()) == before


def test_cli_notes_and_sync(tmp_path: Path, monkeypatch, capsys):
    w = space(tmp_path, RULES)
    monkeypatch.chdir(w.root)
    assert cli.main(["notes", "fe"]) == 0
    assert capsys.readouterr().out.splitlines()[0].startswith("notes/fe-rule.md  rule  fe")
    assert cli.main(["notes", "ops"]) == 1
    assert cli.main(["--dry-run", "sync"]) == 0
    assert "would write" in capsys.readouterr().out and not (w.root / "AGENTS.md").exists()
    assert cli.main(["sync"]) == 0
    assert cli.main(["sync"]) == 0
    assert capsys.readouterr().out.endswith("rules are up to date\n")
    (w.root / "notes" / "bad.md").write_text(note(kind="idea"), encoding="utf-8")
    assert cli.main(["sync"]) == 1
    assert "error: notes/bad.md: kind must be one of" in capsys.readouterr().err
    assert cli.main(["note", "x"]) == 1  # this workspace has no model
    assert "no model" in capsys.readouterr().err


def test_mush_note_drafts_through_the_note_role_and_writes_after_yes(tmp_path, monkeypatch, capsys):
    from mush import cli, flows
    from mush.agents import Access, Reply
    from mush import workspace as ws_

    ws_.init(tmp_path, [])
    (tmp_path / "mush.toml").write_text('[models.glm]\napi = "openai"\nmodel = "m"\nkey_env = "K"\n'
                                        '[agents.note]\nprompt = "builtin:note"\nmodel = "glm"\n', encoding="utf-8")
    calls = []

    def call(agent, request):
        calls.append((agent, request))
        return Reply(agent, "NOTE: notes/use-utf8.md\n\n---\nkind: rule\nstatus: active\nsummary: Open text files "
                     "as UTF-8.\nevidence: []\n---\n\nWindows uses another code page.\n", "", None, 0, 0.1, [])

    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(flows, "real_runtime", lambda space, say=None: type("R", (), {"call": staticmethod(call)})())
    assert cli.main(["note", "always open files as utf-8"]) == 0  # no terminal: shown, not written
    assert not (tmp_path / "memory" / "use-utf8.md").exists()
    assert cli.main(["note", "--yes", "always open files as utf-8"]) == 0
    assert (tmp_path / "memory" / "use-utf8.md").read_text(encoding="utf-8").startswith("---\nkind: rule")
    agent, request = calls[0]
    assert agent == "glm" and request.access is Access.TEXT and request.prompt.startswith("# Note drafter")
    assert "BEGIN TEXT\nalways open files as utf-8\nEND TEXT" in request.prompt
    assert "wrote" in capsys.readouterr().out


def test_a_draft_without_a_status_line_becomes_active_and_other_statuses_still_fail():
    from mush.notes import parse_draft

    draft = parse_draft("NOTE: notes/x.md\n\n---\nkind: rule\nsummary: Do x.\nevidence: []\n---\n\nWhy.\n")
    assert draft.text.startswith("---\nkind: rule\nstatus: active\nsummary: Do x.\n")
    kept = parse_draft("NOTE: notes/x.md\n\n---\nkind: rule\nstatus: superseded\nsummary: Do x.\n---\n\nWhy.\n")
    assert "status: superseded" in kept.text and "status: active" not in kept.text


# ------------------------------------------------------------ memory ideas: learn as you go, index first, the hook


def test_the_guide_asks_agents_to_record_lessons_with_mush_note(tmp_path: Path):
    w = space(tmp_path, RULES)
    notes.sync(w, Team(w.config.data), notes.load(w))
    agents = (w.root / "AGENTS.md").read_text(encoding="utf-8")
    assert "**Learn as you go.**" in agents and '`mush note "<what you learned>"` at once' in agents
    assert agents.index("Learn as you go") < agents.index("## Rules")
    skill = (w.root / guide.SKILL).read_text(encoding="utf-8")
    assert "lesson learned" in skill.split("---")[1] and "**Learn as you go.**" in skill


def test_the_rules_are_an_index_that_points_to_the_notes(tmp_path: Path):
    w = space(tmp_path, RULES)
    notes.sync(w, Team(w.config.data), notes.load(w))
    agents = (w.root / "AGENTS.md").read_text(encoding="utf-8")
    assert "Each line is the summary of one note. Open the note when your work touches its area" in agents
    assert agents.index("Each line is the summary") < agents.index("WS-RULE-MARKER")
    (tmp_path / "e").mkdir()
    empty = space(tmp_path / "e", {})
    notes.sync(empty, Team(empty.config.data), [])
    assert "Each line is the summary" not in (empty.root / "AGENTS.md").read_text(encoding="utf-8")


def test_too_many_area_rules_give_a_short_index_instead_of_an_error(tmp_path: Path):
    many = {f"notes/b{i}.md": note(area="backend", summary=f"B{i} " + "x" * 400) for i in range(90)}
    w = space(tmp_path, {**many, "notes/ws.md": note(summary="WS-RULE-MARKER: keep it.")})
    result = notes.sync(w, Team(w.config.data), notes.load(w))
    sizes = [w for w in result.warnings if "max_summary_chars" in w]  # the long summaries also warn (note-links N5)
    others = [w for w in result.warnings if w not in sizes]
    assert result.errors == [] and len(sizes) == 90 and len(others) == 1 and "rule count" in others[0]
    agents = (w.root / "AGENTS.md").read_text(encoding="utf-8")
    assert len(agents.encode()) <= notes.MAX_BYTES
    assert "WS-RULE-MARKER" in agents and "B1 x" not in agents  # workspace rules in full, the area in short
    assert "- 90 rule(s): before you change files of this area, run `mush notes backend`" in agents


SESSIONS = AREAS + '\n[plugins]\nuse = ["sessions"]\n'


def hooks_of(w) -> dict:
    return json.loads((w.root / guide.SETTINGS).read_text(encoding="utf-8"))["hooks"]


def test_the_sessions_plugin_gets_a_session_start_hook_in_the_local_settings(tmp_path: Path):
    w = space(tmp_path, {}, SESSIONS)
    result = notes.sync(w, Team(w.config.data), [])
    assert w.root / guide.SETTINGS in result.written
    [group] = hooks_of(w)["SessionStart"]
    assert group["matcher"] == "startup"
    assert group["hooks"] == [{"type": "command", "command": guide.hook_command()}]
    assert "-I -m mush.cli sessions --pending" in group["hooks"][0]["command"]
    assert git(w.root, "status", "--porcelain", "--", ".claude/settings.local.json").stdout == ""  # excluded
    assert notes.sync(w, Team(w.config.data), []).written == []  # nothing changed


def test_the_hook_keeps_other_settings_and_goes_when_the_plugin_is_off(tmp_path: Path):
    mine = {"permissions": {"allow": ["Bash(ls)"]},
            "hooks": {"SessionStart": [{"hooks": [{"type": "command", "command": "echo hi"}]}],
                      "Stop": [{"hooks": [{"type": "command", "command": "echo bye"}]}]}}
    w = space(tmp_path, {".claude/settings.local.json": json.dumps(mine)}, SESSIONS)
    notes.sync(w, Team(w.config.data), [])
    data = json.loads((w.root / guide.SETTINGS).read_text(encoding="utf-8"))
    assert data["permissions"] == mine["permissions"] and data["hooks"]["Stop"] == mine["hooks"]["Stop"]
    assert data["hooks"]["SessionStart"][0] == mine["hooks"]["SessionStart"][0]
    assert len(data["hooks"]["SessionStart"]) == 2
    (w.root / "mush.toml").write_text(AREAS, encoding="utf-8")  # the plugin is off
    w = ws.load(w.root)
    notes.sync(w, Team(w.config.data), [])
    assert json.loads((w.root / guide.SETTINGS).read_text(encoding="utf-8")) == mine


def test_no_settings_file_without_the_plugin_and_a_broken_one_is_not_touched(tmp_path: Path):
    w = space(tmp_path, {})
    notes.sync(w, Team(w.config.data), [])
    assert not (w.root / guide.SETTINGS).exists()
    (tmp_path / "b").mkdir()
    broken = space(tmp_path / "b", {".claude/settings.local.json": "{not json"}, SESSIONS)
    result = notes.sync(broken, Team(broken.config.data), [])
    assert result.errors == [] and "not settings JSON" in result.warnings[0] and "by hand" in result.warnings[0]
    assert (broken.root / guide.SETTINGS).read_text(encoding="utf-8") == "{not json"
