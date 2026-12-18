---
when: a change claims a behaviour and needs proof by someone other than its writer
input: the claim (task, PR text or the writer's report), the change, how to run the app
returns: one verdict line (VERIFIED, NOT VERIFIED or INCONCLUSIVE), the claim in a form that can fail, the baseline and treatment evidence, the tree and patch id it covers
---

## Goal

Prove or disprove one claim with evidence that can be repeated. A writer's report says what they meant to build; only a run of the old and the new state on the surface a user touches shows what the change does.

## Steps

1. **Restate the claim so it can fail.** Write the condition, what you will observe, and the threshold: "with an empty config, `mush run` exits 2 and prints `no flow`", not "config errors are handled". Write which result would make it `NOT VERIFIED`. A claim that no result can refute ("the code is cleaner") cannot be verified: ask for a claim that can fail. Done when the claim is one sentence with an observable and a threshold.
2. **Choose the smallest real surface that can disprove it.** Use the surface that the claim is about: a CLI run for a CLI claim, an HTTP request for an API, the browser for a UI, the stored value for a write, timings for a speed claim (the `number` job). A unit test proves pure logic only; it does not prove a UI or an end-to-end claim. Done when the surface and the exact command or action are written down.
3. **Capture the baseline.** Run the command on the old state: the merge base, the parent commit, or the broken reproduction. Use a separate worktree, so the change stays out of the baseline. When no baseline can exist (a new feature), say so, and plan a negative control instead: an input where the behaviour must not happen. Done when the baseline artifact is saved, or the report says why there is none and names the control.
4. **Capture the treatment.** Run the same command on the changed tree, with the same data, warm-up and environment. Capture the action and the resulting state, also the side effects: files written, rows stored, messages sent, exit codes. Done when the treatment artifact is saved next to the baseline.
5. **Compare the raw artifacts.** Compare outputs, exit codes, stored values, screenshots or response bodies, not a summary of them. Look for confounds: a different environment, a cached result, errors that the output hides, work that did not run. Done when each difference is explained, and each confound is ruled out or named.
6. **Give one verdict.**
   - `VERIFIED`: baseline and treatment differ in the claimed direction, past the threshold, with no confound left.
   - `NOT VERIFIED`: the behaviour did not change, moved the wrong way, or missed the threshold.
   - `INCONCLUSIVE`: no valid baseline or control, a noisy signal, a failed measurement, the wrong surface, or an environment difference.

   Record the commit and the `git patch-id` of the change, so that a later rebase can keep the verdict only when the patch is the same. Done when the report has exactly one verdict and the patch id.

## Stop

Stop at the verdict. When you cannot run commands, stop after step 2: give the commands for steps 3 and 4, the output that each verdict needs, and `INCONCLUSIVE: not run`. Do not fix what you find; report it.

## Report

The output format of your role, when the input gives one, wins. Otherwise:

```
VERIFIED | NOT VERIFIED | INCONCLUSIVE
Claim: <the claim, in a form that can fail>
Surface: <command or action>
Evidence:
- <artifact>: baseline=<...>, treatment=<...>, delta=<...>, threshold=<...>
Confounds: <ruled out: ...> | <open: ...>
Covers: <commit>, patch-id <id>
Skipped: none
```

End with the `Skipped:` list: each step you did not do, with the reason (for example: "3: a new command, no baseline; the control is an empty input"), or `Skipped: none`.
