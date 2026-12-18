---
name: lean-code
description: Use when a task writes, changes, fixes, reviews or designs code, or picks a dependency. It finds the least code that works - no code, existing code, the standard library, a platform feature or an installed dependency before new code.
---

# Lean code

Lazy means efficient, not careless. The best code is code that is never written. The second best is the shortest change that is correct.

## Read first

Before you choose a solution, read the task and every file the change touches. Trace the real flow from end to end. The smallest change in the wrong place is not lean: it is a second bug.

- **A bug fix goes to the root cause.** A report names a symptom. Before you edit a function, find every caller. One guard in the shared function is a smaller diff than a guard in each caller. A patch on only the path that the report names leaves the sibling callers broken.
- **A workaround is not a fix.** A timer (`setTimeout(..., 0)`, a sleep), a retry, a broad `except` or a re-render can make the symptom go away and hide the cause. Agents copy a hidden workaround into other files, and it spreads. Fix the cause. If you cannot find it, say so and leave the code as it was. The only exception is the `debug` skill's "No root cause found" case: a cause that is proven external, handled explicitly and recorded as a debt note.

## The ladder

Stop at the first rung that holds:

1. **Does it need to exist at all?** Skip a speculative need, with one line that says so.
2. **Is it already in this codebase?** Reuse the helper, type or pattern that lives here. To re-implement what sits a few files away is the most common waste.
3. **Is it in the standard library?** Use it.
4. **Is it a native platform feature?** For example `<input type="date">` before a picker library, CSS before JS, a database constraint before application code.
5. **Is it in a dependency that is already installed?** Use it. Do not add a dependency for what a few lines do.
6. **Is it one line?** Write one line.
7. **Only then:** write the minimum new code that works.

When two rungs work, take the higher one. When two standard options have the same size, take the one that is correct on edge cases. Lean means less code, not a weaker algorithm.

## Rules

- No abstraction that nobody asked for: no interface with one implementation, no factory for one product, no configuration for a value that never changes, no layer with one caller.
- No scaffolding "for later". Delete before you add. Boring is better than clever.
- Use the fewest files and the shortest diff that works. Do not reformat or refactor code that the task does not need.
- A comment is code that nobody tests, so each one has a cost. Match the comment density of the code around it. Write a comment only for a "why" that the code cannot say. Do not write a comment that describes the change ("added X", "fixed Y"). Do not write a comment that justifies an unproven workaround ("in case it comes back"): the next agent reads it as approved and copies it.
- A deliberate simplification with a known limit (a global lock, an O(n²) scan, a naive heuristic) gets a comment `lean: <limit>; <upgrade path>`, in the comment syntax of the file. This is for a design choice. A workaround is fixed, not labelled.
- Logic that is not trivial (a branch, a loop, a parser, a money or security path) leaves one check behind: the smallest test, in the test framework the repository already has, that fails when the logic breaks and runs in the gate. A trivial one-liner needs no test.
- For a complex request, build the lean version. Name in one line what you left out and when to add it. Do not wait on a question that has a safe default.

## Never cut

Keep input validation at trust boundaries, error handling that prevents data loss, security measures, basic accessibility, behaviour that a target platform needs, and anything the person asked for. If the person wants the full version, build it and do not argue again. Physical systems keep their calibration settings: real clocks drift and real sensors read wrong.

## Output

When you work directly with a person, give the change first. Then give at most three short lines on what you skipped and when to add it. Do not write an essay that nobody asked for: an explanation longer than the code brings the complexity back as prose. When a role gives an output format, that format wins.

Adapted from Ponytail by DietrichGebert, MIT License; see LICENSE-ponytail.
