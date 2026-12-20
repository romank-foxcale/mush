# Plan: mush core — tasks, memory, context, calibration and the dashboard (draft, 2026-12-20)

Status: built 2026-12-20 (steps 0 to 8), not merged. See "Done" under each step. It replaces two open items of `plans/vision.md`: job 1 (knowledge, "memory") and job 5 (the dashboard). It builds on the proof work (PR #62).

## Goal

mush makes the work clear and reliable, with fewer talks between the person and the model than plain Claude Code or Codex. For that, mush:

1. Keeps all memory: debts, rules, decisions, lessons, the person's words, company knowledge and task logs.
2. Gives each step the memory it needs, before the work starts.
3. Runs fixed flows on events (built: PRs #60, #61).
4. Makes each part of mush easy to see, change, add and remove.
5. Calibrates itself: it uses the lessons and the task logs to improve skills, prompts, flows, hooks and memory.

## The words (the person's dictionary, 2026-12-20)

These words replace the old ones in `SPEC.md` § Concepts and `plans/vision.md` (step 0).

| Word | Means | Old word in mush |
|---|---|---|
| **Model** | An LLM, for example Sonnet 5.5 or GPT-6.2 Sol | Model (same) |
| **Flow** | A sequence of steps | Flow (a graph; same) |
| **Step** | One unit of a flow: an agent, a gate, a QA check, an approve | Node |
| **Agent** | A model + its skills and tools + the context it works on | Agent (was a preset container; removed in PR #62) |
| **Context** | The task + the acceptance criteria (test goals) + the memory it needs + what it must know about sources, repos, limits and decisions | Spread over the task template, goals, recall and areas |
| **Memory** | Debts, company rules, decisions, lessons, the dictionary, task logs | `memory/`, napkin, `.mush/runs` |
| **Calibration** | The job that makes mush better from lessons and task logs | Not built (parts: memory lint, skill check) |
| **Task** | One piece of work the person gives, with an id. It can have many runs. | Not built: only runs have ids |
| **Issue** | A problem that was found and is not decided yet: a bug, a repeated gate fail, a review finding. Its id comes from the task that found it. | Not built |
| **Debt** | A gap that we decided to fix later. Its id comes from the task that found it. | A note with `kind: debt`, no task link |

**Ids.** A task is `T042`. A debt is `T042-D1`. An issue is `T042-I1`. No `.` in any id.

**Issue or debt.** An issue is a problem found. A debt is a decision to fix later. The person (or the calibration review) decides each issue: fix it now (a task), make it a debt (the debt keeps `from_issue: T042-I1`) or drop it. So the debt list holds only what we agreed to carry.

## What exists and what is missing

| # | Function | Exists | Missing |
|---|---|---|---|
| 1a | Company knowledge (Notion, GitHub, Slack) | Sources, Connect steps, routines | The routines themselves. **The person builds them later.** This plan only fixes the format they write. |
| 1b | Debts | `kind: debt` notes per area | Task ids. Debt ids from the task. Debts found during work are not saved on their own. |
| 1c | Lessons | Napkin: review findings, retries, `mush learn` (merged PR comments) | Gate-fail patterns, PR summaries linked to the task, misunderstandings, task drift, model limits |
| 1d | Dictionary | `memory/dictionary.md`, `## Terms` in prompts, search expansion | Collection: mush does not propose new words on its own |
| 1e | Task logs | Run records: calls, tokens, seconds, model records per job class | One log per task, across its runs. Person interactions, latency per step, records per skill and per hook. |
| 2 | Memory to the right step | Rules of the areas always; BM25 recall within a budget | Open debts are not sure to reach the planner. No related tasks. One recall for every step type. The person cannot see what a step knew. |
| 3 | Triggers | Built | Own timer; `memory.change` only for lessons |
| 4 | Easy maintenance | UI tabs for flows, skills, hooks, memory, models | Tasks and debts pages. "Where used" and "how it performs" for each part. |
| — | Calibration | Memory lint, skill check, model records | The calibration flow, its proposals and the record of their effect |
| — | Dashboard | Activity, Usage | One home page that keeps the person up to date |

## Design

### A. Tasks: the index for everything

A task is the unit the person thinks in. Runs, debts, lessons, logs and PRs hang on it.

- **Id:** `T<n>` per workspace (per hub for N repos), for example `T042`. Short, easy to say, and sorts by time.
- **Shared or local (decided 2026-12-20):** `[tasks] share = false` by default. Local tasks are in `.mush/tasks/` (git-ignored). With `share = true` they are in `memory/tasks/` and are committed. The Tasks page in the UI has a switch for it; a switch moves the files once. Debts and issues are memory facts and stay in `memory/` in both modes.
- **File:** `T042.md`, one file per task:

  ```
  ---
  id: T042
  title: Add the export button to the report page
  status: open | done | dropped
  area: fe
  repos: [web]
  from: [chat, card:<link>, plan:plans/active/2026-12-20-export.md]
  runs: [20261220-1004-do-1a2b, 20261220-1300-pr-3c4d]
  prs: [web#118]
  debts: [T042-D1]
  related: [T031]
  ---
  One paragraph: what was done, and what was decided.
  ```

- **No conversations.** The file keeps a summary and links, never the chat or message text (repo rule).
- **How a run gets its task:** `mush do|build|fix|plan|pr --task T042`. Without `--task`, mush searches the open tasks (BM25 on titles and summaries). A good match: mush uses it and says so. No match: mush makes a new task. The person can move a run to another task in the UI.
- **Index:** `index.md` in the task folder, generated: one line per task, open tasks first.
- **Status:** `done` when `mush pr` opens its PR, or the person closes it. A PR means the task is done: what is left becomes debts of the task (decided 2026-12-20). The summary is written at that time by a cheap model, after the person's yes (as for facts).

### B. Debts with ids from the task

- **Id:** `T<task>-D<n>`, for example `T042-D1` = the first debt found in task 42. The id alone tells where it came from.
- **File:** a note with `kind: debt`, as now, plus `id`, `from_task`, `files` (globs), `fix_when` (the condition to fix it) and `status: open | fixed | dropped`, `fixed_by: T050`.
- **In, on its own:** an agent reply section `## Debt` (as `## Lesson` now) raises `memory.change`; the built-in `yes-on-memory` asks the person. Also: a review finding that the judge marks "real, out of scope" becomes a proposed debt. `mush debt add "<text>" [--task T042]` adds one by hand.
- **Out:** see D. An open debt in the areas or files of a new task always reaches the planner and the writer.
- **Closed:** a task that fixes a debt says `fixes: [T042-D1]` in its plan; the proof check (or the review) confirms it, and mush sets `fixed_by`.

### B2. Issues

- **Id:** `T<task>-I<n>`, for example `T042-I1`.
- **File:** a note with `kind: issue`, `id`, `from_task`, `files`, `source` (gate, review, bug after push, drift) and `status: open | fixed | debt | dropped`.
- **In, on its own (no question):** mush records each issue it finds in code (see C, the lesson sources), and a review finding that the judge confirms but the run did not fix. An issue is a record of a fact, so it needs no yes to be saved.
- **Out:** open issues in the files of a new task reach the planner, as debts do.
- **Decided:** in the UI, in chat or in calibration (E): fix now, make a debt, or drop.

### C. Lessons, the dictionary and task logs

**Lessons.** Each lesson gets `from: T042` and a `source` type. New sources, each in code (no model) where it can be:

| Source | How mush finds it |
|---|---|
| Gate fails | The same failing check in 2 or more runs (by the first error line) |
| PR comments | `mush learn` on our PRs and, by a routine, on other people's PRs; a summary per PR linked to the task |
| Bugs after push | A `fix` task whose files were changed by a task done in the last 14 days |
| Misunderstanding | An `ASK` answer or a person's correction that changed the plan |
| Task drift | The goal judge says NOT MET, or the diff touches files no goal or plan names |
| Model limits | Model records: a model that fails a job class 3 or more times |

**Dictionary.** mush proposes a row when: the person corrects a word, an `ASK` answer explains a word, or a word with no row comes back in 3 or more tasks. Proposals go to the person in one batch (in calibration, see E). mush still never rewrites the person's text.

**Task logs.** `.mush/tasks/T042.jsonl`, local (git-ignored). One line per run, summed per task: tokens (fresh, cached, out), time and latency per step, model per step, skills used, hooks run and their result, gate and proof fails, review findings, PR comments after push, `ASK` count and the person's approvals. Inputs and outputs stay in the packed run records (`state.json.xz`); the log keeps their hashes. The **person interactions per task** number is the main proof that mush helps.

### D. The context pack: the right memory to the right step

mush code (not the agent) builds one context pack per step, before the step starts.

| Part | Planner | Goals step | Writer | Reviewer |
|---|---|---|---|---|
| Task (5 parts) and goals | yes | yes | yes | yes |
| Rules of the areas | yes | yes | yes | yes |
| Open debts and issues in the areas or files | **always** | yes | **always** | yes |
| Decisions | search | — | search | search |
| Related tasks (summary + PR) | top 3 | — | top 3 | — |
| Lessons | search | search | search | search |
| Company facts (from routines) | search | — | — | search |
| Dictionary terms | matched | matched | matched | matched |
| Repos, sources, limits | yes | — | yes | — |

- The table is the default. `[context.<step type>]` in `mush.toml` changes it, and the UI shows it.
- "Always" items are outside the token budget. All others share the budget, best first.
- **Before the plan:** a built-in hook `context-on-start` on `task.start` builds the pack and shows "Known before the start: 2 open debts, 1 decision, 3 related tasks". The planner must answer each open debt and issue in its plan: fix now, or leave with a reason. A code check (no model) fails the plan when it does not name each one. `[context] debt_check = true` by default; the UI can turn it off (decided 2026-12-20).
- **Visible:** each pack is saved as `context/<step>.md` in the run folder. The run view shows "What this step knew".
- **Free mode:** the one agent gets the planner pack in its first turn and the writer pack items that are new.
- **Measured:** the memory eval gets questions of type "a debt from task A must reach task C". Done when the planner pack finds each such debt.

### E. Calibration

Calibration is a routine flow, `calibrate`. The person starts it in the UI (a Run button on the Calibration page), in chat (the chat agent runs `mush calibrate`, as the `AGENTS.md` guide tells it), or by a timer. It never changes mush on its own: every change needs the person's yes (decided 2026-12-20).

1. **Detect (code, no model).** It reads the task logs and the memory since the last calibration and finds:
   - a gate or proof fail that repeats,
   - a model with a high fail rate for a job class,
   - a skill that is never used, or used and then failed,
   - a hook that never fires, or always passes,
   - an open debt older than 30 days, and open issues that wait for a decision,
   - a task with many `ASK`s or person corrections,
   - proposed lessons and dictionary rows that wait.
2. **Propose (model).** For each finding, one proposal: one change to one part (a skill, a prompt, a flow, a hook `match`, a context profile, the memory budget, the model ranking, a fact). Each proposal has its evidence (task ids, counts) and the number it should improve.
3. **Approve.** The person says yes or no per proposal, in the UI or in chat (`mush calibrate yes <id>` / `no <id>`; the chat agent shows each proposal and asks). A yes writes the change as a diff in the hub. A change to a built-in part of mush becomes a text for a mush PR, never a direct edit.
4. **Check the effect.** `memory/calibration.md` keeps each change, its number before, and its number after the next 10 tasks. A change that made the number worse is shown for undo.

The memory lint and the skill check become parts of step 1. Their commands stay.

### F. The dashboard and easy maintenance

The dashboard is the new home tab of `mush ui`. Activity stays.

| Box | Shows |
|---|---|
| Needs you | Runs that wait, proposals (facts, debts, lessons, words, calibration) that wait for a yes |
| Tasks | Open tasks: runs, PR, goals passed, debts, tokens and time |
| Debts and issues | Open debts by age and area; open issues that wait for a decision; ids link to their task |
| Health | Per week: person interactions per task, first-try gate pass, proof fails, review findings per PR, tokens per task |
| Calibration | The last changes and their effect |
| Limits | The Usage numbers (exists) |

Maintenance: every part (task, debt, fact, word, skill, flow, step, hook, context profile) gets the same page shape: a list, a detail, edit, retire or delete, "where used", and "how it performs" from the task logs. New pages: Tasks (with the shared/local switch), Debts and issues, Calibration. Existing pages get the two new parts.

## Steps

Each step ends with tests of what it built, and a short check on a copy of a real hub.

0. **Words.** Write the dictionary above into `plans/vision.md` and `SPEC.md` § Concepts. In the UI, "node" becomes "step". Done when: no user-facing text says "node".

   Done 2026-12-20. `plans/vision.md` has the words and job 8 (calibration); `SPEC.md` § Concepts has Agent, Flow, Step, Context, Task, Debt, Issue and Calibration. The UI says "step" in 40 strings. Kept on purpose: the `nodes` key in `mush.toml`, and CLI and check messages that name that key.
1. **Tasks (A).** Ids, files, index, `[tasks] share` and its UI switch, `--task`, the match, the UI list. `mush tasks migrate` makes tasks from the existing runs (group by trail and PR). Done when: each run of a hub copy has a task.

   Done 2026-12-20. `mush/tasks.py`, `mush tasks`, `--task` on the flow verbs, the run's `task_id`, the PR of a trail joins its task, the Tasks page (`mush/ui/tasks_api.py`, menu Work). Tests: `tests/test_tasks.py`. Not checked yet: `mush tasks migrate` on a hub copy (step 3 checks it with the logs). A task is done when `mush pr` opens its PR (decided 2026-12-20): a PR means the task is done. Each part the agents left (`## Left for later`, with `why` and `fix when`) becomes a debt of the task; a part with no reason stops the push.
2. **Debts and issues (B, B2).** Debt and issue ids, `## Debt`, `mush debt`, `mush issue`, issue to debt, `fixes:`, the review "out of scope" path. Migrate old debt notes to `T000-D<n>` (task 0 = before tasks). Done when: a test run that reports a debt makes `T<n>-D1` after a yes.

   Done 2026-12-20. `mush/debts.py`, `mush debt`, `mush issue`, the `## Issue`, `## Debt` and `## Fixes` reply sections (free and write roles), a finding accepted in `mush pr` becomes a debt, `mush debt migrate`. Debts and issues are notes (`kind: issue` is new). Tests: `tests/test_debts.py`, one in `tests/test_free.py`. Open debts reach the prompts by area now; by file in step 4.
3. **Task logs (C).** The log, its numbers, records per skill and per hook. Done when: the numbers for a hub copy match its run records.

   Done 2026-12-20. `mush/tasklog.py`: `.mush/task-logs/<task>.jsonl`, one line per ended run (a resumed run replaces its line), `mush tasks log <id>`, the totals on the Tasks page. Each answer of the person is counted (`person`, `person_asks` in the run). Skills per step come from the run snapshot. Checked on a copy of hub B: 16 runs became 16 tasks; the log sums equal the run records (66 calls, 607,102 output tokens); `mush debt migrate` moved its 1 debt note to `T000-D1`. Fixed on the way: a re-save for a label keeps the run's end time; Japanese titles match by character pairs.
4. **Context pack (D).** Profiles, `context-on-start`, the debt check of the plan, "What this step knew", the eval questions. Done when: the eval finds every debt question, and the tokens per prompt do not grow more than 20% over the current recall.

   Done 2026-12-20. `mush/context.py`: profiles per role, `[context]`, open debts and issues (areas and parents, files, words), related tasks, the start line ("Known before the start"), the built-in hook `debts-on-done` (one switch: `[hooks.debts-on-done] off = true`, instead of a `debt_check` key), the plan check in `mush plan`, the packs in `context/` and "What each step knew" on the Tasks page. It is a start line, not a `context-on-start` hook. Measured on a copy of hub B: +9% tokens over the recall (limit 20%); its old debt `T000-D1` reaches the one task of its area. Fixed on the way: reviews of one PR are one task; related tasks ignore common words. Tests: `tests/test_context_pack.py`, one in `tests/test_free.py`. Not measured: the memory eval with debt questions (the hub eval sets are local; add them in each hub).
5. **Lessons and words (C).** The new lesson sources and the dictionary proposals. Each source records an issue or proposes a lesson. `memory.change` for facts, debts and words too. Done when: each source makes a proposal in a test.

   Done 2026-12-20. `mush/detect.py`: detectors in code (no model) over the task logs and the memory: gate (a repeated failure, by its first failing line), bug after push, asks (3 or more answers in a task), drift (goals not met, files outside the areas), model (3 or more failed calls of a step), words (a word in 3 or more task titles that the dictionary and the memory do not know; a word an agent asked about), skills, hooks, old debts and waiting issues. At the end of a run, the gate and bug-after-push detectors save an issue on their own (once each). The others are findings for calibration (step 7): lessons and dictionary rows are proposed there, in one batch. The task log now keeps the gate failure lines, the changed files, the questions, the files outside the areas and the goals not met. Not done: `memory.change` for facts of the note flow (its Approve step is already the person's yes). Tests: `tests/test_detect.py`.
6. **Dashboard (F).** The home tab with the boxes, and the Tasks and Debts pages. Done when: it shows a hub copy, checked in a browser.

   Done 2026-12-20. The Home page (`mush/ui/dashboard_api.py`, the first menu item): Needs you, Open tasks, Debts and issues with their actions, Health per week, Calibration, How each part performs (skills, hooks, models). Checked in a browser (headless Edge) on a copy of hub B: Home, Tasks and Calibration render with its data. The click paths are covered by API tests, not clicked. Not built: "where used" and "how it performs" on each old page; the Home page shows how each part performs in one place instead.
7. **Calibration (E).** Detectors, the flow, the approve and apply path, the effect record, the Calibration page. Done when: on a hub copy it finds at least one real issue, and an approved change is applied and recorded.

   Done 2026-12-20. `mush/calibrate.py`, the system flow `calibrate` (role `calibrate`), `mush calibrate` (`list`, `findings`, `yes`, `no`, `undo`, `--script`), the Calibration page, the rows in the chat guide. State is local in `.mush/calibration/` (not `memory/calibration.md`: tasks are local by default). On a copy of hub B: 4 findings (the model gpt failed 8 of 47 review calls; the word "agent" is in 5 task titles; 2 project skills unused); one real model call gave proposals in the right format; a yes added a dictionary row and was recorded. Fixed on the way: repo and area names are not unknown words; only the workspace's own skills are checked for use; run times with a zone.
8. **Company knowledge format (1a).** Only the contract the person's routines write to: `kind: company` facts with `source` (link), `since` and `area`, and no message bodies. Done when: a test routine output is saved and reaches the planner pack.

   Done 2026-12-20. `mush/company.py`: `kind: company` facts in `memory/company/` with `source` and `since`, a size limit, supersede on change; the memory search finds them. Tests: `tests/test_company.py`. No CLI verb: the person's routines call `company.save`.

Order: 1 and 2 first, because everything else uses task ids. The dashboard (6) comes before calibration (7), so the person sees the numbers before mush acts on them.

## Not in this plan

- The Notion, GitHub and Slack routines themselves (the person builds them).
- Vectors and embeddings. Add them only if the eval in step 4 shows misses.
- An own timer for routines. `mush poll` with Task Scheduler or cron stays.
- Auto-apply of calibration changes.

## Decisions (2026-12-20)

1. **Tasks are local by default.** `[tasks] share` and a switch in the UI make them shared for a project that needs it.
2. **Ids:** tasks `T042`, debts `T042-D1`, issues `T042-I1`. No `.` in an id. Issues are kept apart from debts (see B2).
3. **The debt check of the plan** is on by default and can be turned off in the config and the UI.
4. **Calibration** always needs the person's yes per change. It runs from the UI or from chat.
