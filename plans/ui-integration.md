# Plan: one `mush.toml` shape, a graph engine and `mush ui`

Status: approved 2026-12-09. Phases 1 and 2 are committed. Phase 3 is implemented in the working tree; final verification and commit are blocked.

## Why

The UI spike (`spikes/agent-ui/`, `server.py` 4,756 lines) edits a new `mush.toml` shape that mush does not read. The spike renames the old `[agents]` to `[models]`, replaces `[roles]` with `[agents.*]`, and describes flows as a graph. Today `mush/config.py` refuses these keys (`SECTIONS`, `config.py:26-47`) and the engine runs a linear `steps` list (`engine.py:155-179`).

The spike must not edit a file that mush cannot run. This plan makes the spike shape the only shape, and makes mush run it. It also moves the UI into the package, so the UI and the engine share one set of rules.

## Decisions

| # | Decision | Rejected alternative |
|---|---|---|
| U1 | Hard switch. One shape. `mush migrate` rewrites an old file after a yes and keeps `mush.toml.pre-migrate.bak`. (approved) | A dual-format period: two parsers, two sets of tests, for only 3 hubs. |
| U2 | The UI is `mush ui`, in the package `mush/ui/`. Standard library only. (approved) | A separate package: the rules would drift again, as they did in the spike. |
| U3 | This plan first. No code before approval. (approved) | — |
| U4 | `Model` replaces `Agent` as the concept for a provider + model pair. `Agent` means a job (prompt, skills, output, tools). `Role` goes. SPEC still has seven concepts. The flag `--agent` becomes `--model`; the old flag gives an error with the new name. | Keep both words for the old meaning: the same word with two meanings. |
| U5 | An agent may have a default `model`: one name, a list (the pool of a council) or `"winner"` (write agents only). A node `model` overrides it. This changes a spike rule: the README warns about `model` on an agent. | Spike rule (model only on the node): the callers outside a flow (`mush note`, `triage`, `digest`, `learn`, threads) have no node, and the built-in flows would need models written into every hub file. |
| U6 | A prompt file keeps its front matter `role:` (`mush/roles/write.md:2`). The engine picks the reply handler from it, so a "Customize" copy keeps its contract. A custom prompt with no `role:` gets the generic handler. | The handler from the agent name: a renamed agent loses its parser. |
| U7 | `output` is a prefix for custom prompts. A built-in role keeps its exact pattern (`prompts.py:19-37`). | `output` as a regex in the file: people would write patterns by hand. |
| U8 | Built-in flows are graphs in `mush/flows/builtin/*.toml`. A flow in `mush.toml` (`[flows.<name>]` with `nodes`) wins. `.mush/flows/` is removed. The UI shows a built-in flow read-only, and "Customize" copies it into `mush.toml`. | Keep `.mush/flows/`: a third place to look for a flow, and it is git-ignored. |
| U9 | Review `loop = N` stays a node key, not a cycle of edges. It means: review, fix by the nearest upstream write node, gate, recheck the fix diff. For a write node, `loop = N` means N attempts (`retries = N - 1`). | Back edges in the graph: round state and the "recheck the fix diff only" context would need new rules (`engine.py:906-944`). |
| U10 | Four node kinds are added to the spike: `approve`, `check` (a gate run, with `evidence`), `interview`, and node keys `red`, `keep_test`. They are needed by `fix` and `plan` today. | Drop them: `plan` and `fix` would lose behavior (`engine.py:587, 727, 875, 1070`). |
| U11 | A run reads the config once at start and keeps a snapshot in its run folder. Resume uses the snapshot. | Re-read at each resume: a UI save would change a run in flight. |
| U12 | Runs that are waiting, running or blocked at the switch cannot resume. `mush migrate` refuses while any exists. `mush migrate --stop-runs` stops them and unblocks their trees. | Convert old run state: step indexes do not map to node ids, and the config hash changes anyway (`runs.py:40`). |
| U13 | The tables `conditions.toml`, `connections.toml` and the `TRIGGERS` constant move into code (`mush/flows/`). The engine and the UI read the same table. | Hand-edited toml files next to the server: a test can appear in the UI that no code can run. |
| U14 | The UI helpers "Adapt" and "Gate assistant" call `mush.agents.call` with `Access.TEXT` (a container). The spike starts `claude -p` on the host (`server.py:3975-4066`). | Keep the host process: it breaks the rule "every agent call runs in a container" (SPEC Sandbox, plan D1). |

## Format map

Old keys are from `config.py` and `engine.py`. New keys are from `spikes/agent-ui/README.md` and `server.py`. "Auto" means `mush migrate` does it. "Person" means it asks the person.

