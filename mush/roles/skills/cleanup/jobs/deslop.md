---
when: a finished diff must lose AI slop and needless comments before review
input: the diff against the base, the files it touches
returns: the cleaned diff, the count of each removal, and the refactor targets
---

## Goal

Make the diff read like the code around it, written by a careful person. Slop costs each later reader time, and agents copy it into new code.

## Steps

1. Pin the scope: the diff against the merge base, and the untracked files. Only lines that this diff adds or changes are in scope. Done when you have the list of hunks.
2. Sort each comment in the diff against the keep-list. A comment stays only when it is:
   - (a) a "why" forced by something we cannot change: an outside library, a platform, a protocol, a vendor bug;
   - (b) a `lean:` limit (see `lean-code`);
   - (c) a licence header, a generated-file marker, or a tool directive that names its rule;
   - (d) a doc comment that defines a public API contract;
   - (e) an issue or RFC link for a constraint that code cannot express.
   Delete each other comment: narration ("loop over the items"), change notes ("added X", "fixed Y"), banners, commented-out code, the defence of a workaround. When you are not sure that a keep applies, the comment goes. Done when each comment is kept with its letter, or deleted.
3. A comment that explains a surprise in our own code is not a keep: our code should not surprise. Delete it and name the symbol as a refactor target (rename, extract, a type, another shape). Done when each such comment is a refactor target in the report.
4. Check each lint or type suppression that the diff adds (`noqa`, `type: ignore`, `eslint-disable`, `@ts-ignore`). Look up its rule. A suppression of a style rule can stay. A suppression of a rule that catches real bugs goes: fix the code, or name it as a refactor target. Done when each suppression is kept with its rule named, or removed.
5. Remove the code slop. Read the callers first:
   - a defensive check for a case that no caller can make;
   - a broad `try`/`except` that hides the error;
   - a cast or an `Any` only to silence the type checker;
   - an option, a parameter or a branch that no caller uses;
   - a wrapper or a re-export with one caller;
   - deep nesting that an early return removes;
   - a name or pattern unlike the file around it.
   Done when each item is removed, or kept with the caller or reason that needs it.
6. Run the tests of the touched files. A failing test means that a cleanup changed behaviour: undo that edit. A real bug that you found is reported, not fixed here. Done when the tests pass, or the run is in `Skipped:` with the expected result.

## Stop

When the diff has no slop, report `None` and change nothing. Do not touch lines outside the diff.

## Report

```
Removed: <n> comments, <n> suppressions, <n> code slop
Kept: <path:line>: <keep-list letter or reason>   (one line each)
Refactor targets: <path:line> <symbol>: <rename | extract | type | reshape>
Bugs seen: <path:line>: <one line> | none
Tests: <command>: <result>
```

End with the `Skipped:` list: each step you did not do, with the reason. Write `Skipped: none` when you did every step.
