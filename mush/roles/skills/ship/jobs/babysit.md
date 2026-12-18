---
when: an open pull request must reach merge-ready (no conflict, threads answered, checks green)
input: the pull request number, its branch, the review record
returns: merge-ready with the evidence, or the blocker that waits on a person
---

## Goal

Bring an open pull request to the state where the person only has to merge it. Merge-ready, not merged: the merge is the decision of the person, and it cannot be undone without a revert.

## Steps

1. Read the state once: the head sha, the base, the merge state, the unresolved review threads and the checks. With `gh`: `gh pr view <n> --json headRefOid,baseRefName,mergeable,mergeStateStatus,reviewDecision,statusCheckRollup`, and the review threads. Done when you have each of them for one head sha.
2. Conflicts first. When the pull request conflicts with its base, do not resolve it unless the task allows a rebase: a resolution changes the code that was reviewed. Report each conflicting file and the branch that needs the rebase. Also name the callers that the base added for code that the pull request moves or deletes (`git log <merge-base>..origin/<base> -- <files>`). Done when there is no conflict, or the report names each conflicting file.
3. Review threads next. Read each unresolved comment as a claim and check it against the code. Then pick one: fix (a real defect in this diff), disprove (cite the `path:line` that shows the claim is false), or ask (billing, data, auth, security, or a design choice: these go to the person). Commit the fixes as one wave and push before you answer, so each answer cites its commit. Post the answers only when the task allows posting. Done when each thread has a fix with its commit, a disproof, or an ask in the report.
4. Checks last. For each red check, read its log to the first error. A failure that the diff causes is a bug: fix it at its cause (`debug#diagnose`). A failure in code that the diff does not touch, which passes on the base, may be a flake: it earns one rerun. Red again means a bug: use `debug#flaky` and do not rerun again. Done when each check is green, or each red check has its cause.
5. Grade the review freshness: compare the reviewed commit with the head now. CURRENT: the review covered this head, or only docs changed since. RECENT: 1-3 commits since, at most 5 files, and no commit message with fix, refactor or rewrite. STALE: more than that, or the reviewed commit is gone (a rebase). STALE needs a new review before merge-ready. RECENT is a warning. Done when the review has one grade with its commit count.
6. Compare the pull request text with the commits now. A feature that the text does not name, or a claim that a later commit undid, is a warning. Edit the text only when the task allows it. Done when each commit is covered by the text or listed as a warning.
7. After a push, go back to step 1: the new head can bring new checks and conflicts. Done when one full pass finds no blocker, or two passes in a row end with the same blockers.

## Stop

Stop at merge-ready. Never merge, also when all is green and the task says "ship". Stop when a blocker waits on a person: a conflict, an ask thread, a STALE review, a check you cannot fix in this diff, or an approval. A wait for approval is a stop, not a reason to change code.

## Report

```
PR: #<n> at <head sha>
State: merge-ready | blocked
Conflicts: none | <file>, ... (rebase <branch>)
Threads: <n> fixed (<sha>), <n> disproved, <n> ask: <one line each>
Checks: green | <check>: <cause>
Review: CURRENT | RECENT (<n> commits) | STALE (<reason>)
Text: accurate | <warning>
Next: <the one action for the person>
```

End with the `Skipped:` list: each step you did not do, with the reason. Write `Skipped: none` when you did every step.
