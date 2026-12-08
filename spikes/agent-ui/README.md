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
- A rename also changes the lines that name the thing: a model rename changes `model` of the agents; an agent rename changes `agent` of the flow nodes.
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

- Delete is refused while an `[agents.<role>]` names the model. The message lists the agents.
- `models.toml` (next to `server.py`) lists the models of our subscriptions and API keys, for the model select.

### 2. Agents

An agent is a role with a job: planner, writer, reviewer, judge, triage, note, digest and so on. It replaces the `[roles]` table.

```toml
[agents.planner]                     # writes the build plan; never the writer
model  = "gpt"
prompt = "builtin:planner"
output = "PLAN:"
tools  = "read"

[agents.reviewer]
model  = ["gpt", "gpt", "cursor"]    # a list = several calls (a council)
prompt = "builtin:review"
```

Keys, in this order: `model`, `prompt`, `skills`, `output`, `tools`, `style`.

- `model`: one `[models.*]` name, or a list of names.
- `prompt`: `"builtin:<name>"` (`mush/roles/<name>.md`) or a path relative to the toml folder, for example `"roles/debugger.md"`.
- `skills`: optional list of skill references. An agent uses only the skills in this list; nothing global is used unless ticked. A skill is a folder with a `SKILL.md`. Three sources:
  - mush built-in: `mush/roles/skills/<name>/`. Reference: `"<name>"`, for example `"lean-code"`.
  - This project: `skills/<name>/` next to the toml. Reference: `"project:<name>"`.
  - Global: `~/.claude/skills` (folder set by the env var `MUSH_UI_GLOBAL_SKILLS` when it is set). Searched 2 levels deep: `news/` and `deprecated/fox-debug/` are both skills; `synced` and `deprecated` are groups. Reference: `"global:<path>"`, for example `"global:news"` or `"global:deprecated/fox-debug"`.
  - A project skill and a global skill may have the same name; their references differ. Every reference must exist in its source.
- `output`: optional fixed first line of the reply that mush reads, for example `"PLAN:"`.
- `tools`: `"read"` or `"write"`. Labels: "Read only" (reads files and runs read-only commands; planner, reviewer, judge) and "Read and write" (also edits files; writer, debugger). Write always includes read. A `"write"` agent may use only models whose cli is claude or codex (the rule of `WRITING_CLIS` in `mush/config.py`). The table shows "read only" / "read + write".
- `style`: optional, `"agents"` (default) or `"user"`. Label: "Writes for", with "Other agents" and "Me (the person)". It picks the slot of the Style tab: `to_agents` or `to_user`. Use "Me" for agents whose reply you read. The mock sets `style = "user"` on `note` and `digest`.
- Skills field: a filter box and three collapsible groups (mush, This project, Global with its sub-groups). Each row has a checkbox, the name, the one-line `description:` of the SKILL.md, "View", and for mush and global skills "Customize".
- "View" opens the SKILL.md and the list of the other files. For a project skill it is editable with Save (writes `skills/<name>/SKILL.md` only) and has Delete (refused while an agent uses the skill; asks first).
- "Customize" copies the whole skill folder to `skills/<name>/` next to the toml and swaps the reference to `"project:<name>"`. It is refused when the folder exists (the page offers to open it). It never writes to `~/.claude` or `mush/`.
- The window shows the prompt text. A built-in prompt is read-only; "Customize" copies it to `roles/<agent>.md` next to the toml and switches to that file. A custom file is editable and saved with the agent.
- Prompt files are written only inside the toml folder. `..` and absolute paths are refused. `mush/roles` is never written.
- Delete is refused while a flow node names the agent.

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
  { id = "plan", agent = "planner", x = 40, y = 120 },
  { id = "big", if = "group == C", x = 240, y = 120 },
  { id = "write", agent = "writer", gate = true, x = 640, y = 120 },
  { id = "review", agent = "reviewer", loop = 3, x = 840, y = 120 },
  { id = "end", end = true, x = 1040, y = 120 },
]
edges = [
  { from = "plan", to = "big" },
  { from = "big", to = "write", when = "no" },
]
```

A node has exactly one of `start = true`, `agent = "<agents name>"` (optional `gate = true`, `loop = N`), `if = "<test> <op> <value>"`, `end = true` or `connect = "<service>"`.

```toml
  { id = "start", start = true, x = 0, y = 120 },
  { id = "big", if = "group == C", x = 240, y = 120 },
  { id = "card", connect = "trello", access = "write", read = ["card"], write = ["card"], target = "sprint", x = 1040, y = 240 },
