---
when: the structure of code must change and its behaviour must not
input: the code or module to reshape, the reason, its tests and its callers
returns: the reshaped code, the pin it held, the proof of the same behaviour and the change in reader load
---

## Goal

Make code easier to read and to change, with the same behaviour. A refactor that changes behaviour is a bug hidden in a large diff. A refactor that does not lower the reader load is churn.

## Steps

1. Pin the behaviour first. Trace the code and its callers to learn its contract. Find the tests that cover it. Where coverage is missing, write a characterisation test, a snapshot of outputs, or a harness that records the outputs for a set of inputs. A type check or a lint is not a pin. Done when the pin passes on the code now, and fails when you break the behaviour on purpose (then undo the break).
2. Name the target shape: the module layout, the types and the call graph as you would build them today. The new shape removes branches, invalid states or layers; it does not add indirection. When there are two good shapes and the choice is large, show both to the person. Done when the target shape is written in a few lines and says what it removes.
3. Subtract first: delete dead code, collapse wrappers with one caller, drop checks that repeat, remove orphan references (see `lean-code`). Put this in its own commit. Done when the subtraction commit passes the pin.
4. Move in small steps, and keep the pin green after each one. For an API change, migrate every caller and delete the old API in the same wave: no shim, no old and new path side by side, no alias. When outside users depend on the old API, stop and report it. Search for each renamed name: a rename misses strings, config, docs and dynamic lookups. Done when the old name has no hit and the pin passes.
5. Prove the same behaviour on the real surface: the pin, the full tests of the module, and for a large reshape an old-against-new diff of outputs or a replay of a recorded baseline. "It compiles" is not proof. Done when the proof shows no difference, or each difference is a bug that you report and split out.
6. Measure the reader load: the lines, files, branches and concepts that a reader must hold to make the next change. When it did not drop, undo the reshape. Done when the change is stated in numbers, and the reshape is kept or undone.
7. Order the commits: the subtraction, then the reshape, then any cleanup after it. Each commit passes the tests. Done when the history has that order.

## Stop

When the reshape shows a missing feature or a real bug, split it out: ship the structure change first, against the pin. When no pin is possible, stop and report what would pin the behaviour.

## Report

```
Shape: <before> -> <after>   (a small tree or a diff of the call graph)
Pin: <test or harness> (seen to fail on a broken copy)
Proof: <command>: <result>
Reader load: lines -<a> +<b>, files <n> -> <m>, branches <n> -> <m>
Callers migrated: <n>; old API deleted: yes | no (<reason>)
Kept | undone: <what, why>
Split out: <bug or feature> | none
```

End with the `Skipped:` list: each step you did not do, with the reason. Write `Skipped: none` when you did every step.
