---
when: the error surfaces deep in the call stack and the bad value came from somewhere else
input: the error or the symptom, the code
returns: the chain from symptom to origin with path:line, and the fix at the origin
---

## Goal

Find where the bad value was created, and fix it there. A bug often shows deep in the call stack: a file written to the wrong directory, a database opened with the wrong path, a null deep in a library. A fix where the error appears treats only the symptom.

## Steps

1. **Symptom.** Write exactly what failed, for example `git init failed in ~/project/packages/core`. Done when the symptom is one exact line.
2. **Immediate cause.** Find the line that did the failing operation, and its arguments. Done when you have its `path:line` and the argument values.
3. **Caller.** Find who called it, and with what value. Repeat one level at a time. Done when you reach a caller that created the bad value instead of passing it on.
4. **Origin.** Name where the bad value was created. Typical answers: an empty default, a value read before it was set, a configuration fallback, a platform difference in paths or encodings. Done when the origin has a `path:line`.
5. **Fix at the origin.** Then decide if the path needs guards (the `harden` job). Done when the fix is at the origin, not at the symptom.

Example: `git init` ran inside the source tree. The working directory argument was an empty string, and the process API resolves it to the current directory. The empty string came from a test fixture read at module load, before its setup hook set it. The fix: make the fixture fail loudly when it is read before setup. A check in `git init` is not the fix.

**When you cannot trace by reading,** log just before the suspect operation, not after it fails. Log everything that decides the outcome: the arguments, the current directory, the relevant environment variables, the platform, a timestamp and the full call stack (Python `traceback.format_stack()`, Java `new Throwable().printStackTrace()`, JavaScript `new Error().stack`, C# `Environment.StackTrace`). In tests, write to standard error: test runners often hide application loggers. Run once and look for the pattern: the same test, the same parameter, the same caller. Remove the temporary logging when you find the cause, unless it is useful as permanent diagnostics.

## Stop

Stop at the origin. When the chain leaves the code you can read (a library, the platform, an outside service), stop there and say so: see "No root cause found" in the skill.

## Report

The output format of your role, when the input gives one, wins. Otherwise:

```
## Chain
1. Symptom: <exact line>
2. <path:line> <operation> with <value>
...
n. Origin: <path:line> <how the bad value was created>
## Fix
<the change at the origin>
Skipped: none
```

End with the `Skipped:` list: each step you did not do, with the reason, or `Skipped: none`.
