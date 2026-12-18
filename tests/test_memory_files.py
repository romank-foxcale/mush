"""The memory folder: memory/ (or notes/ before the migration), the dictionary, index.md, log.md and the migration."""

from pathlib import Path

from mush import config as cfg
from mush import dictionary, memory_files, napkin, notes
from mush.flows import system
from mush.workspace import Workspace


def fact(kind="rule", area=None, summary="S.", extra=""):
    return (f"---\nkind: {kind}\n" + (f"area: {area}\n" if area else "") + f"status: active\nsummary: {summary}\n"
            + extra + "---\n\nWhy: because.\n")


def workspace(root: Path, folder: str, files: dict[str, str]) -> Workspace:
    for name, text in files.items():
        (root / folder / name).parent.mkdir(parents=True, exist_ok=True)
        (root / folder / name).write_text(text, encoding="utf-8")
    return Workspace(root, cfg.Config(root / "mush.toml", {"areas": {"db": {"lead": "ann"}}}))


OLD = {
    "trail-names.md": fact(summary="Never put a slash in a trail name.",
                           extra="related: [notes/db/pg.md]\nevidence: [notes/db/pg.md, docs/notes/x.md]\n"),
    "db/pg.md": fact("decision", "db", "We use Postgres 16."),
    "napkin.md": "- [5fb1c6] Count fixture literals by hand. (seen 1, last 2026-12-10, from a gate)\n",
}


def test_an_old_workspace_keeps_notes_and_a_new_one_uses_memory(tmp_path):
    old = workspace(tmp_path / "a", "notes", OLD)
    assert notes.folder_name(old.root) == "notes" and napkin.location(old) == old.root / "notes" / "napkin.md"
    assert sorted(n.path for n in notes.load(old)) == ["notes/db/pg.md", "notes/trail-names.md"]
    new = workspace(tmp_path / "b", "memory", {"x.md": fact(), "index.md": "# Memory index\n", "log.md": "# log\n",
                                               "dictionary.md": dictionary.TEMPLATE, "SCHEMA.md": "# Schema\n"})
    assert [n.path for n in notes.load(new)] == ["memory/x.md"]   # the memory files are not facts
    assert notes.validate(new, notes.load(new)) == []
    assert notes.folder_name(tmp_path / "empty") == "memory"
    assert notes.note_path(new.root, "notes/y.md") == "memory/y.md" and notes.note_path(old.root, "memory/y.md") == "notes/y.md"


def test_the_migration_moves_everything_and_loses_nothing(tmp_path):
    ws = workspace(tmp_path, "notes", OLD)
    (tmp_path / "docs" / "notes").mkdir(parents=True)
    (tmp_path / "docs" / "notes" / "x.md").write_text("x", encoding="utf-8")   # evidence, not a note: it stays
    dry = memory_files.migrate(ws, dry_run=True)
    assert "move notes/ to memory/" in dry.done and (tmp_path / "notes").is_dir()
    result = memory_files.migrate(ws)
    assert result.errors == [] and result.lost == []
    assert not (tmp_path / "notes").exists() and (tmp_path / "memory" / "napkin.md").is_file()
    assert list((tmp_path / ".mush" / "backup").glob("notes-*/trail-names.md"))
    moved = (tmp_path / "memory" / "trail-names.md").read_text(encoding="utf-8")
    assert "related: [memory/db/pg.md]" in moved and "evidence: [memory/db/pg.md, docs/notes/x.md]" in moved
    assert notes.validate(ws, notes.load(ws)) == []
    index = (tmp_path / "memory" / "index.md").read_text(encoding="utf-8")
    assert "- decision: We use Postgres 16. (`memory/db/pg.md`)" in index and "## Area db (lead: ann)" in index
    assert "1 lesson(s)" in index
    assert "migrate | 2 fact(s)" in (tmp_path / "memory" / "log.md").read_text(encoding="utf-8")
    for name in ("dictionary.md", "SCHEMA.md"):
        assert (tmp_path / "memory" / name).is_file()
    again = memory_files.migrate(ws)   # a second run changes nothing
    assert again.errors == [] and again.lost == [] and not any(d.startswith("move") for d in again.done)
    (tmp_path / "notes").mkdir()
    assert memory_files.migrate(ws).errors == ["both notes/ and memory/ exist; merge them by hand first"]


def test_the_dictionary_matches_words_and_areas():
    text = dictionary.TEMPLATE + ("| zone map | the `zone-map` data set | db | not the UI map |\n"
                                  "| the gate | the host gate `check` |  |  |\n| broken row |  |  |  |\n")
    entries, problems = dictionary.parse(text)
    assert [e.word for e in entries] == ["zone map", "the gate"] and problems == ["line 10: a row needs a word and its meaning"]
    found = dictionary.matches(entries, "Rebuild the Zone  Map, then run the gate.", {"db"})
    assert [e.word for e in found] == ["zone map", "the gate"]
    assert dictionary.matches(entries, "zone maps and gates", None) == []          # whole words only
    assert [e.word for e in dictionary.matches(entries, "zone map", {"ui"})] == []  # a row of another area
    assert dictionary.render(found[:1]) == "- zone map: the `zone-map` data set (area db); not: not the UI map"
    assert dictionary.expand(entries, "the gate", None) == "the gate the host gate `check`"
    twice = entries + [dictionary.Entry("zone map", "something else", "db")]
    assert dictionary.check(twice, {"db"}) == ["'zone map' has two meanings in area db"]


def test_written_facts_go_to_the_log_but_never_their_text(tmp_path):
    ws = workspace(tmp_path, "memory", {"x.md": fact()})
    system.remember(ws.root, "learn", "secret-ish summary text", {"notes": [str(tmp_path / "memory" / "x.md")]})
    system.remember(ws.root, "triage", "no facts here")
    log = (tmp_path / "memory" / "log.md").read_text(encoding="utf-8")
    assert "learn | 1 fact(s)" in log and "- `memory/x.md`" in log
    assert "secret-ish" not in log and "triage" not in log


def test_the_note_draft_reads_the_schema_and_lands_in_the_memory_folder(tmp_path):
    ws = workspace(tmp_path, "memory", {"SCHEMA.md": "# Schema\n\nOnly rules about tests.\n"})
    prompt = notes.draft_prompt(ws, [], "always run the gate")
    assert "Only rules about tests." in prompt and "A new note is memory/<kebab-name>.md." in prompt
    shown = []
    written = notes.note_flow(ws, "always run the gate",
                              lambda _: "NOTE: notes/run-the-gate.md\n\n" + fact(summary="Run the gate."),
                              lambda _: True, shown.append)
    assert [p.relative_to(tmp_path).as_posix() for p in written] == ["memory/run-the-gate.md"]


def test_evidence_in_a_packed_run_still_exists(tmp_path):
    ws = workspace(tmp_path, "memory", {"x.md": fact(extra="evidence: [.mush/runs/r1/state.json]\n")})
    (tmp_path / ".mush" / "runs" / "r1").mkdir(parents=True)
    (tmp_path / ".mush" / "runs" / "r1" / "state.json.xz").write_bytes(b"x")
    assert notes.validate(ws, notes.load(ws)) == []
