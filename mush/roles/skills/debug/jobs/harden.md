---
when: invalid data caused a bug and its path needs guards so that the bug cannot come back
input: the root cause, the path of the data from entry to failure
returns: the guards on that path, each with a test that bypasses the guard before it
---

## Goal

Make the bug hard to repeat. One check where you fixed the bug can be bypassed later by another code path, a refactoring or a mock. Guard only the path that the bug used: validation on every function is complexity, not safety (`lean-code`).

## Steps

1. **Trace the data** from its entry to the failure (the `trace` job). Done when each point on the path has a `path:line`.
2. **Choose the guards that the path crossed.** Done when each chosen guard has a place and a reason.
   - **Entry:** where the data enters the system (an API handler, a CLI argument, a file or message parser, a public function). Reject invalid input with a clear error. This guard is always worth it.
   - **Dangerous operation:** just before the step that does damage when the data is wrong (deleting files, writing outside a directory, running a command, charging money). Add a cheap precondition check, for example "do not run `git init` outside a temporary directory during tests".
   - **Diagnostics:** when the failure is costly to investigate, a log line before the dangerous operation, with the context that decides it.
   - A business-logic check between them only when that layer has its own callers that bypass the entry.
3. **Test each guard.** Bypass the entry in a test, and confirm that the next guard catches the bad data. Done when each guard has a test that fails without it.

## Stop

Stop when the entry and the dangerous operation on the path are guarded. When the bug did not come from bad data, add no guards and say so.

## Report

The output format of your role, when the input gives one, wins. Otherwise:

```
## Guards
- <entry | dangerous operation | diagnostics>: path:line - <the check> - test: <test name>
Skipped: none
```

End with the `Skipped:` list: each step you did not do, with the reason, or `Skipped: none`.
