---
when: a session continues earlier work from a checkpoint, a run trail or a pushed branch, and must not redo or undo it
input: the checkpoint or the run trail, the current git state, the plan, the open PRs
returns: the drift since the checkpoint, the decisions and reversals that bind, the inherited claims checked, the resume point and the first action
---

## Goal

Pick up where the earlier work stopped. The earlier trail is the authority on what was done and decided: redoing it wastes the work, and dropping its reversals brings back a mistake it already found. Its claims about state are not proof, though: the world may have moved, so each one is checked before work starts.

## Steps

1. **Find the trail.** Find the latest checkpoint for this branch or task, or the run trail and its last steps. Read the latest part first, then back to the decision points. Done when you name the trail you resume from, or say there is none.
2. **Check the drift.** Compare the HEAD commit and the branch in the checkpoint with the current ones. List the commits that landed since, a branch that differs, and files that changed outside the trail. When HEAD moved or diverged, every open item needs a check in step 5. Done when the drift is listed, or it is "none".
3. **Apply the decisions and reversals.** Take the active decisions as binding and the reversals as limits: do not propose a dropped approach again. Done when each decision and reversal is listed in the report.
4. **Diff done against pending.** Compare what landed (commits, merged PRs, passed gates) with the plan and the open promises. Name the resume point: the first item not done. Do not re-run a finished step or reproduce a bug that is already fixed. Done when each plan item is done or pending, and the resume point is one item.
5. **Check the inherited claims.** For each open item marked `(assumed)` or `(read)`, and for each item when HEAD moved, check its state on the real artifact without changing anything: the file, the test result, the PR state. A passing self-report in the trail is not proof. When you cannot check, mark the claim "not checked". Done when each such claim is confirmed, wrong, or "not checked".
6. **Give the first action.** Name the first action from the resume point. When the task says to continue, start it; otherwise stop at the report. Done when the first action is one concrete step.

## Stop

Stop at the report unless the task says to continue. When no trail exists, say so in one line and use `explain#catchup` to rebuild the state. When a claim is wrong, report it before any work: the plan may need to change.

## Report

```
**Resuming:** <title> from <checkpoint path or run id> (saved <date>)
**Drift:** <commits since, branch change, or none>
### Binding
- Decision: <decision>
- Do not repeat: <dropped approach> (<reason>)
### Claims checked
- <claim>: <confirmed | wrong: what is true | not checked>
### Done vs pending
- Done: <items>
- Resume point: <item>
**First action:** <one step>
```

End with the `Skipped:` list: each step you did not do, with the reason, or `Skipped: none`.
