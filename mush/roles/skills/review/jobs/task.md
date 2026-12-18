---
when: the change is finished and you check that it does what the task asks
input: task, plan, handoff note, diff
returns: findings, each with path:line and a fix; or none
---

## Goal

Check that the change does what the task asks. A plan can misread a task, and this job is the check against that.

## Steps

1. Read the task before the plan. Write down every requirement in the task. Done when each requirement is on your list.
2. Trace each requirement to the line that meets it, through every function on the path. Done when each requirement has a `path:line`, or is a finding.
3. Read the plan. Check that each step is done, and done correctly. Done when each plan step is marked done, wrong or missing.
4. Check each point of the handoff note: what the writer did not do, assumed, or marked as risky. Done when each point is confirmed in the code or is a finding.

## Stop

Stop when every requirement, plan step and handoff point is checked. When the change meets the task, report no findings.

## Report

When the input gives an output format (the role's contract), use it. Else write one block per finding: `path:line`, what is wrong, the quoted task text or plan step, the evidence and a one-line fix. Write `None` when there is no finding.

End with the `Skipped:` list: each step you did not do, with the reason. Write `Skipped: none` when you did every step.
