---
when: one metric must improve over many attempts toward a target
input: the metric and its target, the workload, the regression gate (the tests that must stay green)
returns: the baseline and the final metric with the delta, the attempts kept and reverted, each kept change on one line, the decision log, and the next best idea
---

## Goal

Move one metric toward a target by many small experiments that each prove themselves. One change, one measurement, then keep or revert: stacked changes that nobody measured hide which one helped and which one hurt. A win claimed from reading the code is not a win. For one slow path with a clear limiter, the `debug#perf` job is enough.

## Steps

1. **Ground the workload and the stop rule.** Find a case that shows the problem the person reported, with realistic data size, history and concurrency. When no case shows it, fix the reproduction first: do not climb on a case without the problem. Then fix one metric, the direction that counts as better, and a stop rule that pairs the target with a minimum number of attempts, for example "50% better than the baseline and at least 10 attempts". A lucky early win then cannot end the run. Use the numbers of the person when given. Done when the case shows the problem and the stop rule is written down.
2. **Build the harness, prove it is sensitive, then freeze it.** Run contrasting workloads and check that the target case shows the problem while easier cases do not. When the harness cannot tell them apart, change the workload or the metric. Vet it with the `number` job, and make it print its error count and a count of the work done. Then freeze it: one command that gives the metric as the median of several runs. Record the baseline and one green run of the regression gate before any change. Done when the frozen command, the baseline and the green gate are recorded.
3. **Open the decision log.** One row per attempt: id, hypothesis, change, before, after, delta, tests, kept or reverted, note. Keep it in a scratch folder, outside the repository. Read it before each attempt, so you do not try a reverted idea again. Done when the log exists with its header row.
4. **Form one hypothesis.** It names a mechanism ("move X off the start-up path because it blocks the first response"), not "try a cache somewhere". For a speed metric, order the ideas by the mantras of `debug#perf`. Done when the hypothesis names a mechanism and the change it implies.
5. **One change, one measurement.** Make only that change. Measure with the frozen harness and run the regression gate. Keep the change only when the metric moves past the noise and the gate stays green; otherwise revert it in full. Log the row either way. When your role commits, make one commit for each kept change. Done when the change is kept or fully reverted, and its row is in the log.
6. **Push past a plateau.** After several rejects in a row, change the category of ideas, combine near misses, read the source again, or try a bolder change. A plateau is a reason to pivot, not to stop. Correctness and simplicity come before the number: revert a win that breaks a behaviour, and keep a simplification that holds the number. Done when the next hypothesis comes from a new category, or no idea is left that is worth its cost.
7. **Check the stop rule.** Stop when the rule is met: the target and the minimum attempts. Never change the rule to meet it. Do not stop while cheap ideas that you did not try remain. Done when the rule is met, or the report says why the remaining ideas are not worth their cost.

## Stop

Stop when the stop rule is met, or when only ideas whose cost is larger than their likely gain are left. When you are stuck, say so with the log; do not keep trying the same idea. A read-only role does steps 1 to 4 and hands the hypotheses to a writer.

## Report

The output format of your role, when the input gives one, wins. Otherwise:

```
## Metric
<metric>, <direction>, target <...>, stop rule <...>: met | not met
<baseline> -> <final> (<delta %>), <N> attempts: <k> kept, <r> reverted
## Kept
- <change>: <before> -> <after>
## Log
<path of the decision log>
## Next idea
<the best idea not tried, and why>
Skipped: none
```

End with the `Skipped:` list: each step you did not do, with the reason, or `Skipped: none`.
