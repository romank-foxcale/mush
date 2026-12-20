# What mush is (the person's picture, 2026-12-19)

Every plan checks itself against this page. When a plan and this page disagree, change one of them on purpose.

## The problem

AI writes code much faster than people can follow. A team that merged 3 pull requests a week can now get 300. Most tasks also need knowledge from many places: several repos, meetings, memos and documents. Code that does not use that knowledge does not do what the work needs.

## The idea

The model decides how to do the work. Claude, Codex or any other model picks its steps, its tools, its sub-agents and its skills. mush does not script it.

mush does the rest:

1. It gives the model what it needs: the right knowledge, skills and repos at each step.
2. It runs fixed checks that the model cannot skip or change.
3. It keeps the model in a safe place (Docker).
4. It records everything, so that a person can see, understand and improve it.

## The words (2026-12-20)

| Word | Means |
|---|---|
| **Model** | An LLM, for example Sonnet 5.5 or GPT-6.2 Sol. |
| **Flow** | A sequence of steps. |
| **Step** | One unit of a flow: an agent, a gate, a QA check, an approve. (The file key is still `nodes`.) |
| **Agent** | A model + its skills and tools + the context it works on. |
| **Context** | The task + the acceptance criteria (test goals) + the memory it needs + what it must know about sources, repos, limits and decisions. |
| **Memory** | Debts, issues, company rules, decisions, lessons, the dictionary and task logs. |
| **Task** | One piece of work the person gives: `T042`. It can have many runs. |
| **Debt** | A gap that we decided to fix later: `T042-D1`, from the task that found it. |
| **Issue** | A problem that was found and is not decided yet: `T042-I1`. |
| **Calibration** | The job that makes mush better. It uses the lessons and the task logs to change skills, prompts, flows, hooks and memory, after the person's yes. |

## The jobs

| # | Job | What it means |
|---|---|---|
| 1 | **Knowledge and context manager** | Knows at which step which knowledge is needed, where to find it and how to give it. Gives the planning skills when the model plans and the coding skills when it writes code. Extracts knowledge from meetings, memos and documents into the memory. |
| 2 | **Triggers** | Fixed flows that events start: a gate fail, DONE, a push. They always run in the order we set. The model cannot decide them or change them. |
| 3 | **Proof** | Before any code, mush and the person fix the input, the output and the test goals. The goals are in a file that the model cannot change. A result that does not meet the goals raises a trigger (rewrite, debug). |
| 4 | **Record** | Every run, flow, step and trigger, with tokens, time, memory, failures and PR review results. The data shows which skill, trigger or model does not work well, so we can calibrate. |
| 5 | **Visibility** | The person can easily see how flows run, which skills and models are used, what is inside the skills, and what tasks, documents and words are saved. A dashboard keeps the person up to date. |
| 6 | **Reliability and safety** | Knows where to look and what to look for, and which repos a task needs. Agents run in Docker. |
| 7 | **Models, limits and cost** | Picks the best model for each job within the subscription limits. The person does not juggle subscriptions. |
| 8 | **Calibration** | Finds what does not work (gate fails, PR comments, bugs after push, misunderstandings, task drift, model limits) and proposes one change per problem. The person says yes or no. |

The measure of success: fewer talks between the person and the model per task than with plain Claude Code or Codex, with the same or better results.

## Principles

- **Do not restrict the model more than needed.** Fix only what must never be skipped: the test goals, the checks, the person's yes, the record.
- **Fixed is fixed.** A trigger flow, a test goal and a check are code or files that the model cannot change.
- **Everything is visible.** If a person cannot see it, mush did not do it.
- **Calibrate from data.** Change a skill, a trigger or a model choice because the record shows a problem, not by feel.

## Status (2026-12-20)

Jobs 1, 4, 5 and 8 are built by `plans/core.md` (2026-12-20): tasks, debts and issues, task logs, the context pack, the detectors, calibration and the Home page. The routines that bring in company knowledge are still to build.

| Job | Status | Where |
|---|---|---|
| 1 Knowledge | Memory, recall and areas exist. Knowledge from meetings and documents and skills per phase are not built. Later: routines. | PR #56, `plans/memory.md` |
| 2 Triggers | Built. Gaps: no own timer; `memory.change` is raised only for lessons; a Slack post was not tested for real. | PRs #60, #61 |
| 3 Proof | Not built. "Done when" is only a warning. | `plans/proof.md` |
| 4 Record | Runs, steps, tokens, time and model records exist. Records per skill and per hook, and PR review results, are not linked. | Activity, Usage |
| 5 Visibility | Tabs exist. The dashboard is not built. Later, with job 1. | `mush ui` |
| 6 Reliability | Areas, hubs, Docker, protect paths exist. | SPEC |
| 7 Models | Built. | PR #59, `plans/models.md` |