| Old | New | `mush migrate` |
|---|---|---|
| `[agents.<n>]` model entry (`config.py:48`, `128-167`) | `[models.<n>]`, same keys (`server.py:62-64`) | Auto. A block replaces the inline entry. |
| `fallback = ["gpt"]` names (`config.py:156`, `engine.py:304-328`) | `fallback = [ { cli, model, ... } ]` inline entries (README Models) | Auto. The chain is flattened in the order `Flow.fallbacks` gives. Chains of chains become one list. |
| `escalate = "opus"` (`config.py:163`) | `escalate = { effort = "max" }` or a full entry | Auto. Only the keys that differ are written. |
| `[defaults] base_url`, `login`, `key_env` | Same | Unchanged. |
| `[roles]` (`config.py:16-17`, `29`) | `[agents.<name>]` with `prompt`, `skills`, `output`, `tools`, `style`, `model` (U5) | Auto. `prompt`, `skills` and `tools` come from the front matter of `mush/roles/<role>.md` (lines 2-5). |
| `roles.planner` | `agents.draft.model` and `agents.planner.model` | Auto. One role feeds two agents (`engine.py:58-60`). |
| `roles.judge` | `agents.judge`, `assess-judge`, `plan-judge`, `review-judge`, `check-judge` | Auto. Five agents get one model (`SOURCE`, `engine.py:58-60`). |
| `roles.propose`, `roles.review`, `roles.write` | `propose` and `investigate`; `review` and `check`; `writer` and `test-first` | Auto. |
| `roles.critique`, `assess`, `triage`, `learn`, `note`, `digest` | Same agent names | Auto. |
| `roles.write = "winner"` (default; `engine.py:755-772`) | `agents.writer.model = "winner"` | Auto. |
| A role that is not set | No block. The built-in default applies. | Nothing written. |
| `[flows] build = { council, agent }` (`config.py:51`, `194-215`) | `[flows.build]` with `council`, `solo_model`, `comments` next to `nodes` and `edges` | Auto. A table `[flows]` with inline values cannot sit next to `[flows.build]` (TOML). |
| `[flows.pr]` (`config.py:53`, `195-205`) | Same. It has no `nodes`. | Unchanged. |
| `steps = [...]` (`builtin/*.toml`, `.mush/flows/*.toml`) | `[flows.<name>]` with `nodes` and `edges` | Built-in: written by hand in phase 2. Override: auto when every step is a known kind; else person. |
| `[style] file` (`config.py:45`, `324`) | `[style] to_agents`, `to_user` | Auto. Both get the old value, so no agent writes differently. |
| (none) | `[skills] use`, `skills` on an agent | Auto. `use` lists the skills the migrated agents name. |
| (none) | `[hooks.<n>]` (`run`, `repo`, `timeout`), node `after`, flow `on_wait`, `on_end` | Nothing to migrate. |
| (none) | repo `protect` (`server.py:2743`) | Nothing to migrate. |
| (none) | Nodes `if`, `ask`, `connect`, `end` with `outcome`, `start` with `on` | Nothing to migrate. |
| `[sources.<n>] via`, `allow_agents` (`sources/__init__.py:96`, `204`; `config.py:280`) | The same names, now models | Auto. The names do not change. |
| `[repos]`, `[gate]`, `[gates.*]`, `[areas]`, `[mushers]`, `[workspace]`, `[sandbox]`, `[plugins]`, `[data]`, `[napkin]`, `[notes]`, `[clean]`, `[sessions]`, `[dev]` | Same | Unchanged. The spike never checked most of them: `mush.config` stays their only owner. |

### What the spike shape cannot express, and mush needs today

