# Plan: agents as containers, the task on the node, memory and storage

Status: draft 2026-12-17, for review. The built-in agents, prompts, skills and flows are rewritten, not migrated. The migration of the di and pv hubs is a separate task.

## Why

- **A prompt holds three things.** `mush/roles/judge.md` has the contract (input markers `BEGIN PROPOSAL`, output line `VERDICT: ...`, "the trail is read-only"), the method ("pick the root cause with the strongest verified evidence") and the task ("verify each proposal and pick one"). They change for different reasons, but they live in one file.
- **One prompt, several modes.** `judge.md` judges proposals, diagnoses and security reviews. Every judge call loads all three modes.
- **Inputs are hard-coded.** `engine.py` `ask()` picks a node's input by role (`if role == 'critique'` adds the plan). `self.latest('draft')` takes the newest draft of the run, not the output of a wired node. A node cannot get the user's text directly when an earlier agent drops it.
- **Memory is hidden and fixed.** Every node gets Rules, Lessons, Task and Areas (`engine.base_sections`). There is no chat memory, no history of past plans or reviews, and no code map. The writer does not know that a function already exists in another file.
- **Storage is not visible.** mush keeps about 38 kinds of state (see Storage). Almost nothing under `.mush/` is ever deleted, and the UI shows none of it.
- **Other tools split it the same way.** n8n: the agent node is a root with model, memory and tools as sub-nodes. CrewAI: the agent has `role`, `goal`, `backstory`; the task has `description` and `expected_output`. Anthropic moved review and verification guidance from the Claude Code system prompt into skills.

## Decisions

| # | Decision | Rejected alternative |
|---|---|---|
| C1 | **Agent = container.** `[agents.<n>]` keys: `model`, `tools`, `skills`, `style`, `memory`, `role` (one line). No `prompt`, no `output`, no `jobs`. | Keep the prompt on the agent: the same agent cannot do a different task in another flow. |
| C2 | **Node type = contract.** The old role (`propose`, `judge`, `write`, `review`, ...) becomes the node's `type`. A type is code (`mush/flows/types.py`): its input slots, the contract text (input markers, safety lines, the first-line pattern) and its reply handler. The person cannot edit the contract. | Contract in a free prompt: a changed heading breaks the parser with no clear error. |
| C3 | **Task on the node.** `task` is free text on the node, 1-10 lines: what you get, what you return. It can use `{{name}}` placeholders. | A prompt library that nodes point to: a flow then depends on text in another place. |
| C4 | **Named inputs.** `inputs = { plan = "draft", task = "user" }` maps a placeholder to a source: an earlier node's output (by id), `user` (the task text), an `ask` node's answer, `diff`, `pr`, or a memory source. Each type gives default inputs, so a plain node needs no mapping. Edges set the order; inputs carry the data and can reach any earlier node. | Data only along edges: an agent that drops the user text loses it for every later node. |
| C5 | **Inputs are fenced.** Each input is sent as `BEGIN <NAME> ... END <NAME>`, as today. Text inside is data, never an instruction. | Raw substitution: an injection in a ticket becomes an instruction. |
| C6 | **Method = skills.** The method parts of the role files become small skills, one job each (`judge-proposals`, `judge-diagnoses`, `judge-security`, `review-break`, ...). Skills named on the agent or the node are always loaded in full. | The model decides which skill to load: in an unattended run a missed skill is a silent quality drop. |
| C7 | **No Prompts page.** The Prompts library goes. "Task templates" are optional snippets you insert into a node's task and then edit; a node never points to one. | Keep prompts as a required part: the heavy part the person wants to remove. |
| C8 | **Memory sources.** Chat, Run, Project, History, Code map (see Memory). An agent's `memory` lists the sources it reads, filtered by the task's areas. Run memory is the inputs (C4). | One memory for all nodes: token cost on every call. |
| C9 | **Chat is stored locally, for one run.** The raw chat goes into `.mush/runs/<id>/chat.md` (secrets masked), never committed, deleted with the run. A brief (decisions, constraints, open questions, rejected ideas) is made at the start and approved by the person. Nodes get the brief; the raw chat is opt-in per node. This changes the rule "never store full conversations" to "store a conversation locally for one run only". (approved 2026-12-17) | Only the task line: decisions from the chat get lost. |
| C10 | **Code map.** Per repo, at the locked commit: functions and classes with file, line, signature and first doc line. Rebuilt only when the commit changes. The planner names the code to reuse with `path:line`; a `reuse` review job checks new functions in the diff against the map. (approved 2026-12-17) | Trust the writer to search: it searches for the name it expects. |
| C11 | **Storage page.** One registry in code (`mush/storage.py`) lists every stored item: path, scope, format, writer, reader, retention, a placeholder sample. The UI shows it with sizes, and the settings that exist are editable there. | A doc page: it drifts from the code. |
| C12 | **Hard switch.** The old agent keys are refused with a clear message. Built-ins are rewritten. Hubs are migrated later, by hand or by `mush migrate`. | A dual format. |

