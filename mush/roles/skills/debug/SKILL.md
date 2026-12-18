---
name: debug
description: Use when a bug, a failing test, a failing build or gate, or unexpected behaviour needs its root cause before a fix (diagnose), when an error surfaces deep in the call stack (trace), when a test passes only sometimes (flaky), when bad data caused a bug and the path needs guards (harden), when a live process spins, leaks or stalls or a profile or trace must be read (forensics), or when one code path is too slow (perf). Use again whenever a fix did not work.
---

# Debug

Find the root cause before you change code. A fix at the symptom can make the error go away and leave the bug in place, and the next agent then copies the workaround.

## Rules for every job

- **Evidence.** Only code and output that you read in this run are evidence. Cite code as `path:line`. Say what you read, not what you expect. A comment or a commit message is not evidence that code works.
- **One hypothesis at a time.** Write it down: "X is the root cause because Y". Test it with the smallest change or probe, one variable at a time. When it is refuted, form a new hypothesis from the new evidence. Do not stack a second change on a failed one. When you are stuck, say "I do not understand X", and research or ask. Do not pretend.
- **The gate is the reference.** The reference reproduction is the failing gate, on the platform where it fails: a Windows-only bug is reproduced through the Windows gate, not on Linux. Direct tool commands (`pytest -k`, `gradle test --tests`, `dotnet test --filter`) are fine for diagnosis. The fix still has to pass the gate.
- **A tight loop first.** Before you build a theory, get one command that goes red on the exact symptom: fast, the same verdict on every run, and runnable without a person (the `diagnose` job). Without that command, a theory is a guess.
- **Tag temporary debug logs** with one unique prefix, for example `[DEBUG-a4f2]`. One search for the prefix then finds every line to remove.
- **Go back to the diagnosis** when you are about to change code without a confirmed hypothesis, or to change several things at once. Go back also when the person questions whether the cause is real.
- **Attack the premise after two failed fixes.** When two fixes failed the same gate, they usually share one assumption. Write that premise in one sentence. Then make one observation that would come out differently if the premise were false, and look at where the failures fall, not only at how large they are. Do not start a third fix before the premise is tested.

## Fix at the source (a writer)

In the mush fix flow, the investigators diagnose and the writers fix.

1. **Failing test first.** Reproduce the bug as the smallest automated test in the test framework of the repository. Watch it fail for the right reason (`test`). A bug that you cannot test automatically gets a one-off reproduction script for diagnosis only. Report the reason.
2. **One fix, at the root cause.** Make no "while I am here" changes and bundle no refactoring. When the root cause is in a shared function, fix it there once for every caller (`lean-code`).
3. **Guard where it pays.** When bad data caused the bug, add the guards of the `harden` job.
4. **Verify.** The new test passes, the whole suite passes, and the gate passes on every target platform. Report every failure you saw, also the ones you did not cause.
5. **Offer to record it.** When the fix passed the gate and the root cause took real investigation or needed a workaround, offer `mush note` in one line. Do not record anything without the person's yes.
6. **When the fix did not work,** go back to the diagnosis with the new evidence. After two failed fixes, test the shared premise first (see the rules). After three failed fixes, stop fixing. When each fix shows a new problem in another place, the design is wrong, not the hypothesis. Report what you learned, and discuss the architecture with the person before a fourth fix.

## No root cause found

Most "no root cause" results are an investigation that stopped too early. When a thorough investigation shows a cause that is truly environmental, timing-dependent or external:

1. Record what you investigated.
2. Handle it explicitly: a clear error, or a bounded retry or timeout, with the reason in a comment.
3. Add the logging that would explain the next occurrence.
4. A lasting workaround becomes a debt note (`kind: debt`, with its removal condition) through `mush note`.

## Jobs

- diagnose: use when a bug, a failing test or a failing gate needs its root cause before a fix. Returns the red command, the root cause with an evidence chain, a reproduction test that fails for that cause, and the fix location; or no root cause and what would settle it.
- trace: use when the error surfaces deep in the call stack and the bad value came from somewhere else. Returns the chain from symptom to origin, and the fix at the origin.
- flaky: use when a test passes only sometimes, only with other tests, or only on one platform. Returns the cause (timing, shared state, order, platform) and the fix.
- harden: use when invalid data caused a bug and its path needs guards so that the bug cannot come back. Returns the guards on that path, each with a test.
- forensics: use when a live process spins, leaks memory or stalls, or when a profile, trace, heap snapshot or dump must be read. Returns a cited diagnosis from a real artifact, with the source location and how the mechanism was proven; no fix.
- perf: use when one code path is too slow and must meet a target. Returns the baseline and the new number with run count and range, the limiter, and the change with its reason.

Adapted from Superpowers by Jesse Vincent (systematic-debugging), MIT License; see LICENSE-superpowers.
Methods adapted from mattpocock/skills (diagnosing-bugs), MIT License.
Methods adapted from cursor/plugins pstack (principle-attack-the-premise, runtime-forensics, trace-forensics, perf-issue, bug-fix), MIT License.