| Need | Where | Fix in the final shape |
|---|---|---|
| The person approves the plan (`--yes`, missing checks, group, areas) | `engine.py:727-753` | Node kind `approve` (U10). The Ask node cannot print the plan. |
| The planner asks questions in rounds; answers survive a resume | `engine.py:587-655` | Node `interview = N` on an agent node. |
| A gate run with no writer; its output is evidence | `fix.toml:3`, `engine.py:1070` | Node kind `check = true`, `evidence = true`. `gate = true` stays a flag of a write node. |
| Reproduction test: only tests change, the gate must fail; later the test must not change | `engine.py:875-894`, `fix.toml:7-8` | Node keys `red`, `keep_test`. |
| Review loop: findings, fix by the writer, gate, recheck of the fix diff | `engine.py:906-944` | `loop = N` on a `check` node (U9). |
| Writer is the council winner, else the least-used writer; never the planner | `engine.py:755-772` | `model = "winner"` (U5). The spike refuses a list on a write agent. |
| Which reviewer gets which job changes per run (T2 rotation) | `engine.py:953-956` | A council node with `jobs` and no `model` list draws members from the agent's pool, rotated by run id. An explicit `model` list pairs by position (spike rule). |
| Planner group NC or C, raised by a risky or large diff | `engine.py:916`, `946-948` | The If test `group` reads the planner's group, raised by `diff_group` once a diff exists (`engine.py:127-136`). |
| Solo run (`--solo`, `--agent`, `[flows] agent`) | `engine.py:1173-1191` | Solo: every council node makes one call with the solo model; no judge; a node with `solo = "skip"` is skipped (critique). |
| Failed critic or reviewer: ask again, then list "not checked"; `--yes` never accepts it | `engine.py:465-483`, `1109-1112` | `min_ok` fails the step below the count. Between `min_ok` and all, the engine keeps the "not checked" rule. |
| Reply contracts: `PLAN: GROUP`, `CRITIQUE:`, `CHECK:`, `VERDICT:`, `RESULT:`, `TEST:`, `DEPENDENCY:` | `prompts.py:19-37`, `engine.py:805` | U6 and U7. |
| Five judge prompts with five formats | `prompts.py:22-36` | Five judge agents (U5). One `judge` agent cannot serve them. |
| Callers with no node: `mush note`, `triage`, `digest`, `learn`, threads | `cli.py:363`, `sources/__init__.py:460`, `plugins/sessions.py:250`, `plugins/learn.py:137`, `plugins/threads.py:164` | Agent default `model` (U5). |
| Stamp, secret scan, weakened tests, areas check, lockfile install, napkin lessons | `engine.py:810-842`, `1104-1152` | They stay in the write handler and in `finish`. They are not config. |
| A Connect node that writes to Slack or Notion | SPEC Task sources: "mush never posts to Slack or Notion on its own" | Allowed at load; at run only Trello card (the `card` role) and GitHub work, each after a person's yes. |

The mock file is an example, not the truth. It maps the build plan to `builtin:planner`, but the engine writes the build plan with `draft` (`engine.py:659-671`). It lists two critics with two jobs, but the code has one critic with one job `PLAN CHECK` (`engine.py:65`, `673-697`). The built-in `build` graph follows the code.

## Phase 1: one format

Goal: mush reads and validates only the new shape. The flows still run linear `steps`. Behavior does not change.

Changes:
1. `SPEC.md`: Concepts (20-28), Config (64-127), Agents (300-363), Flows (365-392). Put the final shape and the node kinds (U10) in.
2. `mush/config.py`: `SECTIONS`, `models`, `agents`, `skills`, `hooks`, repo `protect`, style slots, flow tables, the graph check (a new `mush/flows/graph.py`, pure validation). Port the spike checks from `server.py:671-1514` (`model_errors`, `agent_errors`, `flow_errors`, `hook_errors`, `style_errors`, `skills_errors`, `repo_errors`). Keep `validate(data)` returning strings. Add `problems(data, root)` returning `Problem(where, message, item, field)`, which the UI needs (`server.py:126`). Checks that read the disk (a skill or prompt exists) go in `problems`, not in `validate`.
3. `Config.agents` becomes `Config.models`; `Config.agents` is the new job table. Change the 14 modules that read `config.agents` or `[roles]`: `agents/__init__.py`, `agents/api.py`, `cli.py`, `doctor.py`, `flows/engine.py`, `flows/runs.py`, `plugins/learn.py`, `plugins/sessions.py`, `plugins/threads.py`, `sources/__init__.py`, `sandbox/__init__.py`, `style.py`, `review.py`, `pr.py`.
4. `engine.agents_for(role)` (`engine.py:239-250`) reads `agents[<agent>].model` through a `ROLE_AGENT` table, which replaces `SOURCE`.
5. `mush/skills` resolution: `agents/skills.py` takes `name`, `project:<name>` and `global:<path>` (README Agents). A call stages the chosen skills in one temporary folder and mounts it at `/mush/skills` (today one fixed folder, `skills.py:19`, `agents/__init__.py:227`).
6. `mush/style.py`: two slots, `to_agents` and `to_user`; an agent's `style` picks one. `notes.sync_style` writes `to_agents` into `AGENTS.md`.
7. `mush migrate [--dry-run] [--stop-runs]` (new `mush/migrate.py`): reads the old file, writes the new text with `mush/tomledit.py` (see phase 3), shows the diff, asks, writes `mush.toml.pre-migrate.bak`. It refuses to overwrite an existing `.pre-migrate.bak`. It checks the result with `config.problems`. It refuses while a run is waiting, running or blocked (U12); `--stop-runs` marks them `stopped` and calls `stamps.unblock` for their trees (`engine.py:1096-1100`).
8. `mush init` writes the new header (`workspace.py:98`). `mush doctor` reads `models` (`doctor.py:39`, `127`).
9. A flow table with `nodes` is validated, but `start()` refuses to run it until phase 2: "graph flows run from phase 2".

