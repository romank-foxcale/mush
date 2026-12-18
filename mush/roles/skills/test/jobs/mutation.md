---
when: you finish a change with tests
input: the change, its tests
returns: each realistic mutation and the test that catches it, or the gap
---

## Goal

Find behaviour that no test protects. A mutation that no test catches is unprotected behaviour, or a tautological test.

## Steps

1. **Mutate the production code.** Do it in your head, or for real when the workspace has a mutation gate. Try each kind of realistic mutation below. Done when you tried each kind on the changed code.
   - a wrong constant or argument;
   - the wrong branch;
   - a missing state change or side effect;
   - an empty or default return;
   - missing validation of zero, empty, null, unauthorized or malformed input.
2. **Find the test that catches each mutation.** When no test fails, add one (the `first` and `honest` jobs). Done when at least one test fails for each realistic mutation.
3. **Mark the equivalent mutants.** A surviving mutant that cannot change behaviour (for example `<` to `<=` where both branches return the same value at the boundary) gets the skip comment of the mutation tool and a one-line reason. Do not mark a mutant that a test could kill. Done when each surviving mutant is killed or marked with a reason.

## Stop

Stop when each realistic mutation is caught or marked as equivalent.

## Report

The output format of your role, when the input gives one, wins. Otherwise:

```
## Mutations
- <mutation> at path:line: caught by <test> | equivalent: <reason> | gap: <test added>
Skipped: none
```

End with the `Skipped:` list: each step you did not do, with the reason, or `Skipped: none`.
