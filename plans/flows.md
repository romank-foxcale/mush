# Plan: the new built-in flows (decided 2026-12-20)

Status: decided 2026-12-20; step 1 (the eval) running. It builds on `plans/core.md` (PR #63, merged).

## Goal

Replace the built-in flows with a set that follows the best evidence for each trigger and covers every use case of the skills. Keep the vision rule: the model decides the work; mush runs only the fixed checks that must not be skipped (`plans/vision.md`).

## What the evidence says

[E] = a study or a number. [C] = a convention of a vendor or a tool.

| # | Finding | Source |
|---|---|---|
| 1 | A council of planners or writers does not pay. Majority vote explains most of the gain of debate, and debate does not beat self-consistency at equal cost. [E] | Choi et al. 2025; Huang et al., ICLR 2024 |
| 2 | One writer. Parallel writers conflict; coding has few parallel parts. [C, E] | superpowers; Anthropic multi-agent post |
| 3 | Self-correction without outside feedback makes results worse (75.8 to 38.1 in one test). Tests and lint are the best feedback. [E] | Huang et al.; Anthropic Agent SDK post |
| 4 | A reproduction test is the cheapest large gain for bugs: 77 to 96 of 300 solved in one study. [E] | Agentless |
| 5 | Repair rounds give little after round 1 or 2. A fresh sample, or a stronger model writing the feedback, helps more. [E] | Olausson et al., ICLR 2024; EXCODER |
| 6 | Passing tests are not proof: 29.6% of plausible patches act differently from the human fix. Verification failures cause 23.5% of multi-agent failures. [E] | Wang et al.; MAST |
| 7 | A reviewer asked to find problems always finds something. Review in a fresh context, against the task, with no style findings. [C] | Claude Code best practices |
| 8 | Many review specialists raise false blockers (0.63 per PR). One plain review plus one reviewer of another model is as good, at less cost. [E] | gstack |
| 9 | The verify step (reproduce or trace each finding) gives review precision. People reject 56% of unverified bot comments. [E] | Anthropic Code Review; OpenAI; CodeRabbit study |
| 10 | Plan only when the work is large or unclear. Without a planner, the agent under-scopes large work. [C, E] | Codex and Claude Code docs; Anthropic harness 2026 |
| 11 | Stuck: the same action with an error 3 times, 3 messages with no progress, an A/B ping-pong 6 times. [E] | OpenHands stuck detector |
| 12 | A lesson becomes a rule after the same correction twice; a rule that keeps being missed becomes a hook or a check. [C] | Codex, Claude Code, pstack `correct` |

Our own numbers agree: `do` finished 10/10 small tasks like `build`, with about half the tokens (`plans/triggers.md`). Test goals cost about 37k tokens a task and gave no gain on small tasks (`plans/proof.md`).

## The new set

### Work flows (the person starts them)

| Flow | When | Steps | Changes from today |
|---|---|---|---|
| **do** (the default) | any task | one agent session does the task; it plans in the session when the task is large; it ends with DONE or PUSH | stays; becomes what `mush` suggests first |
| **fix** | a bug | reproduce (a failing test, or stop and ask) → root cause → fix → the test goes green and the gate passes | one investigator by default, not a council (finding 1); `--council` keeps the old shape |
| **plan** | large or unclear work, before code | interview (at most 3 rounds) → one planner → one plan review with a fixed rubric (scope, data flow, tests, open debts), no loop → your yes → the plan splits into tasks (`plan#tickets`), each a `T` id | no assess council by default (finding 1); new: tickets become tasks |
| **build** | large or risky work that needs fixed steps | the approved plan → one writer (a model other than the planner) → the DONE checks below | the draft and critique steps go: `plan` does them; build starts from a plan |
| **review** (another person's PR) | `mush review <pr>` | 2 or 3 finders with different focuses (bugs, security, the PR's own task) → verify each finding (run it or trace it in the code) → the judge merges, ranks and caps them → drafts only, never posted, never an approval | finders get different focuses, not the same job (finding 8); a new verify step (finding 9) |

### Fixed checks (events start them; the model cannot skip them)

| Event | Built-in hook | Steps |
|---|---|---|
| `task.start` | **intake** (new) | classify the task: trivial, clear, or unclear. Unclear: ask the person (at most 3 questions, each with a recommended answer). No "Done when": write one from the task and show it. Build the context pack ("Known before the start"). Large and unclear: suggest `mush plan` |
| `agent.done` | debts-on-done, gate-on-done, proof-on-done (stay) | as today |
| `agent.done` | **review-on-done** (changed) | one fresh reviewer against the task and its "Done when", no style findings. Large or risky diffs (group C): a second reviewer of another model family. Each finding is verified before it goes back (finding 9). Lowest severity never blocks |
| `gate.fail`, `agent.stuck` | **repair ladder** (one ladder for every flow) | 2 tries on the same model → 2 tries on a stronger model, in a fresh context with the first brief (finding 5) → after 2 failures with the same cause, the agent writes the premise and tests it → the person, with the evidence |
| (in every run) | **stuck detector** (new thresholds) | the same failing action 3 times, 3 turns with no change, or an A/B ping-pong 6 times (finding 11) raises `agent.stuck` |
| `before.push` | yes-on-push (stays) + **ship-check** (new) | the gate result is still for the current tree (else run it again), a secret scan, the diff stays inside the task, the PR body from the evidence (`ship#pr`): what changed, how it was proven, what did not run, the parts left (debts) |
| `memory.change` | yes-on-memory (stays) | as today |
| `run.end` | **lessons-on-end** (new) | a correction seen twice becomes a proposed rule; a rule seen broken twice becomes a proposed check (finding 12). Proposals go to calibration |

### Routines and system flows

| Flow | Change |
|---|---|
| learn (PR comments) | also other people's PRs, by a routine; each comment linked to its task |
| calibrate | adds "reviewer precision": the share of review findings that led to a change (finding 9) |
| babysit (new routine, `ship#babysit`) | drive an open PR to merge-ready: conflicts, then threads, then CI; a flaky job earns one rebuild; never merges |
| triage, digest, note, memory-lint, skill-check | stay |

## Steps

Each step ends with tests of what it built. The flows change only after step 1 has a baseline.

1. **The eval first.** A hard set of 12 tasks from real hub history: 4 features, 4 bugs, 2 PR reviews (with known real findings), 2 unclear tasks. Hidden checks for each. Run the current flows: done rate, hidden checks passed, tokens, time, the person's answers. Done when: the baseline numbers are in this plan.

   Baseline 2026-12-21 (old flows, `mush eval flows`, the sets are in each hub's `.mush/eval/flows/`). The set is 9 tasks: di F1, B3, R1, U1 (repo ai) and pv F3, F4, B4, R2, U2. The di backend and processor tasks (F2, B1, B2) were dropped: the person never pushes to those repos.

   | Flow | Done | Hidden tests pass | Avg time | Avg tokens | Asked in unclear tasks |
   |---|---|---|---|---|---|
   | do (7 tasks) | 7/7 | 1/7 (F3) | 490 s | 1.09M | U1 yes, U2 no |
   | build (7 tasks) | 6/7 | 1/7 (F3) | 711 s | 2.76M | U1 no, U2 no |
   | review (R1, R2) | 2/2 | caught 2/3 and 2/3 | 319 s | 1.37M | - |

   What it shows: `build` costs 2.5 times the tokens of `do` and passes no more tests. Most fails miss a spec detail (F4 column widths, U2 never asked for the table). Found on the way: the gate copy left out files whose Windows path is longer than 260 characters (fixed, `mush/gates/source.py`).
2. **intake and the stuck detector.** Done when: the eval's unclear tasks ask before code, and no task loops more than the limits.
   Built 2026-12-20 (measured in step 8): `intake` is a built-in hook on `task.start` (it can be turned off). The free agent's first turn gets the intake text: ask only what the repo and the memory cannot answer, at most 3 numbered questions with a recommended answer each, `mush plan` for large unclear work; a task with no "Done when" must get one (`## Done when`), which mush records and adds to the task. An ASK with more than 3 questions goes back to the agent, not to the person. The person now gets the whole question (the list under the `ASK:` line was lost before; the baseline F1 run showed it). The stuck detector adds the A/B ping-pong (the trail switches between two states for 6 turns); the limits are constants (`NO_PROGRESS`, `PING_PONG`, `ASK_MAX`). Found on the way: one reviewer (group NC) never sees the task; step 4 changes that.
3. **The repair ladder** for every flow (2 + 2 + premise + person). Done when: the eval shows the same or better done rate with fewer tokens on failing gates.
   Built 2026-12-20 (measured in step 8): one ladder for the step flows and free mode. `loop` is now the tries per rung (2 in the built-in flows): `loop` tries on the same model, `loop` on a stronger model (free mode: a new session with the full brief and a handoff, not the failed chain), one premise check (the agent writes `## Premise` and tests it), then the person. Before: 3 tries with a stronger model only on the last (step flows), up to 3 x 3 in free mode.
4. **review-on-done and review (PR)** with focuses, the verify step and the cap. Done when: on the 2 PR tasks the real findings are kept and false findings drop.
   Built 2026-12-20 (measured in step 8): `risk()` decides the group from the diff with every signal of "Who decides that a change is risky" and saves it in the run (`risk`: group and why); `--group` is the only way down. Every change: one reviewer with the `task` job (it sees the task and its "Done when"); a risky change also gets `break` from the other model family (`other_family()`, the limit rules apply). The judge verifies the findings of a single reviewer too. A PR review runs `break` and `pr` as separate fresh calls, council or not, and `security` only when risky; the judge keeps at most 7. Also fixed: a gate whose temporary copy cannot be deleted on Windows no longer fails (`ignore_cleanup_errors`; seen in the baseline).
5. **fix, plan and build** in their new shape (single by default, `--council` keeps the old one; plan tickets become tasks).
   Built 2026-12-20: councils are off unless `[flows.<flow>] council = true` or `--council`. `plan`: interview (3 rounds) -> one planner -> one plan review (the critic, rubric: scope, data flow, tests, open debts; its problems are added to the plan) -> the person -> each ticket of `## Tickets` becomes a task (`from: plan:<file>#<n>`; a question ticket stays in the plan). `build --task T043` of such a task builds from the plan and its ticket with no draft call; the critique step is gone from `build`. `fix` keeps its shape; without a council it is one investigator and no judge.
6. **ship-check and babysit.**
7. **lessons-on-end and calibration's reviewer precision.**
8. **The eval again**, and the UI and config changes below. Done when: no task that passed in step 1 fails, and tokens per task are lower. Else the step that made it worse is undone.

   Result 2026-12-21 (the same 9 tasks, label `new`; hidden tests pass / avg time / avg tokens):

   | Flow | Baseline | New flows |
   |---|---|---|
   | do (7 tasks) | 1/7, 490 s, 1.09M | 1/7, 639 s, 1.57M (without U1: 0.97M) |
   | build (7 tasks) | 1/7, 711 s, 2.76M | 2/7 (F4 now passes), 378 s, 1.24M |
   | review R1, R2 | caught 2/3 and 2/3, 1.37M | caught 3/3 and 2/3, 0.45M |

   No task that passed before fails now. Tokens are lower everywhere but `do` on U1: it asked 3 times (the intake works there) and then got stuck, because a Claude writer had no tool to delete a file. Found and fixed: a Claude writer now has `Bash` in its container (the container is the limit, as for Codex); Claude could not read the mounted skills (`--add-dir /mush/skills`); the intake did not ask in U2, where the task is itself a question (the agent recorded the open fact as a debt instead): the intake text now names that case. U1 and U2 run again with these fixes.

   Recheck 2026-12-21 (`do`, the gaps work):
   - **U2 passes** (275 s, 0.72M, 1 question). It asked; 2 of its 3 earlier hidden fails checked two UI details the eval answer never gave (now in the hub answer). The third (a lookup in a plain object hit its prototype) was a normal review miss.
   - **U1 could not read the gate's files** (`gates/ai/requirements.lock`): a writer now gets a "Gate" section with each check, and the hub gate folder of each `hub:` image read-only at `/mush/gate/<repo>` (small text files only; reviewers get none). U1 then read them and ended done.
   - **U1 still failed: the person's answer was lost.** The Codex turn that got the answer failed (`codex exec resume` has no `--color`), and the stronger model started a new session without it, then asked again and guessed. Fixed: no `--color` on resume, and each answer stays in the run and goes into every new session ("The person's answers").
   - **Two more free-mode bugs, found by the U1 reruns.** An ASK with 3 numbered questions and a bulleted recommendation counted as 7, so mush told the agent to ask less and it guessed: only top-level items count now. A Codex resume failed with `no rollout found`: codex 0.163 keeps a thread in its SQLite files, and mush kept only `sessions/`, and only from the second call. The whole codex home (never `auth.json`) is now kept from the first call; two real codex calls in the agent container confirm it.
   - **U1 at the end:** done, 1 question, 966 s, 1.98M; 28 of 38 hidden tests pass. The 10 left check names the eval answer never gave (a `from_env` method, the environment variable names).

### The UI and config changes (step 8, decided 2026-12-20)

1. **Flows and hooks in one tab.** The Hooks tab goes. The Flows tab has 3 groups: Work (do, fix, plan, build, review; the person starts them), Checks (intake, review-on-done, the repair ladder, ship-check and the other built-in checks; events start them), Routines (the person or a timer). Each flow shows "Runs when:" at its top; a command hook shows as a one-step flow.
2. **Where a step runs, as the node color.** No "Docker" badge: light blue = Docker, white = the person's machine or mush itself, light yellow = waits for the person, blue and white split = Docker + Host. The tooltip keeps the details. "No gate" stays as a small red mark.
3. **No Models tab.** The Accounts tab shows the model pool of each login: each model with an on/off switch and its record (calls, failures). The Usage tab keeps the limits. No fallback or escalation editing; `[rank]` stays for experts, not in the UI.
   Changed 2026-12-23: Accounts and Usage are one tab, Models (accounts with their limits and models, then the order per job by drag). The old model editor does not come back.
4. **Models hold only what mush cannot know:** the login (`cli`), the model name and `base_url`. mush makes every fallback and escalation (`mush/pick.py`). `mush migrate` removes the hand-written `fallback` and `escalate` and the `-max` copies, with a backup and the diff first.
5. **Risk, visible and set in the UI.** The Team tab sets the `risky` paths of each area and `[review] second = "always"`. The run view shows the group (NC or C) and why, for example "a test was removed".
6. **Small cuts.** "What is a repo here?" goes from the Sources tab (Repos and gates are part of it). The built-in checks show their limits (the repair ladder 2 + 2, the stuck limits) read-only.

The eval results stay in each hub (`.mush/eval/flows/results/`), with no page.

## Not in this plan

- New skills: the skills of `plans/skills.md` cover the jobs.
- Posting review comments to GitHub: drafts only, as today.
- Auto-merge.

## Decisions (2026-12-20)

1. **`do` is the default.** `mush` suggests `do` first; `build` is for large or risky work that has an approved plan.
2. **No councils by default.** `fix`, `plan` and `review` use one agent per role, as the evidence says (finding 1). `--council` keeps the old shape.
3. **A second reviewer of the other model family for risky changes.** Claude writes, so Codex reviews, and the other way. mush picks the reviewer, never the writer. With only one family logged in: a fresh session of the same model.
4. **The eval set comes from real di and pv history**, and it stays in each hub (`.mush/eval/flows/`), never in this repo.

### Who decides that a change is risky

Code decides, from the real diff after the work. A model can make a change riskier, never less risky. Only the person lowers it (`--group`).

The signals, each in code:
- size: more than 25 files or 800 changed lines (as today);
- risky words in paths (auth, secret, migration, payment, deploy, ...) and CI or compose files (as today);
- a test removed or weakened, or a changed gate, CI or lint file (`scan.weakened`);
- files outside the task's areas;
- a file that an open debt or issue names;
- the person's own `risky` globs per area in `mush.toml`, and `[review] second = "always"`.

The gap today: in `build`, the planner's `PLAN: GROUP NC` can skip the critique step before code exists. The new `build` starts from the approved plan, and the group is set only from the diff.

