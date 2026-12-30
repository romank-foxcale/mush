"""The context rules: input = note + file (C16), loop ledgers (C17), the real limits in every prompt (C19).
The chat brief (C18) is in test_memory.py."""

import subprocess

from mush.flows import engine, inputs, prompts


def test_every_prompt_states_the_tool_cap_and_the_timeout_before_the_input():
    text = prompts.build("judge", [("Task", "x")])
    assert "## Limits\n\nThis call has at most 100 tool calls and 3600 seconds, and it stops after 900 seconds with no step." in text
    assert text.index("## Limits") < text.index("\n---\n") < text.index("## Task")


def test_a_long_output_becomes_its_first_line_and_handoff_and_the_full_text_a_file(tmp_path):
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
    long = "VERDICT: PICK B\n\n## Reasoning\n\n" + "because " * 900 + "\n\n## Instructions for the writer\n\nChange parse_date in src/time.py.\n"
    from types import SimpleNamespace
    flow = engine.Flow.__new__(engine.Flow)
    flow.run = SimpleNamespace(data={"folder": str(tmp_path)})
    note = flow.note_and_file("judge", long)
    assert note.startswith("VERDICT: PICK B\n\n## Instructions for the writer\n\nChange parse_date")
    assert "`.mush-context/judge.md`" in note and len(note) < 1000
    assert (tmp_path / ".mush-context" / "judge.md").read_text(encoding="utf-8") == long
    status = subprocess.run(["git", "status", "--porcelain"], cwd=tmp_path, capture_output=True, text=True).stdout
    assert ".mush-context" not in status   # never in a diff
    assert flow.note_and_file("judge", "VERDICT: PICK A\n\nshort") == "VERDICT: PICK A\n\nshort"


def test_the_note_falls_back_to_the_start_of_the_text():
    text = "FINDINGS: 2\n" + "x" * 7000
    assert inputs.note(text).startswith("FINDINGS: 2\n\nFINDINGS: 2") and inputs.note(text).endswith("…")


def test_the_ledger_gives_one_line_per_failed_attempt():
    assert engine.ledger_reason("...\nok 1\nFAILED tests/test_calc.py::test_add - assert 3 == 2\n1 failed") == \
        "FAILED tests/test_calc.py::test_add - assert 3 == 2"
    assert engine.ledger_reason("") == "no output"
    assert engine.first_line("### F1 [BREAK] a.py:3 · the bug\nImpact: x") == "F1 [BREAK] a.py:3 · the bug"
