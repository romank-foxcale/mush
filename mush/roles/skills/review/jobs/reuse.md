---
when: you check that the new functions of a diff do not duplicate existing code
input: diff, the code, a code map when given
returns: duplicates, each with the new code, the existing path:line, a fix and the lines it saves; or none
---

## Goal

Find new code that does a job that existing code already does. A writer searches for the name it expects, so a function with another name stays hidden and the change adds a duplicate.

## Steps

1. List every function, class, method and constant that the diff adds. Done when each one is on your list.
2. For each one, search the code by behaviour, not only by name: the types it takes and returns, the library calls inside it, and the words of its first doc line. Use the code map when the input has one. Also search the other repos of the workspace and the installed dependencies. Done when each item has its candidates, or none.
3. Open each candidate and compare. A duplicate does the same job for the same inputs, also with another name or signature. A function that only shares a name is not a duplicate. Done when each candidate is marked duplicate, near match or different.
4. For each fix, count the cost. Calling existing code is the first choice. A new shared helper needs at least two real callers in the code, each with `path:line`; a planned caller does not count. Give the lines the fix removes, adds and saves (saved = removed - added), with tests counted on their own. Done when each finding has its callers or the existing code, and its line counts.

## Stop

Stop when every new item is compared. When nothing is duplicated, report none.

## Report

When the input gives an output format (the role's contract), use it, with the `Rank:` line as the skill says and a line `Lines: -<removed> +<added>, saves <n>` in each block. Else write one finding per duplicate: the new code, the existing code with `path:line`, the fix (call the existing code, or move both to one place) and the line counts. Write a near match that needs a small change to fit as a nit, with the suggestion. Write `None` when there is no duplicate.

End with the `Skipped:` list: each step you did not do, with the reason. Write `Skipped: none` when you did every step.
