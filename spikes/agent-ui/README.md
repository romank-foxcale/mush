# agent-ui (spike)

A small local web page to edit the setup of a `mush.toml`: models, agents, style and flows.

It keeps the file exactly as it is, except the one block you change.

## Run

```
uv run python spikes/agent-ui/server.py [path/to/mush.toml] [--port 8790]
```

Open `http://127.0.0.1:8790/`. The server listens on `127.0.0.1` only. It uses the Python standard library only. The page is plain HTML, CSS and JS: no CDN, no build step.

Without a path, it edits `mock_mush.toml` in this folder. Copy that file first if you want to keep it as it is.

Test: `uv run pytest spikes/agent-ui -q`

## The write rule (all tabs)

- Values are read with `tomllib`.
- A save replaces only the text block of the one thing that changed: from its `[section.name]` line to the line before the next table header. Every other byte stays: other blocks, comments, blank lines, line endings, BOM.
- An edit that changes nothing keeps the block as it is. An edit that changes a value writes the whole block again. Each trailing comment stays on its key line at its old column (3 spaces after the code when the code is now longer). A full-line comment stays above its key.
- A new block goes after the last block of the same section, or before `[repos]` when the section has no block yet.
- A rename also changes the lines that name the thing: a model rename changes `model = "<old>"` of the flow nodes (those lines only); an agent rename changes `agent` of the flow nodes.
- Before a write, the server parses the new text with `tomllib` and runs all checks. A new error means nothing is written. An error that was already in the file does not block other edits.
- A save is atomic (temp file, then replace). The previous version stays in `<file>.bak`.
- A block with keys the page does not edit is refused, never cut.

## The tabs

### 1. Models

`[models.<name>]`: `cli` or `api`, `model`, `base_url`, `key_env`, `login`, `effort`, `escalate`, `fallback`. This was the Agents tab; only the words changed.

```toml
[models.claude]                      # the main writer
cli      = "claude"
model    = "claude-opus-5-5"
escalate = { effort = "max" }        # a stuck step: the same model, more effort
fallback = [
  { cli = "codex", model = "gpt-6.1-sol", base_url = "http://localhost:8787/v1" },
]
```

- Delete is refused while a flow node names the model (`model = "<name>"`). The message lists the flows.
- `models.toml` (next to `server.py`) lists the models of our subscriptions and API keys, for the model select.

### 2. Agents

An agent is a role with a job: planner, writer, reviewer, judge, triage, note, digest and so on. It replaces the `[roles]` table. An agent has no model. The model is set on each flow node that uses the agent (see Flow).

```toml
[agents.planner]                     # writes the build plan; never the writer
prompt = "builtin:planner"
output = "PLAN:"
tools  = "read"

[agents.writer]
prompt = "builtin:write"
tools  = "write"
```

Keys, in this order: `prompt`, `skills`, `output`, `tools`, `style`. Then, optionally, a `jobs` sub-table right after the block (see "Jobs").

- An old agent that still has `model` shows a warning in the table ("model is set on the flow node now; remove this key"). It is not an error, and a save keeps the key.
- `prompt`: `"builtin:<name>"` (`mush/roles/<name>.md`) or a path relative to the toml folder, for example `"roles/debugger.md"`.
- `skills`: optional list of skill references. An agent uses only the skills in this list; nothing global is used unless ticked. A skill is a folder with a `SKILL.md`. Three sources:
  - mush built-in: `mush/roles/skills/<name>/`. Reference: `"<name>"`, for example `"lean-code"`.
  - This project: `skills/<name>/` next to the toml. Reference: `"project:<name>"`.
  - Global: `~/.claude/skills` (folder set by the env var `MUSH_UI_GLOBAL_SKILLS` when it is set). Searched 2 levels deep: `news/` and `deprecated/fox-debug/` are both skills; `synced` and `deprecated` are groups. Reference: `"global:<path>"`, for example `"global:news"` or `"global:deprecated/fox-debug"`.
  - A project skill and a global skill may have the same name; their references differ. Every reference must exist in its source.
