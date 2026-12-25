"""Only lessons become lessons, and an open issue is saved once."""

import pytest

from mush import debts, napkin


@pytest.mark.parametrize("text", [
    "Next: run `mush check x` with both gates.", "Next step:** In an environment with npm, run the bundle.",
    "Skipped: step 3. This role cannot run commands.", "**Next step:** fix F1 and F2.",
    "Open debts and issues: The reviews left T000-D2 as it is.", "T005-I1 left: not in this task", "Not run: the e2e tests"])
def test_a_report_line_is_not_a_lesson(text):
    assert not napkin.is_lesson(text)


@pytest.mark.parametrize("text", [
    "F2: Regenerate the rendered docs when their source changes.", "When X, do Y.", "Next.js pages need a default export.",
    "Skipped tests hide a broken gate.", "This container has no Python. Only the gate can run the tests."])
def test_a_lesson_stays_a_lesson(text):
    assert napkin.is_lesson(text)


def test_the_finding_number_goes_and_an_old_line_with_it_still_counts():
    assert napkin.clean("- F2 · Lock the output first.") == "Lock the output first."
    assert napkin.clean("**F3:** Lock it.") == "Lock it."


def test_file_names_of_an_issue_are_clean():
    item = debts.items("- It breaks -- files: [src/a.py, `.github/ci.yml`.]")[0]
    assert item.files == ["src/a.py", ".github/ci.yml"]
