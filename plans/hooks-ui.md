# Plan: hooks and the UI after triggers and auto models (draft, 2026-12-19)

Status: built (2026-12-19), steps 1 to 5. See "Done" at the end.

## Goal

The UI shows what mush does today. Two changes made parts of it out of date:

1. `model = "auto"` (PR #59): mush picks the model, the fallbacks and the escalation. The person does not set them per agent.
2. Triggers (PR #60): a flow can start on an event. The UI still shows every flow as a thing the person starts, and the old `[hooks]` commands are a second, separate idea.

This plan makes one idea, the **hook**, and removes settings the person no longer needs.

## Words

| Word | Meaning |
|---|---|
| Node | One step of a flow: start, agent, if, ask, approve, check, connect or end. |
| Agent | The worker an agent node calls: a role, skills, tools and a model. Not every node is an agent. |
| Hook | "When → Does". When: one or more events, plus an optional `match`. Does: a command or a flow. |
| Hook command | A shell command on the host. Fast, no tokens, no agent. Today's `[hooks]`. |
| Hook flow | A flow with nodes. Its agents run in Docker. Today's trigger flow. |
| Command flow | A flow the person starts with a command: `build`, `do`, `plan`, `review` and others. |

Mush hooks are mush's own. They are not the tool hooks of Claude Code or Codex. mush does not use those (SPEC: "Tool hooks are optional comfort only").

## What exists today

| Part | Today | Problem |
|---|---|---|
| Agents tab | Edits `[agents.*]`: prompt, skills, output, tools, model, effort. | The model is `"auto"`. Prompt, output and tools are fixed by the role. Only skills are a real choice. |
| Models tab | Each model has fallback and escalation fields. | `"auto"` builds both lists. Hand-written lists still win, so they are an override now, not the normal path. |
| Hooks tab | `[hooks.<name>]` with `run`, `repo`, `timeout`. Used by a node's `after` and a flow's `on_wait` and `on_end`. | A second idea next to triggers. The tab says "mush does not run them yet", but the engine runs them. |
| Flows tab | All flows in one list. The Start node of a trigger flow has an "Events" editor with checkboxes. | A command flow, a hook flow and a routine look the same. The When is a form, not a sentence. Nothing shows where a node runs. |
| Built-in checks | `gate-on-done` and `review-on-done` are code, turned off with `[triggers] off`. | They do not show in any list. |

## The hook model

One table holds every hook:

```toml
[hooks.format]                 # a hook command
run   = "ruff format ."
repo  = "app"
on    = ["run.end"]
match = { flow = "build" }

[hooks.ping]                   # today's on_wait = { hook = "ping", remind_every = 15 }
run   = "notify-send mush waiting"
on    = ["run.wait"]
remind_every = 15

[hooks.review-on-done]         # a hook flow
flow  = "review-on-done"       # a name in [flows] or a built-in flow
on    = ["agent.done"]
match = { files = "src/**" }

[hooks.nippo]                  # a routine is a hook flow too
flow  = "nippo"
on    = ["routine.manual", "routine.timer"]
```

Rules:

1. A hook has `run` (a command) or `flow` (a flow), never both.
2. `on` uses the 11 events of the triggers plan. `match` uses the same keys (flow, area, files, model, try).
3. One place holds the When: the hook. A hook flow's Start node holds no `on` and no `match`. The same flow can serve 2 hooks with different When parts.
4. The built-in checks show as hooks with a "built-in" badge. They can be turned off, not deleted. `yes-on-push` and `yes-on-memory` show too, with "cannot be turned off".
5. The trust rule stays: a hook command asks once, and the yes is stored in `.mush/hooks-ok`.
6. `after` stays on a node. It runs a hook command right after that step and before its gate. No event matches that point, so a new event is not added for it. The node panel calls it "Hook command after this step".

The move (`mush migrate`):

| Today | After |
|---|---|
| Start node `on = [events]` and `match` in flow X | `[hooks.X] flow = "X"`, with the same `on` and `match` |
| Flow X `on_wait = "ping"` | `[hooks.ping]` gets `on = ["run.wait"]`, `match = { flow = "X" }` |
| Flow X `on_wait = { hook = "ping", remind_every = 15 }` | Same, plus `remind_every = 15` |
| Flow X `on_end = "notify"` | `[hooks.notify]` gets `on = ["run.end"]`, `match = { flow = "X" }` |
| `[triggers] off = [...]` | `off = true` on the built-in hook |

If one hook command is used by 2 flows, the move makes one hook with `match = { flow = ["X", "Y"] }`. The old keys keep working for 1 release, with a warning.

## Where each node runs

Each node on the canvas gets a small badge. It tells the person where the node runs and what it can touch.

| Node | Runs | Badge |
|---|---|---|
| Agent, council, judge | A Docker container, always. Network: the model host only. | Docker |
| Check (gate) | Per repo: Docker for `env = "docker"`, the host for `mise` or `none`. | Docker, Host, or "Docker + Host" when the repos differ |
| Connect: Trello, Slack | An agent call in Docker, with only the tools of that service. | Docker |
| Connect: GitHub | `gh` on the host, with the person's login. | Host |
| Ask, approve | The person, in the terminal or the UI. | You |
| Start, if, end | mush itself. No agent, no command. | (none) |
| Hook command (`after`, or a hook) | The host, with the person's permissions. | Host |

A click on the badge shows one line: what the node can read, what it can write, and which hosts it can reach. The data comes from the sandbox table in the SPEC.

## The UI

### 1. Hooks tab

- One row per hook: **When → Does**. For example: "When the agent says DONE and files match `src/**` → run the flow `review-on-done`".
- Groups: Built-in, Your hooks, Routines. Each group has its own color and icon.
- Each row has an on/off switch. A built-in hook has the switch too, except `yes-on-push` and `yes-on-memory`.
- A routine row shows the next timer time and a "Run now" button.
- "+ Add hook" asks first: "Command or flow?".
  - Command: the `run`, `repo` and `timeout` fields.
  - Flow: pick a flow, or make a new one. A new flow opens in the Flows tab.
- The When editor: event checkboxes with one plain line per event, and the `match` fields.
- Remove the line "mush does not run them yet".

### 2. Flows tab

- The list has 2 groups: Command flows and Hook flows. A hook flow shows the hooks that use it.
- **Start node**:
  - A command flow shows "Starts with `mush build "<task>"`".
  - A hook flow shows the When sentence of its hook. A click opens the hook in the Hooks tab.
- **End node**:
  - In a hook flow on an agent event (`agent.done`, `gate.fail`, `agent.stuck`), its name is "Back to agent". It shows: "Pass: the agent continues. Fail: this output goes to the agent as its next input."
  - In a command flow and in a routine, its name stays "End". It shows what the run leaves: a PR, a plan, a post or nothing.
- The Docker / Host / You badges on each node.

### 3. Agents tab: remove

- An agent node's panel shows:
  - The role: one line, read-only. The full role file is in the Contracts view.
  - Skills: editable.
  - Tools and the reply header: read-only.
  - The model: "auto", with a link to the Models tab. A hand-set model shows as an override.
- Skills move to the node. The node already accepts `skills`.
- `[agents]` stays in `mush.toml` for configs that need it, and it stays valid. The UI no longer has a tab for it. `mush migrate` removes an agent whose settings are the same as the built-in default.

### 4. Models tab

- Fallback and escalation move into a closed "Override" section. The normal text says: "mush builds the fallback and escalation lists. Set them here only to override."
- The model list and logins stay as they are.

## Steps

1. **Hook model in the backend.**
   - `[hooks]` accepts `on`, `match`, `flow` and `off`.
   - The engine reads the When from the hooks, not from the Start node.
   - Built-in checks appear as hooks.
   - `mush migrate` does the move above.
   - Tests: the move, both kinds of hook, and the old keys with a warning.
2. **Hooks tab.** The list, the When → Does rows, the add flow and the When editor.
3. **Flows tab.**
   - The 2 groups.
   - The Start sentence.
   - The End per kind.
   - The Docker / Host / You badges.
4. **Agents tab removed and the Models override.**
   - The node panel gets role, skills and model.
   - The Models tab gets the Override section.
   - `mush migrate` removes default agents.
5. **Docs and checks.**
   - SPEC: the Hooks section and the Triggers section become one.
   - Each tab gets a headless-browser screenshot.
   - Migrate a copy of each hub's config and compare the runs before and after.

## Decisions (2026-12-19)

1. **The When lives in the hook** (`on`, `match`), not in the Start node. Reason: 2 hooks can share one flow with different conditions, for example one security review flow on `agent.done` for `auth/**` and on `before.push` for the area `payments`. One `match` in a Start node cannot say both.
2. **The UI must turn on, turn off and change every hook**, the built-in hooks included. The UI is for easy setup, maintenance and repair of mush. The UI writes `off = true` to turn a hook off. `yes-on-push` and `yes-on-memory` are the only hooks it cannot turn off.
3. **Routines are a group in the Hooks tab**, and they must be easy to tell apart at a glance:
   - their own color and icon (a clock for a timer, a hand for manual);
   - the next timer time on the row;
   - a "Run now" button, which only routines have.

## Done (2026-12-19)

1. **Backend.** `[hooks]` takes `on`, `match`, `flow`, `remind_every` and `off`; the engine reads the When from the hooks (the Start-node shape still works). Built-in hooks take only `off`; `yes-on-push` and `yes-on-memory` cannot be turned off. `mush run` and `mush poll` take a hook name or its flow's name. `mush migrate` moves the old When keys (backup `mush.toml.pre-hooks.bak`; waiting runs do not block it). The hubs have no old When keys: the move changes nothing there.
2. **Hooks tab.** Three groups with their own color and icon (Your hooks, Routines, Built-in), one When sentence per hook, an on/off switch on each row, "Run now" for a manual routine (it opens a terminal with `mush run <hook>`), and a dialog with "Does: a command or a flow" and the When editor. A flow that a hook runs cannot be deleted.
3. **Flows tab.** The flow list has 3 groups (command flows, hook flows, routines). The Start node says Start, Hook or Routine with its event; the Start panel lists the hooks that run the flow and adds one. The End of a hook flow on an agent event says "Back to agent". Each node has a badge: Docker, Host, Docker + Host (a gate whose repos differ) or You; hover shows what it reads, writes and reaches.
4. **Agents tab and Models.** The Agents tab is gone from the menu. An agent node that uses an agent of `[agents]` shows "Edit this agent" (the same dialog) next to "Detach". The model list of a node has `auto`. In the Models dialog, fallback and escalation are in a closed "Override" section (open when the model has them).
5. **Docs.** SPEC: "Events and hooks", the config example, `mush run` and `mush poll`.

Differences from the plan:

- `mush migrate` does not remove agents: the hub agents are not the same as the built-in defaults (other skill lists), so removing them would change the runs.
- The badge text shows on hover, not on a click.
- A routine row has no "next timer time": mush has no timer of its own (Task Scheduler or cron runs `mush poll <hook>`), so it shows that line instead.
