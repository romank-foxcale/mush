# Plan: master skills with jobs, the skill check, the skill map

Status: approved 2026-12-18. Part of `plans/agent-containers.md` (decision C6, "Method = skills"). This plan replaces §3 of `plans/builtin-set.md`. All decisions S1-S12 are approved.

## What mush is (the frame for every decision here)

mush is a harness to manage agents and to show what they do. Most settings live in `mush.toml` and are easy to change in the UI or in the file. mush shows each flow, each step and each output, and how the data is stored. It is not a chatbot and not a self-loop tool. So a skill must be easy to read, easy to see, and easy to change.

## Why

- **Many small skills do the same thing.** Six skills check claims against the code and then keep or pick: `judge-proposals`, `judge-diagnoses`, `judge-critiques`, `judge-risks`, `verify-findings` and the merge part of `security-review`. `debug` repeats `diagnose-bug`. `critique-plan` repeats part of `review-bar`. `reuse-check` is used by no flow or role.
- **A job is split over two places.** `[agents.reviewer] jobs = {break = "BREAK CHECK"}` (`mush/config.py:52`, `mush/flows/graph.py:39`) holds only a label. The method for that label is a section of `review-bar/SKILL.md`. Nothing checks that the label and the section match. Every review call loads every job.
- **"Agent" means two things.** The flow editor calls a node kind "Agent" (SPEC, node kinds). The person cannot tell the profile in `[agents.*]` from a step on a flow.
- **Some skills use a style that costs tokens and lowers quality.** `tdd` has an "Iron Law" and a rule in capitals. `debug` has fixed phases and "Stop. That is a rationalization." The Anthropic post "Unhobbling agent harnesses" measured these patterns: capital-letter boosters +11% cost, "double-check" rituals +23%, a reviewer on every step +89%. Its advice: give the goal, the reason and the done criteria, not a fixed script.
- **There is no check when a skill is added or changed.** `/skill-doctor` only reports usage and context cost. `/doctor prompt-audit` and `/claude-api prompt-audit` audit all prompts at once, not one skill. mush must build its own check.
- **A description does not show what a skill does.** The person needs to see the jobs, when each one is used, what goes in, what comes out, and which steps use it.

## Decisions

| # | Decision | Rejected alternative |
|---|---|---|
| S1 | **Master skill with jobs.** A skill is one folder for one area of work. `SKILL.md` holds what every job needs and one line per job: when to use it. Each job is one file, `jobs/<job>.md`. (approved 2026-12-18) | One skill per narrow use: 16 skills with repeated text that drift apart. |
| S2 | **One meaning of "job".** A job is a file in a skill folder, and nothing else. The `jobs` table on an agent and `graph.BUILTIN_JOBS` are removed. The jobs of an agent are the job files of its skills. A node picks jobs from them. (approved 2026-12-18) | Keep agent jobs as labels and call skill files "modes": two names for one thing. |
| S3 | **Names in the UI.** "Agent" is only the container in `[agents.*]` (the Agents page). A node on a flow is a "Step". A step card shows "uses agent: reviewer". The toml key `agent = "..."` on a node stays. (approved 2026-12-18) | "Agent node": the person mixes the profile with the step. |
| S4 | **A skill check on every add and change.** A script check, then an agent review, then the person decides (see "The skill check"). (approved 2026-12-18) | No check, or only Anthropic tools, which do not check one skill. |
| S5 | **Group by action:** `plan`, `debug`, `test`, `review`, `judge`, `skill`, plus `lean-code` with no jobs. `judge` is one skill, as the `judge` type in `plans/builtin-set.md` is one type with a "judges" setting. (approved 2026-12-18) | Group by topic, for example a judge job in `debug`: the same judge method is then written five times. |
| S6 | **A job reference is `skill#job`**, for example `review#break`, `project:review#break`, `global:my-skill#job`. A short `break` is valid when only one skill of the agent has that job. (approved 2026-12-18) | `review:break`: the `:` already means `project:` and `global:`. `review/break`: reads as a path. |
| S7 | **Remove the costly style in the same pass.** Each file is rewritten anyway. (approved 2026-12-18) | A second pass later: every file is rewritten twice. |
| S8 | **The built-in skills cover almost every user need, as well as the best public skill sets.** The references are gstack, pstack and mattpocock/skills. A need that one of them covers is reason enough for a job. Each job must be as good as the best reference skill for that need: not a copy, the same quality. The map of needs, gaps and the target set is `plans/skills-coverage.md`. (approved 2026-12-18; it replaces the first S8, "a new skill needs an observed failure") | Add a skill only after a failure: the user must write the common skills, and mush does not reach its goal. |
| S9 | **Every skip has a reason.** A step the engine skips, and a part of a job the agent does not do, are recorded with the reason and shown in the run (see "Skip reasons"). (approved 2026-12-18) | A skip with no reason: the person cannot tell a correct skip from a bug. |
| S10 | **One task template in 5 parts:** goal, known, constraints, done when, proof. It is used for the run task, the chat brief and a step's task (see "The task template"). (approved 2026-12-18) | Free text only: the done check and the proof are often missing. |
| S11 | **A blind test for a skill change.** The old and the new version run on the same saved inputs. A judge scores both under neutral labels, and the person reads both (see "The blind test"). (approved 2026-12-18) | `claude plugin eval` only: it works only for Claude Code and tests the choice of a skill, not the quality of the output. |
| S12 | **Every job has a logic graph.** A flow file next to the job holds the nodes and arrows; the UI draws it as a flowchart with short labels, decisions and loops, and the text stays in the job file. (approved 2026-12-18) | Draw the prose as boxes: a wall of text, not the logic. |

