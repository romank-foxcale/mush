---
when: the change is finished and you check that it does what the task asks
input: task, plan, handoff note, diff
returns: the status of each task and plan item, and findings with path:line and a fix; or none
---

## Goal

Check that the change does what the task asks. A plan can misread a task, and this job is the check against that. Give each item a status, because "done" said too early hides the gap that the person finds later.

## Steps

1. Read the task before the plan. Write down every requirement in the task, quoted. Leave out background, open questions and items the task marks as later or out of scope. Done when each requirement is on your list.
2. Read the plan and add each plan step that is work: create, add, change, remove, test. Done when each plan step is on your list, or the input has no plan.
3. Trace each item to the line that meets it, through every function on the path. Give it one status:
   - `DONE`: the code does what the item says. A touched file is not enough; the behaviour must be there.
   - `PARTIAL`: some of it is there, for example the model but not the handler, or the happy path but not the errors.
   - `NOT DONE`: you looked and the code is not there.
   - `CHANGED`: the code meets the same goal in another way. Say how it differs.
   - `UNVERIFIABLE`: the diff cannot show it, for example a setting in an outside system or another repo you cannot open. Say what the person must check.
   Be strict with `DONE`, fair with `CHANGED` and honest with `UNVERIFIABLE`. Done when each item has a status with `path:line` or the search that found nothing.
4. For each `PARTIAL` or `NOT DONE` item, give the likely reason, with its evidence: scope cut (a removed TODO, a revert), stopped halfway, misread (something else was built), blocked (a dependency is missing) or forgotten (no trace of any attempt). Done when each gap has a reason.
5. Look the other way: list what the diff does that no item asks for. Unrelated files, features and refactors widen the change. Done when each file of the diff maps to an item, or is listed as scope creep.
6. Check each point of the handoff note: what the writer did not do, assumed, or marked as risky. Done when each point is confirmed in the code or is a finding.

## Stop

Stop when every item has a status and every handoff point is checked. When every item is `DONE` or `CHANGED` and nothing is out of scope, report no findings.

## Report

A finding is a `PARTIAL` or `NOT DONE` item, a `CHANGED` item that misses the goal, a scope creep that can break something, or a handoff point that the code does not meet. Keep three kinds apart: missing, wrong implementation, scope creep. Name the kind in the finding title. An `UNVERIFIABLE` item is not a finding; list it under what you did not check.

When the input gives an output format (the role's contract), use it. Put the quoted task text or plan step on the scenario line and add a line `Reason: <reason> · <evidence>`. Else write one block per finding: `path:line`, the kind, what is wrong, the quoted task text or plan step, the reason, the evidence and a one-line fix. Write `None` when there is no finding.

Then, after all the sections of the role's format, add a section `## Items`: each item with its status, one line each, `- DONE · <item> · path:line`, and last one line `Status: <n> DONE, <n> PARTIAL, <n> NOT DONE, <n> CHANGED, <n> UNVERIFIABLE`. Do not put this list in the findings or the nits, because mush reads every line there as a finding or a nit.

End with the `Skipped:` list: each step you did not do, with the reason. Write `Skipped: none` when you did every step.