Deleted: the old `[agents]` inline shape, `[roles]`, `[flows] x = {...}` inline values, `[style] file`, `SOURCE`, the flag `--agent`.

Tests: rewrite the config fixtures of 10 test files (`tests/test_flows.py:18-40`, `test_team_build.py`, `test_fallback.py`, `test_escalate.py`, `test_config.py`, `test_cli.py`, `test_agents_unit.py`, `test_local_state.py`, `test_sandbox_unit.py`, `test_sources.py`) with one helper `tests/helpers.py: write_config(models, agents)`. Add: each old key maps to its new key (a table-driven migrate test from the Format map); the flattened fallback order equals `Flow.fallbacks` for chains of two and three; `migrate` is idempotent on a new file; `migrate` refuses with a run waiting; `.bak` is not overwritten; every spike check that exists has a `config` test; a graph with a missing End, a loop of Ask options or an unreachable node is refused.

Done means: `uv run pytest` green on three OS in CI. `mush migrate --dry-run` run on copies of the 3 real hub files, then `mush doctor` and `mush build --dry-run` on each copy; the dry-run lines equal the lines from the old code (golden file taken before the change). A real run with real agents: not part of CI; run once by hand on one hub before phase 2 starts.

Risks: the same word `agent` with a new meaning (a missed call site gets the wrong table). Rename the property and make a wrong use fail at once with `KeyError: 'cli'`. A migrate that loses a comment: the tool keeps comments on moved keys and the `.bak` keeps the original.

## Phase 2: the graph engine

Goal: one path runs every flow from nodes and edges. Behavior of `plan`, `build`, `fix` and `review` does not change.

Changes: see "Engine" below. Files: `mush/flows/graph.py` (parse, join rules), `mush/flows/conditions.py` (U13), `mush/flows/nodes.py` or `mush/flows/nodes/<kind>.py`, `engine.py` (scheduler, `Flow` helpers, `finish`), `runs.py` (state keyed by node id), `builtin/{build,fix,plan,review}.toml` (graphs with `x`, `y`).

Deleted: `load_steps`, `kind_of`, `KINDS`, `execute`'s index loop, `describe`'s step switch (`engine.py:155-190`, `1154-1170`, `1259-1285`), `.mush/flows/` support, the `steps` key.

Tests: the 71 engine tests (`test_flows.py` 41, `test_team_build.py` about 30) keep their scripted agents. `Agents.role_of` (`test_flows.py:49`) reads `prompts.HEADERS`; keep that table. Add: join waits for every live branch; a dead branch from an If does not block a join; parallel branches run in parallel; resume skips done nodes; `--from <node>` clears that node and its descendants; Ask pick-one follows the option arrow; `--answer` fills a waiting Ask; `--yes` takes `default` and waits when there is none; an Ask in two parallel branches stores two pending questions; a run snapshot survives a change of `mush.toml`.

Done means: the four built-in graphs produce the same `describe` lines and the same call sequence (roles, agents, jobs) as the old steps in the existing tests, not only the same final state. `mush build --dry-run` golden file equal. A real build and a real fix with real agents on one hub: not in CI; run by hand and record it in the plan.

Risks: scheduler bugs in joins and dead paths (see Risks). `latest(key)` semantics change from "highest step index" to "highest completion `seq`" (see Engine).

### Phase 2 result: 2026-12-10

1. Built: graph scheduling, one handler per node kind (`mush/flows/nodes.py`), the four built-in graphs, run snapshots (`snapshots.py`), Ask answers (`--answer`), `--from <node>`, council merges (judge, all, vote) and limited Connect operations (`connections.py`). `load_steps`, `kind_of`, the step `KINDS` and `.mush/flows/` support are gone. Hooks, protect, on_wait and on_end stay validation only (phase 4).
2. Tests: 785 passed, 31 deselected (Docker tests not run); 753 before. New `tests/test_graph_engine.py` (25 tests). It compares the `describe` lines of the four flows and the build CLI output with `tests/fixtures/flows-describe.txt`, taken from the old code.
3. Added beyond the plan: custom flows from `[flows.<name>]` are found by the CLI, and `review` takes the resume flags.
4. Not done: a real build and a real fix with real agents on one hub.

## Phase 3: `mush ui`

Goal: `mush ui [--port 8790]` edits the real `mush.toml` of the workspace. It uses `mush.config.problems` for every check.

