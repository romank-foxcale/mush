---
name: review
description: Use when you check a finished change against its task, look for how a diff breaks, recheck the fix of earlier findings, review a pull request, review a diff for security, check the changed screens of a diff, look for code a diff duplicates, check that a diff does not weaken its own tests and checks, or prove that a change to a shared function, format or contract is safe for its other users. Skip when you judge the reviews of others (use judge).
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

## Rank and confidence

Each finding gets a rank and a confidence, so the judge and the person read the worst and surest first.

- `blocker`: the intended case is wrong. A test fails, the product breaks, or data or secrets are lost.
- `should`: a real bug that a caller hits inside the intended case.
- Anything else is a nit. It goes under the nits, never under the findings.
- Data loss, a skipped trust boundary (auth, sandbox, redaction, consent) and uncapped spend (a paid call or loop with no limit) are always `blocker`.

A `blocker` needs all four: `path:line` on each file it touches, the quoted line, a trigger from a real caller traced step by step, and a check that no caller, guard or framework stops it. Without all four, the rank is `should` at most.

Confidence is how sure you are that the defect is real, from 1 to 10:

- 9-10: you read the whole path and it shows the failure.
- 7-8: a strong pattern; one link of the path is not opened.
- 5-6: plausible. Keep it and mark it `(unconfirmed: ...)`.
- Below 5: drop it. Put a possible `blocker` under what you did not check.

Quote the line that causes each finding. Without a quote, the confidence is 5 at most.

## Finding shape

When the input gives an output format (the role's contract), keep its first line and its finding title exactly as the role says. Put one line `Rank: <blocker|should> · confidence <n>/10` right under the title; the `security` job uses its severity in place of the rank. Add other fields as lines inside the block. Never start a line inside a block with `### ` or with a tag such as `[BREAK]`, because mush starts a new finding there.

Without a role format, write each finding as `### [<rank>] (confidence <n>/10) path:line · what is wrong`, then the impact, the scenario, the evidence and a one-line fix.

## Where findings hide

- Most missed findings sit in unchanged code that a changed line now depends on. Follow each changed line to its callers and to the code it calls.
- Config, migrations, tests and the last files of a diff hide breaks. Read the whole diff.
- A criterion about errors or inputs names several cases. Check every case, not only the first.
- A finding is a class, not a line. Search for the same pattern at the other entry points and list the siblings under one finding.

## When you cannot run commands

Read-only reviewers do not run tests. State the result you expect from the code, with the `path:line` that shows it. The gate checks it later.

## Jobs

The input names your job under `## Your job`, with its text. Do that job first and fully.

- task: use when the change is finished and you check that it does what the task asks. Returns findings and the status of each task and plan item, or none.
- break: use when the change is a diff and you look for how it breaks or is unsafe. Returns ranked findings, or none.
- ui: use when the change touches screens, components or styles and you check what the user of the screen gets. Returns ranked findings, or none.
- recheck: use when a later round checks the fix of the last round's findings. Returns the findings that are not fixed and the new breaks, or none.
- pr: use when you review a pull request against its text and cards. Returns findings and nits, or none.
- security: use when you review a diff only for the security holes it adds or exposes. Returns findings with a severity, or none.
- reuse: use when you check that the new functions of a diff do not duplicate existing code. Returns duplicates, or none.
- gates: use when a diff touches tests, CI, lint or type config, snapshots or error handling, and you check that it does not silence a check. Returns gate findings for the person to decide, or none.
- blast: use when a change alters a shared function, data format, config or contract, and you look for what it breaks outside the diff. Returns the one fact that makes it safe with its proof level, the risks, or "unproven".

Methods adapted from garrytan/gstack (review, gate-integrity, specialists/security, plan-completion, deslop-shared-libs), cursor/plugins pstack (blast-radius) and mattpocock/skills (code-review), MIT License.