- `output`: optional fixed first line of the reply that mush reads, for example `"PLAN:"`.
- `tools`: `"read"` or `"write"`. Labels: "Read only" (reads files and runs read-only commands; planner, reviewer, judge) and "Read and write" (also edits files; writer, debugger). Write always includes read. A flow node of a `"write"` agent may use only a model whose cli is claude or codex (the rule of `WRITING_CLIS` in `mush/config.py`; checked on the flow node). The table shows "read only" / "read + write".
- `style`: optional, `"agents"` (default) or `"user"`. Label: "Writes for", with "Other agents" and "Me (the person)". It picks the slot of the Style tab: `to_agents` or `to_user`. Use "Me" for agents whose reply you read. The mock sets `style = "user"` on `note` and `digest`.
- Skills field: a filter box and three collapsible groups (mush, This project, Global with its sub-groups). Each row has a checkbox, the name, the one-line `description:` of the SKILL.md, "View", and for mush and global skills "Customize".
- "View" opens the SKILL.md and the list of the other files. For a project skill it is editable with Save (writes `skills/<name>/SKILL.md` only) and has Delete (refused while an agent uses the skill; asks first).
- "Customize" copies the whole skill folder to `skills/<name>/` next to the toml and swaps the reference to `"project:<name>"`. It is refused when the folder exists (the page offers to open it). It never writes to `~/.claude` or `mush/`.
- The window shows the prompt text. A built-in prompt is read-only; "Customize" copies it to `roles/<agent>.md` next to the toml and switches to that file. A custom file is editable and saved with the agent.
- Prompt files are written only inside the toml folder. `..` and absolute paths are refused. `mush/roles` is never written.
- Delete is refused while a flow node names the agent.

#### Jobs

A job is one perspective a council member can take. Its text is added to the agent's prompt. Jobs belong to the agent, as a sub-table right after the agent's block:

```toml
[agents.reviewer]                    # the review loop: break, task and plan checks; never the writer
prompt = "builtin:review"
output = "FINDINGS:"
tools  = "read"

[agents.reviewer.jobs]               # the perspectives of a council member; the text is added to the prompt
break    = "How does this change fail? Read the diff and the code it touches. ..."
task     = "Does the change do what the task asks, all of it and nothing more? ..."
plan     = "Does the change follow the approved plan? ..."
security = "Look only for security problems: secrets, injection, auth and unsafe input."
```

- A job is `<id> = "<text>"`: the id is letters, digits, `-` and `_`; the text is not empty. The `=` is aligned like in the other blocks. An agent with no jobs has no `[agents.<name>.jobs]` table. The mock has jobs on `reviewer` (break, task, plan, security) and `critique` (task, break).
- The edit window has a "Jobs" section after Skills: a hint, one row per job (id, a text area that grows, a remove button) and "+ Add job". Errors show next to the row (bad id, duplicate id, empty text). Remove asks first when a flow node of this agent uses the job, and names the flow and node. The table has a "Jobs" column with the ids.
- The agent block includes its jobs table: add, edit, delete and rename handle both as one unit (a rename changes both headers). Every other byte of the file stays. Comments stay with their job line and with the header.
- A save that removes a job is refused while a flow node of this agent lists the job in `jobs`. The message names the flow and the node.
- A rename of a job changes the id in the `jobs` lists of the flow nodes of this agent (those lines only).
- The jobs are in `spec.jobs` of each agent in `/api/state`; there is no top-level `jobs`. A write call sends `spec.jobs` as a list of rows `{id, text, was}` (`was` is the id the row had; it tells a rename from a new job) or as a table `{id: text}`.
- A `[agents.<name>.jobs]` table that is not right after its agent, or an inline `jobs = { ... }` key, is refused as another layout.

### 3. Style

```toml
[style]
to_agents = "plain"                  # agent-to-agent messages
to_user   = "~/.agents/style.md"     # what the person reads
```

Each value is `"plain"` (built in: `mush/styles/plain.md`), `"none"`, a file path (relative to the toml folder, or with `~`) or an https URL (shown, not fetched). Two cards, each with a source select, the path or URL field and a text preview. The text is read-only for plain, `~` paths and URLs; it is editable, and saved, for a file inside the toml folder. A save changes only the `[style]` block (and the style files you edited).