Module split of the spike `server.py` (the line numbers are the spike's):

| New module | From | Moves as-is or rewritten |
|---|---|---|
| `mush/tomledit.py` | `Block`, `Parsed`, `parse_text`, `render_body`, `put_new`, `rename_everywhere`, `retarget`, `atomic_write`, `save` (1515-2300, 2307-2740 helpers, 3586-3620) | As-is. Shared by the UI and `mush migrate`. Add a `base` digest re-check just before the replace. |
| `mush/config.py` | checks (671-1514, 2751-2840, 3132-3200) | Rewritten as phase 1. The UI keeps only the form logic. |
| `mush/ui/skills.py`, `prompts.py` | 133-670 | As-is. Paths read `Config.root`. |
| `mush/ui/gates.py` | gate edit and suggest (2307-2740, 3403-3585) | As-is. |
| `mush/ui/repos.py` | 2743-3400 | As-is. |
| `mush/ui/adapt.py`, `assist.py` | 3811-4505 | Rewritten: the model call goes through `agents.call` (U14). URL fetch and context building move as-is. |
| `mush/ui/state.py` | `state`, `apply*` (3653-3810) | Rewritten: reads `Config`, adds the active-run list. |
| `mush/ui/server.py` | `Handler`, `main` (4506-4756) | Keep the Host and Origin check (`4520-4526`). Drop `supervise` (the reload child) except behind `--dev`. |
| `mush/ui/static/` | `index.html` (3,853 lines), `icons/` | As-is. `models.toml` becomes a default catalog plus `~/.mush/models.toml`. |

Changes also: `cli.py` adds `ui`; the UI adds the node kinds of U10 and the `default model` field of an agent (U5); the Flow tab shows a built-in flow read-only with "Customize" (U8); `pyproject.toml` includes `mush/ui/static` in the wheel; `mush ui` offers to add `*.bak` to the ignore file (`mush init` does this for `.mush/`, `workspace.py:84-90`).

Deleted: `spikes/agent-ui/` (code, `conditions.toml`, `connections.toml`, `mock_mush.toml.bak`). The mock file and the icons stay as test fixtures in `tests/ui/`.

Tests: move `spikes/agent-ui/test_agent_ui.py` (25 tests) to `tests/ui/` and run them against `mush.config`. Add: `base` is required on every write (the spike skips the check when `base` is missing, `server.py:3717`); a save during a changed file gives 409; the UI refuses a file that `config.problems` says is old-format and names `mush migrate`; Adapt calls `agents.call` with `Access.TEXT` (a fake call, no host process).

Done means: `uv build` wheel contains `static/index.html` and the icons (checked by listing the wheel). `mush ui` started on a copy of a migrated hub: open each tab, save one change per tab, and see that `mush doctor` accepts the file and the diff touches only that block. Light UI checks only, as agreed for the UI work; no PR until the person asks.

Risks: a 3,853-line single `index.html` stays hard to review; split it only after the move.

### Phase 3 result: 2026-12-10 (implementation done; verification and commit blocked)

1. Implemented `mush ui --port 8790`, with a reload supervisor only under `--dev`. Split the server into `mush/ui/` modules. Extended the shared editor without a dependency on UI forms. Config checks use `mush.config.problems`. Writes require `base`, with a digest recheck before replacement and a 409 on conflict. Old files name `mush migrate`. The page includes agent default models, built-in flow customization, U10 controls, flow settings and active-run notices. Added the default catalog and `~/.mush/models.toml` overlay. Both assistants use `agents.call` with `Access.TEXT`.
2. UI tests improved from 16 failed and 9 passed to 63 passed. The focused UI, config, migration and graph checks passed: 210 tests. The full unit suite ran once: 844 passed, 31 deselected, 8 setup errors. All eight errors are in `tests/test_local_state.py`: `[WinError 206]` while creating session fixture paths. The required external base path is repeated in the encoded project directory, exceeding the Windows path limit. This is not the default-temp permission error covered by the resume exception. Stopped without a workaround or another full run. The shared tree includes four unrelated trail tests; those changes were not edited. No Docker tests or real model calls ran.
3. `uv build` succeeded once. The wheel contains `mush/ui/static/index.html`, all three provider icons and `mush/ui/models.toml`. Removed `dist/` after inspection. Started and stopped a test server on port 18891, using a fixture copy outside the repo. HTTP checks saved one change through each of nine tabs. Config validation and `doctor.files_check` passed after every save. Each config diff changed only the expected block. Prompt edits changed only their file. JavaScript syntax passed `node --check`. Visual browser checks remain: the Browser tool failed with a trusted-code-path error. Full `mush doctor` environment checks were not run.
4. Verified that the mock fixture equals `git show HEAD:spikes/agent-ui/mock_mush.toml` byte for byte. Kept the mock, icons and prompt fixture in `tests/ui/`. Removed spike code, catalogs and the backup from the working tree. The private working mock, skills and gates remain unchanged; four protected files were checked by digest. Git index changes failed: `Unable to create 'C:/Users/KozyrevRoman/orca/mush/.git/index.lock': Permission denied`. The tracked mock still needs `git rm --cached`; never delete or stage its private working copy. No commit, push, PR or merge was made. Unrelated trail changes and `.claude/` were left untouched.
5. Added beyond the module move: shared pure built-in agent defaults for validation and runtime. Customizing a built-in graph otherwise failed when its agents had no explicit workspace blocks. Helpers show phase progress because `agents.call` has no partial-text callback. Cancellation discards late results; it cannot terminate an active call through that interface. Verification differs from the plan: HTTP checks replaced visual interaction because the Browser tool could not connect. Remaining: resolve the path-length setup errors, complete visual checks, finish Git index removal and commit after a green suite. No report file was written into the repo.

## Phase 4: new features on top

Goal: the keys that the UI can already save have a runtime.

1. **Hooks.** `mush/hooks.py` runs `[hooks.<n>]` on the host with `subprocess` and the `timeout` (default 300 s), in the trail folder of the repo named by `repo` (else every repo the step changed). `after` runs after the agent step and before the gate (`engine.py:818-826`). A failure is a failed attempt; its output goes to the attempts log, like a failed gate. `on_wait` runs when a run stops as `waiting`; `on_end` when a run ends as `done`, `failed`, `stopped`, `rejected` or `blocked`, in a `finally`. A hook failure there is logged only. See open question 3 for trust.
2. **`protect`.** After each writer step, compare the writer's own diff (`agents.diff(since=before)`, `engine.py:800`) with `protect`. A hit fails the attempt; mush restores only those paths (a new `agents.restore(..., paths=)`). A hub trail has paths under `<repo>/` (`split`, `engine.py:373`). In a one-repo workspace `mush.toml` is in the tree, so the built-in default protects `mush.toml`.
3. **`--answer`.** `mush <flow> --resume <run> --answer [node=]<value>`, repeated for a check list or several waiting Asks. State: `data["pending"][node] = {question, answer, options}`. A terminal asks in place (`rt.ask`, `rt.confirm`).
4. **Triggers and Connect.** See open question 2. Default in this plan: the keys are validated and stored. At run, `connect` supports `trello` (card, after a yes) and `github` (`gh`), each after a person's yes. A `start` trigger other than `manual` runs only through `mush poll <flow>` (once; for cron or Task Scheduler), which reads the board or PRs through an agent with read tools, as `mush next` does. mush starts no daemon (SPEC Non-goals).

Tests: a hook runs in order, a failing hook fails the attempt and the writer retries, `on_end` runs after a crash in a node, `on_wait` runs once at a stop, `protect` restores a protected file and keeps the rest of the diff, `--answer` for radio, check and text, a Connect write node refuses `--yes`.

Done means: each feature has a test that fails without it (remove the call, see the test fail). `remind_every` works only while mush waits at a terminal prompt: a stopped run has no process. SPEC says so.

### Phase 4 result: 2026-12-10

1. Done: `mush/hooks.py` (trust in `.mush/hooks-ok`, no terminal means no run, timeout, per-repo cwd). `after` runs before the gate on writer nodes (a failure fails the attempt and the writer retries) and after other agent nodes (a failure stops the node). `on_wait` and `on_end` run in `Flow.execute` in a `finally`, also after a crash; their failures are logged only. `remind_every` runs only during a terminal prompt (`Flow.prompt`).
2. Done: `protect` (`agents.changed_paths`, `agents.restore(paths=)`); the one-repo default protects `mush.toml`.
3. Done: `--answer` for radio, check (comma list) and text, with several waiting Asks.
4. Done: `mush poll <flow>` (Trello through the configured source, GitHub through `gh`; one pass, a lock file, a seen-id file in `.mush/poll/`). A non-manual `start` trigger refuses a direct run. Connect `trello` and `github` writes ask a person; `--yes` does not answer.
5. Tests: `tests/test_phase4.py`, 26 tests. Removing the protect call, the `on_end` call, the `on_wait` call or the `after` call each fails tests. Deviation: `tests/test_graph_engine.py::space` got a `hooks` argument so tests write valid `[hooks.*]` blocks.
6. Not done: a real hook, a real Trello card and a real `gh` call (no real services in tests).

## Engine (phase 2 detail)

**Run state** (`runs.py`). `data["nodes"][id] = {status, seq, result}` with status `done`, `waiting`, `skipped`. `seq` is a counter that grows with each completed node. `latest(key)` (`engine.py:233`) returns the value from the highest `seq`, as it returned the highest step index. Loop and retry state (`loops`, `attempts`, `interview`, `interview_pending`) is keyed by node id instead of step index (`engine.py:781`, `912`, `592`).

**Scheduler** (`Flow.execute`). It starts the Start node. A node is ready when every incoming edge is resolved. An edge is resolved when its source is done and took it, or when it is dead. A node whose incoming edges are all dead is skipped, and its outgoing edges are dead (an If skips one branch). Ready nodes run in a `ThreadPoolExecutor`, as `gather` does (`engine.py:453`). A `Stop` from any node ends the run after running nodes finish. `Stop("waiting")` stores the node as `waiting`.

**Node interface.** One function per kind, in a table `NODES = {kind: fn}`:

```
def run(flow: Flow, node: dict, upstream: Upstream) -> Result   # Result: dict + optional branch
```

`Upstream` gives the results of the incoming nodes and `latest`. `branch` is `yes` or `no` (If) or an option text (Ask pick-one); the scheduler kills the other edges. Kinds: `start`, `agent`, `if`, `ask`, `approve`, `check`, `connect`, `end`.

**The `agent` kind** picks a handler by the `role:` of its prompt (U6). Existing code maps this way:

| Handler (role) | Old code | Notes |
|---|---|---|
| `draft` | `draft` `engine.py:659` | Writes `group`. `--group` wins (`engine.py:667`). |
| `critique` | `critique` `engine.py:673`, `plan_judge` `699` | One critic, job `PLAN CHECK`. Skipped in solo and for NC (`solo = "skip"` plus the If `group == C`). The plan judge is a second node with `merge = "judge"`, off in the built-in graph. |
| generic read, council | `ask`, `gather`, `judge` `engine.py:418-585` | `propose`, `investigate`, `assess`, `review`, `security`. Members in parallel, then `merge` = `judge`, `all` or `vote`. `vote` is new. |
| `writer`, `test-first` | `write` `engine.py:774-844`, `red` `875` | Attempts, gate, secret scan, hooks, protect, install. `loop = N` is `retries + 1`. |
| `check` (with `loop`) | `loop` `engine.py:906`, `first_checks` `972`, `recheck` `985`, `check_verdict` `998` | Round 1: jobs per member. Later rounds: one recheck of the fix diff. The fix calls the writer handler of the nearest upstream write node, keeping its writer (`engine.py:913`, `939`). No judge when every reviewer says LGTM. |
| `planner` with `interview` | `interview` `engine.py:587` | Asks through the Ask machinery. Answers stay in state. |

`approve` is `engine.py:727`. `check` (a gate with no writer) is `engine.py:1070`. `end` runs `finish` (`engine.py:1104`) for `done`; `failed` sets `failed`; `person` is `Stop("waiting")`.

**Councils and judges.** `gather_jobs` and `labelled` (`engine.py:465`, `518`) are reused. `min_ok` fails the step below the count; between `min_ok` and the full count the "not checked" list works as today. A judge node names `judge` (an agent) and `judge_model`; the five judge agents keep their formats.

**`--council` and `--solo`.** `council_for` (`engine.py:1188`) stays. In solo, a council node calls only its first member, or `--model`, with no judge. A node with `solo = "skip"` is skipped. `[flows.<n>] council = false` and `solo_model` work as `council` and `agent` do today.

**Sizes and groups.** The size S/M/L is already gone; the group NC/C is in code (`GROUPS`, `engine.py:64`). The built-in `build` graph has two If nodes: `group == C` before the critic, and `group == C` after the write, where the test uses the raised group. The review has two nodes: a solo `check` with job `break`, and a council `check` with jobs `break` and `task`. Both use `loop = 3`.

**Fallback, escalate, health, stats.** `Flow.call` (`engine.py:255-302`) is kept. It gets the model name and a chain made from the inline `fallback` entries. `health.subscription(spec)` works on an inline entry (cli and login, or api and key). `stronger` (`engine.py:330`) builds the escalate spec. Call records keep `agent` as the model name, so `mush stats` history stays; each record gets `node` and `as` (the agent name). `switch` lines name the node: `3. REVIEW (BREAK CHECK): ...` stays.

**Resume.** `mush <flow> --resume <run>` loads the snapshot and runs the nodes that are not `done`. `--from <node>` also clears that node and all nodes after it (their results and their loop, attempt and interview state). The input check (`runs.py:30-41`) keeps notes and repo commits. It no longer hashes the config, the flow or the prompts, because the snapshot holds them. If the live `mush.toml` differs, resume prints one line and keeps the snapshot: "settings changed since the run started; this run keeps the old ones; add --new to start a new run". The same command again (`engine.py:1208`) behaves the same.

## The UI and the file while a run is active

- **Read once.** A run copies the config, the used project prompts, the used project skills and the style files into `.mush/runs/<id>/snapshot/` at start. Prompts and styles are read at call time today (`prompts.py:44`, `style.py:59`), so without the copy a UI save would change a run in flight. Gate files (`hub:` Dockerfiles) are not copied: the gate cache key already includes their text, so a change is a new gate run.
- **What the UI shows.** A banner when `.mush/runs/*/state.json` has a run with status `running` or `waiting`: "N runs are active. They keep their settings. Your save applies to the next run." Editing stays allowed.
- **The disk check.** Every write sends `base` (the digest of the file). The server re-reads and compares just before `os.replace` (the spike compares once at the start, `server.py:3717`). A change gives 409 "the file changed on disk; reload the page". `base` is required.
- **The backup.** `mush.toml.bak` holds the version before the last UI save, one deep (`server.py:3608`). `mush migrate` writes `mush.toml.pre-migrate.bak`, which no save touches. For a deeper history the hub uses git; the plan adds nothing.
- **More editors.** The UI, a person's editor and `mush migrate` may write the same file. The UI never merges. A 409 means reload. A thread lock covers two requests of one server only. A second `mush ui` for the same file is allowed; the digest check is the guard.
- **What the UI never does.** It never runs a flow, a hook or a check command. It never reads a secret: `key_env` is a name only.

## Risks

| Risk | Impact | Mitigation |
|---|---|---|
| Scheduler bug: a join waits forever, or a dead branch runs | A run hangs or runs a node that must not run | Table-driven tests of dead-path rules; a node timeout; the run state names the waiting node in `mush status`. |
| Built-in graphs differ from the old steps in call order | Silent change of cost and quality | Compare the call sequence in the old tests (roles, agents, jobs), not only the end state. |
| A hook is RCE through a shared `mush.toml` | A teammate or an agent adds `run = "..."`; it runs on every machine | Open question 3: approval per machine. Never run a hook from a file that changed since the last yes. |
| A writer edits `mush.toml` or `.mush/` in a one-repo trail | The config of the next run changes | Default `protect = ["mush.toml"]` for a one-repo workspace; the writer's diff is already scanned. |
| `mush migrate` breaks a real hub file | A hub cannot run | Dry run first, diff, yes, `.pre-migrate.bak`, `config.problems` check of the result, test on copies of the 3 hubs. |
| An abandoned run keeps a tree blocked | Push is refused (`engine.py:1080-1087`) | `migrate --stop-runs` calls `unblock`; `mush status` shows blocked trees. |
| Global skills (`global:<path>`) copy files from the home folder into a container | Breaks "no home folder" (SPEC Sandbox) | Copy only the named skill folder, read-only, into the staging folder; list it in the run log. |
| The UI helpers need Docker | "Adapt" does not work without an engine | Show "needs the container engine" and disable the button; `mush ui` itself starts without it. |
| `agents.call` does not return partial text (the spike shows a live draft) | The progress view of Adapt is poorer | `Transcript` already streams lines (`agents/__init__.py:215`); pass them to the job. If not enough, show a spinner only. |
| The wheel misses `static/` | `mush ui` shows a blank page | A test lists the wheel. |
| Old `.mush/flows/*.toml` in a hub | The override is ignored | `migrate` converts it or names it as "person". |
| `output` is a prefix, so a custom prompt can start with a near match | A wrong reply is accepted | The first line must start with the prefix after the text before it is cut, as `from_header` does (`prompts.py:73`). The built-in roles keep exact patterns. |

## Decided questions

The person approved each recommendation below on 2026-12-09.

1. **Agent default `model` (U5).** It lets `mush note`, `triage` and the built-in flows work with no node, and it keeps the pool rotation. It changes a spike rule. Recommend yes. Without it, every hub file must repeat the models in every flow, and five callers outside a flow have no model.
2. **Triggers and Connect nodes now?** mush has no daemon. Recommend: validate and store the keys in this plan; run `trello` card write and `github` after a yes; start triggers only through `mush poll`, in a later plan. Slack and Notion writes stay refused (SPEC Writing back).
3. **Hook trust.** A hook in a shared `mush.toml` runs code on every machine. Recommend: the first run of each hook (its `run`, `repo`, `timeout` hash) asks once on a terminal and stores the yes in `.mush/hooks-ok` (local, git-ignored); with no terminal the hook does not run and the run says so. The alternative is to trust the file as the spike README does ("Only add commands you trust").
4. **Host helpers.** "Adapt" and the gate assistant through a container (U14) need Docker to be up. Recommend yes. The alternative, a host `claude -p` as in the spike, is faster to ship but breaks the sandbox rule.
5. **`--agent` to `--model` with no alias (U4).** Recommend a hard rename, as for the file. The old flag prints the new name. An alias keeps old scripts alive but leaves two names for one thing.
