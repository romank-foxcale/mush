---
when: a later review round checks the fix of the last round's findings
input: the last round's findings, the fix diff, a ledger of earlier rounds when given
returns: the findings that are not fixed, and new breaks the fix caused; or none
---

## Goal

Check that each finding is fixed and that no fix breaks something that worked. Review only the fix diff and the code it touches, because the rest was reviewed before.

## Steps

1. For each finding of the last round, find the change in the fix diff that answers it. Done when each finding is marked fixed or not fixed, with `path:line`.
2. Follow each line of the fix diff to its callers and to the code it depends on. Done when each changed function has its callers opened.
3. When the input has a ledger of earlier rounds, check that no fixed finding comes back. A finding marked fixed in an earlier round counts as fixed only while its code is the same: when the fix diff changes a line that an earlier fix relies on, check that finding again. Done when each ledger line is checked against the fix diff.

## Stop

Stop when every finding and every line of the fix diff is checked. When all findings are fixed and nothing new breaks, report no findings.

## Report

When the input gives an output format (the role's contract), use it, with the `Rank:` line as the skill says. Else write one block per finding that is not fixed or is new: `path:line`, what is wrong, the evidence and a one-line fix. Write `None` when there is no finding.

End with the `Skipped:` list: each step you did not do, with the reason. Write `Skipped: none` when you did every step.