### 4. Flow

A simple canvas. `[flows.<name>]` has `nodes` and `edges`, one per line.

```toml
[flows.build]                        # build flow
nodes = [
  { id = "plan",            agent = "planner",  model = "gpt-headroom", x = 80,  y = 120 },
  { id = "big",             if = "group == C",                          x = 280, y = 120 },
  { id = "critique",        agent = "critique", model = ["claude", "cursor"], jobs = ["task", "break"], merge = "all", x = 500, y = 40 },
  { id = "write",           agent = "writer",   model = "claude",       gate = true, x = 720, y = 120 },
  { id = "end",             end = true,                                 x = 940, y = 120 },
]
edges = [
  { from = "plan",            to = "big" },
  { from = "big",             to = "critique",        when = "yes" },
  { from = "big",             to = "write",           when = "no" },
  { from = "critique",        to = "write" },
  { from = "write",           to = "end" },
]
```

A node has exactly one of `start = true`, `agent = "<agents name>"` (with `model = "<models name>"`, and optional `gate = true`, `loop = N`), `if = "<test> <op> <value>"`, `end = true` or `connect = "<service>"`.

- **Agent node model**: the agent is the job (prompt, skills, output, tools, writes). Which model runs it is set on the node: `model` is required and is one `[models.*]` name. Checks: the model exists; when the agent has `tools = "write"`, the model's cli is claude or codex. The box shows the agent name and, on line 2, the model name. The settings panel has a Model select right under Agent (each model with its label). A new agent node gets the first model.
- **A council** is one agent node with a list of models (see "Council nodes" below).
- **Parallel branches**: any node except End may have several arrows out; any node except Start may have several arrows in.
  - Several arrows out of an agent, connection or Start node: the next nodes run in parallel.
  - An If node: exactly one yes arrow and exactly one no arrow.
  - Several arrows into a node (the join): it waits until every branch that runs has reached it, and gets all their replies (a judge or a writer can take several replies). A branch that an If skipped does not count.
  - Two arrows with the same from and to are refused.

```toml
  { id = "start", start = true, x = 0, y = 120 },
  { id = "big", if = "group == C", x = 240, y = 120 },
  { id = "card", connect = "trello", access = "write", read = ["card"], write = ["card"], target = "sprint", x = 1040, y = 240 },
```

- **Start**: has only an OUT port; drawn as a small green circle. Checks: exactly one `start` node per flow; it has no incoming edge and at least one outgoing edge (several are allowed: parallel branches); every other node is reachable from it. A node with no incoming edge that is not the Start gets "not connected: <id>".
- **Start trigger**: `on` = `"manual"` (default, may be left out), `"trello"` (`board`, `list`: a card moved to the list starts a run; the card is the input) or `"github"` (`repo`, `event` = `"PR opened"`, `"PR comment"` or `"label added"`, and `label` only for "label added"; the PR or the comment is the input). The triggers are hard-coded in `server.py` (`TRIGGERS`), returned in `/api/state` as `triggers`, and the window is built from them. Checks: `on` is in the list; the keys of another trigger are refused; `board`/`list`/`repo`/`event` are required for their trigger; `label` is required for and only for "label added". The box shows the trigger on line 2: "manual", "Trello: Ready", "GitHub: label mush".
  ```toml
    { id = "start", start = true, on = "trello", board = "Sprint", list = "Ready", x = 0, y = 120 },
    { id = "start", start = true, on = "github", repo = "app", event = "label added", label = "mush", x = 0, y = 120 },
  ```
