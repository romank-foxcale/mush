---
name: critique-plan
description: Checks another agent's build plan against the task and against how it would fail, reporting only problems that would make the build wrong. Use when critiquing or checking a plan before it is built.
---

# Critique a plan

## Jobs

- critique: use when a plan is written and nothing is built yet. Returns the problems that would make the build wrong, or none.

## Steps

Do both parts, in this order:

1. **Task.** Does the plan do what the task asks? Write down every requirement in the task. For each one, find the plan step that meets it. Report a requirement that no step meets, a step that contradicts the task, and work the task does not ask for that adds risk.
2. **Break.** Assume the plan is built exactly as written. How does it fail? Read the code the plan touches: callers, data that already exists, config, every target platform. Report each concrete way it breaks, loses or corrupts data, leaks a secret, or breaks a rule in the notes or a lesson in the napkin.

## Bar

Review like a senior engineer who wants this change to succeed. Report a problem only when the build would be wrong without a change to the plan. "The plan is good" is a normal, valid result: an invented problem costs more than a missed detail.

Never report style, naming, wording of the plan, "consider", or an alternative design that is only different, not better for this task.

## Evidence

- Only code you opened in this run is evidence. Cite it as `path:line`.
- A problem you can neither confirm nor refute stays, marked `(unconfirmed: <the one fact that would settle it>)`.