## The built-in set: 16 skills become 7

| Skill | Jobs | Made from |
|---|---|---|
| `lean-code` | none (every agent needs all of it) | lean-code |
| `plan` | `interview`, `steps`, `critique`, `risks` | plan-steps (interview and plan parts), critique-plan, pre-mortem |
| `debug` | `diagnose`, `trace`, `flaky`, `harden` | debug, diagnose-bug, debug/root-cause-tracing.md, debug/flaky-tests.md, debug/defense-in-depth.md |
| `test` | `first`, `honest`, `mocks`, `mutation` | tdd and its files honest-tests.md, mocks.md, mutation-check.md |
| `review` | `task`, `break`, `recheck`, `pr`, `security`, `reuse` | review-bar, security-review (review part), reuse-check |
| `judge` | `proposals`, `diagnoses`, `critiques`, `risks`, `findings`, `security` | judge-proposals, judge-diagnoses, judge-critiques, judge-risks, verify-findings, security-review (merge part) |
| `skill` | `from-source`, `check` | writing-skills-from-sources, new check job |

Rules that every job of a skill repeats today go into its `SKILL.md` once. Examples: "a claim needs `path:line` you opened in this run" goes to `review` and `judge`. "Report a problem only when the result would be wrong without a change" goes to `plan`, `review` and `judge`.

The new built-in agents (`plans/builtin-set.md` §2) use them like this:

| Agent | Skills |
|---|---|
| `planner` | lean-code, plan |
| `thinker` | lean-code, plan, debug |
| `judge` | lean-code, judge |
| `writer` | lean-code, test, debug |
| `reviewer` | review |
| `helper` | none |

## Phase 7: coverage and logic graphs (added 2026-12-18)

1. **Logic graph.** Each job has `jobs/<job>.flow.json` (a skill with no jobs: `SKILL.flow.json`): nodes with short labels (input, step, decision, end, fail) and arrows with labels. The Skills tab draws it as a flowchart, and a click on a node shows the step text and its "Done when". The skill check agent writes the file for a user skill (`skill#flow`), and the script check validates it. (S12, approved 2026-12-18)
2. **Coverage.** The built-in set grows from 7 skills and 31 jobs to 14 skills and 64 jobs (`plans/skills-coverage.md`, section C). The weaker jobs get better, and the new master skills are `design`, `verify`, `ship`, `docs`, `explain`, `cleanup` and `learn`. Every job gets a flow file and passes the skill check.

## The format

```
review/
  SKILL.md          name, description; the rules for every job; one line per job
  jobs/
    break.md        when, input, returns; goal, steps, stop, report
    task.md
    ...
  references/       optional: long material a job opens only when its line says so
```

`SKILL.md` front matter is the Agent Skills format: `name` and `description`. The description starts with "Use when", names one trigger per job, and adds "Skip when" when it helps. The body lists each job as one line: `- break: use when <trigger>. Returns <what>.`