- **End outcome**: `outcome` = `"done"` (default, may be left out), `"failed"` or `"person"` (needs a person). A flow may have several End nodes. The circle is green, red or amber, with the label "done", "failed" or "needs a person" under it.
- **If**: the condition is not free text. `conditions.toml` (next to `server.py`, edited by hand, read on every request, returned in `/api/state` as `conditions`) lists what an If node can test: one table per test with `label` and either `values = [...]` or `number = true`. Tests: `group`, `gate`, `review`, `risky`, `diff_lines`, `diff_files`. Checks: the test is a key of `conditions.toml`; the op is `==` or `!=` for a value test and `>`, `<` or `==` for a number test; the value is in `values`, or a whole number.
- **Connection**: one palette item per service. `connections.toml` (next to `server.py`, edited by hand, read on every request, returned as `connections`) has one table per service: `label`, `target` (the name of the target field in the settings window), `read = [...]` and `write = [...]` (the items a node can tick). Services: Trello, Slack, Notion, GitHub, Docker. Node keys: `access` (`"read"` is read only; `"write"` is read and write), `read` (ticked read items), `write` (ticked write items, only with `access = "write"`), `target` (optional text: board, channel, page, repo or gate). Checks: the service exists; every ticked item is in the list of the service; `write` items need `access = "write"`; at least one item is ticked. The old `action` key is gone. The box shows the service on line 1 and "read: board, card" or "write: card" on line 2.
- Edges: `when = "yes"|"no"` only from an If node, which needs exactly one of each. The End node has no outgoing edge.

#### Council nodes

An agent node can be a council: several calls in parallel, then the replies are combined. It copies the ideas of `mush/flows/engine.py` (`gather_jobs`, `labelled`, the judge); it does not import mush.

```toml
  { id = "review", agent = "reviewer", model = ["gpt-headroom", "gpt-headroom", "cursor"], jobs = ["break", "task", "plan"], min_ok = 2, merge = "judge", judge = "judge", judge_model = "gpt-headroom", loop = 3, x = 920, y = 120 },
```

- `model`: a string is solo (as before). A list of 2 to 8 `[models.*]` names is a council, one entry per member; a model may repeat.
- `jobs` (optional): one job per member, same length as `model`; `""` is no job. A job is a perspective added to the agent's prompt. It is one of the jobs of the node's agent (`[agents.<name>.jobs]`, see "Jobs" under Agents).
- `min_ok` (optional, default all members): how many members must answer, 1 to the number of members. A failed member first tries its model's fallback. With fewer answers than `min_ok`, the step fails.
- `merge` (default `"judge"`):
  - `"judge"`: a judge reads all replies (shuffled, anonymous labels) and writes one result. Needs `judge` (an `[agents.*]` name) and `judge_model` (a `[models.*]` name).
  - `"all"`: every reply goes to the next node, unchanged.
  - `"vote"`: the result is what most members said (a fixed first line such as LGTM or FINDINGS); a tie counts as the agent's "no" / findings.
- Checks: list length 2 to 8; every model exists; `jobs` has the same length and every non-empty job is in the jobs of the node's agent; `min_ok` is 1 to the number of members; `merge` is in the list; `judge` and `judge_model` are required only for `merge = "judge"` and must exist; the council keys are refused on a solo node; an agent with `tools = "write"` cannot be a council (only one writer changes files).
- Settings panel, under Agent: a "Council" switch. Off: one Model select. On: one row per member (Model, Job, remove button) and "+ Member" (at least 2 rows). Switching on copies the model into 2 rows; switching off keeps the first member. The Job select lists only the jobs of the node's agent ("—" first); an agent with no jobs shows "—" only and the hint "This agent has no jobs. Add them on the Agents tab."; when the agent of the node changes, the member jobs that the new agent lacks are cleared. Then "At least N must answer" and "Combine the replies" (Judge, with a Judge agent and a Judge model; Pass all on; Vote). The write-agent error shows there.
- On the canvas, a council box is stacked: two lighter copies behind it (4 px and 8 px down-right) and a small "×N" pill at the bottom-right. Line 2 shows the models ("gpt-headroom ×2, cursor"); a small line 3 shows the merge ("judge: judge", "pass all on", "vote"). The loop badge stays top-right and the × button top-left.

Page:

