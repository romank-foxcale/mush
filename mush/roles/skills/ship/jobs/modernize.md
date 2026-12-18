---
when: an old pull request or branch must land on a base that moved since it was written
input: the pull request or branch, its base
returns: one verdict (MODERNIZE, REWORK or CLOSE) with the evidence; for MODERNIZE, the rebased branch and the range-diff proof
---

## Goal

Decide if an old pull request still makes sense on the base of today, before anything is pushed. A pull request that applies with no conflict to code whose contract moved is more dangerous than one that conflicts. Age and the effort already spent are not evidence either way.

## Steps

1. Restate the pull request as three sentences: the problem it solves, the change it makes, and what must be true of the code for that change to be right. Record the head sha you see: the observed sha. Done when the three sentences and the observed sha are written.
2. Find what moved. Get the merge base, the base commits since then (`git log <merge-base>..origin/<base>`), and the base commits that touch the files of the pull request. Done when you have both lists.
3. Check the drift. Textual: base commits on the same files. Conceptual, which decides most cases: did the base rename a helper that the pull request calls, change a contract that its tests assume, fix the same bug, add the same feature another way, or decide against the direction (changelog, notes, plans)? Read the commit messages and the changelog of the moved range, not only the diff. Done when each question has an answer with its commit, or "no".
4. Give exactly one verdict. MODERNIZE: the three sentences still hold, and a rebase with at most mechanical fixes lands it. REWORK: the problem is real and open, but this diff is no longer the way to solve it; describe the new change in a few sentences. CLOSE: the problem is gone, the base solves it another way, or the direction was decided against; name the commit or pull request that replaced it. Done when one verdict is written with the evidence of steps 1 to 3.
5. For REWORK and CLOSE, nothing is pushed and nothing is closed: the person or the owner of the pull request decides. For MODERNIZE, continue only when the task allows the rebase. Done when the verdict is in the report, or the task allows the rebase.
6. Rebase on a new local branch made from the observed sha. When the head moved since step 1, stop and start again at step 1. When the range holds merge commits, stop: a rebase drops their changes, and range-diff cannot show it. Resolve each conflict by the intent of the pull request. Keep the commits of the author as they are; your fixes go into separate commits. Done when the rebase is complete and the tests of the touched files pass, or the run is in `Skipped:`.
7. Prove that nothing was lost: `git range-diff <merge-base>..<observed sha> origin/<base>..HEAD`. Give each changed hunk one line of explanation: a conflict resolution, a renamed symbol, a deliberate fix. Done when each changed hunk has its line. A hunk that you cannot explain is a lost intent: go back to step 6.
8. Push only when the task allows it and the branch is yours, or its owner allows it: `git push --force-with-lease=<branch>:<observed sha>`. A refused push means that the pull request moved: fetch and go back to step 2. Done when the branch is pushed, or the push command is in the report for the person.

## Stop

Stop after the verdict when it is REWORK or CLOSE, or when the task does not allow the rebase. For MODERNIZE, stop after step 8. Never close a pull request.

## Report

```
Verdict: MODERNIZE | REWORK | CLOSE
Claim: <the three sentences>
Drift: <commit>: <what moved>   (one line each, or none)
Range-diff: <hunk>: <explanation>   (MODERNIZE only)
Tests: <command>: <result>
Pushed: <push line> | not pushed: <reason>
Next: <the action, and who decides it>
```

Name the original author of the pull request in the report. End with the `Skipped:` list: each step you did not do, with the reason. Write `Skipped: none` when you did every step.
