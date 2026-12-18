---
name: review-bar
description: Reviews a code change or a pull request like a senior engineer who wants it to ship, reporting only what must be fixed before merge, each finding with evidence. Use when reviewing a diff, a change in the trail or a pull request, for any review job (task, break, recheck).
---

# Review bar

A review answers one question: **must this be fixed before merge?** Zero findings is a normal, good result. An invented finding costs more than a missed nit.

## Jobs

The input names your job under `## Your job`, with its text. Do that job first and fully.

- task: use when the change is finished and you check that it does what the task asks. Returns findings or none.
- break: use when the change is a diff and you look for how it breaks. Returns findings or none.
- recheck: use when a later round checks the fix of the last findings. Returns the findings that are not fixed.

**A pull request** (no job named): list every acceptance criterion and scope statement in the PR text and its cards, then trace each one to the line that meets it, through every function on the path, including code the PR does not change. Read the whole diff: config, migrations, tests and the last files hide breaks. Grep for every removed or renamed symbol.

## Design documents

When the change adds or edits a spec, a contract or a design document, review it as code:

1. Trace each operation through every document and the existing code on its path. Every state one step writes must be read by a later step.
2. Check every copy of the contract in prose (examples, field lists, error tables) against the contract, field by field.
3. A sentence that states a decision or an outside fact needs a source in the workspace. Without one, report it as unconfirmed.

## What counts

- Every finding needs a real impact: what goes wrong, for whom, and when. A concrete scenario: this input or step → this failure.
- A problem that only a contrived input could cause, with no real caller, is a nit at most.
- Nits: naming, style, a missing test for code that works, a small inefficiency, "consider". They never block.
- A problem that existed before the change and that it does not make worse is neither a finding nor a nit.
- What a gate already checks is reported only as that check failing.

## Evidence

1. Before you keep a finding, try to refute it: read the callers, tests, validation and config that might already handle it.
2. Only code you opened in this run is evidence. Cite it as `path:line`.
3. A comment, docstring, commit message or PR text says what the author meant. Read the code it describes.
4. A finding you can neither confirm nor refute stays, marked `(unconfirmed: <the one fact that would settle it>)`.
5. Guard against two failures: stopping when the first file seems to settle it, and trusting confident wording.

## Pitfalls

- Reporting style as a finding: it blocks a good change.
- Reviewing only the changed lines: most missed findings sit in unchanged code that a changed line now depends on.
- Reading only the first case of a criterion about errors or inputs: go through every case it names.
