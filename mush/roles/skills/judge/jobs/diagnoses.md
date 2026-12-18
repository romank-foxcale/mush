---
when: you pick the root cause among several bug diagnoses
input: bug report, failing gate output, anonymous diagnoses (root cause and reproduction test each)
returns: a pick or a rejection, with the reproduction test and the fix for the writer
---

## Goal

Pick the root cause that the evidence supports. A guess is not a root cause, and a fix for a wrong cause hides the bug.

## Steps

1. Check each `path:line` claim of each diagnosis in the code. Done when each claim is marked holds, fails or unconfirmed.
2. Check that the diagnosis explains every caller of the faulty function, not only the reported path. Done when the sibling callers of each named function are opened.
3. Check the reproduction test. It fails on the current code because of the root cause itself, not only because of the symptom. A test that fails only for the symptom passes after a patch that hides the symptom, and the root cause stays. Done when each test is marked fails-for-the-cause or fails-for-the-symptom.
4. Pick the root cause with the strongest verified evidence, not the most confident wording. When two diagnoses name the same cause, keep the clearer one with the better test. Done when one diagnosis is picked, or all are rejected.

## Stop

Stop when one diagnosis is picked. Reject when no diagnosis is backed by evidence, and say which fact would settle it.

## Report

Use the output format of the role in the input. Else write the decision line, the reasoning with `path:line`, then the instructions for the writer in two parts: the reproduction test (path, full code, the failure it gives) and the fix at the root cause.

End with the `Skipped:` list: each step you did not do, with the reason. Write `Skipped: none` when you did every step.
