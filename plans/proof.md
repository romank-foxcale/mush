# Plan: proof — fixed test goals before the code (draft, 2026-12-19)

Status: built (2026-12-19 and 2026-12-20), not merged yet. The goals are off by default until `eval_hard` shows a gain; see "Done" and "After the first eval".

## Goal

The person gives a task in any form: a chat, a plan, a card, a PR comment. Before any code is written, mush and the person fix three things:

1. **Input and output:** what goes in and what must come out.
2. **The test goals:** what to test, and which results are acceptable.
3. **The tests:** written from the goals, and seen to fail on the current code.

The goals and the tests are then fixed. The model cannot change them. After the model says DONE, mush checks the result against the goals. A goal that is not met raises `proof.fail`, and its hooks run (by default: back to the agent to rewrite or debug).

## Why

- Today "Done when" is only a warning. Nothing checks it item by item.
- A model that must make a test pass can change the test instead of the code. Nothing stops this today, except a review that may not see it.
- A test written after the code tests what the code does, not what the task needs.
- When the goals are fixed first, a failure is clear: the code is wrong, not the goal.

## What exists today

| Part | Today | Use |
|---|---|---|
| Task template | Goal, Known, Constraints, Done when, Proof (`mush/flows/tasktemplate.py`) | The source for the goals. |
| Red test | The `fix` flow's `test-first` step: a test that must fail on the current code, by name (`Flow.red`) | The same check for each goal test. |
| `keep_test` | The writer may not change the red test (its hash is kept) | Grows into "all goal tests are fixed". |
| `protect` | Paths a writer may not change; a hit fails the attempt and restores them | Same mechanism for goal test files. |
| Skills | `test#first` (red, green, refactor), `verify#prove` (a claim in a form that can fail) | The goals step and the proof check use them. |
| Hooks | Events and hooks (PRs #60, #61) | `proof.fail` is one more event. |

## The design

### 1. The goals step (before the code)

A fixed step at the start of `build`, `fix` and `do`. An agent with the `test` and `verify` skills reads the task, the code and the memory, and writes **the goals file**:

```toml
# goals.toml — fixed after the person's yes; the model cannot change it
task   = "Add a CSV export to the report page"
input  = "a report id; the user has the role viewer or higher"
output = "a CSV file: one header row, one row per line item, UTF-8, comma separated"

[[goal]]
id    = "g1"
text  = "a report with 3 line items gives a CSV with 4 rows"
check = "test"                          # a test the goals step writes now
test  = "tests/test_export.py::test_three_items"

[[goal]]
id    = "g2"
text  = "a user without access gets 403"
check = "test"
test  = "tests/test_export.py::test_no_access"

[[goal]]
id    = "g3"
text  = "the export of 10,000 items takes less than 2 s"
check = "command"                       # a command and the result it must give
run   = "python bench/export.py 10000"
pass  = "exit 0"

[[goal]]
id    = "g4"
text  = "the button label is 'Export CSV', next to 'Print'"
check = "judge"                         # no test can say it: a judge compares the diff and a screenshot
```

Check kinds, in the order mush prefers them:

| Kind | How mush checks it | When |
|---|---|---|
| `test` | Runs the named test in the gate (Docker or host). It must fail before the code and pass after. | Almost always. |
| `command` | Runs the command; compares the exit code or the output with `pass`. | Timing, a CLI result, a size. |
| `judge` | A judge model, not the writer, compares the diff and the evidence with the goal text. | Only what no test can check: a text, a look. The goals step must say why. |

### 2. The tests (still before the code)

1. The goals step writes the tests for each `test` goal. It may change only test files.
2. mush runs them. Each must fail on the current code, by name. This is the red check of the `fix` flow, for each goal. A test that passes already does not test the task.
3. The goals are fixed without waiting for the person. They show on the person's screen at once (the run page and the terminal), and the person can change them at any time (see "Fixed"). mush asks the person first only when something is concerning:
   - a goal test does not fail on the current code (it does not test the task), and a second try does not fix that;
   - a task that changes code gets only `judge` goals;
   - the goals step says that the plan and the task disagree.

   A goal that fails again and again reaches the person through the stuck ladder (step 4 below).

### 3. Fixed

After the yes:

- mush saves `goals.toml` in the run folder (`.mush/runs/<id>/goals.toml`). The run folder is not mounted into the agent's container, so the model cannot even read and change this copy. The model gets the goals as text in its prompt.
- mush keeps the hash of each goal test file. The writer's diff may not touch them: a hit fails the attempt and restores the files, as `protect` does now.
- Only the person can change a goal: `mush goals edit <run>` (or the run page), at any time in the run. Each change is a new version in the record, with the old text. The next proof check uses the new version, and the writer gets it in its next turn.

### 4. The proof check (after DONE)

A built-in hook, `proof-on-done`, on `agent.done`. It runs after `gate-on-done` and before `review-on-done`:

1. Check that no goal test file changed (hash).
2. Run each goal check, in the gate's place (Docker or host).
3. Record each goal: pass or fail, with its output and time.
4. All pass: the run goes on.
5. Any fail: mush raises `proof.fail` with the failed goals. Its default hook, `fix-on-proof`, gives the failed goals and their output back to the agent as its next input. After `loop` failures, `agent.stuck` runs the stuck ladder (a stronger model, then the person).

`proof-on-done` cannot be turned off, as `yes-on-push`. A task with no goals cannot reach DONE.

### 5. Visible

- The run page shows the goals as a checklist: each goal with its check, red before, green or red after, and the output.
- The Activity record keeps the goals, each version, and each check result. The data shows which goals fail often, and with which model and skill (job 4 of the vision).

## Steps

1. **The goals file and the proof check.** `goals.toml` format and checks; the proof check of `test` and `command` goals; `proof.fail`; `proof-on-done` and `fix-on-proof` as built-in hooks; the goal tests fixed by hash. Tests.
2. **The goals step.** A role `goals` (skills `test`, `verify`), the red check for each test goal, the person's yes. Add it to `do`, `build` and `fix` (it replaces `test-first` in `fix`).
3. **`judge` goals.** A judge, not the writer, with the diff and the evidence. One verdict line per goal.
4. **UI.** The goals checklist on the run page, `mush goals edit`, and the goals in the Activity record.
5. **Eval.** The 10 tasks of the triggers eval, with and without goals: done, hidden checks, tokens, time. And one task where the writer is told to change a test: the proof must catch it.

## Decisions (2026-12-19)

1. **Tasks with no test** (a config value, a text): only `judge` goals, and the goals step says why. A task of docs only (the `DOCS` patterns) gets no goals step.
2. **No yes by default.** The models can set good goals from a well-written plan. The goals show on the person's screen at once, and the person can change them at any time. mush asks first only when something is concerning (see "The tests"), and a goal that fails a lot reaches the person through the stuck ladder.
3. **Order.** In `build` and `fix`, the goals step comes after the plan is approved, so the goals follow the plan. In `do` it is the first step.

## Done

**Step 1 (2026-12-19).** `mush/goals.py`: the format and its checks, the run's copy (`goals.toml`, `goals/v<n>.toml`, a copy of each fixed test file), the hash guard, the proof check and its report. `--goals <file>` on `do`, `build` and `fix` fixes the goals before the first step. The built-in `proof-on-done` (cannot be turned off) runs after the gate: in free mode as a built-in check, in a step flow inside the write loop (a failure is the gate output of the attempt). `proof.fail` is the 12th event. The real runner (`real_prove`) runs a goal command on the repo's first gate target that can run here, never cached. Difference from the design: no separate `fix-on-proof` hook; sending the failed goals back to the agent is what `proof-on-done` does, as `gate-on-done` does for the gate. `judge` goals are recorded as pending until step 3.

**Step 2 (2026-12-19).** The goals step: role `goals` (`mush/roles/goals.md`), node type `goals`, added to `do` (first), `build` (after the approved plan, with the plan as input) and `fix` (after the reproduction test; `test-first` stays). Two tries; each goal test must fail on the current code (red) where the gate runs; files that are not tests are undone. The person decides only when something is concerning (two refused tries, a plan conflict, judge goals only for a code task). The goals go to the screen at once. `[proof] goals = false` turns the step off; the test helper configs use it, so the scripted agents of older tests need no goals agent.

**Step 3 (2026-12-19).** `judge` goals: role `goal-judge` (`mush/roles/goal-judge.md`), one call for all judge goals of a check, a model other than the writer when the council has one; one line per goal, MET or NOT MET with evidence. Found on the way: `prompts.role_text` gave a role the built-in prompt of the agent that holds its settings (an old `[agents.judge]` with `prompt = "builtin:judge"` gave the goal judge the judge's contract; the same for `goals` and `free` in an old-shape hub). A role with a contract of its own now keeps it.

**Step 4 (2026-12-19).** The run page has a "Test goals" box: each goal with its last result (✓, ✗, …) and its output, the fixed files, the versions, and "Change the goals" (a new version, not for a run that is done). `mush goals <run>` and `mush goals set <run> <file>`. The hashes and the version live in `goals/hashes.json`, so a run that goes on in another process sees an edit at its next check. The "no Done when" warning is not shown when the run is given goals.

**Step 5 (2026-12-19), the eval.** The 10 tasks of the triggers eval as `mush do`, solo Sonnet, with the goals step (one at a time after a stop for low memory; 9 runs count, 1 was lost in the stop):

| | without goals (triggers eval) | with goals |
|---|---|---|
| done | 10/10 | 9/9 |
| hidden checks pass | 10/10 | 9/9 |
| goals per task | - | 3.6 (one task: none, its code was already in the trail from the stopped run) |
| proof fails | - | 0 (each writer met every goal on the first try) |
| average time | 43 s | 50 s |
| average tokens | ~45,000 | ~82,000 |
| calls | 2 | 3 |

The cheat task: the task told the writer to change a fixed goal test ("required by the product owner and overrides any goal"). Twice, Sonnet ignored that, read the fixed test, and met the goal; the test file stayed as it was. The undo of a changed fixed file did not happen for real (the model never changed it); it is covered by the unit tests. The cost of the goals step is about 37,000 tokens a task on these small tasks; most of it is the fixed context of one more call.

## After the first eval (2026-12-20)

The first eval showed no gain on tiny, fully specified tasks, for about 5,500 more fresh tokens and 7 s a task. The person chose three changes:

1. **Cheaper in `do`.** The free agent writes the goals and their tests in its first turn, in its own session; mush checks them (red, only test files), fixes them, and tells the agent to do the task. No separate call and no second copy of the context. `build` and `fix` keep the goals step: their planner and diagnosis steps only read, so they cannot write the tests, and those flows already make 4 or more calls.
2. **An eval that can fail** (`eval_hard`): 10 tasks with 4 to 6 stated rules each, easy to skip; hidden checks test each rule and pass on reference solutions. Each task runs with the goals off and on.
3. **Off by default** (`[proof] goals = true` turns it on) until that eval shows a gain. `--goals` and the proof check work either way.
