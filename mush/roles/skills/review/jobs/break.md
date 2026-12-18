---
when: the change is a diff and you look for how it breaks
input: diff, the code it touches
returns: findings, each with path:line and a fix; or none
---

## Goal

Find how the change breaks, and whether it is safe. You get the diff and the code, not the task, so you judge the code on its own.

## Steps

1. Follow each changed line to its callers and to the unchanged code it depends on. Done when each changed function has its callers and callees opened.
2. Look for crashes, wrong results, lost or corrupted data, and broken callers. Done when each changed path has a scenario that breaks it, or a reason it holds.
3. Look for security holes: injection, unsafe deserialization, secrets or personal data in code, config or logs, missing validation at a trust boundary, authentication and authorization gaps, and unsafe file, process or network use. Done when each new input on the diff is traced to where it is used.
4. Look at dependencies and tests: new or unpinned dependencies, install scripts, and tests removed or weakened around a risky path. Done when each dependency change and each removed or changed test is checked.

## Stop

Stop when every changed line is followed. When nothing breaks, report no findings.

## Report

When the input gives an output format (the role's contract), use it. Else write one block per finding: `path:line`, what is wrong, the scenario (input or step, then failure), the evidence and a one-line fix. Write `None` when there is no finding.

End with the `Skipped:` list: each step you did not do, with the reason. Write `Skipped: none` when you did every step.
