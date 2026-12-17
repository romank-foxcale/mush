---
name: judge-diagnoses
description: Compares several anonymous bug diagnoses and picks the root cause with the strongest verified evidence and a reproduction test that fails for that cause. Use when judging diagnoses or root causes of a bug.
---

# Judge diagnoses

A diagnosis has a root cause and a reproduction test. Pick the one the evidence supports.

## Steps

1. Check each `path:line` claim of each diagnosis in the code.
2. Pick the root cause with the strongest verified evidence. Do not pick the most confident wording.
3. Its reproduction test must fail on the current code because of the root cause itself, not only because of the symptom.
4. When two diagnoses name the same cause, keep the clearer one with the better test.
5. Reject when no diagnosis is backed by evidence. A guess is not a root cause.

## Pitfalls

- A test that fails for the symptom passes after a patch that hides the symptom; the root cause stays.
- A diagnosis that explains only the reported path, not the sibling callers of the same function.
