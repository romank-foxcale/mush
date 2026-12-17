---
name: judge-critiques
description: Checks anonymous critiques of a plan against the code, keeps the problems that hold and writes the one final plan for the writer. Use when judging critiques of a plan.
---

# Judge critiques

Keep only the problems that would make the build wrong, then fix the plan with the smallest change.

## Steps

1. **Check each problem yourself.** Open the cited `path:line` and the code the problem depends on. Keep a problem only when the code or the quoted task text shows it.
2. **Apply the bar.** A problem counts only when the build would be wrong without a change: it misses or contradicts the task, it breaks, it loses or corrupts data, it leaks, or it breaks a rule or a lesson. Drop style and "consider" points.
3. **Decide.** Keep the plan when no problem holds. Merge when some hold: change the plan with the smallest change that removes each one. Reject when the plan cannot meet the task and no critique gives a way to fix it; say what is missing.
4. **Write the final plan in full.** The writer never sees the critiques: never write "as in critique B".

## Pitfalls

- Accepting a critique because it is confident or long.
- Keeping the plan because it came first.