A job file has its own front matter, read by the check and by the skill map:

```
---
when: the change is a diff and you look for how it breaks
input: diff, the code it touches
returns: findings, each with path:line and a fix; or none
---
```

The body of a job file has these parts, in this order:

1. **Goal:** one or two sentences, with the reason.
2. **Steps:** each step ends with "Done when …", a check that a reader can make.
3. **Stop:** when to stop, and what to return when there is nothing to do.
4. **Report:** the exact shape of the reply. It ends with the `Skipped:` list (see "Skip reasons").

There are no capital-letter boosters, no "double-check" step and no scripted inner thoughts. A rule that code can check goes into the type contract or into the skill check, not into prose.

## How a step uses a job

1. A step names jobs in toml, one for each council member, in the order of `model`. `""` means no job, as today (SPEC, node keys).

   ```toml
   { id = "review", agent = "reviewer", model = ["gpt", "grok"], jobs = ["review#break", "review#task"] }
   ```

2. Config validation resolves each reference against the skills of the agent and the step. An unknown skill or job is a config error that lists the valid jobs.
3. The prompt gets the skills as today (`mush/agents/skills.py`). A call that can read files gets a list. Every other call gets the `SKILL.md` bodies inline.
4. The picked job file is always inline under `## Your job`, for every kind of call. It is small, and an unattended run must not depend on the model opening the right file (C6).
5. A skill with no job picked gives only its `SKILL.md`. A call that can read files can open a job file by its line. An inline call cannot. So a step whose agent is TEXT or api and whose skill has jobs must name a job. Without one, validation shows a warning.
6. The engine labels `BREAK CHECK`, `TASK CHECK`, `PLAN CHECK` and `RECHECK` (`engine.py:871`, `engine.py:1196`, `engine.py:1219`, `nodes.py:181`) become `review#break`, `review#task`, `plan#critique` and `review#recheck`.

## The skill check

The check runs when a skill is added or saved in the UI, when `mush skills check <ref>` runs, and in `mush doctor` (part 1 only). The person sees the result before the skill is saved. The person can save it with warnings.

1. **Script (no model, free).**
   - Front matter: `name` and `description` exist, and `name` is the folder name.
   - Every `jobs/*.md` has a line in `SKILL.md`, and every line points to a file that exists.
   - Every job has `when`, `input` and `returns`.
   - Size: `SKILL.md` and each job stay under a line limit (120 lines for `SKILL.md`, 150 for a job; approved 2026-12-18).
   - Style: no capital-letter boosters (`MUST`, `IMPORTANT`, `CRITICAL`, `NEVER` in capitals) and no "Iron Law".
   - Overlap: two jobs whose `when` lines share most of their words get a warning.
2. **Agent review (one call, the `skill#check` job).** The criteria are these:
   - Can a reader pick the right job from the `when` lines alone?
   - Does a word have two meanings?
   - Does a step have no "Done when"?
   - Is there no stop condition?
   - Is the report not fixed?
   - Is a fixed script written where a goal would do?
   - Is a rule written in prose that code could check?

   It returns findings with a suggested change. It does not edit the skill.
3. **Blind test (on request).** Compare the new version with the saved one on real inputs (see "The blind test"). It costs model calls, so it runs only when the person starts it.

The check is a built-in system flow (`skill-check`: script, agent, approve), like `note` and `triage`. The person sees its steps and outputs like any other flow.

## Skip reasons

pstack keeps a skipped step in its todo list, marked "skip", with the reason. mush does the same at two levels.

1. **A step the engine skips.** Today a dead path is stored as `{}` with the status `skipped` (`engine.py:1466`). A solo skip is `{'skipped': True}` (`nodes.py:241`). Only the plan judge writes its reason, and only to the event log (`engine.py:895`). After the change, every skip stores `{"skipped": true, "reason": "..."}`. The reasons are these:
   - a dead path: "the if step '<id>' took '<branch>'";
   - a solo step: "solo: the flow runs with one model";
   - a judge with nothing to judge: "every critic agrees", "no critique", and so on;
   - a step the person skipped: "skipped by <name>".
2. **A part of a job the agent does not do.** The report of every job ends with a `Skipped:` list: each step of the job that the agent did not do, with the reason. An empty list is written as `Skipped: none`. The type handler keeps the list in the step output, and the run view shows it. The writer's "Partial work in the trail" list (commit 914a397) stays as it is.

