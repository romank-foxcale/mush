---
when: a bug, a failing test or a failing gate needs its root cause before a fix
input: bug report, reproduction section (the gate output, if a gate fails), notes
returns: root cause with an evidence chain, a reproduction test that fails for that cause, the fix location and its callers, rejected hypotheses; or no root cause and what would settle it
---

## Goal

Find the root cause of the failure, and design the test that proves it, without editing anything. The writer fixes only what you prove, so a guess here becomes a wrong fix.

## Steps

1. **Read the whole error.** Read the bug report and the reproduction section in full: every line of the stack trace, every warning before it, file paths, line numbers, exit codes. The answer is often already there. Done when you can quote the first line that went wrong.
2. **Check what changed.** Use `git log` and `git diff` against the last known good state, manifests and lockfiles, configuration, environment and platform. When a good and a bad commit are known, `git bisect` with the failing command finds the culprit (when you can run commands). Done when you list the changes that touch the failing path, or "none found".
3. **Find where it breaks.** In a chain of components (CI → build → package, API → service → database), find the boundary where the data or the configuration stops being right. When you cannot run anything, read what enters and leaves each boundary. Done when you name the one component where it breaks.
4. **Trace back to the origin.** When the error surfaces deep in the call stack, follow the bad value up the callers to its origin (the `trace` job). Done when each link of the chain from symptom to origin has a `path:line`.
5. **Compare with what works.** Find similar code in this codebase that works. When you follow a reference implementation or documentation, read all of it: a skim gives a partial copy. List every difference between working and broken, however small. Note what the broken code depends on: configuration, environment, order, platform, versions. Done when each difference is explained or rejected with evidence.
6. **Settle the hypotheses.** Keep the one that the evidence confirms. For each hypothesis you rejected, write the evidence that rejected it. Done when exactly one hypothesis is left, or none.
7. **Design the reproduction test.** Use the smallest test in the existing test framework of the repository. It fails on the current code because of the root cause, not only because of the symptom (`test`). You cannot run it: state the failure you expect and why, from the code. The gate checks it later. Done when the test has a file path, full code, and the expected failure.
8. **Locate the fix.** Put it at the root cause. When the cause is in a shared function, name every caller that the fix also changes (`lean-code`). Do not write the full fix code. Done when the fix names a function and lists its callers.

## Stop

Stop when one hypothesis is confirmed with evidence, or when all are rejected. If you find no root cause, say so: a guess is not a root cause. Give what you checked and the one fact that would settle it.

## Report

The output format of your role, when the input gives one, wins. Otherwise:

```
## Root cause
<one sentence>, then the evidence chain from symptom to origin, with path:line
## Reproduction test
<file path>, the test code in a fenced block, the failure it gives on the current code
## Fix
<where and what to change, and every caller it also changes>
## Rejected hypotheses
- <hypothesis>: <the evidence that rejected it>
Skipped: none
```

End with the `Skipped:` list: each step you did not do, with the reason (for example: "2: no git history in the trail"), or `Skipped: none`.
