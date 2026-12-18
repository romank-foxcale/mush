---
when: you keep the critiques of a plan that hold
input: task, plan, anonymous critiques
returns: the plan kept, merged or rejected, and the final plan in full
---

## Goal

Keep only the problems that would make the build wrong, then fix the plan with the smallest change. A wrong problem makes the writer change a good plan.

## Steps

1. Check each problem yourself. Open the cited `path:line` and the code the problem depends on. Keep a problem only when the code or the quoted task text shows it. Done when each problem is marked holds, refuted or unconfirmed.
2. Apply the bar. A problem counts only when the build would be wrong without a change: it misses or contradicts the task, it breaks, it loses or corrupts data, it leaks, or it breaks a rule or a lesson. Drop style and "consider" points. Done when each kept problem names one of these.
3. Decide. Keep the plan when no problem holds. Merge when some hold: change the plan with the smallest change that removes each one. Reject when the plan cannot meet the task and no critique gives a way to fix it; say what is missing. Done when the decision is one of kept, merged or rejected.
4. Write the final plan in full. The writer never sees the critiques, so do not write "as in critique B". Done when the plan names no label.

Do not keep the plan only because it came first.

## Stop

Stop when the final plan is written. When no problem holds, keep the plan as it is.

## Report

Use the output format of the role in the input. Else write the decision line, the problems kept and refuted with `path:line`, and the final plan.

End with the `Skipped:` list: each step you did not do, with the reason. Write `Skipped: none` when you did every step.