## The task template

pstack asks for a task in 5 parts and keeps two things out. mush uses the same template in three places: the task of a run (`mush run`, the chat entry), the chat brief (C18), and the `task` of a step (C3).

```
Goal:         what is wrong, or what you want
Known:        what you already know (a failing job id, a file, a log line)
Constraints:  the real limits (reproduce first, do not change the API)
Done when:    a check that can pass or fail
Proof:        what the reply must show (commands and their output, counts before and after)
```

Two things stay out of the template: how to do it, and a guess at the cause. Both narrow the agent's search to the place you pointed at.

- The chat brief gets the two missing parts: today it has decisions, constraints, open questions and rejected ideas. It gets "Done when" and "Proof". The person approves them with the brief.
- A run task with no "Done when" gets a warning before the run starts. The run does not stop.
- In the flow editor, "Task templates" (C7) start with this template.
- A job file's "Done when" lines check the steps of one job. The template's "Done when" checks the whole task.

## The blind test

A skill change must make the output better, not only different. The test is on request: "Compare" in the skill editor, or `mush skills compare <ref>`.

1. **Inputs.** The person picks 1-5 saved steps from past runs that used the skill (`.mush/runs/<id>/`). Each one has the inputs and the job of that step. No new task is invented.
2. **Run.** Each input runs twice with the same model: once with the saved version of the skill (from git, `HEAD`) and once with the edited version. The prompt does not say that this is a test.
3. **Labels.** The two outputs get the labels A and B in random order. The judge never sees which one is new.
4. **Judge.** One judge call scores both outputs against a fixed rubric, the same for every skill:
   - Does the output meet the job's "returns"?
   - Is every claim backed by evidence?
   - Does it stop where it should?
   - Is it short?
   - Is the `Skipped:` list honest?
5. **Person.** The page shows both outputs side by side, the judge's scores, and then which one is new. The person decides to keep or revert the change. When the person disagrees with the judge, the rubric is the first suspect.
6. **Record.** The result is stored in `.mush/skill-tests/<skill>/<date>.json`: the inputs, the scores and the decision. It is added to the storage registry (C11).

## The skill map (the visual)

The Skills page shows each skill as a tree: skill → jobs. Each job shows `when`, `input`, `returns` and "used by" (the agents and the flow steps that pick it). The page builds the tree from the files and `mush.toml`. No model call is needed. The last check result is shown on the skill (ok, warnings, findings). A job used by no step and no agent is marked "unused".

## What changes

1. **Skills:** `mush/roles/skills/` is rewritten into the 7 folders above. The old folders are removed. The licence files (`LICENSE-superpowers`, `LICENSE-ponytail`, `LICENSE-grilling`) move with the text that came from them.
2. **Config** (`mush/config.py`, `mush/flows/graph.py`):
   - `jobs` is refused on `[agents.*]`, with a message that names the new place.
   - `BUILTIN_JOBS` is removed.
   - Step `jobs` take `skill#job` references.
   - An old skill name is refused with its new reference, for example `judge-risks` → `judge#risks`.
   - `BUILTIN_SKILLS` lists the new folders.
3. **Skills loader** (`mush/agents/skills.py`): parse `skill#job`, find the job file, put the job text inline under `## Your job`.
4. **Engine:** the four job labels become job references (see "How a step uses a job", item 6).
5. **Role files** (`mush/roles/*.md`): the skill lists in their front matter use the new names, until `plans/agent-containers.md` removes the role files.
6. **The skill check:**
   - the script in a new module `mush/skillcheck.py`;
   - the job `skill#check`;
   - the system flow `skill-check`;
   - `mush skills check`;
   - the part 1 checks in `mush doctor`.
7. **UI:** see "UI changes" below.
8. **SPEC:** the Skills section, node keys (`jobs`), agent keys (no `jobs`), and the "Step" name.

## UI changes

All places are in `mush/ui/static/index.html` unless named otherwise.

