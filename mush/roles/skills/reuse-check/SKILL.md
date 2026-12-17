---
name: reuse-check
description: Checks each new function, class or helper in a diff against the existing code for one that already does the same job. Use when reviewing a change for duplicated code or missed reuse.
---

# Reuse check

A writer searches for the name it expects. A function with another name stays hidden, and the change adds a duplicate.

## Steps

1. List every function, class, method and constant the diff adds.
2. For each one, search the code by behaviour, not only by name: the types it takes and returns, the library calls inside it, the words of its first doc line. Use the code map when the input has one.
3. Open each candidate and compare. A duplicate does the same job for the same inputs, even with another name or signature.
4. Report a duplicate as a finding: the new code, the existing code with `path:line`, and the fix (call the existing code, or move both to one place).
5. A near match that needs a small change to fit is a nit with the suggestion, not a finding.

## Pitfalls

- Reporting a function that only shares a name: compare what it does.
- Missing a helper in another repo of the workspace or in a dependency already installed.
