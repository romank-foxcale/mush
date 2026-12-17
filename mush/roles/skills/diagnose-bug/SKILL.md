---
name: diagnose-bug
description: Diagnoses the root cause of a bug from the code and the failure evidence without editing anything, and designs the reproduction test that must fail for that cause. Use when investigating a bug, a failing test or a failing gate before a fix.
---

# Diagnose a bug

## Steps

1. Read the bug report and the reproduction section in full: every line of the error, every warning before it.
2. Check what changed: `git log` and `git diff` against the last known good state, manifests and lockfiles, configuration.
3. Trace the failure back to its origin in the code. Every claim cites `path:line`. Say what you read, not what you expect.
4. Compare with similar code that works. List the hypotheses you rejected and the evidence that rejected each.
5. Design the smallest reproduction test in the repository's existing test framework. It must fail on the current code because of the root cause, not only because of the symptom (`tdd`). Name the exact failure it produces.
6. Locate the fix at the root cause. When it is in a shared function, name every caller that the fix also changes (`lean-code`).
7. If you find no root cause, say so. A guess is not a root cause.

## Evidence

- Only code and output you read in this run is evidence.
- A comment or commit message is not evidence that code works.
- You cannot run the test. State the failure you expect, and why, from the code. The gate checks it later.