## What changes

### Config (`mush/config.py`, SPEC)

1. `AGENT_KEYS` becomes `model, tools, skills, style, memory, role`. `prompt`, `output`, `jobs` are refused on an agent, with the new place in the message.
2. `ROLE_AGENT`, `ONE_AGENTS`, `TEXT_ONLY_AGENTS`, `PLANNERS`, `WRITERS` move from agent names to node types. Today a renamed agent loses its rules.
3. Node keys add `type`, `task`, `inputs`, `skills` (added to the agent's skills). `jobs` stays a node key (the council perspectives).
4. Validation: an unknown type, a placeholder with no input, an input from a later or missing node, an input that no placeholder uses (a warning).

### Engine (`mush/flows/`)

1. New `types.py`: one entry per type with slots, contract text, the first-line pattern (today `prompts.HEADERS`) and the handler.
2. `prompts.build` builds: contract + task (placeholders filled) + skills + memory + style.
3. `engine.ask()` and the 39 `role ==` branches read inputs from the node mapping, not from the role.
4. Calls outside a flow (`note`, `triage`, `digest`, `learn`, threads) use a type with a built-in task.

### Built-ins (`mush/roles/`, `mush/flows/builtin/`)

1. `mush/roles/*.md` (23 files, 1,238 lines) are removed. Contract text goes to `types.py`; method text to skills; task text to the built-in flow nodes.
2. The built-in flows (`build`, `fix`, `plan`, `review`) get `type`, `task` and `inputs` on each node.
3. Built-in agents are rewritten as containers: fewer agents, because one agent serves many types.

### Memory

1. Project: today's Rules and Lessons become opt-in sources.
2. Chat: `mush ui` and the chat entry save the chat and make the brief (C9).
3. History: past plans (`plans/`), PR rounds (`.mush/prs/`), review findings, by area.
4. Code map: `.mush/codemap/<repo>-<commit>.jsonl`, built by a parser per language; Python first.

### UI (`mush/ui/`)

1. Remove the Prompts page. Add task templates inside the node panel.
2. Agent editor: a container with ports for Model, Skills, Memory and Tools, and the one-line role.
3. Node panel: Type, Task with placeholder chips, an Inputs table (name, from, description), warnings.
4. New Storage page under Setup (C11).

### Docs and tests

1. SPEC: Agents, Flows, Memory and Storage sections; the `.mush/` table is completed.
2. Tests: types and their contracts, input resolution, validation messages, prompt build, the storage registry and sizes. The full suite before the PR.

## Storage today (the inventory)

38 items: 27 in the workspace, 7 in the home folder, 4 elsewhere. Findings:

1. `.mush/` has no retention except step logs (`[clean] steps_days`). Runs, snapshots (copied skill folders per run), gate cache, stamps, blocks, PR rounds and poll cursors grow forever.
2. Pruning the step logs also deletes the drift marks that the person set in Activity.
3. `~/.mush` is defined in three places (`health.py`, `sandbox/clean.py`, `ui/catalog.py`).
4. Nothing writes `.mush/ui-{cursor,codex,claude}-models.json`; only a test does.
5. A crash in `mush poll` leaves `.mush/poll/<flow>.lock`, and polling refuses until the file is deleted by hand.
6. Step logs keep full prompts and replies (secrets masked), including diffs and PR text: the largest and most sensitive item.

## Phases

1. Done: this plan, the storage mock and the agent/node mock.
2. Done: types and the node shape (C2-C5), engine and config.
3. Done: skills split and the rewrite of the built-ins (C6, C7).
4. Done: UI: agent container, node panel in tabs, Contracts only in dev mode, the Flows tab (node id as the name, sub-node popovers, input arcs).
5. **No presets (C13).** A new Agent node is empty, with safe defaults. Reuse is Duplicate node and copy and paste. An old node that points to an agent keeps working and can be detached (its values are copied into the node).
6. **Storage page (C11, C15).** The registry in code, real sizes, retention and archive settings, the archive summary and index.
7. **System work as built-in flows (C14).** note, triage, digest and learn become built-in flows with visible fetch nodes, and they save their results as memory notes.
8. Memory sources: Project, History, then Chat, then Code map (C8-C10).

## Decisions added 2026-12-17

| # | Decision | Rejected alternative |
|---|---|---|
| C13 | **No presets.** An agent is the node: model, tools, skills, type, style, task, inputs, memory, hooks. The `[agents]` table stays only for the calls outside flows until C14 moves them into flows. | Presets as defaults: a change to a preset silently changes every flow that uses it. |
| C14 | **note, triage, digest and learn are built-in flows**, editable like build and fix. The data fetch is a visible node: GitHub PR comments (learn), Trello, Slack and Notion (triage), session logs (digest). The conversation picks the flow; the fetch node gets outside data; the agent node processes it. Their results are saved as memory notes. | Hidden code paths: the person cannot change how mush learns. |
| C15 | **Archive with a summary and an index.** Before data is archived or deleted, one call summarizes it and adds an index entry (what, when, area, where the full text was), so an agent can still find it. The Storage page shows and sets, per item: where, format, size, retention, archive rule, and summarize-before-archive. | Delete by age only: the knowledge is lost with the data. |

## Context rules (approved 2026-12-17)

A context strategy decides what an agent re-reads on each call. Measured on a 100-step task, four strategies compare like this: keep everything reads 10.1M tokens; keep the last 20 results reads 1.8M but drops the early clue and fails; summarise past 50k reads 2.8M because the summaries are re-read; write notes, then clear reads 0.9M and succeeds. mush already clears: every call is a fresh process, and state lives on disk. The leaks are where full text accumulates or a window drops old facts.

| # | Decision | Rejected alternative |
|---|---|---|
| C16 | **Input = note + file.** A node input inlines the source node's short handoff (its first line and its handoff or decision section). The full output stays in the run folder as a file, and the input names the path, so the agent reads it only when it needs it. A type that needs the full text (the diff for review and security) keeps it inline. Today every input is the full text (`inputs.py:71-84`), and a `merge = "all"` council passes every reply. | Full text inline: each later node re-reads it, and the cost grows as a triangle. A cut to the first or last N characters: it drops the clue. |
| C17 | **Loops keep a ledger, not a window or a pile.** A write retry gets the last attempt in full (result and gate tail) and one ledger line for each earlier attempt (the approach and why it failed). The review loop gets the same ledger of earlier rounds (finding, fixed or refuted), like "Known decisions" in PR rounds. Today write retries add every attempt's gate tail (`engine.py:157`), and the review loop sees only the last round (`engine.py:1134-1145`). | All attempts in full: the prompt grows with each retry. Only the last round: a finding that a later fix brings back is not recognised. |
| C18 | **Chat input = the brief, never the tail.** C9 changes: a node gets the approved brief inline. The raw `chat.md` is opt-in as a file to search, never inlined. When the chat goes on during a run, new decisions are added to the brief as lines; the brief is not rewritten at a size threshold. | The last N messages: early decisions drop out. A summary at a threshold: it is re-read and loses detail at each pass. The whole chat inline: the most expensive option. |
| C19 | **Show the real limits.** The contract tells each agent its tool-call cap (100) and its timeout (900 s), so it can plan its work. Today only the writer learns about the cap, after a failed attempt (`write.md:34`). | Hidden limits: the agent starts work it cannot finish. |

No summary at a token threshold anywhere. The only summary is C15, made once before data is archived.

## Open questions

1. History search: by area only, or by text too (needs an index)?
2. When is a decision final: after the person's approval, or after the PR merges?
3. Code map languages after Python: which repos in di and pv need which languages?
