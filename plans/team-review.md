# Plan: team build with a review loop and the napkin

Status: built in one PR. Design in `SPEC.md` § Build: plan, write, review, and § The napkin.

## Why

A council review of a draft PR found more problems than the build that wrote the code. The build had no review step after the gate: the writer's own tests decided, and one writer's reading of the task was never checked by a fresh agent.

## Decisions

| # | Decision | Rejected alternative |
|---|---|---|
| T1 | One planner (`[roles] planner`) writes the plan; critics check it, one job each; the judge merges. The writer is never the planner. | Several proposals and a pick (kept for overrides: the `propose` step still exists). |
| T2 | The review loop is part of `build`: fresh reviewers, one job each (break, task, plan; gap pass for L), only the inputs each job needs. | Each agent twice, with and without the writer's context: more calls, errors that go together, little new coverage. The writer's context goes to the reviewers as a handoff note instead. |
| T3 | Parallel to find, cascade to verify: the judge checks findings; the finder proposes the fix, the other reviewers check it; the writer applies; the gate; a recheck of the fix diff only. Up to 3 rounds. | A pure cascade: the second reviewer anchors on the first. |
| T4 | Senior bar: only break, task, data, leak and rule findings with a real impact block; nits never block; LGTM is a normal result. Also in the PR review roles. | "Find whatever you can". |
| T5 | Size S/M/L from the planner (`--size` wins); a risky or large diff raises the review to L. | A separate cheap-model size call: one more call for what the planner already knows. |
| T6 | Savings: no judge when every reviewer says LGTM or every critic agrees; one shared context pack first in every reviewer prompt (cache); one fix call per agent; later rounds see the fix diff only; `mush stats` per job. | — |
| T7 | The napkin, `notes/napkin.md` in the workspace (the hub repos, not the mush repo), filled on its own from confirmed findings, fixed gate failures and accepted human comments (`mush learn`); a lesson seen twice is suggested as a `mush note` rule. | Asking the person for each lesson; a local-only file. |

## Done

- Roles: `draft`, `critique`, `plan-judge`, `check`, `check-judge`, `fix-propose`, `fix-check`; `write` has a handoff note and a lesson; `review` and `review-judge` have the senior bar and nits; `learn` returns lessons.
- Engine: steps `draft` and `loop`; `critique` and `plan-judge` in `ask` and `judge`; the writer is never the planner; each call records its job.
- `mush napkin`, `[napkin] max_lines`, `[roles] critique`, `build --size`, `mush stats` per job.
- Tests: `tests/test_team_build.py`; the older engine tests run the earlier build steps as a workspace override.

## Not done yet

- Not run with real agents. The first real runs should check the cost per job in `mush stats`.
- The fix flow has no review loop yet.
- `mush pr` decisions do not add napkin lessons; human comments reach the napkin through `mush learn`.
- The context pack has the diff and the changed files, not their callers.
- `tests/e2e/run.py` (manual, real agents) was not run. It still sets only `propose`, so it runs the new build with the default planner (the judge); its escape check now allows `notes/napkin.md`.
