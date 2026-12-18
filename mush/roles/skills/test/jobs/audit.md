---
when: the suite is slow or noisy, or tests keep test-only code alive, and low-value tests must be found
input: the scope (paths, or a ref to compare with), the test suite, the code
returns: a read-only report: each candidate test with its verdict (retire, rewrite, extend, retain) and a complete card, grouped in batches for the person to approve
---

## Goal

Find the tests that cost more than they protect, and prove it for each one before anything is removed. A low-value test slows every run and can keep dead production code alive. A wrong removal loses protection that nobody sees until a bug ships, so each verdict needs evidence, and the person approves each batch.

## Steps

1. **Set the scope.** Use the paths that the task gives, or the test files changed since a ref (`git diff --name-only <ref>`). Take the whole repository only when it is small. Set a budget: at most 20 candidates in one report. Done when the scope and the budget are written down.
2. **Make a shortlist by pattern.** Before you read a test closely, search the scope for these patterns:
   - a test with no assertion;
   - an assertion that compares a value with itself or with a copy of itself;
   - a test that reads source text, or compares a copied list of exports, files or names;
   - two tests with the same content, or one contract tested again for each caller of a shared helper;
   - a test whose only purpose is to keep a test-only export, flag or wrapper alive, and production code whose only callers are tests.

   A line on the shortlist is a lead, not a verdict: a source search can be the declared contract. Done when each pattern was searched and each hit is on the list.
3. **Knock out functions.** When you can run the tests, copy the code to a throwaway place, never the working tree. Replace the body of one function at a time with a default return, and run its tests. A function whose tests still pass is weakly covered, or its tests are tautological: add it to the shortlist. Done when each function in scope is marked "killed" or "survived", or the step is in `Skipped:` with the reason.
4. **Apply the value bar.** Read each candidate in full, with the production code it protects, its callers and the tests that overlap it. A test is worth keeping when it answers all four questions:
   1. What behaviour, invariant or contract does it protect?
   2. What realistic regression makes it fail?
   3. Why does no other test catch that regression?
   4. Does it need a production seam (an export, a flag, a hook) that no production caller needs? If yes, a test at the real boundary is better.

   Always keep a test that is the only guard of a public API, a protocol, a configuration, a migration, storage, security, a platform difference, a default or a generated output. Keep anything that the package entry point reaches. Slow or static is not a reason to remove a test. Done when each candidate is "retain" with the contract it guards, or goes to step 5.
5. **Fill the card.** For each test that is not retained, write: `test`, `detects` (what it catches today), `non_test_callers` (the search command, its exclusions and the hit count), `stronger_proof` (the test that covers the same behaviour better), `history` (from `git log --follow`: why it was added), `unlocks` (test-only code that can go with it) and `validation` (the command to run after the change). Give a verdict: retire, rewrite at the owning boundary, or extend (fold into an existing table test). Done when each card has every field; a card with a missing field is marked "not ready".
6. **Group into batches.** Group the ready cards by the production module that owns the behaviour. For each batch, give the test lines and the production lines it removes, separately. Done when each ready card is in one batch.

## Stop

This job edits nothing. Stop at the report, or when the budget ends: then list the candidates you did not read and the scope that resumes the audit. The person approves each batch. A writer then makes only the approved changes. Production code is removed only when the build, the type check or the dead-code tool of the repository passes without it.

## Report

The output format of your role, when the input gives one, wins. Otherwise:

```
## Scope
<paths or ref>, <N> candidates of budget <M>; not read: <list> | none
## Batch <owner module>: -<test lines> test, -<production lines> production
- <test>: retire | rewrite | extend
  detects: ...; non_test_callers: <command> -> <hits>; stronger_proof: ...; history: ...; unlocks: ...; validation: <command>
## Retained
- <test>: guards <contract>
## Not ready
- <test>: missing <field>
Skipped: none
```

End with the `Skipped:` list: each step you did not do, with the reason (for example: "3: no commands in this step"), or `Skipped: none`.
