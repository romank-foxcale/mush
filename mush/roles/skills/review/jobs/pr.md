---
when: you review a pull request against its text and cards
input: pull request text and cards, diff, known decisions
returns: findings and nits, each with path:line; or none
---

## Goal

Find what must be fixed before the pull request merges. The PR text says what the author meant, so check it against the code, not the other way.

## Steps

1. List every acceptance criterion and scope statement in the PR text and its cards. Done when each one is on your list.
2. Trace each criterion to the line that meets it, through every function on the path, also code the PR does not change. Done when each criterion has a `path:line`, or is a finding.
3. Read the whole diff, also config, migrations, tests and the last files. Done when every file of the diff is opened.
4. Search for every removed or renamed symbol. Done when each one has no caller left, or the caller is a finding.
5. When the PR adds or edits a spec, a contract or a design document, review it as code (see below). Done when each operation of the document is traced, or the PR has no such document.
6. Drop a finding that repeats a known decision, unless the code changed since. Done when each finding is checked against the known decisions.

## Design documents

1. Trace each operation through every document and through the existing code on its path. Every state that one step writes must be read by a later step.
2. Check every copy of the contract in prose (examples, field lists, error tables) against the contract, field by field.
3. A sentence that states a decision or an outside fact needs a source in the workspace. Without one, report it as unconfirmed.

## Stop

Stop when every criterion, every file and every removed symbol is checked. When nothing must be fixed, report no findings.

## Report

When the input gives an output format (the role's contract), use it. Else write the findings (one block each: `path:line`, what is wrong, the impact, the evidence, a one-line fix), then the nits (one line each), or `None`.

End with the `Skipped:` list: each step you did not do, with the reason. Write `Skipped: none` when you did every step.