| # | Place | Today | After |
|---|---|---|---|
| U1 | Agents tab, agent window: the "Jobs" field (line 1014; `drawJobs` from line 2689; `forms.parse_jobs`) | The person types a job id and its text | Removed. In its place, a read-only list "Jobs from skills": each job of the agent's skills with its `when` line. A click opens the job on the Skills tab. |
| U2 | Flow editor, step panel, council members (lines 5583-5622) | The job select lists the agent's own jobs. The hint "This agent has no jobs. Add them on the Agents tab." | The select lists `skill#job` of the agent's skills plus the step's own skills, grouped by skill, and shows the `when` line of the chosen job. The hint becomes "The skills of this agent have no jobs. Add a skill with jobs on the Agents tab." |
| U3 | Flow editor, node names (`KIND_NAME` line 5393, palette item line 4828) | The kind is "Agent" | The kind is "Step". The card shows "uses agent: <name>". The palette group of agents stays "Agents": dragging one makes a step that uses it. |
| U4 | Skills tab, skill detail (`skills.skill_info`, `skillfiles.check`) | A flat file list, and a check for broken links and orphan files | A tree: `SKILL.md` → jobs. Each job shows `when`, `input`, `returns` and "used by" (agents and steps). The check result has the part 1 script results, and a "Run agent review" button for part 2. |
| U5 | Skills tab, skill editor (save, and the adapt flow in `mush/ui/adapt.py`) | Save writes the file | Save runs the part 1 check first and shows the result. The person saves with warnings or fixes them. "New job" makes `jobs/<name>.md` from the job template and adds its line to `SKILL.md`. |
| U6 | Skills tab, list (`renderSkills` line 3079) | A row per skill | A row per skill with its job count and the check state (ok, warnings, findings). A skill or job that no agent or step uses is marked "unused". |
| U7 | Run view (the outputs of a step) | The prompt shows `## Your job` with a label | The prompt shows the job reference and the job text. A click opens the job on the Skills tab. |
| U8 | Run view, skipped steps and job reports | A skipped step is grey, with no reason | A skipped step shows its reason on the card. A step output shows its `Skipped:` list above the report. |
| U9 | Run task, chat brief, step task | Free text | The 5 fields of the task template. "Done when" shows a warning when it is empty. |
| U10 | Skills tab, skill editor | Save, check | "Compare": pick saved steps, run the blind test, and show A and B side by side with the scores. Then keep or revert. |

## Phases

1. **Format and loader.**
   - `skill#job` references, the job front matter and the `## Your job` inline.
   - Validation of `jobs`, and agent `jobs` refused.
   - Tests: resolution, errors, inline text.
2. **Rewrite the built-in skills** into the 7 folders, without the costly style. Each new skill passes the part 1 check. Tests: the built-in flows validate and a dry run builds the same prompt sections.
3. **The skill check:** the script, the `skill#check` job, the system flow, the CLI and doctor.
4. **Skip reasons and the task template:** S9 and S10 in the engine, the types, the brief and the job report format. U8 and U9.
5. **The blind test:** `mush skills compare`, the judge rubric, the record and U10.
6. **UI:** U1-U7. U1 and U2 must ship with phase 1, because phase 1 refuses agent `jobs` and the old Jobs field would then write a config that fails.

## Out of scope

- A blind test for every skill in CI: cost. It stays on request.
- `claude plugin eval`: it works only for Claude Code. The blind test covers output quality for every agent.
- A pstack-style router, where the model picks a playbook at run time: in mush the playbook is the flow, and the person sees and picks it.

## Sources

- `plans/agent-containers.md` (C1-C6), `plans/builtin-set.md` (§2, §3).
- claude.dev/blog/unhobbling-agent-harnesses: costly patterns, prompt-audit.
- Claude Code docs: `/skill-doctor`, `claude plugin eval`. A skill keeps `SKILL.md` short and names each extra file and when to read it.
- github.com/garrytan/gstack: `review/specialists/`, `write-skill` (the level table and the edit ladder).
- "pstack Full Guide" video (youtube.com/watch?v=UXcMa3fOHXk): skip with a reason (2:19), the 5-part prompt (2:44), the blind test (17:06).
- github.com/cursor/plugins `pstack`: a router `SKILL.md` with `playbooks/<job>.md`, and "Skip when" in descriptions.
- github.com/mattpocock/skills: `SCOPE.md` (a change needs an observed failure), `writing-for-agents` (the description as a pointer, one trigger per branch, "Done when" on every step).
