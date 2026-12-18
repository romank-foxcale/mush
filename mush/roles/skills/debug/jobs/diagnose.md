---
when: a bug, a failing test or a failing gate needs its root cause before a fix
input: bug report, reproduction section (the gate output, if a gate fails), notes
returns: the red command, the root cause with an evidence chain, a reproduction test at a correct seam, the fix location and its callers, the ranked hypotheses with the evidence for each; or no root cause and what would settle it
---

## Goal

Find the root cause of the failure, and design the test that proves it, without editing product code. The writer fixes only what you prove, so a guess here becomes a wrong fix. A tight red signal comes first: with one, bisection and probes find the cause; without one, reading code only gives theories.

## Steps

1. **Read the whole error.** Read the bug report and the reproduction section in full: every line of the stack trace, every warning before it, file paths, line numbers, exit codes. The answer is often already there. Done when you can quote the first line that went wrong.
2. **Build the feedback loop.** Get one command that goes red on the exact symptom of the report, not on a failure nearby. It must give the same verdict on every run, finish in seconds, and run without a person. Try the ways in `references/loops.md` in order; read it when the gate output is not already such a command. For a bug that is only sometimes red, raise the reproduction rate (loop the trigger, add load) until it is red often enough to debug. When you cannot run commands, write the command and the red output you expect from the code; the gate runs it later. Done when you name the command and its red output (seen, or expected and marked "not run"), or you state that no loop is possible, what you tried, and what you need: access to the failing environment, a captured artifact, or permission to add temporary instrumentation.
3. **Minimise.** Cut inputs, callers, configuration, data and steps one at a time. Run the loop after each cut, and keep only what keeps it red. A smaller case leaves fewer suspects and becomes the regression test. When you cannot run the loop, minimise by reading and mark the result "by reading". Done when removing any one remaining element turns the loop green.
4. **Check what changed.** Use `git log` and `git diff` against the last known good state, manifests and lockfiles, configuration, environment and platform. When a good and a bad commit are known, `git bisect run` with the loop command finds the culprit. Done when you list the changes that touch the failing path, or "none found".
5. **Find where it breaks.** In a chain of components (CI → build → package, API → service → database), find the boundary where the data or the configuration stops being right. When the error surfaces deep in the call stack, follow the bad value up the callers to its origin (the `trace` job). Done when you name the one component where it breaks, and each link from symptom to origin has a `path:line`.
6. **Compare with what works.** Find similar code in this codebase that works. When you follow a reference implementation or documentation, read all of it: a skim gives a partial copy. List every difference between working and broken, however small, and what the broken code depends on: configuration, environment, order, platform, versions. Done when each difference is explained or rejected with evidence.
7. **Rank 3-5 hypotheses before you test one.** One hypothesis anchors you on the first idea. Write each one with its prediction: "If X is the cause, then changing Y makes the symptom go away." A hypothesis with no prediction you can check is a guess: sharpen it or drop it. Rank them by the evidence so far. Done when each hypothesis has a prediction and a rank.
8. **Probe and settle.** Each probe tests one prediction and changes one variable. When several hypotheses are left, choose the probe whose result removes the most of them, like a binary search. Prefer a debugger or a REPL; else log at the boundary that separates the hypotheses, with the tag of the skill rules. When your role cannot edit or run, name the probe, its tagged log lines and the result each hypothesis predicts. Done when exactly one hypothesis is confirmed by runtime evidence and each other one has the evidence that rejected it, or all are rejected.
9. **Design the reproduction test at a correct seam.** A correct seam reaches the real bug pattern as it happens at the call site. A seam too shallow to repeat it (one caller when the bug needs two, a unit that cannot build the chain) gives false confidence. When no correct seam exists, say so: that is a finding for the design, not a reason for a weak test. Use the smallest test in the existing test framework of the repository. It fails on the current code because of the root cause, not only because of the symptom (`test`). When you cannot run it, state the failure you expect and why, from the code; the gate checks it later. Done when the test has a file path, full code and the expected failure, or the report says why no correct seam exists.
10. **Locate the fix.** Put it at the root cause. When the cause is in a shared function, name every caller that the fix also changes (`lean-code`). Do not write the full fix code. Done when the fix names a function and lists its callers.

## Stop

Stop when one hypothesis is confirmed with evidence, or when all are rejected. If you find no root cause, say so: a guess is not a root cause. Give what you checked and the one fact that would settle it. When step 2 finds no loop, stop there and report what you need: do not hypothesise without a red signal.

Before you report, remove every temporary log with your tag (one search for the prefix) and any throwaway script you made in the repository.

## Report

The output format of your role, when the input gives one, wins. Otherwise:

```
## Red command
<command> -> <the red output, seen or expected ("not run")>
## Root cause
<one sentence>, then the evidence chain from symptom to origin, with path:line
## Hypotheses
1. <hypothesis>: <prediction> - confirmed | rejected: <the evidence>
## Reproduction test
<file path>, the test code in a fenced block, the failure it gives on the current code (or: no correct seam, because ...)
## Fix
<where and what to change, and every caller it also changes>
Skipped: none
```

End with the `Skipped:` list: each step you did not do, with the reason (for example: "4: no git history in the trail"), or `Skipped: none`.
