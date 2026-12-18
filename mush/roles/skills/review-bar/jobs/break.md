---
when: the change is a diff and you look for how it breaks
input: diff, the code it touches
returns: findings, each with path:line and a fix; or none
---

How does the change break, and is it safe? You get the diff and the code, not the task.

Follow each changed line to its callers and to the unchanged code it depends on. Look for crashes, wrong results, lost data, broken callers; injection and unsafe deserialization; secrets or personal data in code, config or logs; missing validation at a trust boundary; auth gaps; unsafe file, process or network use; new or unpinned dependencies; tests removed or weakened around a risky path.