- Left: a palette in three collapsible sections (the open state is kept in localStorage). Agents: one item per agent. Logic: Start, If, End. Connections: one item per service. Drag an item onto the canvas.
- Canvas (SVG): drag a box to move it (snaps to 20 px). Every node has an IN port (left, middle) and an OUT port (right, middle); `start` has only OUT, `end` only IN. Drag from an OUT port onto another box to draw an edge. An edge from an If takes the free yes/no (the first free one; "yes" when both are used). When an agent or connection box has several arrows on one side, their ends spread along that side of the box; a circle or a diamond keeps one port and the curves fan out. Click an edge to select it; the Delete key removes it. The yes/no label of an edge from an If is a small toggle: click it to flip (the other edge takes the old value). Agent boxes show the agent name and the model of the node; a `loop = N` agent shows a circular-arrows badge; a connection box is light green; `if` is a diamond; `end` is a circle.
- Settings window (a `<dialog>`, like the Agents and Models windows). It opens when a node is dropped, on double-click of a node, and with the gear icon on the selected node. Fields: Start: id, "Starts when" and the keys of the trigger. End: id and outcome (with a hint). Agent: id, agent, model (a select of `[models.*]`), "Run the gate after this step" (`gate`), "Repeat until it passes, up to N rounds" (`loop`, 1 to 100). If: id, test (by label), op, value (a select, or a number field for a number test), a preview `if = "group == C"` and a hint about the yes and no arrows Connection: id, the service (read-only), target, Access ("Read only" or "Read and write"), "Read" checkboxes, and "Write" checkboxes (only for Read and write). The check errors of the node show in the window. Each node also shows a hint about parallel branches (out for Start, in for End, both for the others). Buttons: Cancel, Apply (changes the flow in the page; Save writes the file), Delete node.
- Check errors of the flow show in a box above the canvas. Save writes only that `[flows.<name>]` block.
- A real `[flows]` table (`build = { council = true }`) is never touched. This page lists only `[flows.<name>]` tables that have `nodes`.

## JSON API

- `GET /api/state`: everything: `models`, `agents`, `flows`, `style` (values and previews), `prompts`, `skills`, `connections`, `conditions`, `saved` (the text of each section), `options` (model lists), errors.
- `POST /api/models|agents|flows`: add. `PUT /api/<section>/<name>`: edit or rename (`new_name`). `DELETE /api/<section>/<name>`.
- `PUT /api/style`: save both slots.
- `GET /api/skills`: all three sources (`name`, `ref`, `source`, `group`, `description`). `GET /api/skill?ref=`: SKILL.md text and the other files. `POST /api/skill/customize` `{ref, agent?}`: copy into the project. `PUT /api/skill?ref=project:<name>` `{text}`: save SKILL.md. `DELETE /api/skill?ref=project:<name>`.
- `GET /api/prompt?path=<builtin:name | roles/x.md>`: the prompt text. `GET /api/style?value=<value>`: the preview of a style value.
- Add `?dry=1` to a write call for the preview, the changed lines and the diff, without a write. A body may have `files` (`{ "roles/x.md": "text" }`): the prompt or style files to write with it.
- `GET /api/version`: changes when `server.py` or `index.html` change; the page reloads itself.

## What it does not do

- A file with another layout (a quoted name, a dotted key, an extra sub-table, an old `[agents]` or `[roles]` table). The page shows the reason and does not write.
- Fetch a style URL, run a flow, or check that a custom prompt file exists.
- A login, users or HTTPS. It is for one person on one machine.

## Next

`mush/config.py` and the runtime must read these before the UI can edit a real hub file:

- `[models.*]` (the old one-line `[agents]` table).
- `[agents.*]`, replacing `[roles]`.
- `[style]` `to_agents` and `to_user`.
- `[flows.<name>]` `nodes` and `edges`, next to the flow files and the existing `[flows]` keys (`council`, `max_rounds`).
- The runtime must map connection nodes to mush sources (`mush/sources`: Trello, Notion, Slack via MCP), the GitHub plugin, and the gate runner (Docker).
- The runtime must build council calls from these keys (`model` list, `jobs`, `min_ok`, `merge`, `judge`, `judge_model`); `engine.py` has the pieces: `gather_jobs`, `labelled`, the judge.
- The runtime must send the SKILL.md of a ticked skill as prompt text to every model. Codex and cursor cannot load Claude Code skills themselves.