```

- **Start**: has only an OUT port; drawn as a small green circle. Checks: exactly one `start` node per flow; it has no incoming edge and exactly one outgoing edge; every other node is reachable from it. A node with no incoming edge that is not the Start gets "not connected: <id>".
- **Start trigger**: `on` = `"manual"` (default, may be left out), `"trello"` (`board`, `list`: a card moved to the list starts a run; the card is the input) or `"github"` (`repo`, `event` = `"PR opened"`, `"PR comment"` or `"label added"`, and `label` only for "label added"; the PR or the comment is the input). The triggers are hard-coded in `server.py` (`TRIGGERS`), returned in `/api/state` as `triggers`, and the window is built from them. Checks: `on` is in the list; the keys of another trigger are refused; `board`/`list`/`repo`/`event` are required for their trigger; `label` is required for and only for "label added". The box shows the trigger on line 2: "manual", "Trello: Ready", "GitHub: label mush".
  ```toml
    { id = "start", start = true, on = "trello", board = "Sprint", list = "Ready", x = 0, y = 120 },
    { id = "start", start = true, on = "github", repo = "app", event = "label added", label = "mush", x = 0, y = 120 },
  ```
- **End outcome**: `outcome` = `"done"` (default, may be left out), `"failed"` or `"person"` (needs a person). A flow may have several End nodes. The circle is green, red or amber, with the label "done", "failed" or "needs a person" under it.
- **If**: the condition is not free text. `conditions.toml` (next to `server.py`, edited by hand, read on every request, returned in `/api/state` as `conditions`) lists what an If node can test: one table per test with `label` and either `values = [...]` or `number = true`. Tests: `group`, `gate`, `review`, `risky`, `diff_lines`, `diff_files`. Checks: the test is a key of `conditions.toml`; the op is `==` or `!=` for a value test and `>`, `<` or `==` for a number test; the value is in `values`, or a whole number.
- **Connection**: one palette item per service. `connections.toml` (next to `server.py`, edited by hand, read on every request, returned as `connections`) has one table per service: `label`, `target` (the name of the target field in the settings window), `read = [...]` and `write = [...]` (the items a node can tick). Services: Trello, Slack, Notion, GitHub, Docker. Node keys: `access` (`"read"` is read only; `"write"` is read and write), `read` (ticked read items), `write` (ticked write items, only with `access = "write"`), `target` (optional text: board, channel, page, repo or gate). Checks: the service exists; every ticked item is in the list of the service; `write` items need `access = "write"`; at least one item is ticked. The old `action` key is gone. The box shows the service on line 1 and "read: board, card" or "write: card" on line 2.
- Edges: `when = "yes"|"no"` only from an If node, which needs exactly one of each.

Page:

- Left: a palette in three collapsible sections (the open state is kept in localStorage). Agents: one item per agent. Logic: Start, If, End. Connections: one item per service. Drag an item onto the canvas.
- Canvas (SVG): drag a box to move it (snaps to 20 px). Every node has an IN port (left, middle) and an OUT port (right, middle); `start` has only OUT, `end` only IN. Drag from an OUT port onto another box to draw an edge. An edge from an If takes the free yes/no. Click an edge to select it; the Delete key removes it. The yes/no label of an edge from an If is a small toggle: click it to flip (the other edge takes the old value). Agent boxes show the agent name and its models; a `loop = N` agent shows a circular-arrows badge; a connection box is light green; `if` is a diamond; `end` is a circle.
- Settings window (a `<dialog>`, like the Agents and Models windows). It opens when a node is dropped, on double-click of a node, and with the gear icon on the selected node. Fields: Start: id, "Starts when" and the keys of the trigger. End: id and outcome (with a hint). Agent: id, agent, "Run the gate after this step" (`gate`), "Repeat until it passes, up to N rounds" (`loop`, 1 to 100). If: id, test (by label), op, value (a select, or a number field for a number test), a preview `if = "group == C"` and the hint "Draw two arrows out: yes and no." Connection: id, the service (read-only), target, Access ("Read only" or "Read and write"), "Read" checkboxes, and "Write" checkboxes (only for Read and write). The check errors of the node show in the window. Buttons: Cancel, Apply (changes the flow in the page; Save writes the file), Delete node.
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
- The runtime must send the SKILL.md of a ticked skill as prompt text to every model. Codex and cursor cannot load Claude Code skills themselves.
