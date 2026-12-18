---
when: a plan is written and nothing is built yet
input: task, plan
returns: the problems that would make the build wrong, each with path:line; or none
---

## Goal

Find the problems in a plan before it is built, because a fix to a plan is cheaper than a fix to code. Review like a senior engineer who wants the change to succeed.

## Steps

Do both parts, in this order.

1. **Task.** Does the plan do what the task asks? Write down every requirement in the task. For each requirement, find the plan step that meets it. Report a requirement that no step meets, a step that contradicts the task, and work that the task does not ask for and that adds risk. Done when each requirement is matched to a step or reported.
2. **Break.** Assume that the plan is built exactly as written. How does it fail? Read the code that the plan touches: the callers, the data that already exists, the config, every target platform. Report each concrete way it breaks, loses or corrupts data, leaks a secret, or breaks a rule in the notes or a lesson in the napkin. Done when you opened the code of each place the plan changes and its callers.
3. **Settle each problem.** Open the code that each problem depends on, and try to refute it. A problem that you can neither confirm nor refute stays, marked `(unconfirmed: <the one fact that would settle it>)`. Done when each problem is confirmed with `path:line`, refuted and dropped, or marked unconfirmed.

## Stop

Stop when both parts are done. When no problem holds, say that the plan is good: that is a normal, valid result.

## Report

The output format of your role, when the input gives one, wins. Otherwise:

```
## Problems
1. <what is wrong> - path:line - <the change to the plan that removes it>
(or: None)
Skipped: none
```

End with the `Skipped:` list: each step you did not do, with the reason, or `Skipped: none`.
