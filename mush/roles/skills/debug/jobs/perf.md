---
when: one code path is too slow and must meet a target
input: the slow path, the target (a number), the workload, the tests
returns: the baseline and the new number with run count and range, the limiter, each kept change with its mantra; or the reason the target is out of reach
---

## Goal

Make one slow path meet its target with the smallest change that a measurement supports. A change that "should be faster" from reading the code is often not, so every change is tied to a number, and every number is vetted before you trust it. For a long series of attempts on one metric, use `verify#climb` instead.

## Steps

1. **State the target and the workload.** Write the claim you want to make, in the words you would ship, for example "export of 60,000 rows: p50 under 2 s". Choose a workload that shows the slowness the person reported: realistic data size, history and concurrency. Done when the target is a number and the workload reproduces the slowness.
2. **Measure the baseline.** Use one fixed command. Run it at least 5 times and record the median and the range: the range is the noise floor. Vet the number with `verify#number` (did the work run, did it error, is the setup like production). When you cannot run commands, say that you have no numbers, give the command, and continue from the code; the report then claims no speed-up. Done when the baseline has a median, a range and a run count, or the report says "not measured".
3. **Find the limiter.** Profile in a separate run that you do not report, because a profiler slows the work. Map the hot spot to the source (the `forensics` job for a deep profile). Note its share of the total time: removing a part that takes 10% of the time can make the path at most about 11% faster. Done when the limiter has a `path:line` and its share of the time.
4. **Pick a change by the mantras, cheapest first.** Try them in this order on the limiter, and stop at the first one that can meet the target:
   1. Do not do it: remove work whose result nothing uses.
   2. Do it, but do not do it again: cache or reuse the result.
   3. Do less of it.
   4. Do it later.
   5. Do it when nobody waits for it.
   6. Do it concurrently.
   7. Do it cheaper: a faster algorithm or data structure.

   Done when the chosen change names its mantra, and the reason the earlier mantras do not apply.
5. **One change, then measure.** Make only that change. Measure with the same command, the same workload and the same number of runs, alternating old and new when you can. Run the tests. Keep the change only when the gain is larger than the range and the tests pass; otherwise revert it in full. Done when the change is kept with its new median and range, or reverted with its numbers.
6. **Repeat or stop.** When the target is not met, go back to step 4 with the next mantra or the next limiter: a kept change often moves the limiter. Done when the target is met, or no change is left whose possible gain is worth its cost.

## Stop

Stop when the target is met. Stop also when the limiter is outside the code you can change (the network, the disk, an outside service, a physical limit): report it with the arithmetic. Correctness comes before speed: revert a gain that breaks a test or a behaviour.

## Report

The output format of your role, when the input gives one, wins. Otherwise:

```
## Result
<met | not met | not measured>: <baseline median> -> <new median> (<delta>), <N> runs per side, range <a> to <b>
## Limiter
path:line - <what bounds the time>, <share of the total>
## Changes
- kept | reverted: <change> (mantra <n>): <before> -> <after>
Skipped: none
```

End with the `Skipped:` list: each step you did not do, with the reason (for example: "2: no commands in this step; the numbers are not measured"), or `Skipped: none`.
