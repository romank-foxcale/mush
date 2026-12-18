---
when: a test passes only sometimes, only with other tests, or only on one platform
input: the test, its failures, the suite
returns: the cause (timing, shared state, order or platform) with evidence, and the fix at that cause
---

## Goal

Find the root cause of a flaky test, like any other bug. A retry or a longer sleep makes it green today and hides the bug until it fails under load or in CI.

## Steps

1. **Timing: wait for the condition, not for a guess.** An arbitrary delay (`sleep`, `setTimeout`, `Thread.sleep`, `Task.Delay`) passes on a fast machine and fails under load or in CI. Wait for the condition that the test needs: an event received, a state reached, a count met, a file present. Use the waiting helper of the test framework when it has one (for example the auto-waiting of Playwright, Awaitility in Java, `pytest` plugins, `xUnit` async assertions). Done when the test has no arbitrary delay left.

   ```
   wait_for(condition, description, timeout):
       start = now()
       loop:
           result = condition()          # read fresh state on every pass
           if result: return result
           if now() - start > timeout:
               fail("timed out waiting for " + description)
           sleep(10 ms)                  # poll, but not in a hot loop
   ```

   A fixed delay is correct only when the behaviour under test is itself timed (debounce, throttle, tick intervals). Then wait for the trigger first, then wait the documented duration, with a comment that says why.
2. **Shared state: find the polluter.** When a test fails only with others, or something appears on disk during the suite, another test leaks state. Run the tests one file at a time. After each file, check if the pollution appeared: a file, a directory, an environment variable, a database row, a global. The first file that creates it is the polluter. With many files, bisect: run the first half, check, and narrow down. Then find why the polluter leaks (missing cleanup, a shared fixture, a global singleton) and fix it there. Done when you name the polluter and the leak.
3. **Order and parallel runs.** Run the suite in random order and in parallel when the framework can. A test that fails only in some orders depends on another test. Each test creates its own temporary directories, ports and data. Done when the test uses no shared fixed directory, port or data.
4. **Platform.** A test that is flaky on only one target platform often depends on path separators, line endings, a case-insensitive file system, file locks (Windows keeps open files locked), time zones or locale. Reproduce it through the gate of that platform. Done when the failure reproduces on that platform, or the step is in `Skipped:` with the reason.

## Stop

Stop at the first step that finds a confirmed cause, and fix it there. Do the other steps only when that cause does not explain every failure.

## Report

The output format of your role, when the input gives one, wins. Otherwise:

```
## Cause
<timing | shared state | order | platform>: <what>, with path:line
## Fix
<the change at the cause>
Skipped: <step>: <reason> (for example: "4: the test fails on every platform")
```

End with the `Skipped:` list: each step you did not do, with the reason, or `Skipped: none`.
