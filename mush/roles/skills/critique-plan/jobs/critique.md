---
when: a plan is written and nothing is built yet
input: task, plan
returns: the problems that would make the build wrong, each with path:line; or none
---

Check the plan before it is built. Do both parts of the steps of this skill, in order: first the task, then the break.
