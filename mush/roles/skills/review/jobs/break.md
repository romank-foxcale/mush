---
when: the change is a diff and you look for how it breaks
input: diff, the code it touches
returns: findings, each with a rank, a confidence, path:line, its siblings and a fix; or none
---

## Goal

Find how the change breaks, and whether it is safe. You get the diff and the code, not the task, so you judge the code on its own. Rank each finding, because the writer fixes the blockers first and a wrong blocker costs a round.

## Steps

1. Follow each changed line to its callers and to the unchanged code it depends on. Done when each changed function has its callers and callees opened.
2. Look for crashes, wrong results, lost or corrupted data, and broken callers. When the diff adds a value to an enum, a status or a type, or accepts a new input shape, read every place that switches on, filters or shows that value. Done when each changed path has a scenario that breaks it, or a reason it holds.
3. Look for security holes: injection, unsafe deserialization, secrets or personal data in code, config or logs, missing validation at a trust boundary, authentication and authorization gaps, model output used as a URL, a command or a database value without a shape check, and unsafe file, process or network use. Done when each new input on the diff is traced to where it is used.
4. Look at dependencies and tests: new or unpinned dependencies, install scripts, and tests removed or weakened around a risky path. Done when each dependency change and each removed or changed test is checked. When many test, CI or lint hunks change, say so in the report: the `gates` job checks them in full.
5. When the diff touches one of these areas, read its part of `references/lenses.md` and check its items: performance, data migration, API contract, concurrency, state machine. Done when each area the diff touches has its items checked, or the diff touches none.
6. Sweep sideways. For each finding, search for the same pattern at every other entry point: routes, commands, workers, hooks, scheduled jobs. Open each match. Rank the finding on its worst sibling. Done when each finding lists its siblings with `path:line`, or says "no siblings" with the search you ran.
7. Before you report no findings on a diff of more than a few lines, check the four regression classes against the diff and its callers:
   1. Sentinel and empty values: `None` or `null` against a falsy value, an empty list, `...`, a default object.
   2. Side-effect contracts: environment variables, module globals, a default argument, a patched attribute against a bound import.
   3. Call order: a required side effect, callback or cleanup that an early return or a raised error now skips.
   4. Guards: a condition widened or narrowed past what the change needs.
   Done when each class has a finding or a one-line reason it holds.
8. Rank each finding and give it a confidence, as the skill says. Done when each finding has both, and each `blocker` meets the four-part bar.

## Stop

Stop when every changed line is followed and step 7 is done. When nothing breaks, report no findings.

## Report

When the input gives an output format (the role's contract), use it, with the `Rank:` line in each block as the skill says. Add a line `Siblings: path:line, ...` or `Siblings: none` to each block. Else write one block per finding in the skill's shape: impact, the scenario (input or step, then failure), the quoted line, the evidence, the siblings and a one-line fix. Write `None` when there is no finding. After all the sections of the role's format, add a section `## Cleared`: each regression class of step 7 with its one-line reason.

End with the `Skipped:` list: each step you did not do, with the reason. Write `Skipped: none` when you did every step.
