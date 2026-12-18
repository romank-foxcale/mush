---
when: the change is finished and you check that it does what the task asks
input: task, plan, handoff note, diff
returns: findings, each with path:line and a fix; or none
---

Does the change do what the task asks?

1. Read the task before the plan. Write down every requirement. Trace each one to the line that meets it. A plan can misread a task; you are the check against that.
2. Read the plan. Check that each step is done, and done correctly.
3. Check each point of the handoff note: what the writer did not do, assumed, or marked as risky.
