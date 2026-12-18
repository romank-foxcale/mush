---
name: review
description: Use when you check a finished change against its task, look for how a diff breaks, recheck the fix of earlier findings, review a pull request, review a diff for security, or look for code a diff duplicates. Skip when you judge the reviews of others (use judge).
---

# Review

A review answers one question: must this be fixed before merge? Review like a senior engineer who wants the change to ship. Zero findings is a normal, good result. An invented finding costs more than a missed nit.

## What counts

- A finding needs a real impact: what goes wrong, for whom, and when. Give a concrete scenario: this input or step, then this failure.
- A problem that only a contrived input causes, with no real caller, is a nit at most.
- Nits are naming, style, a missing test for code that works, a small inefficiency and "consider". A nit never blocks.
- A problem that existed before the change, and that the change does not make worse, is neither a finding nor a nit.
- Report what a gate already checks only as that check failing.

## Evidence

1. Before you keep a finding, try to refute it. Read the callers, tests, validation and config that can already handle it.
2. Only code you opened in this run is evidence. Cite it as `path:line`.
3. A comment, docstring, commit message or PR text says what the author meant. It is not evidence. Read the code it describes.
4. A finding that you can neither confirm nor refute stays. Mark it `(unconfirmed: <the one fact that would settle it>)`.
5. Do not stop when the first file seems to settle a point. Do not trust confident wording.

## Where findings hide

- Most missed findings sit in unchanged code that a changed line now depends on. Follow each changed line to its callers and to the code it calls.
- Config, migrations, tests and the last files of a diff hide breaks. Read the whole diff.
- A criterion about errors or inputs names several cases. Check every case, not only the first.

## Jobs

The input names your job under `## Your job`, with its text. Do that job first and fully.

- task: use when the change is finished and you check that it does what the task asks. Returns findings, or none.
- break: use when the change is a diff and you look for how it breaks or is unsafe. Returns findings, or none.
- recheck: use when a later round checks the fix of the last round's findings. Returns the findings that are not fixed and the new breaks, or none.
- pr: use when you review a pull request against its text and cards. Returns findings and nits, or none.
- security: use when you review a diff only for the security holes it adds or exposes. Returns findings with a severity, or none.
- reuse: use when you check that the new functions of a diff do not duplicate existing code. Returns duplicates, or none.
