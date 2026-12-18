---
when: a later review round checks the fix of the last round's findings
input: the last round's findings, the fix diff
returns: the findings that are not fixed, and new breaks the fix caused; or none
---

Is each finding fixed? Does a fix break something that worked? Review only the fix diff and the code it touches.
