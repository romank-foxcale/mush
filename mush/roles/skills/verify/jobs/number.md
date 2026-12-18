---
when: a performance or quality number is claimed, compared or used for a decision
input: the claim or the measurement, the measurement script, the sides to compare
returns: one verdict (faster, slower, no measurable difference or inconclusive) with the number, unit, run count, range and limiter
---

## Goal

Test a measured number before anyone acts on it. A number can measure something other than the work: errors that return fast, a cache, an untuned side, work that never ran, or noise. Each question below is answered from a run, not from reading the code.

## Steps

1. **Write the claim before you run.** Write the sentence you expect to report, in the words you would ship: "export is 30% faster at p50 on the 60,000-row data set". Write the result that would change the decision. Read the measurement script: what it times, what it counts, what it leaves out. Check the load of the machine (`uptime` and the core count, or the Task Manager on Windows); on a busy machine, alternate the sides so both see the same noise, and say so. Done when the claim, the decision it serves and the scope of the script are written down.
2. **Why not double? Name the limiter.** Find the one resource or code path that bounds the result: one core at 100%, I/O wait, a lock, a chain of serial requests, the load generator itself. Profile in a run that you do not report, because a profiler slows the work. When a change did not move the number, the limiter explains why. Done when the limiter is named from a profile or counters, not from a guess.
3. **Was each side tuned like production?** Release builds, production flags, the same data, versions, pools and batch sizes, and caches as warm or cold as users see them. A side on defaults (a debug build, a missing index, a commit per row) compares configurations, not implementations: tune it and measure again, or pick no winner. Done when each side runs like production, or the gap is named.
4. **Did it break a limit?** Do the arithmetic: bytes per second against disk and network bandwidth, operations per second times the cost of one against the cores, the time saved against the time the changed part took. Removing a part that took 10% of the run makes the run at most about 11% faster. A result past a limit measured something else. Done when the arithmetic is written and the result fits inside the limits.
5. **Did it error?** Count failures, timeouts, retries and non-success responses, and check that the outputs are correct, not only present. Rejections are fast; retries are slow. When the script does not count errors, add the count. Done when the error count of each side is known.
6. **Does it reproduce?** Run each side at least 5 times, alternating (A, B, A, B), so warm-up, caches and drift favour neither side. Report the median and the range. A gap smaller than the run-to-run range is no measurable difference; when the call is close, use the statistics of the harness or a rank-sum test. Done when each side has a median, a range and a run count.
7. **Does it matter end to end?** Next to a micro result, measure the path that a user waits on, with realistic data and concurrency, and give the micro result as a share of it. A helper that takes 1% of a request can make the request at most 1% faster. Done when the end-to-end share is known, or the claim is limited to the micro scope.
8. **Did the work happen?** Confirm that the work ran inside the timed part: the request reached the server, the rows were written, the bytes were read, the result was used. Code that is never awaited, a generator that nobody reads, and a timeout give numbers for work that did not run. Done when you have evidence that the work ran on each side.
9. **Give the verdict.** Faster, slower, no measurable difference, or inconclusive. It is inconclusive when you claim a difference but cannot name the limiter, when a side ran untuned, or when steps 5 or 8 have no answer: name the gap. Done when the verdict line has the number, the unit, the run count, the range and the limiter.

**A ballpark.** When the person asks only for a rough number, one run is enough: say that it is one run, and still do steps 5 and 8. A choice between options is never a ballpark.

**A quality number** (an eval score, a pass rate): check that every run did the task, that the gap holds across at least two trials and across inputs, and that the scenario matters. A gap inside the trial-to-trial spread is no difference.

## Stop

Stop at the verdict. When you cannot run commands, do not vet from the code: give the commands for steps 2 and 6 and the verdict `inconclusive: not run`.

## Report

The output format of your role, when the input gives one, wins. Otherwise:

```
<faster | slower | no measurable difference | inconclusive>: <metric> <before> -> <after> <unit>, median of <N> alternating runs per side, range <a> to <b>, bound by <limiter>
Claim: <the sentence from step 1>
Errors: <count per side>; work ran: <evidence>; end-to-end share: <...>
Gap: <what makes it inconclusive> | none
Skipped: none
```

End with the `Skipped:` list: each step you did not do, with the reason (for example: "7: the claim is about the parser only"), or `Skipped: none`.
