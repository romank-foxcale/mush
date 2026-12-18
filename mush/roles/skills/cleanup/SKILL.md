---
name: cleanup
description: Use when a finished diff must lose AI slop and needless comments before review, when the structure of code must change and its behaviour must not, or when CI jobs, hooks, rules, flags or docs have grown and some may be cut. Skip when you write new code (use lean-code) or look for code that new functions duplicate (use review#reuse).
---

# Cleanup

Cleanup changes how code and process read, never what they do. Each cut makes the next change cheaper for every reader, human or agent.

## Rules for every job

- The rules for lean code are in the `lean-code` skill: the ladder, the comment rules, the `lean:` marker and the "Never cut" list. Apply them to the code that exists. This skill does not repeat them.
- Keep the behaviour. A bug or a missing feature that you find on the way is a separate change: report it, do not mix it in.
- Delete before you add. A cleanup that adds lines in sum needs its reason in the report.
- "Unused" needs proof. Search for each caller, also in strings, config, tests, docs and dynamic lookups (getattr, registries, reflection). Only code you opened in this run is evidence.
- Each cut keeps its way back: the commit to revert, or `git restore --source=<sha> -- <paths>`.
- Stay in the scope that the task names: the diff, the module or the area. A finding outside it goes to the report, not into the change.
- When you cannot run commands, say what the tests must show, and list the run in `Skipped:`. The gate checks later.

## Jobs

The input names your job under `## Your job`, with its text. Do that job first and fully.

- deslop: use when a finished diff must lose AI slop and needless comments before review. Returns the cleaned diff, the count of each removal, and the refactor targets.
- refactor: use when the structure of code must change and its behaviour must not. Returns the reshaped code, the pin it held, the proof of the same behaviour and the change in reader load.
- cuts: use when CI jobs, hooks, rules, flags, config or docs have grown and some may be cut. Returns a ranked list of candidates, each with a verdict and its way back.

Methods adapted from cursor/plugins (cursor-team-kit deslop; pstack no-comments, comment-sicko, refactoring, principle-migrate-callers-then-delete-legacy-apis) and garrytan/gstack (complexity-killer), MIT License.
