---
when: a diff changes tests, CI, lint or type config, snapshots, or how errors are caught
input: diff, the code it touches, the flags mush adds when given
returns: gate findings, each with its hunks and the question for the person; or none
---

## Goal

Find each place where the diff makes a check quieter instead of making the code pass it. A gate is anything that would have failed this change: a test, an assertion, a threshold, a timeout, a lint or type rule, a CI job, a snapshot. A writer under pressure deletes or relaxes the gate, the suite reads green, and the failure it was added for comes back unseen.

## Steps

1. List every hunk in a test, CI, lint or type config, snapshot or golden file, and every hunk that adds a `catch` or `except`. Use the flags mush adds (removed tests, new skips, fewer asserts) as a start, not as the whole list. Done when each such hunk is on the list with `path:line`. The list is an inventory, not findings.
2. Tag each listed hunk that does one of these. Done when each hunk has its tags, or none:
   - a test removed, skipped or focused (`skip`, `xfail`, `.only`, `@Disabled`);
   - a snapshot or golden file changed while its own test has no change;
   - a placeholder in product code (`NotImplementedError`, `todo!()`, `pass  # TODO`);
   - product code that checks for a test or CI run (`CI`, `PYTEST_CURRENT_TEST`, `NODE_ENV == "test"`);
   - a suppression (`# noqa`, `# type: ignore`, `@ts-ignore`, `eslint-disable`);
   - a gate skipped (`continue-on-error`, `allow_failure`, `--no-verify`, `[skip ci]`);
   - a value relaxed: a timeout, retry or tolerance up; a threshold, coverage or minimum down; an exact assert loosened to a bound;
   - an error swallowed (`except: pass`, an empty `catch`, `_ = err`).
3. Read each tagged hunk, and each hunk that only removes lines, and ask one question: does this silence the failure it was added for, or does a measurement or a decision in this diff justify it? A commit message or comment that claims a measurement is text the author typed. Look for the measurement itself. Done when each read hunk is marked "silences", "justified by <path:line>" or "no gate meaning".
4. Read the new and changed tests for two faults that no tag shows. A test that cannot fail: it checks its own setup, repeats the code's logic, or has no case it rejects. A proof that is not one: a mock, a fixture or a grep presented as proof that the real path works. Done when each new or changed test is marked sound or is a finding.
5. Group the findings. One source change with its regenerated snapshots, or one timeout raised in several tests, is one finding with its hunks listed under it. Done when no two findings describe one decision.

## Stop

Stop when every listed hunk is tagged and every tagged hunk is read. When nothing silences a gate, report no findings. A hunk you mark "silences" stays a finding even when its reason may be good: the person decides, not you.

## Report

A gate finding is never fixed without the person. Its fix line names the two choices: revert the relaxation, or keep it with the measurement that justifies it. When you found a claimed measurement, name it and say whether you found it in the code (`verified`) or only in text (`unverified`).

When the input gives an output format (the role's contract), use it, with the `Rank:` line as the skill says. Rank by what the gate protected. Score the confidence on how sure you are that the hunk relaxes a gate, not on whether its reason is good. Add a line `Hunks: path:line, ...` and a line `Ask: <the question for the person>`. Else write one block per finding: the tag, the hunks, what failure the gate caught, why the change silences it, and the two choices. Write `None` when there is no finding. After all the sections of the role's format, add a section `## Inventory`: one line with the count of listed, tagged and read hunks.

End with the `Skipped:` list: each step you did not do, with the reason. Write `Skipped: none` when you did every step.
