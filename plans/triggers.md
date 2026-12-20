# Plan: triggers, a free mode and routines (draft, 2026-12-18)

Status: built (PR #60, merged 2026-12-19). Hooks replaced the Start-node `on` and `match`: `plans/hooks-ui.md` (PR #61).

## Goal

The agent does the work freely, as in gstack or pstack: it picks its tools, skills and next steps. mush keeps only the checks that must not be skipped. Each such check is a small flow that an event starts. mush code starts it, not the agent. Routine work that only the person starts (for example a daily report) is a flow too.

## What mush is (the person's picture, 2026-12-18)

The models (Claude, GPT and others) decide the work: the steps, the skills, the sub-agents. mush does not script them. mush has 6 jobs:

1. **Context and memory manager.** Each agent gets the right context: the right repos, the right facts, lessons and terms (the memory work, PR #56).
2. **Triggers.** Small flows that mush starts at fixed events, for the checks that must not be skipped (this plan).
3. **Activity record.** A full log of each run in the Activity tab: what happened, which trigger ran and why, why something failed. The person uses it to adjust and calibrate.
4. **Skills help.** Easy creation, checks and comparison of skills (exists: `mush skills check`, `mush skills compare`).
5. **Routines.** Routine work that only the person or a timer starts, with fixed rules: where to look, what to write, where to post.
6. **Models, limits and cost.** mush picks the best model for each job, knows the limits of each subscription and when they reset, and moves work between subscriptions. The person does not choose. (Own plan: `plans/models.md`, not written yet.)

## Why

- A full flow scripts every step. That is slow to change, and the agent can do most steps well without a script.
- An instruction in a prompt ("run the gate after the code") is advice. The agent can forget it or skip it.
- Some things must happen every time: the gate before "done", a second view, the person's yes before a push or a post, a record of the run. A flow is for these things only.

The test for each step: put it in a flow only if skipping it costs a lot and the model can skip it.

## What exists today

| Part | Today | Change |
|---|---|---|
| Start node | `on = "manual"`, `"trello"` or `"github"`; `trello` and `github` start a run only through `mush poll <flow>` | `on` takes a list of events, plus a `match` filter |
| `[hooks.*]` | Shell commands: `after` a step, `on_wait`, `on_end` | No change. A hook is a command; a trigger starts a flow |
| Agent call | Each step is a new container with an empty context | New free mode: one agent session in one container for the whole task |
| Gate, git, memory writes | Run on the host, through mush | No change. These are the borders that mush watches |

## Words

- **Event:** a thing that happens at a border that mush controls, for example `gate.fail`.
- **Trigger:** the `on` list and the `match` filter of a flow's start node. When an event matches, the flow runs.
- **Free mode:** one agent works on the whole task in one container. Between triggers, it decides what to do.
- **Routine:** a flow that only the person or a timer starts (`routine.manual` or `routine.timer`). An agent can never start it.

## Events

The list is closed (11 events): mush defines the events, and a flow cannot invent new ones. This keeps triggers from getting too wide. Each event is general (`gate.fail` covers every gate), so they are not too narrow. The `match` filter narrows them when needed. A workspace cannot add its own events: `match` covers that need (for example `on = ["agent.done"], match = { files = "db/migrations/**" }`).

| Event | When | What the flow gets |
|---|---|---|
| `task.start` | A task comes in, before the agent starts | The task, the brief, the areas |
| `agent.done` | The agent ends its turn with the header `DONE` | The reply, the diff |
| `gate.fail` | The gate fails | The gate output, the diff, the try number |
| `gate.pass` | The gate passes | The diff |
| `before.push` | The agent asks mush to push or open a PR | The diff, the branch, the target |
| `memory.change` | A fact, a lesson or a dictionary row is proposed | The change, its source |
| `run.wait` | The run stops and waits for the person | The reason |
| `run.end` | The run ends (`done`, `failed`, `stopped`, `rejected`, `blocked`) | The status, the record |
| `agent.stuck` | The agent makes no progress (see Escalation) | The reason, the tries, the diff |
| `routine.manual` | The person starts a routine (`mush run <flow>`, a new verb, or the UI) | The arguments |
| `routine.timer` | A timer starts a routine (`mush poll`, cron or Task Scheduler) | The time |

`trello` and `github` stay. `manual` becomes `routine.manual`; `mush migrate` rewrites it (decided 2026-12-18).

## The TOML shape

```toml
# flows/review-on-done.toml: when the agent says DONE and code changed, 3 reviewers and a judge check the change
nodes = [
  { id = "start", start = true, on = ["agent.done"], match = { files = "src/**" } },
  { id = "review", agent = "agent", model = ["claude", "codex", "claude"],   # model names are examples
    jobs = ["review#break", "review#security", "review#perf"], merge = "judge",
    task = "Review this change.\n{{change}}", inputs = { change = "start" } },
  { id = "clean", if = "review == LGTM" },
  { id = "pass", end = true },
  { id = "fail", end = true, outcome = "failed" },
]
edges = [
  { from = "start", to = "review" },
  { from = "review", to = "clean" },
  { from = "clean", to = "pass", when = "yes" },
  { from = "clean", to = "fail", when = "no" },
]
```

The node kinds are the ones that exist today (a council Step, If, End). Only `on` as a list and `match` on the start node are new.

Rules:
1. `on` is a list of event names from the table. An unknown name is a config error.
2. `match` can test `flow`, `area`, `files` (a glob over the changed files), `model` and `try`. All tests must match.
3. The start node gives the event's data to the flow as an input named after the start node.
4. The end node gives the result back. `done` is a pass. `failed` is a fail: in free mode the flow's last output (for example the review findings) goes back to the agent as its next input, and the fail counts toward `agent.stuck`. For a routine, the result goes to the person.
5. More than one flow can match one event. They run in name order, and the first that fails stops the rest.
6. A trigger flow cannot start another trigger flow, so there are no loops. Its own steps can still use `loop`.

## How mush watches the agent

mush does not watch each tool call. The SPEC rule stays: "Rules are enforced by mush and git, not by an agent's tool hooks." mush watches only the borders that the agent cannot cross without it:

1. **End of a turn.** The agent's reply starts with a fixed header. mush reads it: `DONE` raises `agent.done`, `PUSH` raises `before.push`, `ASK` raises `run.wait` (a question for the person), `STUCK` raises `agent.stuck`.
2. **Files.** After each turn, mush reads the git diff of the trail folder.
3. **The gate** runs on the host, not in the agent's container.
4. **Push and PR** go only through mush. The container has no push rights.
5. **Memory** changes go only through mush, and the person approves them.

The agent can do anything inside its container. It cannot reach the outside world without mush.

## Free mode

1. `mush do "<task>"` (a new verb) or the UI starts a run in free mode: one agent session in one container. mush gives it the context (job 1): the repos of the task's areas as trails, the memory recall, the dictionary terms, the skills, and the list of headers it can end a turn with.
2. The agent works until it ends a turn. mush then raises the matching event (`agent.done`, `before.push`) and runs the trigger flows.
3. The result of the flows goes back to the agent as its next input, for example "The gate failed: <output>".
4. The run ends when `agent.done` passes every trigger flow and the person approves, or at the run's limits (time, tool calls, turns).
5. The default checks are built-in trigger flows (table below). A workspace turns one off or replaces it in `mush.toml` (`[triggers] off = ["review-on-done"]`, or a flow file with the same name).

| Built-in trigger | On | What it does |
|---|---|---|
| `gate-on-done` | `agent.done` | Sorts the changed files; runs the gate of the changed repos when code changed (see The gate on `agent.done`) |
| `review-on-done` | `agent.done` | A review council in new containers, when code changed |
| `yes-on-push` | `before.push` | Asks the person before a push or a PR. It cannot be turned off |
| `yes-on-memory` | `memory.change` | The person approves each fact, lesson or dictionary row. It cannot be turned off |
| `stuck-ladder` | `agent.stuck` | The escalation ladder (see Escalation) |

Order on `agent.done`: `gate-on-done` first, then `review-on-done`; a failed gate skips the review.

The step flows (`build`, `fix`, `review`) stay. A person can still pick a full flow for a task that needs fixed steps.

## Activity record

Each run keeps a full record, and the Activity tab shows it as one timeline:

1. Every event, with its time and its data.
2. Every trigger that matched, and why (the `match` tests), and every trigger that did not match a test it was close to (for example the files).
3. Every agent turn: its header, a short summary, the diff size, the tokens and the time.
4. Every model switch (escalation, fallback, usage limit) with the reason, in the format that exists today.
5. The end: the status and which check passed or failed last.

The person reads it to see why something failed, and to change a trigger, a budget or a limit.

## Containers

- The agent still runs in a container. The container is the safety limit, as today.
- In free mode the container lives for the whole session, not one step. It is killed at the end of the run or at a limit.
- Trigger flows run their own agent steps in new containers, as today. A second view (review) must not share the writer's context.
- The gate, git, posting and hooks run on the host, as today.

## Routines

A routine is a flow with `on = ["routine.manual"]`, `["routine.timer"]` or both. An agent can never start it. Example: a daily report (nippo).

```toml
# flows/nippo.toml (a template; the channels are examples)
nodes = [
  { id = "start", start = true, on = ["routine.manual", "routine.timer"] },
  { id = "read", connect = "slack", access = "read", read = ["#team"], since = "last run" },
  { id = "prs", connect = "github", access = "read", read = ["prs"], since = "last run" },
  { id = "write", agent = "agent", skills = ["nippo"], task = "Write the report with the template.\n{{slack}}\n{{prs}}",
    inputs = { slack = "read", prs = "prs" } },
  { id = "ok", ask = "Post this report?", answer = "radio", options = ["post", "stop"] },
  { id = "post", connect = "slack", access = "write", target = "#nippo" },
  { id = "end", end = true },
  { id = "stop", end = true, outcome = "failed" },
]
edges = [
  { from = "start", to = "read" }, { from = "start", to = "prs" },
  { from = "read", to = "write" }, { from = "prs", to = "write" },
  { from = "write", to = "ok" },
  { from = "ok", to = "post", when = "post" }, { from = "ok", to = "stop", when = "stop" },
  { from = "post", to = "end" },
]
```

New here: `since` on a Connect node, and a Slack `write` at run time (today only the Trello card and GitHub work at run time). A routine starts with `mush run <flow>` (a new verb) or from the UI, and on a timer through `mush poll <flow>`.

A routine has 4 parts:
1. **Where to look:** the sources and a time window.
2. **What to write:** a template and the rules, kept in a skill.
3. **Where to post:** the target.
4. **The person's yes before the post.** This is always on, because a post goes outside and cannot be taken back. A routine with a `write` to the outside and no Ask or Approve node before it is a config error.

## The gate on `agent.done` (decided 2026-12-18)

`agent.done` does not always run the gate.

1. mush reads the diff and sorts the changed files by path rules, not by a model. Path rules are exact and free; a model costs tokens and can be wrong. A model is asked only when a file matches no rule.
2. The default rules: `*.md`, `docs/**`, `plans/**`, `memory/**` are docs. A workspace changes them in `mush.toml` (`[gate] docs = [...]`).
3. Only docs changed: no gate.
4. The gate runs only for the repos that changed. Today the gate checks every repo of the trail; an unchanged repo is fast only when the result cache has its tree. New: an unchanged repo is skipped.
5. A repo's `after` dependencies stay: a repo that another changed repo depends on is still checked.

## Loops, councils, escalation and fallbacks

**Loops.** The free agent retries inside its own session as it wants. mush counts only the tries at a border: each time the same trigger fails (`gate.fail`, review findings), the count goes up. The trigger flow sets the limit (`loop = 3`). At the limit, mush raises `agent.stuck`.

**Councils.** The free agent is one writer, never a council (as today: a write agent is never a council). Councils move into trigger flows: for example, `agent.done` starts a review by 3 models and a judge, in new containers, so the reviewers do not share the writer's context. A risky task can get a plan council on `task.start`.

**Escalation.** mush raises `agent.stuck` when one of these is true:
1. The same trigger failed its limit of times.
2. The same review finding comes back after a fix.
3. The diff did not change for N turns.
4. The agent reached its time, turn or tool-call limit.

The built-in `agent.stuck` flow climbs a ladder, using the `escalate` keys that exist today:
1. The same model with more effort.
2. A stronger model (for example of another provider). It gets a handoff: the task, the diff, the recall, the last failure.
3. The person (`run.wait`).

**Fallbacks.** No change: a failed call (an error, a usage limit, a timeout, the tool-call cap) goes to the next entry of the model's `fallback` list, with the same rules as today. A session cannot move to another provider, so the fallback gets the same handoff as an escalation.

## Steps

1. Events in the engine: raise the 11 events at the borders and log them in the run record. No flow reacts yet. Done when: a build run's record lists its events in order, and the Activity tab shows them.
   Done 2026-12-19: `mush/triggers.py`; the engine raises the events at the borders; each is in the run record (`triggers`) and the Activity feed. `before.push` is raised by `mush pr` for the run that made the trail (a failed trigger stops the push), and in free mode on `PUSH`.
2. Triggers: `on` as a list, `match`, the event input, the end result, the no-loop rule; the built-in triggers. Done when: in a build run, `agent.done` starts `gate-on-done` and `review-on-done`, and the record shows why each ran.
   Done 2026-12-19: `on` as a list, `match`, the event as the Start input, the result back (task.start stops the run, agent.done fails the attempt in a step flow), the no-loop rule. The built-in triggers run in free mode only, in code (not flow files): in a step flow the build already has its gate and review.
3. Free mode: `mush do`, one session, the turn headers, the result back to the agent, the limits, `agent.stuck` and the ladder. Check session resume for Claude and Codex here. Done when: a small task runs in free mode, the gate fails once, the agent fixes it, and the person approves.
   Done 2026-12-19: `mush do`, the `free` role, session resume (checked in Docker with Claude: one session file across 3 turns; the gate failed once, the agent asked, got the answer, fixed it, the gate passed). `yes-on-push` is the yes of `mush pr`; `yes-on-memory` asks the person before the free agent's lessons go to the napkin (with nobody to ask they stay in the run).
4. Routines: `routine.manual` and `routine.timer`, the yes rule before an outside write, the nippo example as a template (not with real channels). Done when: a routine runs from `mush run` and from `mush poll`, and stops for the yes before it posts. This step also adds `since` and a Slack write at run time.
   Done 2026-12-19: `mush run`, `mush poll` for routine.timer, Slack read and post in a Connect node (each post after the person's yes; checked with a fake model, not posted for real), `since = "last run"`. The config rule for a yes before an outside write is not needed: every Connect write asks the person at run time.
5. UI: the start node shows its events and filter; the run view shows which triggers ran and why. Done when: the UI shows a trigger run next to the main run.
   Done 2026-12-19: the Start editor has "Events" (event boxes and the match tests), the run view has an "Events and triggers" box, a trigger run shows under its run. Checked with a headless screenshot.
6. Eval: the same 10 small tasks in a full flow and in free mode. Compare the result, the time and the tokens. Done when: the numbers are in this plan.
   Done 2026-12-19: 10 small tasks (a function and its tests each; a hidden check run on the result afterwards), solo with Sonnet 5.5, `mush build` against `mush do`, 4 runs at a time:

   | Mode | Done | Hidden check passed | Avg time | Avg calls | Avg tokens |
   |---|---|---|---|---|---|
   | `mush build` | 10/10 | 10/10 | 62 s | 3.0 | ~82,600 |
   | `mush do` | 10/10 | 10/10 | 43 s | 2.0 | ~45,000 |

   Free mode needed one turn for every task. The tasks are small, so this shows the cost of the flow's fixed steps (plan, write, review), not how the two modes compare on hard work, where the build flow's plan and critique may pay off. A harder set is a later eval.

## Decisions (2026-12-18)

1. A session stays with the model that started it: Claude continues Claude, Codex continues Codex. mush picks the first model (job 6). A switch happens only on escalation, a fallback or a usage limit, and the new model gets the handoff.
2. `agent.done` runs the gate only when code changed, and only for the changed repos (see The gate on `agent.done`).
3. A workspace cannot add its own events; `match` covers that need.
4. The filter key is `match` (edges keep `when`).
5. Routines start with `routine.manual` or `routine.timer`; the old `manual` becomes `routine.manual`.

To check while building (facts, not choices): session resume in the Claude CLI (`--resume`) and in Codex (`codex exec resume`); an API model gets the history again.

## Risks

- A long session costs more tokens than a short step. Step 6 measures this.
- An agent can end a turn with `DONE` before the work is done. The `agent.done` checks (gate, review) are the answer; they must be on by default.
- Too many trigger flows make a run hard to follow. The run view must show each trigger, its event and its result.
