# mush — spec v0

> You are the musher. Your agents are the team. Say `mush` and they run.

`mush` is a small harness that runs several coding agents as one team. You plug in any agent (Claude Code, Codex, Cursor, Z.ai, any API), give each a role, and run plain verbs: plan, build, fix, review, check. It works the same for a new project (0 repos), one repo, or many repos.

It replaces the Control Center (CC) kit. The CC grew one code path per council, rules in tool hooks that Claude and Codex run differently, and a hard dependency on Nix and WSL. `mush` keeps what worked (independent proposals, an anonymous judge, a gate before push, lessons from reviews) and drops the rest into optional plugins.

## Principles

1. **Seven concepts, few verbs.** If a feature needs a new concept, it is a plugin.
2. **One engine for every council.** Planning, coding, debugging and review are the same flow with different roles.
3. **Rules are enforced by mush and git, not by an agent's tool hooks.** Every agent gets the same rules.
4. **The gate decides.** No agent says code works; a gate run does.
5. **Any OS.** Windows, macOS and Linux natively. No WSL needed unless a backend needs it.
6. **Small.** Prefer an existing tool over new code.

## Concepts

| Concept | What it is |
|---|---|
| **Model** | A named provider + model pair you plug in, e.g. `sol` = Codex with GPT-6.1 Sol, `luna` = Codex with another model. One provider can give many models. One adapter contract: prompt + folder + access in; text + diff + tokens out. |
| **Agent** | A model + its skills and tools + the context it works on. A step of type agent sets them (type, task, skills, model); `model = "auto"` lets mush pick. |
| **Flow** | A sequence of steps, stored as a graph of nodes and edges (`nodes` in `mush.toml`). The built-in shape: ask N models in parallel → judge them anonymously → (you approve) → one model writes → gate. |
| **Step** | One unit of a flow: an agent, a gate, a QA check, an approve, a script. In `mush.toml` a step is a node. |
| **Context** | What a step gets: the task, the test goals, the memory it needs, and what it must know about repos, sources and limits (see Context pack). |
| **Workspace** | Where the code lives: 0, 1 or N repos. |
| **Gate** | A command that proves the code works, run in an environment backend. |
| **Area** | A part of the workspace with a lead musher: the whole workspace, a repo, or paths inside a repo. Areas nest. |
| **Task** | One piece of work the person gives, with an id: `T042`. It can have many runs (see Tasks). |
| **Debt** | A gap that we decided to fix later: `T042-D1`, from the task that found it. |
| **Issue** | A problem that was found and is not decided yet: `T042-I1`. The person makes it a task, a debt, or drops it. |
| **Calibration** | The routine that proposes changes to skills, prompts, flows, hooks and memory from the lessons and task logs; each change needs the person's yes. |
| **Note** | One rule, decision or debt in `memory/` (`notes/` before `mush memory migrate`), scoped to an area. Agents get the rules, decisions and debts of the areas they touch. |

### Team vocabulary

| Word | Meaning |
|---|---|
| musher | a person: you or a teammate |
| lead musher | the person who leads an area |
| team | your agents |
| lead dog | the judge |
| trail | a feature branch / worktree set |
| `.mush/` | local state: runs, cache, worktrees, data sets (git-ignored) |

## Verbs

| Verb | What it does |
|---|---|
| `mush init` | Create or adopt a workspace: empty folder, one repo, or a hub of repos. |
| `mush plan "<task>"` | Risk audit by the team, then an agreed plan with acceptance checks. |
| `mush build "<task>"` | Open a trail: one agent plans, others check the plan, another agent writes, the gate runs, and the team reviews and fixes the change until LGTM (see Build: plan, write, review). |
| `mush fix "<bug>"` | Diagnose the root cause, add a failing test, fix, gate. |
| `mush review <pr>` | Team reviews a PR; the judge verifies each finding and drafts the review comments to copy (`#<n> path:line:` blocks, also in the run's `comments.md`). When GitHub refuses the diff of a large PR, git makes it in the local clone. A review that cannot read its PR is a failed run of a task. |
| `mush pr [trail]` | Push a trail's branch and open its PR. First asks whether to run extra checks (see Pull requests). |
| `mush check` | Run the gates. A pass stamps the tree; push needs a stamp. |
| `mush lock` | Write `mush.lock`: each repo's commit and each gate image. |
| `mush team` | Show the areas, their leads and the hierarchy. |
| `mush note "<text>"` | An agent drafts a note from what was learned; you confirm it. |
| `mush notes [area]` | The generated index: one line per note. |
| `mush napkin [add <lesson> \| drop <id>]` | The lessons mush learned (`memory/napkin.md`, see The napkin). |
| `mush memory migrate [--dry-run]` | Move `notes/` to `memory/` with a backup, and check that no fact or lesson is lost (see The memory folder). |
| `mush memory lint [--last] [--script] [--dry-run]` | The memory lint (see The memory folder): on demand only when more than `[memory] lint_min` work runs ended since the last one. |
| `mush know "<question>" [--job J] [--file F] [--area A]` | What mush knows about a question, from the knowledge graph: decisions, facts, documents, earlier work and code. |
| `mush memory update` | Compare merged code and finished runs with what mush knows, and propose changes (see The knowledge graph). |
| `mush memory index` | Write `memory/index.md`: one line per active fact, by area. |
| `mush memory eval [file]` | How well the memory gives an agent the fact it needs, and at what prompt size: on a question set (`.mush/eval/memory.jsonl` by default, one `{"q", "areas", "expect"}` per line), it compares what a node gets today with the 5 best items by BM25. The result goes to `.mush/eval/memory-<time>.json`. |
| `mush sync` | Write the guide to the mush verbs and the active rules into one generated block of `AGENTS.md`, and the `mush` skill for Claude Code. `mush init` runs it too. |
| `mush next [area]` | Your next tasks from Trello, Notion meetings, Slack and chat, filtered by the areas you lead. |
| `mush health` | The subscriptions that are down after a usage limit or a broken login, in every hub (see Fallback). `mush health clear [subscription]` ends a mark. |
| `mush usage [models [days]]` | How much of each subscription is used: the 5-hour and 7-day windows, the pace and the reset times, in every hub (see Usage). `models`: how each model did each job class in this workspace over the last days (default 30), and the ranking changes the numbers suggest (see Model choice). |
| `mush migrate [--dry-run] [--stop-runs]` | Rewrite an old `mush.toml` in the new shape (see Agents: Migration of the file). Shows the diff, asks, keeps `mush.toml.pre-migrate.bak`. |
| `mush poll <flow>` | Read the flow's Trello or GitHub trigger once and start one run per new item; for a routine (a hook name, or the flow of a hook) on `routine.timer`, start it once. One pass, no daemon; run it from cron or Task Scheduler. `--dry-run` only says what it would poll. |
| `mush do "<task>"` | Free mode: one agent does the whole task in a trail, turn by turn; mush checks at the borders (see Free mode). |
| `mush run <routine> ["<input>"]` | Start a routine: a hook with `flow` on `routine.manual`, by the hook's name or its flow's name (see Events and hooks). |
| `mush goals <run>` | The test goals of a run and their last check; `mush goals set <run> <goals.toml>` changes them (a new version). See Events and hooks: Test goals and proof. |
| `mush ui [--port 8790] [--dev]` | Edit the workspace's `mush.toml` in a local browser. Active runs keep their settings. `--dev` enables the development reload supervisor. |
| `mush skills check <ref> [--review]` | The skill check of one skill (see Skills): `<ref>` is a name, `project:name`, `global:path` or a folder. It prints each problem of the script check and exits with 1 when there is an error. `--review` also runs the agent review (one model call); it never edits the skill. |
| `mush skills compare <ref> [--runs <run-id>/<step>,...] [--runs-per-input K] [--model <name>] [--yes] [--dry-run]` | The blind test of a skill change (see Skills): the old version (git `HEAD`) and the new one (the working tree) run K times (default 2) on 1-5 saved steps that used the skill; a judge scores the outputs under neutral labels, and a negative control (old vs old) checks the judge. It shows both, the scores, then which one is new, and asks keep or revert. The result goes to `.mush/skill-tests/`. |
| `mush clean` | Show what the container engine keeps that no mush run uses, and remove it after your yes (see Clean). Other verbs offer it after the work. |

Common flags: `--solo` (one model, no council), `--dry-run` (no model call), `--model <name>` (the model of a solo run; the old `--agent` is refused and names `--model`). Flow flags: `--yes` (approve the judge's plan; never a high security finding), `--area <area>` (the areas the task belongs to; the diff is checked against them), `--trail <name>`, `--resume <run>`, `--group NC|C` (build: the group of the change instead of the planner's). A stopped run resumes when you run the same command again. `mush status [run]` shows the runs and their progress.

## Config: `mush.toml`

```toml
[defaults]
base_url = "http://localhost:8787"     # e.g. a Headroom proxy; per-model value wins
model    = "auto"                      # every agent that names no model: mush picks it by the job class of the role

[models.claude]                        # a model: a provider and a model name
cli      = "claude"
model    = "claude-opus-5-5"
effort   = "high"
escalate = { effort = "max" }          # a stuck step: the same model, more effort
fallback = [                           # tried in order when it fails
  { cli = "codex", model = "gpt-6.1-sol", base_url = "http://localhost:8787/v1" },
]

[models.gpt]
cli      = "codex"
model    = "gpt-6.1-sol"
base_url = "http://localhost:8787/v1"
fallback = [{ cli = "claude", model = "claude-opus-5-5" }]

[models.grok]
cli      = "cursor"
model    = "grok-4.7-high"
login    = "wsl:~/.config/cursor/auth.json"   # only when not in the usual place
escalate = { cli = "codex", model = "gpt-6.1-sol", effort = "high" }   # a stronger model of another provider

[models.glm]
api      = "openai"
model    = "<model>"
base_url = "<endpoint>"
key_env  = "ZAI_API_KEY"

[models.luna]                          # same provider, another model
cli      = "codex"
model    = "<another codex model>"

[agents.draft]                         # a container: a prompt, skills, a reply format, tools and a default model
prompt = "builtin:draft"               # "builtin:<name>" (mush/roles) or a file next to mush.toml
skills = ["lean-code", "test"]         # see Skills
output = "PLAN:"                       # the first line of the reply; for a custom prompt this is a prefix
tools  = "read"                        # read | write
model  = "gpt"                         # writes the build plan (and the plan of `mush plan`)

[agents.critique]
prompt = "builtin:critique"
tools  = "read"
model  = ["claude", "grok"]            # a list is a pool: the council members, one call each

[agents.writer]
prompt = "builtin:write"
tools  = "write"
model  = "winner"                      # never the planner; "winner": the winning proposal's model, else the least-used writer

[agents.judge]
prompt = "builtin:judge"
tools  = "read"
model  = "luna"                        # an agent names a model, so the judge can be another model of the same provider

[agents.triage]
prompt = "builtin:triage"
tools  = "read"
style  = "user"                        # the reply is read by the person: see Style
model  = "glm"                         # cheap model: turns meeting notes and messages into tasks

[skills]
use = ["lean-code", "test"]            # the skills the agents of this workspace may name

[hooks.format]                         # a hook: When (on, match) -> Does (run: a host command, or flow: a flow); see Events and hooks
run     = "ruff format ."
timeout = 120                          # seconds; default 300

[hooks.sec]                            # a flow hook: a second review of login code
flow  = "review"
on    = ["agent.done"]
match = { files = "auth/**" }

[flows.build]                          # settings of a built-in flow; council on or off per flow
council    = true
solo_model = "gpt"                     # the model of a solo run; `--model` wins

[flows.fix]
council    = false
solo_model = "gpt"

[flows.review]
comments = "Japanese"                  # language of the drafted review comments (default English)

[flows.pr]                             # see Pull requests
extra_checks = "ask"
max_rounds   = 3
reviewers    = ["dana"]

[napkin]
max_lines = 40              # the lessons kept; the ones seen least and longest ago drop out first

[notes]
max_summary_chars = 160     # above it, a warning: the summary goes into every prompt of its area
max_body_bytes = 2048       # above it, a warning: split the note into linked notes

[style]
to_agents = "plain"         # what agents write to other agents: "plain" (built in), "none", a path, or an https URL (see Style)
to_user   = "~/.agents/style.md"   # what the person reads

[repos]                     # omit for 0 or 1 repo
api = { url = "github.com/acme/api", protect = [".env", "migrations/"] }   # protect: paths a writer may not change
web = { url = "github.com/acme/web", after = ["api"] }

[dev]
env = "mise"                # tools on the host for daily coding

[gate]                      # the default gate of every repo; this table is the target "linux"
env      = "docker"         # none | mise | pixi | nix | docker
image    = "Dockerfile.test"
timeout  = 1200             # seconds per check; default 3600
check    = ["ruff check .", "pytest -q"]   # one command, or a list that must all pass
services = "compose.test.yml"

[gate.windows]              # one more target: every target must pass before a stamp
env   = "mise"
check = "pytest -q"

[gates.web]                 # a hub repo's own gate, instead of [gate]
env   = "docker"
image = "Dockerfile.test"
check = "npm test"
```

Secrets are never in the file: only the name of an environment variable (`key_env`).

**One shape.** mush reads only this shape. An old file (`[agents]` with `cli` or `api` keys, `[roles]`, `[style] file`, `[flows] build = { ... }`) is refused with the line `run mush migrate`. `mush migrate` rewrites it (see Migration of the file). `mush.toml` is a base file: it holds no task, no data and no plan of a project.

**Model and agent.** A *model* is a provider and a model name: `[models.<name>]`. An *agent* is a container: `[agents.<name>]` with a prompt, skills, a reply format, tools and a default model. A flow node names an agent and may name another model. The word "agent" never means a model.

**Checks.** `mush.config.validate(data)` gives one text per problem and reads nothing from the disk. `mush.config.problems(data, root)` gives `Problem(where, message, item, field)` objects, and also checks the files: a prompt file next to `mush.toml`, and each skill reference. `mush doctor` and `mush ui` use the second one. The check of a flow graph is in `mush/flows/graph.py`.


## Mushers and areas

Areas tell the agents who leads what, so "what are my next tasks as lead of DB" has one answer.

### Many mushers (example: pv)

```toml
[mushers]
roman = { github = "romank-foxcale" }
a     = { github = "<login>" }
b     = { github = "<login>" }
c     = { github = "<login>" }

[areas]
backend = { repo = "backend", lead = "a" }
db      = { in = "backend", paths = ["db/", "migrations/"], lead = "roman" }
fe      = { repo = "web", lead = "b" }
infra   = { repo = "infra", lead = "c" }
```

```text
pv (workspace)
├── backend ─ a
│   └── db ─ roman
├── fe ─ b
└── infra ─ c
```

### One musher (example: mush itself)

Nothing to write. With no `[areas]`, the person in `git config user.name` (or `MUSH_ME`) leads the whole workspace. One line makes it explicit:

```toml
[mushers]
roman = { github = "romank-foxcale" }
```

### Rules

- **Who am I:** `MUSH_ME`, else the musher whose `github` matches `gh` login, else whose name matches `git config user.name`.
- **Where a change belongs:** the most specific area whose repo and paths match the file, as in `CODEOWNERS`. A file in `backend/db/` belongs to `db`; a file in `backend/api/` belongs to `backend`.
- **Hierarchy:** an area named with `in` sits under that area. An area with only `repo` sits under the workspace. The workspace lead is `[workspace] lead`, or the only musher.
- **No lead:** `lead` is optional. An area with no `lead` takes the lead of its parent area, and at the top the workspace lead. When a musher is deleted in `mush ui`, the `lead` of each area they led is removed, and `[workspace] lead` is removed when it names them.
- **Escalation:** a decision that leaves your area goes to the lead of the parent area. A change to `db` that also touches `backend/api/` needs `a`.

### What uses it

| Flow | Use |
|---|---|
| `mush next` | Your open tasks: plans, PRs, issues and cards whose changed paths, labels or `area` field fall in your areas. It also lists items in your areas that wait on another lead. |
| `mush plan` | Names the leads of every area the plan touches; each must agree. |
| `mush review` | Names the lead of each touched area as the human approver. |
| `mush build` / `fix` | Warns when the diff leaves the areas the task named. |
| agents in chat | `mush team --json` is the context an agent reads for "who leads X". |

`mush team --codeowners` can write a `CODEOWNERS` file from the areas, so GitHub requests the same reviewers.

Names in `[mushers]` are short ids; the file stores a GitHub login, never an email.

## Notes

Notes keep what the team decided and learned, so a new session does not start from zero. They are committed Markdown files in `memory/`: in the repo for 0 or 1 repo, in the hub for N repos. A workspace that has only `notes/` keeps using it until `mush memory migrate` (see The memory folder).

```markdown
---
kind: rule                # rule | decision | debt
area: db                  # omit for the whole workspace
status: active            # active | superseded (with superseded_by) | retired
summary: Every migration is reversible; a down step is required.
evidence: [backend/migrations/README.md]
related: [notes/db-engine.md]   # optional: notes this one depends on, explains or limits
---

Why, and the limits. A debt note names the condition for its removal.
```

| Kind | What it holds | How agents use it |
|---|---|---|
| **rule** | A short "always do / never do" | Its summary goes into every role prompt for its area. |
| **decision** | A choice and the reason for it | Read on demand from `mush notes`. |
| **debt** | A hack or a known gap, with its removal condition | Read on demand; listed by `mush next` for the area's lead. |
| **issue** | A problem that was found and is not decided yet (see Debts and issues) | In the role prompts of its area, as debts are. |

### Rules

- **Scope:** a change gets the rules of every area it touches and of their parents. A change in `backend/db/` gets `db`, `backend` and workspace rules, not `fe` rules.
- **Same for every agent:** mush puts the rules into each role prompt itself. `mush sync` writes them into one generated block of `AGENTS.md` for interactive sessions (Claude Code reads it through `CLAUDE.md`, Codex directly).
- **Mush first in chat:** an interactive agent picks a tool by matching the request against its skills, so a generic review skill or a personal assistant can win over mush. The generated block starts with a "Use mush first" table (job → verb, with the enabled plugins), and `mush sync` writes `.claude/skills/mush/SKILL.md` with the same table, so Claude Code's skill matching finds mush first. Sync rewrites that skill, never a `SKILL.md` it did not write.
- **An index first, the details on demand:** the generated block lists each active rule as one line, its summary and its note, and tells the agent to open the note when its work touches that area. When every line would not fit in 32 KiB (the most Codex reads of `AGENTS.md`), each area gets one line with its rule count and `mush notes <area>`; the workspace rules stay in full, and sync warns. Only when the workspace rules alone do not fit, sync refuses.
- **Learn as you go:** the guide tells interactive agents to offer `mush note` as soon as the person corrects them, or a command, a tool or an assumption fails in a way the repo did not show. A lesson then reaches every agent of the team through a note, after the person's yes, and not only one agent's private memory.
- **Review:** the review judge reports a finding that breaks a rule as `[RULE]` and names the note.
- **Ownership:** a new decision in an area needs that area's lead.
- **Strongest form wins:** when a lint or test can enforce a rule, mush offers to add that check; the note's evidence then points to the check.
- **Writing:** `mush note` drafts a note; nothing is written before you confirm. Review comments become rules through the `mush learn` plugin, each after your yes.
- **Checking:** `mush check` validates the fields and links, and warns when an evidence file changed after its note (from git history, no date field).
- **Links, one hop:** `related` names other notes by path. mush computes the back links, so one link shows on both notes. A rule line in a prompt or in `AGENTS.md` ends with `see also:` and the linked paths; mush never puts the text of a linked note into a prompt, so the prompt does not grow with the graph. `mush notes <path>` shows one note with its links in both directions and their summaries. A link to a missing note or to the note itself is an error; a link to a superseded note is a warning that names its successor.
- **Size:** `[notes] max_summary_chars` (default 160) and `max_body_bytes` (default 2048). A note above a limit gets a warning from `mush notes`, `mush sync` and `mush check`, never an error, so older notes keep working. Split a long note into linked notes.

### The napkin

The napkin keeps short lessons so the team does not make the same mistake twice. It is one committed file, `memory/napkin.md` (in the hub for N repos), one line per lesson: `- [<id>] <lesson> (seen <n>, last <date>, from <source>)`.

- **In, on its own (no question):** a lesson for each finding the build review judge confirmed, a lesson from a writer whose retry fixed what an earlier attempt broke, and lessons from accepted human review comments (`mush learn`). `mush napkin add "<lesson>"` adds one by hand.
- **Out:** every role prompt gets the napkin, the lessons seen most first.
- **Counting:** a lesson that comes back (the same words, or the judge names its `[id]`) counts again. At 2, mush suggests `mush note "<lesson>"`, which makes it a rule after the person's yes.
- **Size:** at most `[napkin] max_lines` lines (default 40); the ones seen least and longest ago drop out first. People may edit or delete any line (`mush napkin drop <id>`).
- It is not a note: `mush notes` and `mush check` skip it, and a run resumes after the napkin changed.

Dropped from the CC: the kit and project layers (mush's own docs ship with the package), the hand-kept index, blocking hooks, `verified_at`, and the glossary as a kind.

## Tasks

Plan: `plans/core.md` (A). A task is one piece of work the person gives: `T042` (no `.` and no `-` in a task id). Runs, PRs, debts (`T042-D1`) and issues (`T042-I1`) link to it. `mush/tasks.py`.

- **Where:** `[tasks] share = false` (default) keeps the files in `.mush/tasks/` (local). `share = true` keeps them in `memory/tasks/` (committed); they are not notes. `mush tasks share on|off` or the switch on the Sessions page moves the files once and writes the setting. An id is one more than the highest in either folder.
- **A file:** `T042.md`, front matter `id`, `title`, `status` (`open`, `hold`, `done`, `dropped`), `area`, `repos`, `from`, `runs`, `prs`, `debts`, `issues`, `related`, `start` and `due` (days that the person set), `created`, `closed`, `held` and `hold` (on hold since, and what it waits for), `goal` (what must be there at the end and what is not part of it, as the person agreed), then one paragraph: what was done and what was decided. Never chat or message text. `index.md` is generated.
- **The task of a run:** `--task T042` on `plan`, `build`, `fix`, `do` and `review`; else the open task of a run on the same trail; else the open task of the chat that starts the run; else (with `[tasks] match`, default true) the open task whose title holds at least 60% of the new task's words; else a new task. The run's `task_id` names it, and the run says which task it got. System flows, hook runs and routines get no task. `mush tasks move <run> <task>` moves a run.
- **A chat in a terminal of the app** (`chat.record`): when the person starts Claude Code in a new terminal, the first message that the agent works on makes a task and a `chat` run, so the work is on the Sessions page while it goes on. mush finds the chat by its process (`~/.claude/sessions`) and stores its id and a short title with secrets masked, never the text. After `/clear`, the next message is a new task; a chat opened again with `/resume` goes on with its task. A flow that the chat starts joins the task and gives it a better title; when the flow has a task already (`--task`, the same PR or trail), the chat moves there and its own task is dropped. When the person closes the terminal, the app asks if the work is finished ("Close task"); without a yes the task is in Review. PowerShell, Git Bash and Codex terminals make no task.
- **The start of a task** (`mush/chat.py`): a task with no runs has the button "Start", later "Continue". When it has only a title ("+ New"), the agent speaks first: it asks what the task is about, what is not part of it, and if it should interview the person first (`plan#interview`, grilling). It does no work before the person agrees to the goal, and saves it with `mush tasks goal <id> "<goal>"`. The task page shows the goal. Each chat that opens later is told to read it, and to ask before a step that is not part of it. This is an instruction to the agent, not a check in code. A task from the inbox starts with its handoff instead.
- **Groups** (`mush/recap.py`, a display rule; the task file keeps its status): **Open**: a run works or needs the person, or no run started. **On hold**: the person waits for something (`mush tasks hold <id> <what>`, or "Put on hold" on the Sessions page). It wins over the runs and the card, keeps the dates, and its runs do not count as "Needs you". It ends when the person ends it or a new work run starts on the task; to open its chat does not end it. **Review**: the work ended, well or not; the person goes on, puts it on hold or closes it, and one button closes all tasks where every run is done. **Closed**: only when the person closed or dropped the task, or `mush pr` opened its pull request. A run that is done, or a terminal that was closed, never closes a task. A run is `replaced` when a later `build` or `do` on the same trail is done (a `fix`: only by a `fix` with the same name; a `review`: by a later review of the same PR). A replaced run needs nobody: gray tag, not on Home.
- **Summaries** (`mush/tasksummary.py`, role `task-summary`): while the pages or the app are open, one light text call writes the summary of a closed or finished task from its chats (the words of the person and the agent only, secrets masked, never stored) and the results of its runs. A task that the person closed is due at once; one that is finished but not closed, after its chat was quiet for a day. The same call proposes at most 3 lessons and 3 open problems, which wait in the newest run as proposals. mush never replaces a summary that a person wrote or changed. It writes its own again after the task went on. Tasks that closed before the first start: `mush tasks summarize --all`. `[tasks] summaries = false` turns it off.
- **Proposals** (`mush/proposals.py`): a lesson or a debt that an agent proposed with nobody to ask stays in its run. The task and the run show it with Keep and No; Home only counts what each task needs (runs that wait, lessons, debts, issues) and links to the task: a kept lesson goes to the napkin, a kept debt becomes a debt of the task. A line that starts with the id of an existing debt or issue is a note about it, never a new item.
- **Recap** (`mush/recap.py`): for a run that waits, is blocked or was interrupted, the Sessions page shows its goal, what it did so far, why it stopped, and later runs of the same task or trail (the work may be done already). It comes from the saved state, with no model call. "I do not need this run" marks the run as stopped; `--resume` still continues it.
- **Names** (`mush/names.py`): a run and a task have a short name for the person; no agent gets it. `--name "<name>"` on `do`, `plan`, `build`, `fix` and `review` names the run and a new task (at most 80 characters); the guide of `mush sync` tells the chat agent to give one. Without it: the first sentence of the task text, at most 70 characters. `mush tasks rename <task or run> [name]`, or Rename on the Sessions page, changes it; an empty name brings the automatic one back. A rename of a run is the file `name` in its folder. A named task keeps its first prompt line as `prompt`, so a new run still matches it.
- **PRs:** a pull request means the task is done. `mush pr` finds the task of the newest work run of the trail and the parts its runs left (`## Left for later`: `- <part> -- why: <reason> -- fix when: <condition>`, kept in the run as `left`). A part with no reason stops `mush pr` before the push ("later is easier" is not a reason; do it, or give one). The parts are shown before the push; when the PR opens, each becomes a debt of the task (`source: pr`, its reason in the body), `<repo>#<n>` is added, and the task is `done`.
- **Commands:** `mush tasks [--all] [--json]`, `show <id>`, `source <id>` (the Slack thread, Trello card or Notion page of a task from the inbox, read now), `new <title>`, `goal <id> [text]`, `close <id> [summary]`, `hold <id> [what it waits for]`, `drop <id>`, `open <id>`, `move <run> <id>`, `migrate [--dry-run]` (one task per trail, or per run with no trail, for runs that have none), `share on|off`.
- **The task log** (`mush/tasklog.py`): `.mush/task-logs/<task>.jsonl` (local), one line per ended run, written at the end of the run, so the numbers stay after the run folder is cleaned: time (start to end, and in model calls), calls, tokens, per step (calls, seconds, tokens, models, skills from the run snapshot), per model, hooks, gate fails, proof fails, review findings, issues, debts, fixes, lessons, stuck, switches, and `person`: how many times the run asked the person and got an answer (each answer is also in the run, `person_asks`). `mush tasks log <id> [--json]`. `mush tasks migrate` writes the lines of the old runs.
- **The Home page** (`mush ui`) opens first and shows the Timeline (the link `#timeline`). Sessions and the Inbox are their own menu entries.
- **The Timeline** (`mush/timeline.py`, `/api/timeline`) shows each task, each Trello card where the person is a member and that has no task, new Slack and Notion topics, and the events of the person. Dropped tasks and `T000` are not shown.
  - **Days:** a task with a card has the start and due date of the card in Trello; another task has `start` and `due` of its file. With no start, the bar starts on the day of the first run; with no deadline, it goes on until today. Done work ends on the day it was done. Items with no days are in the list at the right.
  - **Events** (`mush/events.py`, `.mush/events.json`, local): a meeting, a release or another thing that happens on a day: a title, a day, and when needed a last day, a time, a note and a link. `+ Event` on the page adds one, and so does "Add to timeline" on an inbox topic that is no work. After its last day an event is done.
  - **State:** a run that works or needs the person wins, then the list of the card, then the group of the task.
  - **Drag** a bar to move it, an edge to change the start or the deadline, an item of the list onto a day, or a bar onto the list to remove its days. The arrow keys move a bar; with Shift they change its deadline. A topic that is dragged onto a day becomes a task, or an event when the check says it is one. A click opens the item in Sessions or in the Inbox.
  - **Trello:** a change of a card is sent after 6 seconds, in which the person can undo it. mush keeps the time of day. It writes nothing when the dates changed in Trello since the last look, and it needs the write token; without it, bars of cards are fixed. The page reads the dates again when the last look is older than 5 minutes.
- **The color of a run** (`mush/outcome.py`) on the Sessions page says what the run reached, not how it ended. Green: done, or every check passed and only the person's last yes was missing. Green with a dashed border: it made something, but its checks did not finish. Grey: it ended before it made anything, or a later run did the work. Red: a check failed, the agent was stuck, or findings are open. A closed or interrupted run follows the same rule, and its status does not change.
- **The Sessions page** (`mush ui`, Sessions; the link `#tasks`, and `#activity` for the runs). A switch at the top of the list has two views: "Tasks", which opens first (open tasks first, each opens to show its runs; a running or waiting run is marked on its task; runs with no task, such as hook runs and routines, are "Other runs"), and "Runs" (every run, running and waiting first). Under the search box each view has filters with their counts: All, Needs you, Running, Open, For review and Closed for tasks; All, Needs you, Running, Did not finish and Done for runs. A task that needs the person says why in the list (runs that wait or did not end well, lessons, debts, issues; `needs` in `/api/tasks`), and the counters of Home open these filters. A task shows what waits for the person, its totals, summary, runs, debts and issues, with Close, Drop and Open again. "Continue" opens the agent chat of the task again in a terminal, also after the task ended (`mush/chat.py`): `claude --resume` with the chat that started the newest run (`caller` in the run state). When no log of such a chat is left, a new chat starts that reads a brief first, and the person's message is the next step. Code writes the brief to `.mush/chats/<task>.md`: the task's summary and the results of its newest runs. The chat's id comes from the workspace and the task, so the next Continue opens it again. In the app it is a terminal next to the page, and a chat that is open already is shown, not opened twice. Each Continue is a new run of the task, with the flow name `chat` and `continues` (the run before it). Its steps are read from the log of the chat, from the click to the next Continue; mush stores no text of it. It shows as running while the chat is open and its log changed in the last 10 minutes, or while a flow that it started works. Its map (`mush/chatmap.py`) is what really happened: one node for the chat, split only where it started a flow, and one node below for each of these flows, for example "plan flow", with the state of that run; a click opens the run. The task shows a graph of all its runs (`drawTaskMap` in the page). The chat is a bar at the top, and each flow is a box below the chat that started it, with one arrow down. Time goes from left to right, then to the next line, where the bar goes on. In the box are the steps that really ran, from top to bottom, also when a check failed and the agent worked again (`mush/flowsteps.py`: from the events of the run, with no model call; a run of more than 14 steps shows its first and last ones). A step that is empty did not end, or nobody answered it. A run that a trigger started is the last step of its parent's box. Runs with no known chat are below a dashed bar. A run that a chat of this task started for another task has a dotted border and the id of that task. The list shows the runs of a task from the oldest to the newest; a run that was started from another run (a trigger, a branch, or a flow of a chat; `chatmap.parents`) is indented below it. Continue uses the same run again while its chat is open, or when nothing was said in it. The "After" node of the earlier run ends at the person's next message. "Resume the run" shows only when the newest run did not end, and runs its `--resume` command. A run shows its steps, its flow map (the drawing of the Flows canvas, scaled to the panel), test goals, events, tokens, what each step knew, and Move to another task. The "⋯" menu has the share switch and Make tasks from old runs. A run whose mush process is gone but whose file says `running` shows as "interrupted" with its `--resume` command (`owner` in the run state: the process token; `runs.shown_status`).

## Debts and issues

Plan: `plans/core.md` (B, B2). `mush/debts.py`. Both are notes in the memory folder with an id from their task: a debt `memory/debts/T042-D1.md` (a gap we decided to fix later), an issue `memory/issues/T042-I1.md` (a problem found, not decided yet). Extra keys: `id`, `from_task`, `files` (globs), `fix_when` (a debt), `source` (an issue: agent, person, gate, review, bug after push, drift), and when closed `closed` (`fixed`, `dropped`, or for an issue `debt`, with the date), `fixed_by`, `debt`, `from_issue`. An open one is `status: active`; a closed one is `status: retired`. The note check wants the id to match the file name and `from_task`.

- **From a reply:** a writer or the free agent ends its reply with `## Issue` (`- <problem> -- files: <glob>`), `## Debt` (`- <gap> -- fix when: <condition> -- files: <glob>`) and `## Fixes` (ids). An issue is saved on its own (it records a fact) and raises `memory.change`. A debt raises `memory.change` with the built-in `yes-on-memory`: the person says yes (`--yes` keeps it); with nobody to ask it stays in the run (`proposed_debts`). The ids in `## Fixes` are closed as fixed by the run's task when the run ends done.
- **From `mush pr`:** a finding the person accepts as a known limit becomes a debt of the trail's task, with the reason.
- **By hand:** `mush debt add <task> <text> [--fix-when X] [--files G] [--area A]`, `mush issue add <task> <text>`, `show`, `fixed <id> [task]`, `drop <id> [why]`, `mush issue debt <id> [--fix-when X]` (the person carries it as a debt), `--all`. `mush debt migrate [--dry-run]` moves the old debt notes (no id) to `T000-D<n>`; task `T000` holds them, and links to them are rewritten.
- **Fix now** (`mush/fixnow.py`, `mush issue fix <id>...`, `mush debt fix <id>...`, "Fix now" on a task and on the Knowledge page): one separate agent checks and fixes the selected items in a `do` run, with the gate, the review and the person's yes. Issues of one task stay in that task and on its branch; debts, and issues whose branch is merged, get a new task. The agent gets each item in full, the part of the reply that found it, the task's summary and the files that the branch changed. It must check first that the problem is real. An item closes only when the run ends done, changed something and names it in `## Fixes`. An item in `## Not a problem` (`- <id> -- why: <reason>`) stays open with that reason (`refuted`) until the person drops it. Items about files that no trail has (the memory of a hub, `.git`) go to the chat of the task. "Make a task" makes a task for later; its runs always get the item.
- **To the work:** open debts and issues of a task's areas go into the role prompts (`notes.PROMPT_KINDS`).

## Calibration

Plan: `plans/core.md` (E). mush proposes changes to itself from its records, and changes nothing without the person's yes.

- **Detectors** (`mush/detect.py`, code, no model) read the task logs and the memory: gate (the same first failing line in 2 or more runs), bug after push (a `fix` run that changes files of a task done in the last 14 days), asks (3 or more answers of the person in one task), drift (goals the goal judge says are not met; files outside the areas), model (3 or more failed calls of a step in 30 days), words (a word in 3 or more task titles that the dictionary, the memory, the repos and the areas do not know; a word an agent asked about), skills (the workspace's own skills: failed in 3 or more runs, or unused for 30 days), hooks (10 or more runs and never failed; 3 or more fails), debts (open for more than 30 days) and issues (waiting for more than 7 days). `mush calibrate findings`.
- **At the end of each run**, the gate and bug-after-push detectors save an issue of the task (once each).
- **The system flow `calibrate`** (script, the step of type `calibrate`, role `calibrate`, reply `PROPOSALS: <n>`, Approve): `mush calibrate` makes one proposal per new finding (`--script`: no model call; each finding is its own proposal). A proposal names the part, the change, the number it should improve, and when it can an exact edit: `word <word> | <meaning>`, `lesson <text>`, `toml <dotted.key> = <value>` or `replace <path>` with `<<<` old `===` new `>>>`.
- **The person decides** in the UI (the Calibration page) or in chat (the chat agent runs `mush calibrate list`, shows each proposal, and runs `mush calibrate yes <id> [--means X]` or `no <id> [why]` only on the person's answer). A yes applies the edit; a `toml` edit that makes `mush.toml` invalid is refused and the file is put back; a `replace` must match exactly once; an edit of a file outside the workspace (a built-in part) is written to `.mush/calibration/upstream/<id>.md` for a mush pull request, never made. `mush calibrate undo <id>` puts the old value or text back.
- **The effect:** each applied change keeps its number before; after 10 more tasks with an ended run mush computes it again and marks a change that made it worse. A number mush cannot compute (a word, the uses of a skill) is "not measured".
- State is local, in `.mush/calibration/`: `pending.json`, `changes.jsonl`, `upstream/`, the reports.

## The Home page

Plan: `plans/core.md` (F). The first page of `mush ui` (`mush/ui/dashboard_api.py`): sections that fold (the browser remembers which): Tasks (counters that open their list: Open tasks, For review, Needs you as "open or review | closed" tasks with a waiting run or something to decide, Knowledge to decide, Open issues), Inbox (new topics for you, for your team, and other news), the Timeline, Debts and issues (by age, with Fixed, Drop and Make it a debt), Health per week (tasks, the person's answers per task, first-try gate, proof fails, review findings per run, tokens per task), Calibration (the proposals that wait, the last changes and their effect) and How each part performs (skills, hooks and models from the task logs).

## Company knowledge

Plan: `plans/core.md` (step 8). The person's routines (Notion, GitHub, Slack) write company facts through `mush/company.py`: a note `memory/company/<name>.md` with `kind: company`, `summary`, `source` (a link or an id), `since` (YYYY-MM-DD), an optional `area`, and a body of at most `[notes] max_body_bytes`, in our own words, never the source text. A changed fact supersedes the old one. The memory search finds company facts like decisions.

## Task sources

`mush next` collects tasks from where the team actually puts them. Each source returns items as `{id, title, link, source, area?, assignee?, due?, status}`.

**With an API key, code reads the source and no model is called** (`mush/apps/`): Slack, Trello and Notion, when `via` is `auto` and the key is set. A key comes from the environment or the password store (`mush key set <NAME>`), and only goes into a request header.

| App | Key | mush uses it to |
|---|---|---|
| Slack | `MUSH_SLACK_TOKEN` or `NEWS_SLACK_TOKEN` | read; files need the permission `files:read` |
| Notion | `MUSH_NOTION_TOKEN` or `NEWS_NOTION_TOKEN` | read the pages that are shared with the integration |
| Trello | `MUSH_TRELLO_KEY` and `MUSH_TRELLO_TOKEN`, or `NEWS_TRELLO_KEY` and `NEWS_TRELLO_TOKEN` | read |
| Trello | the same key and `MUSH_TRELLO_WRITE_TOKEN` | change cards (see Cards) |

**Accounts and shared sources** (`~/.mush/connections.toml`, `mush/connections.py`): each person sets their accounts, sources and models once on their computer, and names the projects that use each one. A shared model (`[models.<name>]` with the keys of a model, and `projects` or `all = true`) joins the `[models]` of these projects when mush loads `mush.toml` (`config.with_shared`); a model of the project with the same name wins. A new project uses the models with `all`. The file holds the names of the keys, never a key. `mush connections` shows it.

```toml
[accounts.slack-foxcale]              # a second Slack workspace; the default account is [accounts.slack]
app   = "slack"
token = "MUSH_SLACK_FOXCALE"          # the name of the key: `mush key set MUSH_SLACK_FOXCALE`
me    = "Aki Tanaka"                  # your name and teams, for each Slack source of this account
teams = ["@ai-team: search"]

[sources.dev-chat]
kind     = "slack"
account  = "slack-foxcale"            # none: the default account of the app
channels = ["#dev"]
projects = ["C:/code/shop_mush"]
# teams  = ["@shop-team"]            # Slack: other teams than those of the account
```

- The keys of the table above belong to the default account of each app, so they work with no file. A Trello account has `key`, `token` and `write_token`.
- `[sources]` in `mush.toml` still works, for sources that the team shares. It wins over a shared source with the same name, and it can name an `account` too.
- A source that names an account is read only with the keys of that account, never through a connector of a model, which can belong to another account.

Without a key, `mush next` reads a source **through an agent that has the connection** (`via`). mush gives that agent a fixed prompt and the JSON schema above, allows only the connector's read tools, and checks the reply against the schema.

| `via` | Where the connection lives |
|---|---|
| `auto` (the default) | mush picks a Claude model for each call: the order for its job class (`mush next`: light), the used share of each limit and its reset time (`mush.pick`). Only Claude models can use the connectors today, so when the Claude limit is reached, no other provider can take over |
| `claude` | claude.ai connectors in the user's Claude account |
| `gpt` (codex) | MCP servers in `~/.codex/config.toml` |
| `grok` (cursor) | MCP servers in Cursor's `mcp.json` |
| `mcp` | mush itself connects to an MCP server URL (later; for API-only agents) |
| `api` | mush calls the app's API with `token_env` (later) |
| `paste` | no connection: the user pastes notes or messages into chat; `triage` reads them |

Many apps run an official remote MCP server (Trello, Slack, Notion, Linear, Atlassian, and others), so one server can serve Claude, Codex and Cursor users alike. `mush doctor` lists, per source, which agent can reach it.

```toml
[sources.trello]
via     = "claude"
board   = "<board URL>"
labels  = ["AI"]                      # only cards with one of these labels, and your own cards; none: every card
area_by = "label"                     # label "db" → area db; or "list"
# card_lists = { doing = "In progress" }   # other list names; keys: todo, doing, review, done

[sources.notion]
via      = "claude"
meetings = "<database or page>"       # meeting notes with action items
since    = "14d"

[sources.slack]
via      = "claude"
channels = { "#pv-db" = "db", "#pv-backend" = "backend", "#pv-fe" = "fe" }
mentions = true                       # messages that mention you, in any channel
since    = "7d"
```

Only the read tools of each connector are allowed in a collect call. Writing back (a Trello card) is a separate call with only that write tool, after your confirmation.

| Source | Structured? | How an item gets its area |
|---|---|---|
| Trello | yes | card label or list; members give the assignee |
| Notion meetings | no | `triage` extracts action items, owner and area |
| Slack | no | channel map first; else `triage` |
| Chat with you | — | you say it; the agent runs `mush next --add "<task>" [--area db]` |

### How `mush next` works

1. **Collect** from every source: one read-only agent call per source, in parallel, each reply checked against the schema.
2. **Triage** the unstructured items (Notion, Slack) with the `triage` role. It gets `mush team --json` and returns tasks with area and owner, or nothing. It also links duplicates: the same task in a meeting, a Slack thread and a card becomes one task with three links.
3. **Filter** by your areas. Show three groups: *yours*, *in your areas but owned by someone else*, *waiting on your parent lead*.
4. **Show** each task with its links. Nothing is written anywhere.

### The inbox: Slack, Trello and Notion

`mush run slack-inbox`, `mush run trello-inbox` and `mush run notion-inbox` (also "Run now" in the Flows tab, the check buttons of the Inbox page, and `mush poll <name>` for a timer) are built-in routines that tell the person what is new in one app (`mush/inbox.py`, one role each). They only read. Each app has its own check, file and lock, so the checks can run at the same time.

- **Code reads, a model summarizes.** The check needs the API key of the app (above). Code finds what changed and its text; text calls with no tools (job class judge, `model = "auto"`, 8 items in a call, 3 calls at a time) return for each item a title, a summary, what the person must do (`todo`), the news in named parts (`parts`), the important days (`dates`), who it is for (`me`, `team`, `other`) with the reason, and what it can become (`task`, `event`, `lesson`, `debt`, `issue`, `info`), the deadline (`due`) and the days of an event. Code sets the id, the link, the time and the people.
- **Settings.** Trello reads the `board` (with `labels`) and Notion the `meetings` page or database of each source. Slack has `channels`, `me` (the person's name) and `teams` (free text such as `@ai-team: search, ranking`). Both only tell the model who the person is, for all three apps. `via` and `allow_agents` limit which models see the text.
- **Slack:** every thread with a new message, also an old thread. Files (text, HTML, Word, Excel, PowerPoint), canvases, linked Notion pages and linked Trello cards (description, checklists, last 30 comments, names of the attachments) are read too, at most 60 000 characters each. The topic keeps their key points (never the text), a link to the document and to its message, and says when a document was read in part or not at all. A file that the key may not open is tried again at each check.
- **Trello:** one topic per changed card. With `labels`: only cards with one of them, cards of the person, and comments that mention the person. Without: also one topic "Board progress" with the counts of all other changes.
- **Notion:** one topic per page that was made or edited, with its comments. Notion does not show what changed in a page, so the summary covers the page. **The first check reads every page**; pages older than 7 days are in their own group and do not count as news.
- **Time:** each channel, board or page has its own last check; the first one reads 7 days (Trello: 3). It moves only when everything was read and has a summary. Each group is saved at once, and an item that is saved is not summarized again, so a stopped check continues. The page shows a progress bar, says which places are checked for the first time, and afterwards how many topics came from each place.
- **Knowledge** (`mush/knowledge.py`, role `inbox-knowledge`): after a check, one text call compares the new topics with the active facts. **mush saves a decided fact by itself** and the person says when one is not right (`wrong`): the fact is retired, or the person's text replaces it, and the model does not find it again. Undo brings it back. A decided fact that changes a known one replaces it, also without a question. mush asks only when the fact has a reason in `ask`: the model sees a contradiction that the dates do not settle, or a high risk (security, data, money, law, a change of direction), or code finds one (`knowledge.doubt`: it changes a rule or the person's own words, or the known fact is newer). An open fact from before these answers is judged again at the next check (`knowledge.unjudged`). Two kinds are not saved: a fact that is only proposed (`waiting`; a later topic that decides it settles it), and any fact while a run works or waits, because a changed memory stops that run from continuing (`held`; mush saves it at the next check or when the Inbox page opens). A saved fact is a company fact with its source and the links to the document, its message and the topic. With `[memory] update = "ask"` or `"off"` nothing is saved by itself.
- **The Inbox page** shows the topics of all three apps in one list, with filters for whom (`For you`, `For your team`, `Other news`) and for the app, and one topic at a time next to it: what to do first, then the news in parts, the days, the linked Trello cards, the facts and the files. A topic from before the parts shows its summary and can be read again. **Check now** checks every app that was checked before, all at the same time; the menu next to it has the check, the last result and the problems of each app, and starts a first check. With the filter Trello there is also the view Cards (below; the link `#cards`).
- **What the person can do with a topic.** **Work on it with an agent** makes a task and opens its chat. First code reads the source again (`inbox.prepare`); a model writes a new summary only when there are newer messages, a document that was not read before, or no parts yet. The chat gets a handoff in `.mush/chats/<task>.md` (`inbox.handoff`): what to do, the parts, dates, notes, key points of the documents, proposals, known facts of the area, what was not read, and links to other places. `mush tasks source <id>` prints the full source as it is now; mush never stores it. The first chat of such a task starts by itself: it reads both, says what it understood, proposes the first step and changes nothing before the person answers. **Add to timeline** (`inbox.plan`, `inbox.add`): work becomes a task with its deadline, a meeting an event; there is no form when the day is known, or for work with no day, and the message offers Undo and Edit. **Done** removes the topic. Under "⋯": add with changes, **Report a problem** (an issue; on Home it can become a debt), write a fact, read it again. Topics for the person with a day from today on are offered once, all together. A newer reply brings a handled topic back, and so does the removal of what was made from it. A debt or an issue with no task goes to `T000`.
- **Ask, or add what you know** (`inbox.question`, role `inbox-ask`): one text call answers from the thread, card or page, which code reads again with its links, and from the known facts. What the person tells is kept as a note of the topic. The question and the answer are never stored, and nothing is written to the app.
- **Stored:** `.mush/inbox/<app>.json` (local). A handled topic is deleted after 90 days.

### Cards: Trello follows the work

`mush cards` and the Cards view (Inbox, Trello) compare the Trello board with the pull requests (`gh`) and the tasks (`mush/cards.py`). Code decides, no model.

| When | On the card | Asks first |
|---|---|---|
| a run of a task with a card changes code | To Do → In progress; the person as member when nobody is; the start date | no |
| a pull request is open and not a draft | the PR attached; → In review | no |
| all its pull requests are merged | → Done, marked complete; its item in the parent's checklist ticked | no |
| your own pull request is on a card with no member | you as member | no |
| own work has no card; all children of a parent are done; a merged card has open checklist items; parts were left for later | a new card, Done, a comment | yes |

- **Scope:** cards with one of the `labels` of the source, cards of the person, and cards of their own pull requests.
- **Proof:** a pull request belongs to a card when it is attached to it or when a task has both. A link in its text or a similar title is only a question.
- **Only forward, and each move once.** A card that a person moves back stays there. Cards in other lists (Blocked) only move to Done. Before a write, mush looks at the card again.
- **No spam:** mush never comments by itself. A model drafts a new card (role `card-draft`) or a comment (role `card-comment`) in Japanese; the person changes and confirms the text.
- **Off by default.** "Move cards automatically" is saved in `.mush/cards.json` on this computer, not in `mush.toml`, and needs the write token. Then mush looks every 5 minutes while `mush ui` is open, when a run of a task with a card starts, after `mush pr`, and on `mush cards sync`. There is no daemon.

### Writing back

- A task from chat or from triage goes to Trello as a card **only after you confirm** the exact card; else it stays in `.mush/tasks.toml` (local, git-ignored).
- mush never posts to Slack or Notion on its own.

### Privacy

- A key stays in the environment or the password store. With `via = "claude"`, mush holds no tokens: the connectors stay in your Claude account.
- mush stores ids, titles and links, and for the Slack inbox a short summary with secrets masked. It never stores message bodies or meeting transcripts; the agent call sees them in memory only.

## Agents

A *model* is a provider and a model name (`[models.<name>]`). An *agent* is a container (`[agents.<name>]`). This section has the models first, then the agents.

### Models

Each adapter maps the same fields to its CLI or API:

| Field | claude | codex | cursor | api |
|---|---|---|---|---|
| `model` | `--model` | `-m` | `--model` | request body |
| `effort` | `--effort` (`low`, `medium`, `high`, `xhigh`, `max`) | `-c model_reasoning_effort=...` (`minimal`, `low`, `medium`, `high`, `xhigh`, `max`) | not allowed: the effort is in the model name | not allowed |
| `base_url` | `ANTHROPIC_BASE_URL` | `-c openai_base_url=...` (the `OPENAI_BASE_URL` variable is ignored) | none: Cursor's own protocol; calls go direct to the Cursor hosts, not through Headroom | request URL |
| read-only | trail mounted read-only; tools Read, Grep, Glob | trail mounted read-only | trail mounted read-only | no tools, no files |
| write | trail mounted read-write; adds Edit, Write | trail mounted read-write | not allowed | not allowed |
| tokens | from CLI output | from CLI output | from CLI output | from response |

Every call is a new container with an empty context, has a tool-call cap and a timeout, and is killed with its container. The provider sandboxes are off: the container is the limit (plan D1). An api model's request runs from the container with `curl`; its key is passed by variable name.

Set `timeout` on a model or fallback entry to its time limit in seconds. The default is 900 seconds.

Set `timeout` (seconds) and `tool_cap` (tool calls) on an `[agents.<name>]` table to the limits of each call of that agent in a flow. The timeout is only the maximum: 3600 s and 100 tool calls, and 7200 s and 250 tool calls for a writing agent. A call that shows no step for 900 s (`IDLE`) stops earlier, with `timed out after 900 s without progress`; one that works goes on. When the model also has a `timeout`, the longer one is used.

A model entry has these keys: `cli` or `api` (exactly one), `model` (required), `base_url`, `key_env` (api only), `login` (cli only), `effort`, `escalate` and `fallback`. A model name is letters, digits, `-` and `_`. The names `winner` and `auto` are reserved.

**Model choice (`auto`).** An agent's or a node's `model = "auto"` lets mush pick the model for each call (plan: `plans/models.md`). Each call has a job class: `plan` (planner, thinker), `write` (writer, and any write access), `review` (reviewer and other read steps), `judge` and `light` (helper: triage, notes, digests, learn, the memory lint). The ranking per class is `mush/ranking.toml` (`"<cli>:<model>"`, best first), mapped to the workspace's `[models.*]` (an entry with no `effort` first); the workspace's `[rank]` (`review = ["gpt", "cursor"]`, model names) goes first, then the person's `[rank]` in `~/.mush/models.toml` (every hub; names a hub does not have are left out). `auto` on a writer takes the first model of the ranking that may do the call and passes the limit rules (when every one is stopped, the first that may do the call). `auto` on an agent with a pool (a council) takes one model per provider of the ranked models, in ranking order, each the best of its provider that passes the rules, at least 2 members; in a run the writer is left out of an auto review council and the planner out of an auto critique council, while others remain. `auto` on a planner or a judge takes the best ranked model of another provider than the writer's. Critique counts as `review` work. A planner and a writer may both be `auto`: mush keeps them apart. An auto step with no `fallback` list gets the next models of its class (at most 3), and with no `escalate` the same model at a higher effort (an entry of the workspace), else the model above it in the plan ranking. A model that a node or agent names keeps its own lists.

**Model records.** `mush usage models` reads the run records of the workspace: per model (`<cli>:<model>` and its effort) and job class, the calls, the failed calls, how often it was switched away (a call with `instead_of`), escalated (a `<model>/escalate` call), the average time, the success rate and the new tokens per task (input and output without the cache reads, with retries). The success rate is the share of calls that did the job, the same for every class; a call that a limit, a login or the sandbox stopped does not count. For `write` also the first attempt that passed the gate, for `plan` how often the judge picked its proposal; two models are compared by these only when each has 10 tries. mush never changes the ranking by itself: when a model ranked lower does a class better by at least 15 points over at least 10 calls each, the command proposes it, and the person changes `[rank]`.

**The Models page** (`mush ui`, `/api/usage` and `/api/providers`; the old links `#accounts` and `#usage` open it). One card per account: a subscription with its login state, its windows (the used share, the pace mark and the reserve, hatched) and its models, each with an on/off switch and its record; or an API key that is set or that a model uses. A card says why mush cannot use the account now (logged out, down, in the reserve, paid extra usage). Below, the job classes side by side, each with its models in ranking order: the first one that is ready is blue, and a skipped one says why. A drag inside a job, or ↑ and ↓ on a selected row, changes the order and writes `[rank]` of this project (`mush.toml`) or of every project (`~/.mush/models.toml`; the default, unless this project has its own order) at once; Undo writes the old list back. A saved name that this hub does not have stays in the list, at its end. A proposed ranking change shows inside its job with a button that applies it. One table gives all numbers of the picked job (the last 30 days). Then the model switches of the last runs.

**Limit rules** (every call, named or auto; `mush.pick`, from `~/.mush/usage.json`). A rule that stops a model sends the call to the next entry of its chain, with a switch line (`REASON: claude 7d window at 85% (reserve 20%), resets in 2d 3h (Mon 10:00)`). The last entry of the chain is always asked.

| Rule | What |
|---|---|
| Reserve | No window (5 hours, 7 days) past `1 - [usage] reserve` (default 0.2): the rest is the person's |
| Pace | A `light` job skips a subscription more than `[usage] pace_margin` (default 0.15) ahead of the pace |
| Use before reset | A window that resets within 1 hour with more than 30% unused moves its model up one place in the ranking |
| No paid extra | A subscription on paid extra usage (Claude overage) is skipped |


### Agents (the step)

A step is a node in a flow that calls an agent: a container that holds everything about one step (plan: `plans/agent-containers.md`). The UI calls this node kind "Step"; "Agent" is only the container in `[agents.*]`, and a step card shows "uses agent: <name>". The toml key stays `agent = "..."`. There are no presets: a new Step starts empty, with safe defaults (the workspace default model, read only, no skills, reply style to agents, no type). Reuse is Duplicate node, or copy and paste.

| Node key | Meaning |
|---|---|
| `type` | The contract: what mush parses from the reply. `plan`, `draft`, `propose`, `diagnose`, `assess`, `critique`, `judge`, `write`, `write-test`, `review`, `security`; the system flows use `note`, `triage`, `digest`, `learn`. Each type is a role file in `mush/roles/` (contract only; the Contracts page in dev mode). No type: a free reply. |
| `judges` | For `type = "judge"`: `proposals`, `diagnoses`, `critiques`, `risks`, `findings` or `security`. It picks the reply format and the job of the `judge` skill (`judge#proposals`, ...). |
| `task` | Free text, what to do in this step. `{{name}}` names an input. |
| `inputs` | `name = "<node id>"`, `"user"`, `"diff"` or `"pr"`, or a list (the first node that ran wins). `{{task}}`, `{{diff}}`, `{{pr}}` need no row. Each input reaches the agent between BEGIN and END lines, as data. |
| `skills` | The node's skills, added to the type's skills. Built-in skills need no `[skills].use` entry. |
| `memory` | What it reads besides its inputs: `rules`, `lessons`, `history`, `codemap`, `chat`. Default: rules and lessons. |
| `model` | One model, a council list, or `"winner"` (a write node). |
| `tools`, `style`, `role` | Read or read and write; the reply style (`agents`, `user`); one optional line on who it is. |
| `after`, `loop`, council keys | As before: hooks after the step, repeat rounds, the council. |
| `jobs` | The job of each member: a job file of the step's skills, `skill#job` (see Skills). |

The prompt is built in this order: the type's contract, the input sections, the memory, the role line, the task with its inputs, the skills, the style.

`[agents.<name>]` is the earlier shape: a node that names such an agent takes each setting it leaves empty from it, and can Detach (the UI copies the agent's settings and contract into the node). The six built-in containers (`planner`, `thinker`, `judge`, `writer`, `reviewer`, `helper`) and the blank `agent` stay for files that still use them; the built-in flows use blank `agent` nodes.

### System flows

`note`, `triage`, `digest` and `learn` are built-in flows (`mush/flows/builtin/<name>.toml`), customizable like build and fix: a fetch node (GitHub merged PR comments, task sources, agent sessions), the step, Approve, and a save node (`memory`: notes, tasks, memory log). Their commands (`mush note`, `mush next`, `mush sessions`, `mush learn`) fetch the data in code and take the agent's type, task, role, skills, jobs, model and style from the flow. The memory log (`.mush/memory/<kind>.jsonl`) keeps one summary line per saved result.

`skill-check` is the fifth system flow (see Skills, The skill check): a script node (`skills`: skill files, script check), the step (type `skill-check`, job `skill#check`) and Approve. It has no save node: the person reads the findings and changes the skill. `mush skills check --review` runs it.

### Memory

| Source | Where | Note |
|---|---|---|
| rules | `memory/` | the active rules, decisions and debts of the task's areas (`AGENTS.md` lists rules only) |
| lessons | `memory/napkin.md` | |
| terms | `memory/dictionary.md` | always: the rows whose word is in the task or the chat brief, as a `## Terms` section after the task; nothing when no word matches |

**Recall** (`mush/recall.py`, `[memory] recall`, default `"search"`). A prompt gets every rule of the task's areas and every lesson learned in this run. Then a BM25 search (SQLite FTS5) adds the decisions and debts, the notes of other areas and the lessons that match the task, the chat brief, the changed files and the meanings of their dictionary words. They go in best first, until `[memory] budget` tokens (default 300, characters / 4). Common English words are not searched. `recall = "all"` gives the rules, decisions and debts of the areas and the whole napkin, as before. Each recall writes the ids it gave to `.mush/memory/use.jsonl` (local), for the lint. On 41 questions from three hubs (30 written, 11 real run tasks), search found 41 at about 570 tokens per prompt, `all` found 37 at about 1,410.
| history | `plans/`, `.mush/memory/*.jsonl`, `.mush/archive/index.jsonl` | filtered by the areas, newest first |
| codemap | the knowledge graph | functions and classes of the files that the work touches |
| chat | `.mush/runs/<id>/brief.md` | `--chat <file>` keeps the chat (`chat.md`, secrets masked) and one call makes the brief (decisions, constraints, open questions, rejected ideas, done when, proof); the person approves it; nodes read the brief, never the raw chat |

### The memory folder

`memory/` holds what the workspace knows, one fact per file (a note), plus five files that are not facts:

| File | What | Who writes it |
|---|---|---|
| `napkin.md` | short lessons (see The napkin) | mush, after runs |
| `dictionary.md` | the person's words and the exact terms agents need: one table row per word (`word`, `means`, optional `area` and `not`) | you; `mush learn` proposes rows |
| `index.md` | one line per active fact, by area | generated by `mush sync` and `mush memory index` |
| `log.md` | append-only: `## [date] kind \| N fact(s)` and the paths, when a system flow writes facts; never the text that led to them | the system flows |
| `SCHEMA.md` | the kinds, the areas and how to write a fact; the `note` step reads it | you |

- A dictionary row reaches a prompt only when its word is in the task or the chat brief (whole words, any case; a row with an area only for a task in that area or with no area). A memory search adds the meanings of its matched words to the query.
- `mush memory migrate [--dry-run]` moves `notes/` to `memory/`: a backup in `.mush/backup/notes-<time>/`, `notes/` paths in `related`, `superseded_by` and `evidence` become `memory/`, the five files are added, and it checks that every fact and every lesson is still there (it fails and names what is lost). A second run only adds missing files. With both folders it stops.
- A note the `note` or `learn` step names `notes/<name>.md` lands in the current folder.

**The memory lint** (`mush/memorylint.py`, the system flow `memory-lint`: script, agent, approve). The script check (no model) finds facts whose summaries share most words, a lesson that repeats a fact, links to superseded facts, facts with no evidence, facts and lessons no prompt got in 90 days (only when the use log covers 90 days), and dictionary problems. The agent review (role `memory-lint`, `FINDINGS: <n>`) reads every active fact, the lessons, the dictionary and the script result, and reports contradictions, duplicates in meaning, stale facts, lessons that should be rules and missing dictionary words. It never edits the memory; the person does. The report goes to `.mush/memory-lint/<time>.md`; `.mush/memory-lint.json` keeps the last lint; the use log keeps 90 days.

- **On its own:** after `[memory] lint_every` (default 20) work runs ended since the last lint, the next work run starts `mush memory lint --auto` in the background; the run does not wait.
- **On demand:** `mush memory lint [--script] [--dry-run]` or the button on the Knowledge page (Updates), only when more than `[memory] lint_min` (default 5) work runs ended since the last lint; else it says how many more. `--last` shows the last report.
- A work run is a run of a flow that is not a system flow, that ended (done, stopped, failed, rejected, blocked). A message is not a run.

**The knowledge graph** (`mush/graph.py`, `mush/codemap.py`; plan answers of 2026-12-25). One local SQLite file per project, `.mush/graph.db`, holds every rule, decision, fact, lesson, word, debt, issue, document, plan, task, run, PR, inbox topic, code file and API route, and the links between them. It is only a copy: each part is read again when its files change, and `mush` can build all of it from the files. The code is read from git at `origin/<branch>`, never from a working tree, with tree-sitter (Python, TypeScript, JavaScript, Vue, C#, Java) for functions, classes, calls, imports and HTTP routes. A meeting, a message or a Notion page that names nothing gets a link `similar` to the two texts with the most words in common. An item whose `evidence` changed after its date (or its `checked` day) has the state `check`; a superseded one has `replaced`.

- **What an agent gets** (`mush/know.py`): the best matches for the task, the files and the areas, by job: plan 900 tokens, write, debug and review 700, a PR 300 (`[memory] graph_budget` sets one number for all; `[memory] graph = false` turns it off). It is added to the recall above. A replaced item is never given as current, and a doubtful one says "To check" and why. Finished plans, tasks and runs, pull requests, messages and meetings are marked "history" and rank below what is true now; a message or a pull request whose facts were all replaced by newer ones is left out. The ids go to the use log. `mush know "<question>"` gives the same answer in a terminal.
- **The history** (`mush/history.py`, `.mush/history/`, local): every pull request of the project's GitHub repos with its files, comments, reviews and line threads (the `gh` login), and the pages of its Notion sources (the person's key; the first read also opens the pages and databases inside a page, at most 500 pages of a place). It only reads, uses no model, and masks keys. It is read when the graph is opened and in a knowledge update, at most once an hour, and then only what changed. `[memory] history = false` turns it off. A comment shorter than 40 characters or from a bot is left out. Slack and Trello stay summaries from the inbox, never the messages.
- **What a model writes about it** (`mush/explain.py`; each is a text call on a click or on opening an item). *Ask* (`knowledge-ask`): the search finds up to 14 texts, the model answers only from them and names them, and can ask once for other search words; nothing is saved. *Summary* (`knowledge-summary`): of a document, plan, meeting or PR with more than 700 characters, when it is opened the first time, when an answer uses it, or all at once with a button; `.mush/summaries.json` keeps it until the text changes, and the agents get it as the short text. *Steps* (`code-explain`): each box of a process in plain words, and its calculation as a formula; `.mush/steps.json`.
- **Keeping it current** (`mush/keep.py`, role `knowledge-update`, `mush memory update`): the merged commits and the finished runs since the last look are compared, in text calls, with the knowledge that they can touch. The changes are new, changed, no longer true or still true, each with its source. mush saves them by itself (`auto_save`), but not while a run works or waits. Only one with a reason in `ask` (as in the inbox) waits for the person. The person can take back what mush did in the last 14 days (`undo`): what it replaced counts again, and the model does not propose it again. A changed fact becomes a company fact that replaces the old one. A document in `docs/`, `plans/` or `research/` is never edited: `.mush/knowledge.json` (local) marks it as checked or replaced. `[memory] update = "auto"` (default) also looks after a work run, at most once in 30 minutes, and asks for facts from the new topics after an inbox check; `"ask"` only on a click, and then nothing is saved before the person's yes; `"off"` never. A terminal chat outside a flow reaches the knowledge through `mush sessions`.
- **The Knowledge page** (`mush ui`, menu entry Knowledge; `mush/ui/knowledge_api.py`; the links `#knowledge`, `#graph`, `#waiting`, `#problems`, `#codemap`, `#entries` and `#know/<id>`). **Knowledge graph** (first): every node and link as one moving picture, with filters by kind, area and day, a search that lights up its hits, a view of only what is near one node, and Ask. **Updates** (`#waiting`): what mush saved by itself, with Not right; above it what only the person can decide, when there is something (the number on the tab); the items that may be out of date, and the lint. **Problems**: issues and debts. **Code-map**, a picture for the person: the whole code as boxes in boxes (repos, folders, files) with an arrow for each use and API call; or one process (`mush/flowmap.py`), from a route or a function through the functions it calls, also into another repo. mush reads the calls in the text and does not run the code; a call that it cannot place is named in its box. **All entries**: the same knowledge as a list. The dictionary is in Settings, Your words (`#words`). An item shows its text, its source, its links and the runs that got it. The person can confirm, change (the old text stays as history), retire, use again, or make a task of it. A run shows which knowledge each step got. The page warns when a run waits, because a changed memory stops it from continuing. A workspace with only `notes/` gets a Move button.

### Evaluating retrieval and agent workflows

Run `uv run python -m mush.eval_baseline` from this checkout. Add `--output baseline.json` to save a new
report. This runs in temporary Git repositories using Python and Git Bash on Windows. It makes no model
calls. The report contains these independent measurements.

- Sixty synthetic questions cover direct lookups, dependencies, Japanese queries over English sources,
  long versions of the same short tasks, superseded facts and questions without evidence. Each group has
  ten questions. Neighboring project notes are intentional distractors. Two terms lack dictionary entries.
- Four smoke controls and one later holdout per profile exercise the grader. Each coding control must fail
  on its base and pass on the solution. Research controls check for a required claim, a citation and the
  absence of a contradictory claim. These small controls measure grading behavior. They cannot establish
  model quality, throughput or production readiness.
- Two diagnostic probes report whether a handoff warning and a late filename survive their respective
  length limits. A false result describes the current behavior. A grading control failure exits nonzero.

For a workspace, use `mush memory eval` with one question per line in `.mush/eval/memory.jsonl`.

```json
{"id":"retry","q":"How many retries?","required":["memory/queue.md"],"optional":["code:app/src/queue.py"],"forbidden":["memory/old-queue.md"],"grades":{"memory/queue.md":3},"job":"review","language":"en","access":"read","areas":["app"],"files":["app/src/queue.py"],"constraints":["retry three times"]}
{"id":"none","q":"Where is the lunar base?","required":[],"no_answer":true}
```

Legacy `expect` and the any-hit table still work. Use repository-prefixed paths for changed files.
Each stage lists unique sources in order. Candidates combine graph ranking and recall candidates before
budgeting. Selected sources follow the order of the context sections. Rendered sources must survive in
the offline request after prompt assembly, skill expansion and styling. This uses standard roles and
text or read access, and stops before any provider adapter. Only evidence sections count toward exact
constraint matches. Saved workspace reports hash question and source IDs and omit raw text.

Coverage divides required hits by required sources, so one of five scores 20%. Recall at five and ten
uses the same denominator. Precision at k divides relevant hits by k. Optional hits improve rank metrics
but cannot replace a required source. Grades run from 1 to 3 for normalized discounted cumulative gain.
The report averages over questions with defined values. Unanswerable questions contribute only to noise
measures such as the false-positive rate. Forbidden cases count questions with at least one forbidden hit.

#### Replaying trusted historical tasks

Keep the existing task fields in `.mush/eval/flows/tasks.toml`. Pin revisions by commit ID. Add a timestamp
such as `started = "2026-10-02T09:00:00+09:00"`, a `family` shared by similar tasks, a `profile` and
`split = "smoke"` or `"holdout"`. Keep all holdouts later than the smoke set. Use only task descriptions
and answers available at start. Choose the pre-fix review head for reviews.

```sh
mush eval flows --flow reference
mush eval flows --flow plain --flow do --estimate-usd 3 --dry-run   # plain: one agent with only the task text, in the writer's container
mush eval flows --flow do --flow fix --trials 3 --estimate-usd 0.40 --budget-usd 12 --dry-run
```

The first command executes trusted setup and grading scripts on the host, even without a model. Use only
repositories and checks you trust. Hidden assertions must exit 1 on the base and 0 on the known solution.
The second command previews the schedule. Removing `--dry-run` can make paid calls. Supply an estimate per
model-backed trial, using zero for free models. The optional budget checks the planned total before launch.
It cannot enforce a provider billing cap. The default split is smoke. Select `--split holdout` explicitly.

Replay takes the last first-parent hub snapshot strictly before task start and a fresh local Git origin
containing only the base and its ancestry. It uses tracked hub inputs, including memory, dictionary,
prompts, skills and lockfile, plus this installed version of Mush for built-ins. It disables live integrations
and avoids linking the current environment. Reviews receive the permitted diff and use a file and line
rubric. The grader writes hidden files only to disposable copies. Missing start times fall back to the
base date and make the run partial. Missing inputs, unavailable dependencies and invalid controls are
reported as exclusions or reconstruction errors. A complete paired holdout with matching model settings
is required for eligibility. Inspect partial and excluded rows before interpreting the descriptive table.

Trials alternate execution order. The local journal resumes only matching task, snapshot, trial, flow set
and tool fingerprints. Score files omit answers, transcripts and command output. Work directories remain
local and may contain private data. Skill comparisons also alternate old and new execution while keeping
judge labels randomized and retaining the old-versus-old control.

### The task template

One task has 5 parts (S10). mush uses it for the task of a run, the chat brief and the `task` of a step.

```
Goal:         what is wrong, or what you want
Known:        what you already know (a failing job id, a file, a log line)
Constraints:  the real limits (reproduce first, do not change the API)
Done when:    a check that can pass or fail
Proof:        what the reply must show (commands and their output, counts before and after)
```

How to do it and a guess at the cause stay out: both narrow the agent's search to the place you pointed at.

- `mush/flows/tasktemplate.py` reads a task into the 5 parts. A line `Goal: ...` or a heading `## Goal` starts a part; free text with no part is the Goal.
- A run task with no "Done when" (in the task, or in the chat brief) gets a warning before the run starts. The run does not stop. A PR review or a trigger run has no warning.
- The chat brief has two more sections, `## Done when` and `## Proof`; the person approves them with the brief. When the brief has no "Done when", the warning comes before the approval.
- **The session that started a run** (`mush/caller.py`). A run started from Claude Code stores the session id (`caller` in `state.json`), never the text. The run view reads the steps from the log of Claude Code each time and masks secrets. The map gets a node **Before** (from the person's last message to the start of the run) and a node **After** (from the end of the run to the person's next message); the feed also has the group "While the run worked". An older run has no id: it is matched only when exactly one session of the workspace names the run and called mush just before it started. A run started in a plain terminal, in Codex or in the page has no such nodes.
- In `mush ui`, the task of a step has a "Task template (5 parts)" button: the 5 fields write the 5-part text, and an empty "Done when" shows a warning. The run view shows the chat brief and a warning when the run task has no "Done when".
- A job's "Done when" lines check the steps of one job. The template's "Done when" checks the whole task.

### The context pack

Plan: `plans/core.md` (D). `mush/context.py`. Besides the recall (rules, decisions, lessons within the budget), mush code gives each step two parts by its role:

| Role group | Open debts and issues | Related tasks |
|---|---|---|
| plan (planner, propose, draft, investigate, assess, critique, sceptic) | yes | 3 |
| write (write, test-first, free) | yes | 3 |
| goals | yes | 0 |
| review (check, review, the judges, security) | yes | 0 |
| other | no | 0 |

- **Open debts and issues** of a task: those of its areas and their parents, of the files it changes (a review gets the diff's files), and those whose summary and files share at least 2 words with the task; never the task's own. They are outside the budget. The recall leaves out debts and issues that have an id, so each is listed once.
- **Related tasks:** the tasks whose title and summary share at least 2 words, and at least 25% of the smaller word set, with the task; words in more than 20% of the task titles do not count. Each with its status, PRs, debts and summary.
- `[context] related` (default 3) and `[context.<role>]` `debts` (true or false) and `related` (a number) change the table.
- **Before the work:** a run with a task says what mush knows: `Known before the start: 2 open debt(s), 0 open issue(s), 1 related task(s) (T012-D1, T020-D2)` (the run's `known`).
- **The built-in hook `debts-on-done`** (on `agent.done`, on by default; `[hooks.debts-on-done] off = true` turns it off): the plan (`mush plan`: one more try, then the run fails), the writer's reply (as the gate output of that attempt) and the free agent's DONE (its first check) must name each open debt and issue of the pack by its id: fixed (in `## Fixes`), or left with a reason. The plan of the run and the judge's instructions count.
- **Visible:** each pack (the sections of the prompt, without the role text) is saved as `context/<step>-<role>.md` in the run folder; the Sessions page shows "What each step knew" for each run.
- Measured on a copy of hub B (16 runs, 13 tasks): the pack adds 9% to the tokens of the recall; its one old debt reaches the one task of its area.

### Context rules

Every call starts empty; state lives on disk. No summary is made at a token threshold.

- **Input = note + file (C16).** A node output longer than 6,000 characters reaches the next node as its first line and its handoff section; the full text is in `.mush-context/<node>.md` in the working folder (ignored by git). The diff and the PR text stay inline. A judge gets the replies it judges in full, under their labels: an input that is these replies names that section and is never a shortened copy.
- **Every review gets a decision.** The PR review judge names each review that reports findings in a `Found by:` line, `## Refuted` or `## Nits`. When its verdict skips one, mush asks the judge once more; when it skips one again, the run fails and keeps both verdicts (`dropped-*.md`). It never reports `CLEAN` over a finding nobody judged.
- **Loops keep a ledger (C17).** A write retry gets the last attempt in full and one line per earlier attempt; a recheck gets one line per finding of the earlier rounds.
- **Chat = the brief (C18).** See Memory.
- **Real limits (C19).** Every prompt states the tool-call cap and the timeout of its agent (by default 100 and 3600 s; 250 and 7200 s for a writer), and the 900 s with no step.

### Versioned handoffs (Phase 1, A3)

Set `MUSH_HANDOFFS=1` before starting Mush to opt new runs into version 1 of the handoff format.
The default is the original C16 behavior. To enable it for the desktop app from PowerShell, close any
running instance first and launch the app from the same shell.

```powershell
$env:MUSH_HANDOFFS = "1"
uv run --group app python -m mush.app
```

Use `Remove-Item Env:MUSH_HANDOFFS` and restart Mush to restore the default for new runs. Each existing
run keeps its original format on resume. No migration is needed. Run `uv run python -m mush.eval_baseline`
in the same shell to check the handoff diagnostic. A1 observations are independent of this switch.

#### What crosses a node boundary

Mush reads named upstream results as data. The Markdown reader collects repeated sections including
Goals, Constraints, Decisions, Changes, Evidence, Risks, Not checked, Open questions, Handoff, Not done
and Instructions for the writer. Identical repeated sections are deduplicated. Unknown prose remains
available in the complete source. Use explicit headings for important requirements. A prose heuristic
cannot reliably identify every implicit constraint.

An agent can add one fenced JSON object after its normal role header. This example supplements the
readable Markdown. The version and status are required. Other fields are optional arrays of nonempty
strings.

```mush-handoff
{"version":1,"status":"ready","objective":["Resume an archive"],"constraints":["Keep newer state"],"decisions":["Use SQLite"],"changed_files":["archive.py"],"evidence":["Reproduction script"],"unverified":["No data loss"],"risks":["Concurrent edits"],"questions":[],"next_action":["Check resume after interruption"]}
```

Allowed statuses are `ready`, `partial`, `done`, `blocked` and `failed`. A blocked or failed source pauses
its consumer. Agent assertions, including claims under Verified, cannot set a runner check or create
a file reference. Mush checks its recorded gate results separately. Unsupported versions, invalid
statuses, duplicate JSON keys, incompatible claims about status and unknown fields cause a pause.

- Short sources travel inline. For sources over 6,000 characters, a file-capable agent receives the
  named requirements inline and the complete artifact under `/mush/handoffs`. The temporary mount is
  read-only even for writers. Each call stages only its own declared sources.
- Text calls receive the complete named inputs inline. An explicitly configured API fallback for a
  read call gets text access without a trail. A writer still requires write access. Mush renders each
  attempt again. The context preview shows the file-capable view. Activity records the dispatched
  attempt and its access, including any switch to text.
- The run stores an artifact manifest with its source node, owner, version, byte count and content and
  check digests. Long sources live under `handoffs/` inside the run directory. Keep that directory
  alongside the state when moving a run. Treat this data as private. Missing, linked or changed
  artifacts pause the consumer. Restore the exact file or rerun the producing node after inspecting
  its effects. A version mismatch prevents automatic restart.
- A named source is limited to 4 MiB. The combined inline handoffs have a 64,000-character limit.
  Proof and verdict calls use complete evidence. A goal judge needs the full diff, and the review
  judge needs all reviews. Each of those inputs also has a 64,000-character limit. Split oversized
  work before retrying. These limits are local safeguards and do not estimate a provider token limit.

#### Review coverage

For a judged change or pull request, finding IDs combine a shuffled reviewer label and the finding's
position in that review. The judge must account for each ID once in Findings, Refuted or Nits. For
example, a merged finding can list `Found by: Review A.1, Review B.1` while a separate refutation begins
with `Review A.2 ·`. A bare label is accepted when its review contains exactly one finding. Missing,
duplicate and contradictory decisions or inconsistent verdict counts get one corrective request.
A second invalid verdict fails the step. Source labels and decisions are recorded with the verdict.
The existing vote, all and unanimous no-finding paths retain their own merge rules.

### Optional call observations (Phase 1, A1)

Set `MUSH_OBSERVE_CALLS=1` **before** starting a new Mush process. The default is off. Close and restart the desktop app after changing the setting, once any active work has completed. The app must inherit the variable from the launching shell. From the Mush source checkout on Windows, run the following in PowerShell.

```powershell
$env:MUSH_OBSERVE_CALLS = "1"
uv run --group app python -m mush.app
```

After a flow, use the folder containing the observed workspace's `mush.toml` as the argument. Omit the path when running from that workspace with Mush installed. The default report selects the most recently updated observation directory. Select an exact folder name with `--run RUN_ID` or use `--standalone` for calls outside a flow.

```powershell
uv run python -m mush.call_report "C:\path\to\workspace"
Remove-Item Env:MUSH_OBSERVE_CALLS -ErrorAction SilentlyContinue
```

This switch is observational. It does not change ranking, prompts, permissions, tool limits, billing or what appears in the UI. Turning it off for the next process leaves previous records available. No migration is required.

- Flow manifests live in `.mush/runs/<run>/context/calls/<id>.json`. The observation ID on the local call record links to the file. A retry or fallback gets its own ID, attempt number and previous ID within that call chain. Independent calls start at attempt one. Cumulative wait samples cover the flow's wrapped confirmation and question callbacks since that process started. Do not sum these samples.
- Non-flow calls with a workspace config use `.mush/observations/`. Without a config root there is no standalone record. These records can be removed separately after use. Observation generates a file per invocation, so opt in for the measurement period. A failed write is nonfatal. A pending file indicates an ongoing call or an interrupted update. Reports identify missing flow records and unreadable files.
- Schema 1 records the final rendered prompt size in UTF-8 bytes and characters after skills and style, the sandbox input byte count (including the API envelope when known), access, effective caps, selected source references and timing. Body counts exclude heading and framing bytes. A section plan is available for recognized flow prompts. Standalone calls, resumed messages and evicted plans may have only the final sizes. Source reasons describe the supplying mechanism. They do not prove that an agent read a file.
- Each record is limited to 32 KiB, 48 sections, 96 ordered source references and 96 skill references, with omission counts. The observer uses fixed categories and opaque IDs instead of storing prompt bodies, replies, arbitrary headings, paths, model names, tool arguments, session IDs or raw errors. Treat these linkable IDs as workspace-private. Existing activity logs and saved context are separate and retain their existing behavior.
- Provider counts remain separate from local measurements. Fresh input includes reported cache creation. Cached input represents reads. Missing figures remain unknown. Cumulative result events replace prior totals. Codex turn counts add across turns, deduplicated when turn IDs are available. Sessions, tools and providers can add unseen context. The report cannot reconstruct that overhead.
- `render_ms` covers final skill expansion, style and request preparation. `observer_before_dispatch_ms` measures metadata extraction and the pending write, excluding earlier section collection and final persistence. Compare the complete synthetic paths with `uv run python spikes/call_observer_benchmark.py`. It uses temporary workspaces and a mocked provider.

### Storage

`mush/storage.py` lists every kind of stored data (path, scope, format, writer, reader). The Storage page and `mush storage` show the real sizes. `[storage.<item>]` sets `keep_days`, `keep_last`, `archive` and `summarize` where the item supports them. `mush storage clean` (or Clean now) archives into `.mush/archive/<item>/` as zips, with one summary line per archived thing in `.mush/archive/index.jsonl`, or deletes. `mush storage find <words>` searches the index and the memory log. A running or waiting run is never touched; pruning keeps the drift marks. An ended run (done, stopped, failed, rejected) not saved for an hour is packed at the start of the next run: `state.json` becomes `state.json.xz` (about 5 times smaller). Every reader opens both; a resume reads the packed state, and its next save writes `state.json` again.

### Writing prompts

A prompt is the role contract: the outcome this agent owns, its authority and boundaries, the inputs it receives, its
place in the flow, the evidence and stop conditions, and the reply contract. A skill is a reusable method. A prompt may
say when and why to use a skill, but does not repeat how the skill works. Runtime facts stay in the input, collaboration
and branching stay in the flow, read/write authority stays in `tools`, and shared presentation preferences stay in
`[style]`. The packaged guide and template are in `mush/ui/static/prompt-guide.md` and in the Prompts tab of `mush ui`.

The UI can draft a project prompt without saving it, report deterministic contradictions in the whole effective agent,
ask a model to review the prompt, skills, tools, model, style and flow uses together, and evaluate the contract against
the standard normal, insufficient-evidence, untrusted-instruction, outside-authority and conflicting-upstream scenarios.
Assistant results are drafts and advice only; no helper changes a prompt, skill or setting until the person applies and
saves it.

UI assistants are not flow agents. They use a logged-in Claude, Codex or Cursor CLI on the host so they consume the
person's provider subscription rather than an API key, and they do not require the container engine. Each call starts in
a new empty temporary directory and is never given the workspace path. Claude runs with tools and customizations off;
Codex runs ephemeral with its read-only sandbox and user configuration off; Cursor runs in ask mode with its sandbox in
the empty workspace. Any observed tool call discards the reply. Cancellation or timeout kills the host process group.
Configured API models are not offered for UI assistance. Normal agents and other run work keep their existing sandbox
and gate execution rules below.

### Fallback

A failed call must not stop a run when another model can do the job. `fallback` is a list of model entries to try after this model, in order. An entry has the same keys as a model, except `fallback` and `escalate`. mush names the entry `<model>/fallback<n>`; stats and run logs show that name.

- Any failed call goes to the next entry: an error, a usage limit, a timeout or the tool-call cap. A reply in the wrong format does not: it gets the format reminder, as before.
- After a timeout, mush skips escalation to the same model at a different effort and tries the fallback instead.
- A fallback keeps the flow rules. It must be able to do the call (only claude and codex write; an api model only gets text). The writer does not review its own change, the planner does not critique its own plan, and the planner writes only when no other model in the chain can. An entry that is the same entry as the writer's model counts as the writer.
- A failed writer's edits are undone before its fallback writes (files that git ignores stay). The fallback writer keeps the change: it also gets the review's fixes.
- Only a writer that ran out of time or hit the tool-call cap keeps its edits. Its fallback gets the list of changed files in a "Partial work in the trail" section and continues that work. When the last writer of the chain stops that way, the next attempt also continues the edits.
- A model that failed once is not asked again in that run while it has a fallback.
- **Health, shared by every hub** (`~/.mush/health.json`). A subscription is a CLI and its login (two claude models with other model names share one), or an api and its key. Each failed call gets a class:

  | Class | Example | What mush does |
  |---|---|---|
  | quota | usage limit, 429, quota exceeded | the subscription is down until its reset: the time in the error, else 1 hour (at least 5 minutes, at most 8 days) |
  | login | OAuth token revoked, not logged in | the subscription is down for 7 days, or until `mush health clear` |
  | transient | 5xx, overloaded, connection reset | the same model once more after 20 s, then the next entry |
  | stuck | mush's timeout, the tool-call cap | the next entry; only this run skips the model |
  | other | anything else | the next entry; only this run skips the model |

  Every run in every hub skips a subscription that is down, without a call, while the chain has another entry. A successful call clears its subscription's mark. `mush health` lists the marks; `mush health clear [subscription]` ends one or all.
- **Usage, shared by every hub** (`~/.mush/usage.json`). After each call, mush keeps the windows that the CLI reports for its subscription: the used share and the reset time. Claude reports the 5-hour and 7-day windows in a `rate_limit_event` of its stream-json output. Codex reports them only in its session log, so the codex call is not ephemeral: after codex ends, the container shell prints the last `rate_limits` line of the log (the home is a tmpfs, so the log goes with the container) and keeps codex's exit code. Cursor reports no windows. The numbers include the person's own use outside mush. A window whose reset time has passed shows as empty. `mush usage` shows each window with its used share, its pace (the share of the window that is gone) and its reset time, and the subscriptions that are down. A failure to write the file never fails a call.
- The last entry of the chain keeps the old handling: its failure counts as a failed call.
- Each switch is one line in the run log and again at the end of the run:
  `5. REVIEW (review#break): Cursor: grok-4.7-high -> Codex: gpt-6.1-sol high. REASON: usage limit reached (down until 14:00)`
- **Escalation.** `escalate` names one stronger model. It is `{ effort = "max" }` (the same model with a higher `effort`) or a full entry (`{ cli = "claude", model = "claude-opus-5-5", effort = "max" }`). mush names it `<model>/escalate`. It gets the step when the model is stuck:
  - the call timed out or hit the tool-call cap: the stronger model goes before the fallbacks;
  - the gate failed on every write attempt but the last: the stronger writer does the last attempt and keeps the change;
  - the reply had no format line, also after the reminder: the stronger model gets one try.

  A usage limit is not stuck: it goes to the fallbacks, because the stronger model is often on the same subscription. The stronger model keeps the flow rules, as a fallback does. The switch line says `REASON: stuck: ...`.
- Only flow calls (plan, build, fix, review) have fallbacks. `triage`, `note` and `digest` do not yet.

### Skills

A skill is a plain folder with a `SKILL.md` (the Agent Skills format). A reference names it, in three forms:

| Reference | Folder |
|---|---|
| `lean-code` | built in: `mush/roles/skills/<name>/` |
| `project:debug-notes` | this project: `skills/<name>/` next to `mush.toml` |
| `global:news` | global: the path under `~/.agents/skills`, then `~/.claude/skills` (the first folder that has it). `MUSH_GLOBAL_SKILLS` (folders split by the path separator) replaces both. |

`[skills].use` lists the references the workspace may use; an agent's `skills` must be in it. mush puts the skills into the prompt itself, so nothing depends on a CLI's own skill loader and any model gets them.

The checkbox on the Skills tab means "allowed in this project", for the flows and for the chat:

- **Flows:** a checked skill is in `[skills].use`, so an agent or a step can name it. A built-in skill that an agent, a step or mush itself uses is always on; its box is locked and names the users.
- **Claude Code chat:** a skill in `~/.claude/skills` is loaded by Claude Code itself. Unchecked, it gets `"user-invocable-only"` in `skillOverrides` of `.claude/settings.local.json`: Claude does not see it, and the person can still type `/<name>`. This is a personal setting, not in git. A skill that was never unchecked stays visible; it shows "chat only" while it is not in `[skills].use`.
- **Not controlled:** Codex chats (Codex ignores `skills.config` in a project's `.codex/config.toml`, tested with 0.163.0; only the global file or a start flag works), Claude Code plugins, and the skills in the project's own `.claude/skills`. It guides the agent and is not a security limit: an agent can still read a skill file by its path.

- A model that can read files (READ or WRITE through claude, codex or cursor) gets a short list: the name, the one-line `description` and the path of each skill. mush copies only the chosen skill folders into one temporary folder for the call and mounts it read-only at `/mush/skills`. The model opens a `SKILL.md` only when the task needs it, and other files next to it only when the `SKILL.md` points to them.
- A model that cannot read files (TEXT, COLLECT and every api model) gets the full skill bodies inline, as `# Skill: <name>`.
- The prompt order is: role text, skills, input, then the style.
- A prompt holds one marker line for the skills until `agents.call` knows the access and the model kind. It fills the marker in, and no marker reaches a model.

**Jobs.** A skill can have jobs. A job is one file, `jobs/<job>.md`, in the skill folder, and nothing else. Its front matter has three lines: `when` (when to use it), `input` (what it gets) and `returns` (what it gives back). `SKILL.md` holds what every job needs and one line per job: `- <job>: use when <trigger>. Returns <what>.`

- A step picks jobs with `jobs` (see The graph). A job reference is `skill#job`, for example `review#break`, `project:review#break` or `global:my-skill#job`. A short `job` is valid when only one skill of the step has a job of that name.
- The skills of a step are the skills of its type (or of its agent's prompt), of its agent and its own. The config check resolves each reference against them. An unknown skill or job is an error that lists the valid jobs.
- The text of the picked job is always inline under `## Your job`, for every kind of call: the reference on the first line, then the body of the job file. A run must not depend on the model opening the right file.
- A skill with no job picked gives only its `SKILL.md`. A call that can read files can open a job file by its line; an inline call cannot. So a step on an api model whose skills have jobs should name one. Without one, `mush ui` shows a warning.
- An agent has no `jobs` key. The jobs of an agent are the job files of its skills. `jobs` on `[agents.<name>]` is a config error that names the new place.
- The built-in steps use these jobs when the step names none: `plan#critique` (the plan critic), `review#break` and `review#task` (the review), `review#recheck` (the recheck of a fix). Every other built-in role has its own job (`prompts.ROLE_JOB`), for example `debug#diagnose` for a diagnosis, `plan#risks` for a risk assessment and `judge#findings` for the review judge; a judge of the `judge` role takes `judge#proposals`, `judge#diagnoses` or `judge#security` by what it judges. A step that names jobs gets those instead.
**Flow files.** A flow file draws the logic of one job as a flowchart on the Skills tab. It is `jobs/<job>.flow.json` next to the job, or `SKILL.flow.json` for a skill with no jobs (it draws the first numbered list of `SKILL.md`, for example the ladder of `lean-code`). It holds only the shape and short labels; the text stays in the job file.

```json
{"nodes": [{"id": "in", "kind": "input", "label": "Bug report"},
           {"id": "s1", "kind": "step", "step": 1, "label": "Read the whole error"},
           {"id": "d1", "kind": "decision", "label": "Cause found?", "detail": "Stop when one cause is left."},
           {"id": "e1", "kind": "end", "label": "Report: cause + fix"},
           {"id": "f1", "kind": "fail", "side": true, "label": "No cause"}],
 "edges": [["in", "s1"], ["s1", "d1"], ["d1", "e1", "yes"], ["d1", "f1", "no"]]}
```

- A node has an `id` (unique), a `kind` (`input`, `step`, `decision`, `end` or `fail`) and a `label` of at most 32 characters.
- `step` is a number n: the node draws step n of the job (the n-th item of its `## Steps` list). A step or decision node can have it. When the person clicks the node, the page shows the full text of step n and its "Done when" check from the job file.
- `detail` is the text for a node with no `step`. `side: true` puts the node in a column to the right.
- An edge is `[from, to]` or `[from, to, label]`. The nodes go top to bottom in their order. An edge to an earlier node is a loop: a dashed line on the left.
- A job with no flow file shows "No flow yet" and "Draw flow". It runs the job `skill#flow` (role `skill-flow`, the model of the `skill-check` flow, `POST /api/skill/flow`). The reply is written only when the script check finds no error in it, and only to a skill that the page can write.

**The skill check.** A skill must be easy to read and to check, so each new or changed skill gets a check. It has two parts, then the person decides.

1. **The script** (`mush/skillcheck.py`, no model). It reads one skill folder and gives each problem with its level, file and line. An error fails the check; a warning does not.

   | Rule | Level |
   |---|---|
   | `SKILL.md` exists; its front matter has `name` and `description`; `name` is the folder name | error |
   | Each `jobs/<job>.md` has a line `- <job>: use when ...` in `SKILL.md`, and each such line has its file | error |
   | Each job has `when`, `input` and `returns` | error |
   | `SKILL.md` has at most 120 lines, a job at most 150 | error |
   | A link to a file of the skill that does not exist (a path under `jobs/`, `references/`, `scripts/`, `assets/` or another folder of the skill, or a bare lower-case `.md` name; a repo file the skill only names, such as `pyproject.toml` or `README.md`, is not a link) | error |
   | The description starts with "Use when"; a job line says "Returns ..." | warning |
   | No capital boosters (`MUST`, `IMPORTANT`, `CRITICAL`, `NEVER`) and no "Iron Law" | warning |
   | A job has Goal, Steps, Stop and Report in this order; each step has "Done when"; the report has the `Skipped:` list | warning |
   | Two jobs whose `when` lines share most of their words (a reader cannot pick one) | warning |
   | A file of the skill that no file links to (a job file is named by its line, so it is never an orphan) | warning |
   | A flow file is JSON with known node kinds, unique ids, edges between existing nodes, and a `step` that the file has | error |
   | A job has no flow file; a flow leaves a step out, has not exactly one input node or no end node, or a label longer than 32 characters | warning |

2. **The agent review:** one call with the job `skill#check`, in the system flow `skill-check`. It gets the skill files and the script result. It returns findings with a suggested change, or none. It never edits the skill.

`mush skills check <ref>` runs part 1; `--review` adds part 2. In `mush ui`, the Skills tab shows each skill as a map: `SKILL.md`, then each job with its `when`, `input`, `returns` and the agents and steps that use it (a skill or job that nothing uses is marked unused; an agent never picks a job, a step or a built-in step does). The list shows the job count and the part 1 state of each skill. Save runs part 1 on the draft first; with problems, a second click saves anyway. "Run agent review" runs part 2. "New job" makes `jobs/<name>.md` from the job template and adds its line to `SKILL.md`. A job reference in a prompt of the run view opens the job. `mush doctor` runs part 1 for each skill that `mush.toml` names (`[skills].use`, the `skills` of each agent and of each flow step): an error fails, warnings are listed. Every built-in skill passes part 1 with no problem (a test checks it).

- **Coverage goal.** The built-in skills cover almost every user need, so a person writes a skill only for a narrow case. The reference sets are gstack, pstack and mattpocock/skills (all MIT): a need that one of them covers is reason enough for a job, and each job must be as good as the best reference for that need, not a copy of it. The map of needs and the target set is `plans/skills-coverage.md` (rule S8 in `plans/skills.md`). A job that adapts text keeps a `LICENSE-<source>` file and an "Adapted from" line in its `SKILL.md`.
- The built-in skills are 14, with 64 jobs:

  | Skill | Jobs |
  |---|---|
  | `lean-code` | none: the rules for every change |
  | `plan` | interview, steps, critique, risks, premise, spec, tickets |
  | `design` | shapes, deepen, domain, prototype |
  | `debug` | diagnose, trace, flaky, harden, forensics, perf |
  | `test` | first, honest, mocks, mutation, audit |
  | `review` | task, break, recheck, pr, security, reuse, gates, blast |
  | `judge` | proposals, diagnoses, critiques, risks, findings, security, compare |
  | `verify` | prove, qa, number, climb |
  | `ship` | pr, babysit, modernize, release |
  | `docs` | update, write |
  | `explain` | how, why, teach, catchup, research |
  | `cleanup` | deslop, refactor, cuts |
  | `learn` | retro, handoff, resume, rules |
  | `skill` | from-source, check, flow, slim, sharpen |

  Each built-in job has a flow file, and `lean-code` has `SKILL.flow.json`. An old built-in name (`tdd`, `review-bar`, `judge-risks`, ...) is a config error that names the new skill or `skill#job`.
- The built-in agents have the skills their roles use: `planner` lean-code, plan, design; `thinker` lean-code, plan, debug, design; `judge` lean-code, judge; `writer` lean-code, test, debug, cleanup; `reviewer` review; `helper` none. The method of the roles `learn`, `digest` and `note` is in the skill `learn`: their role files keep only the input and the output format, and name the skill; `learn` also takes the job `learn#rules`.

**The blind test.** A skill change must make the output better, not only different. The test runs only on request, because it costs model calls: `mush skills compare <ref>`, or Compare in the skill editor (`/api/skill-compare`): the person ticks saved steps, reads A and B side by side with the scores and the judge text, then "Show which one is new", then Keep or Revert (a confirm dialog shows the exact git command first).

1. **Inputs.** 1-5 saved steps of past runs that used the skill: their prompt names the skill in its skills line or a job of it under `## Your job` (`.mush/runs/<id>/steps.jsonl`). `--runs <run-id>/<step>,...` picks them; without it, the newest 5. No new task is invented.
2. **Versions.** The old version is the skill folder at git `HEAD`; the new one is the working tree. A skill that is not in git (a global skill, often), has no file at `HEAD` or has no change stops the test with a message.
3. **Run.** Each step runs once per version with the same model, K times (`--runs-per-input K`, default 2; one model reply is not repeatable): its own model, or `--model <name>`. Each run is judged on its own. Its saved prompt is rebuilt for each version: the skill's job text under `## Your job` is replaced, and the skill bodies go inline (a text call, the same for both). The prompt does not say that it is a test.
4. **Labels.** The two outputs get A and B in random order. The record keeps which one is new.
   **Negative control.** One more judge call on the first step gets two outputs of the old version (the first two runs; with K = 1, one more old call). They are the same version, so the judge must score a tie. When it does not, the result says "judge not reliable", and the person should not trust the scores.
5. **Judge.** One call per run of a step, with the role `skill-compare` and the job `judge#compare` (agent `judge`). It gets the step's input without the job text, what the job returns (both lines, when the change edits it) and the two outputs. It never sees which one is new. It scores each output 0, 1 or 2 on 5 questions, the same for every skill: does it meet what the job returns; is every claim backed by evidence; does it stop where it should; is it short; is the `Skipped:` list honest. The first line is `WINNER: A`, `WINNER: B` or `WINNER: TIE`, then `SCORES A: ...` and `SCORES B: ...`.
6. **Person.** mush shows both outputs, the judge's text and scores, then which one is new, and asks: keep or revert. Revert runs `git -C <repo> checkout HEAD -- <skill folder>` only after the person says yes to that exact command; it puts back the files git tracks, and a new file stays. With `--yes` or with no terminal, nothing is reverted and the decision is `undecided`; mush prints the command. When the person disagrees with the judge, the rubric is the first suspect.
7. **Record.** `.mush/skill-tests/<skill>/<date-time>.json`: the skill, the commit, the steps (one entry per run, with its `run` number), which label was new, the scores, the winner, the judge's text, `runs_per_input`, the negative `control` and `judge_reliable`, and the decision. The outputs are not kept. Storage item `skill-tests`, `keep_days` 365 by default.

`--dry-run` lists the steps and the calls it would make; it calls no model and writes nothing.

### Style

The style says how agents write, for the person and for other agents. It is at the end of every agent prompt that mush sends (`agents.call`; not for COLLECT calls, which return JSON only), and in the generated block of `AGENTS.md`, which Claude Code, Codex and Cursor read in the workspace.

- `[style]` has two slots: `to_agents` (what other agents read) and `to_user` (what the person reads). The `style` key of an agent picks its slot. The `to_agents` style goes into `AGENTS.md`.
- A slot is `"plain"` (the default, built in), `"none"`, a Markdown file the team writes (a path from the workspace root, or with `~`), or an https URL to a shared file. A GitHub page link to a file works; mush reads its raw form.
- `plain` (`mush/styles/plain.md`) is based on ASD-STE100 (about 80% strict) and an answer-first shape: short by default, details only when asked; the result or the next action first; at most 5 items in a list; one fact per sentence; every "not", "never", "no" and "only" kept; code, commands, paths and errors copied exactly.
- A URL is fetched by `mush sync` into `.mush/style.md` (`.mush/style-to_user.md` for `to_user`); runs read that copy. When the fetch fails, sync warns and keeps the copy.
- At most 8 KiB, because it goes into every prompt.
- A broken style never stops a run: agents get `plain`, and `mush sync` and `mush doctor` name the error.
- A fixed reply format of a role wins over the style.

### Migration of the file

`mush migrate [--dry-run] [--stop-runs]` rewrites an old `mush.toml`. It shows the diff, asks, and keeps the old file as `mush.toml.pre-migrate.bak`. On a file of the new shape it does two later moves, each with its own backup: the When of flows into `[hooks]` (`mush.toml.pre-hooks.bak`, see Events and hooks), and the old `[agents.<name>]` blocks out (`mush.toml.pre-agents.bak`). An old agent block goes when it has only `prompt` (built in), `skills`, `output`, `tools`, `style` and `model = "auto"` (or none), and no flow node names it; each step then uses its built-in agent, its role's own contract and skills, and `[defaults] model = "auto"` is added. A block with a custom prompt, a fixed model or keys of its own stays, with a note.

- Each `[agents]` entry becomes `[models.<name>]`. A `fallback` list of names becomes inline entries, flattened in the order the old engine used (the list, then the lists of those, each once). `escalate = "opus"` becomes `{ effort = "max" }` when only the effort differs, else a full entry.
- Each `[roles]` key becomes `[agents.*]` blocks with `prompt`, `skills`, `output` and `tools` from the role file, and the old value as `model`. One role feeds more than one agent: `propose` feeds `propose` and `investigate`; `review` feeds `review` and `check`; `write` feeds `writer` and `test-first`; `judge` feeds the five judge agents; `planner` feeds `draft` and `planner`. A role that is not set gives no block. `[skills] use` lists the skills the new agents name.
- `[flows] build = { ... }` becomes `[flows.build]`; its `agent` key becomes `solo_model`. `[style] file = X` becomes `to_agents = X` and `to_user = X`.
- It keeps comments and every block it does not change. It checks the result with `config.problems` and writes nothing when the result has a problem.
- It refuses while a run is waiting, running or blocked, because such a run cannot resume in the new format. `--stop-runs` marks them `stopped` and lifts the push block of their trees. It never overwrites an existing `mush.toml.pre-migrate.bak`.
- `.mush/flows/*.toml` (an old flow override with `steps`) is not migrated yet; migrate names the file.


## Flows

A flow is a graph of nodes and edges. A built-in flow is a short file; a workspace may define a flow in `mush.toml` as `[flows.<name>]` with `nodes` and `edges`. A flow in `mush.toml` wins over the built-in flow of the same name.

The engine runs every flow from a graph. Built-in graphs are in `mush/flows/builtin/*.toml` and include canvas coordinates. The Flows page shows a flow for reading: for `do` also the checks around the one step, and the way back when one fails. It edits a flow only in dev mode, or when `mush.toml` has that flow already.
The runtime no longer reads `.mush/flows/` overrides or the `steps` key.

| Flow | Steps |
|---|---|
| `do` (the default) | one agent session does the task; mush checks it at the borders (see Free mode) |
| `plan` | plan interview (at most 3 rounds; the planner asks only what the code cannot answer; `--yes` lets it decide) → one plan review (the critic, rubric: scope, data flow, tests, open debts; its problems go into the plan) → approve → each ticket of `## Tickets` becomes a task (`from: plan:<file>#<n>`) |
| `build` | plan (one planner; none when the task is a ticket of an approved plan: `--task <id>`) → approve → write (another agent) → gate → a UI review when a UI file changed → review loop. See Build: plan, write, review. |
| `fix` | diagnose (one investigator; a council with `--council`) → approve → failing test (must fail) → fix (test unchanged) → gate |
| `review` | the focuses `break` and `pr` (and `security` for a risky change), each a fresh call → the judge verifies each finding, merges and keeps at most 7 → one review |

Councils are off by default (plans/flows.md, decision 2): `--council` or `[flows.<flow>] council = true` turns one on. The evidence: a council of planners or writers does no better than one agent at the same cost.

**Who decides that a change is risky (group C).** Code, from the diff (`risk()` in `mush/flows/engine.py`), never the writer: more than 25 files or 800 changed lines; a risky path word or a CI or compose file; a test removed or weakened; a changed check (gate, CI, lint, `mush.toml`); files outside the named areas; a file an open debt or issue names; the person's `[areas.<name>] risky` globs; `[review] second = "always"`. A planner can raise the group, never lower it; only the person lowers it (`--group NC`). The run keeps the group and why (`risk`).

### The graph

```toml
[flows.build]
council    = true                 # settings of the flow sit next to the graph
solo_model = "gpt"
nodes = [
  { id = "start",    start = true,                                          x = 0,   y = 120 },
  { id = "plan",     agent = "draft", model = "gpt",                        x = 80,  y = 120 },
  { id = "big",      if = "group == C",                                     x = 280, y = 120 },
  { id = "critique", agent = "critique", model = ["claude", "grok"], jobs = ["critique", ""], merge = "all", x = 500, y = 40 },
  { id = "ok",       approve = true,                                        x = 600, y = 140 },
  { id = "write",    agent = "writer", model = "claude", gate = true,       x = 680, y = 140 },
  { id = "review",   agent = "check", model = ["gpt", "gpt", "grok"], jobs = ["break", "task", ""], min_ok = 2, merge = "judge", judge = "check-judge", judge_model = "gpt", loop = 3, x = 860, y = 140 },
  { id = "end",      end = true,                                            x = 1060, y = 120 },
]
edges = [
  { from = "start", to = "plan" },
  { from = "plan", to = "big" },
  { from = "big", to = "critique", when = "yes" },
  { from = "big", to = "ok", when = "no" },
  { from = "critique", to = "ok" },
  { from = "ok", to = "write" },
  { from = "write", to = "review" },
  { from = "review", to = "end" },
]
```

The agents and models that the example names (`check`, `check-judge`) are set in `[agents.*]` and `[models.*]`. The jobs (`critique`, `break`, `task`) are job files of the skills of each step (see Skills). A node has an `id` (letters, digits, `-`, `_`; unique) and exactly one of the kind keys below. `x` and `y` are the place on the canvas of `mush ui`; the engine ignores them.

| Kind | Key | What it does |
|---|---|---|
| Start | `start = true` | The one entry. `on` is the trigger: `"manual"` (default), `"trello"` (`board`, `list`) or `"github"` (`repo`, `event`, `label`). A trigger other than `manual` is stored; it starts a run only through `mush poll <flow>`. The events that start a flow are in a hook (`[hooks.<name>] flow = "<flow>"`, see Events and hooks); `on` as a list of events in the Start node is the shape before hooks: it still works for one release, and `mush migrate` moves it. |
| Step | `agent = "<agents name>"` | One call, or a council. Keys: `model`, `jobs`, `min_ok`, `merge`, `judge`, `judge_model`, `solo`, `gate`, `loop`, `after`, `interview`, `red`, `keep_test`. |
| If | `if = "<test> <op> <value>"` | Two arrows out: one `when = "yes"` and one `when = "no"`. |
| Route | `route = [{ name = "<path>", if = "<condition>" }, ...]` | Sends the work down the paths that fit the change. Code decides, with no model call. One arrow per path with `when = "<path>"`, and one with `when = "else"` for no match. `pick = "all"` (default) runs every path whose condition is true; `"first"` runs only the first one, from the top. |
| Ask | `ask = "<question>"` | Asks the person. `answer` is `"radio"` (pick one), `"check"` (pick any) or `"text"`. `options` (radio at least 2, check at least 1; each at most 40 characters, unique). `default` is the answer `--yes` takes; with none, the run waits. |
| Approve | `approve = true` | The person approves the plan: the plan, the checks that are missing, the group and the areas are shown. `--yes` approves, except a "not checked" job or a high finding. |
| Check | `check = true` | A gate run with no writer. In a hub it checks the repos that changed; `repos = ["<repo>", ...]` names the repos to check instead (none of them in the trail: the gate is skipped, not passed). `expect = "failed"` requires a check failure. With `evidence = true`, its output is evidence for the investigators. |
| Connect | `connect = "<service>"` | A service: `trello`, `slack`, `notion`, `github`, `docker`. Keys: `access` (`"read"` or `"write"`), `read` and `write` (the items the node uses), `target`. At run, only the Trello card and GitHub work, each after a yes; mush never posts to Slack or Notion on its own. |
| End | `end = true` | Ends the run. `outcome` is `"done"` (default), `"failed"` or `"person"` (needs a person: the run waits). |

Keys of a Step:

- `model`: one model name (solo), `"winner"` (a write agent), or a list of 2 to 8 names (a council: one call per name; a name may repeat). With no `model`, the default `model` of the agent applies (see Agents).
- `jobs`: one job per member, in the order of `model`; `""` is no job. With one model, a list of one job. A job is a job reference, `skill#job` or a short `job`, of the skills of the step (see Skills). With a pool of the agent and no `model` list, the members are drawn from the pool, rotated by run id.
- `min_ok`: how many members must answer. A failed member first tries the fallback of its model. Fewer answers than `min_ok` fail the step. Between `min_ok` and all, the "not checked" rule applies as before.
- `merge`: `"judge"` (default; a judge reads the replies under shuffled, anonymous labels), `"all"` (every reply goes on unchanged) or `"vote"` (the most common first line; a tie counts as the agent's "no"). `judge` names an agent and `judge_model` a model; both are for `merge = "judge"` only.
- `solo = "skip"`: the node is skipped in a solo run (the critique).
- `gate = true`: the gate runs after the write step. A write agent is never a council. In a hub every gate of a flow (a write step, a Gate node, free mode) checks only the repos that the trail changed; before any change (the evidence of `fix`), the repos of the run's areas, else all.
- `loop = N`: on a write node, N attempts. On a review node, N rounds: review, fix by the nearest write node upstream, gate, recheck of the fix diff only.
- `after = ["<hook>", ...]`: hooks that run after the step and before the gate (see Hooks). A failing hook fails the attempt, and the writer retries.
- `interview = N`: the agent asks the person up to N rounds of questions; answers survive a resume (the `plan` flow).
- `red = true`: the write agent adds only a reproduction test; the gate must fail and name it. `keep_test = true`: a later write step must not change that test (the `fix` flow).

Rules of the graph:

- Exactly one Start node. At least one End node. Every other node is reachable from Start. A node that nothing leads to is an error: "not connected".
- Any node except End may have several arrows out; any node except Start may have several arrows in. Several arrows out of a Start or a Step run in parallel. A node with several arrows in waits for every branch that runs; a branch that an If or a Route skipped does not count. Two arrows between the same two nodes are an error, except two paths of one Route.
- An If node has exactly one yes arrow and one no arrow. A radio Ask has one arrow per option, each with `when = "<option>"`. A check or text Ask has exactly one arrow, with no `when`.
- A Route node has one arrow per path and one `else` arrow. A path name is unique, at most 40 characters, and not `else`. Its conditions are `repo <name>` and `area <name>` (a changed file is in it; an area counts its sub-areas), `file <patterns>` (a changed file matches), `only <patterns>` (every changed file matches), and every If test. Patterns have a comma between them, and match the path in the trail or in the repo. With no change, only `else` runs. When several paths have a gate, the end of the run stamps the last gate result of each repo.
- The If tests are `group` (`NC`, `C`), `gate` (`passed`, `failed`), `review` (`LGTM`, `findings`), `risky` (`yes`, `no`) with `==` or `!=`, and `diff_lines`, `diff_files` with `>`, `<` or `==` and a whole number. The tests, the services and the triggers are tables in `mush/flows/conditions.py`; the engine and the UI read the same tables.
- Flow keys next to `nodes` and `edges`: `council`, `solo_model`, `comments` (the review flow), `on_wait` and `on_end` (the shape before hooks: a run.wait or run.end hook replaces them, and `mush migrate` moves them). See Hooks.

**Hooks.** (When → Does: see Events and hooks.) A command hook (`[hooks.<name>] run = ...`) runs on the host in the trail folder of its `repo` (else of each repo the step changed), with its `timeout` (default 300 s). `after` runs after an agent step and before the gate: the gate sees the files the hook formatted, and a failing hook fails the attempt like a failing gate (its output goes to the attempts log). `on_wait` runs once when a run stops as `waiting`. `on_end` runs once when a run ends as `done`, `failed`, `stopped`, `rejected` or `blocked`, also after a crash in a node; a failing `on_wait` or `on_end` hook is only logged. **Trust:** a hook is code from `mush.toml`, so the first run of each hook asks once on a terminal. The yes is stored in `.mush/hooks-ok` (local, git-ignored), keyed by a hash of the hook's `run`, `repo` and `timeout`; a change asks again. With no terminal a hook does not run and the run says so. `remind_every` repeats `on_wait` only while mush waits at a terminal prompt; a stopped run has no process, so it gets no reminder.

**Protect.** After each writer step mush compares the writer's own diff with the repo's `protect` paths. A hit fails the attempt, mush restores only the protected paths, and the rest of the diff stays. In a one-repo workspace `mush.toml` is protected by default.

**Connect at run time.** `trello` (create a card) and `github` (`gh`: open PR, comment, review) run only after a person's yes in a terminal; `--yes` never answers them. Slack and Notion writes stay refused.

**Council on or off.** `[flows.<flow>] council` sets the default per flow; `--council` / `--solo` override it for one run. Solo runs one model (`--model`, else `solo_model`, else the first model of the first role): no judge, the same approve → write → gate steps.

**Scheduling and state.** `state.json` stores `nodes[id] = {status, seq, result}`. Node status is `done`, `waiting` or `skipped`.
Completion increments `seq`; `latest(key)` reads the result with the highest completion sequence.
Retry, review and interview state use node ids.
An incoming edge is resolved when its source completes or the edge becomes dead.
A join waits for every incoming edge to resolve and runs when at least one is live.
A node with only dead incoming edges is skipped; its outgoing edges become dead.

**Skip reasons (S9).** Every skip says why, so the person can tell a correct skip from a bug. A skipped step stores `{"skipped": true, "reason": "..."}` as its result, and the run view shows the reason on the step.

| Skip | Reason |
|---|---|
| A dead path (status `skipped`) | `the if step '<id>' took '<branch>'` (`the ask step ...` for an Ask); a node after a skipped node takes its reason |
| `solo = "skip"` in a solo run | `solo: the flow runs with one model` |
| The plan judge with nothing to judge | `no critique`, `every critic agrees`, `every critic that replied agrees`, or the solo reason |

There is no manual skip of a step today; when one comes, its reason is `skipped by <name>`. The event log keeps its lines.

**The `Skipped:` list.** The report of every job ends with a `Skipped:` list: each step of the job that the agent did not do, with the reason, or `Skipped: none`. mush reads the last `Skipped:` line of each reply (`prompts.skipped_list`) and keeps the list in the step result as `skipped_steps` (a council reply gets `<agent>: ` before each item). The format line of the reply stays the first line, so nothing else changes. The run view shows the list above the report. The writer's "Partial work in the trail" list stays as it is.
Ready nodes run in a thread pool. A Stop prevents new nodes from starting; running nodes finish before the run stops.
Successful End nodes defer final checks and stamps until all live branches finish.

**Snapshot and resume.** A run copies settings, prompts, skills and styles into `.mush/runs/<id>/snapshot/`. A project or global skill is copied; a built-in skill ships with mush and keeps its name, so one skill never has two names in a prompt.
Gate files remain live because their text is part of the gate cache key.
Resume uses the snapshot and skips completed nodes. Notes, the task and repo commits must still match.
A changed `mush.toml` prints: "settings changed since the run started; this run keeps the old ones; add --new to start a new run".
`--new` starts a fresh run. `--from <node>` clears that node, its descendants and their retry and question state.
`--answer [node=]<value>` answers a waiting Ask; repeat it for a checklist or several waiting questions.
When several Asks wait, each answer must name its node. With `--yes`, an Ask takes its default or waits.
Each call record keeps `agent` as the model name and adds `node` and `as` for the graph node and agent job.

**Every reply counts or says why.** Each role's reply starts with a fixed format line. Text before that line is cut. A reply with no such line is asked once more with a format reminder; if it still has none, it is dropped and kept in the run folder (`dropped-<call>.md`). When a council judges fewer replies than it asked for, the report starts with a "council degraded" warning, so a half council never reads like a full one.

**A writer is judged on its own edits.** A trail can hold work that is not committed yet. A write step compares the trail after the agent with the trail just before it, so "the test-first agent changed only tests" and "the writer changed nothing" are about that agent's edits only. The diff the run reports and the gate still cover the whole trail against its last commit.


### Build: plan, write, review

One agent plans, other agents check the plan, a different agent writes, and fresh agents review the result. The same agents fill every step; only their job changes. No agent reviews its own work in the context it wrote it in.

1. **Plan.** A task that is a ticket of an approved plan (`mush plan`, then `mush build --task <id>`) is built from that plan and its ticket, with no call. Else the `draft` agent writes a short plan. The plan critique is in `mush plan`, not in `build`.
2. **Group.** The code decides it from the diff after the write (see "Who decides that a change is risky").
4. **Approve**, then **write**: the writer is never the planner when another agent can write. The writer's reply ends with a handoff note (assumptions, places it is not sure of).
5. **Gate.** Review starts only on a change that passes the gate.
6. **Review loop.** Fresh reviewers (the `check` agent) get one job each and only the inputs that job needs:

   | Job | Sees | Answers |
   |---|---|---|
   | `review#break` | diff, code | How does this break, lose data or leak? It is also the security review: injection, secrets, trust boundaries, authorization, unsafe defaults, dependencies. |
   | `review#task` | task, plan, handoff note, diff | Does this do what the task asks (read the task first: a plan can misread it)? Is every plan step done, and done right? |
   | `review#ui` | task, diff, code | What goes wrong for the user of a changed screen: states, actions, access, fit with the app, layout? It reads code only, not the screen. A Route before the review runs it only when a UI file changed (`*.tsx`, `*.css`, `*.html`, ...), for at most 2 rounds. |
   | `review#recheck` | the last findings, the fix diff | Is each finding fixed? Did a fix break something? |

   - `NC`: one `review#task` (it sees the task and its "Done when"). `C`: `review#task` and `review#break`, and `review#break` goes to a reviewer of the other model family than the writer (Claude writes, Codex reviews; mush picks it, within the limit rules; with one family only, a fresh call of the same). Which agent gets which job changes from run to run.
   - **Senior bar.** A finding must be fixed before merge: it breaks (`[BREAK]`), it misses the task (`[TASK]`), it loses or corrupts data or damages the codebase (`[DATA]`), it leaks or opens a security hole (`[LEAK]`), or it breaks a rule (`[RULE]`). Each needs a real impact. Everything smaller is a nit: listed, never blocking. `LGTM` is a normal result.
   - When every reviewer says `LGTM`, there is no judge call. Otherwise the judge verifies each finding against the code, also for a single reviewer, drops the refuted ones, and numbers the rest (`F1`, `F2`) with the reviews that found them. The run records each review (`reviews`: the findings reported, the ones kept, their titles) for calibration.
   - **Fixes.** The writer of the change gets the confirmed findings, each with the judge's `Fix:` line, and fixes them; then the gate runs. The reviewers do not propose or check fixes: that cascade cost up to a third of a build's tokens, and the gate and the recheck catch a wrong fix.
   - Round 2 and later: the first finder rechecks only the fix diff. The loop ends at `LGTM`, or stops after `rounds` (default 3) with the open findings in the run's `review.md`; the edits stay in the trail.
   - **A job that drops out is not an agreement.** When a critic's or reviewer's call fails or times out, its job goes once more to another agent of the list. A job that still has no reply is listed as `not checked` at plan approval, and at the end of the build the person must accept the change without it; `--yes` never does.
   - **The repair ladder** (every flow): `loop` tries on the same model (2 in the built-in flows), `loop` on a stronger model (with the ledger of the attempts, not the failed chain), one premise check (the writer writes `## Premise`, what its fixes assume, and tests it), then the person.
   - **No separate security step.** The `review#break` job covers security, and a `[LEAK]` finding that is still open after the last round stops the run like any other. A workspace that wants a separate security review adds `{ ask = "security", judge = "judge" }` to its own `build` flow; then a `high` finding needs the person, also with `--yes`.

**Tokens and time.** Every reviewer of a round gets the same context pack first (rules, napkin, areas, changed files, diff) and its job last, so the providers can cache the shared part. Independent calls run in parallel. A clean review ends the loop at once. `mush stats` shows, per job and agent, the findings the judge confirmed per 1,000 tokens, so a job that never finds anything can be dropped with evidence.

**One provider only.** A council does not need several providers: `[agents.propose] model = ["sol", "luna"]` with `[agents.judge] model = "luna"` mixes models of one provider. `model = ["sol", "sol"]` runs independent calls of the same model, with the least diversity.

## Events and hooks

Plans: `plans/triggers.md`, `plans/hooks-ui.md`. An event is a thing that happens at a border that mush controls; the list is closed:

| Event | When |
|---|---|
| `task.start` | a task comes in, before the work starts |
| `agent.done` | a writer ends with `RESULT: DONE` (a step flow) or `DONE`/`PUSH` (free mode) |
| `gate.fail`, `gate.pass` | the gate fails or passes |
| `before.push` | `mush pr` is about to push the trail of a run (also each push of its review loop); in free mode also when the agent ends with `PUSH` |
| `memory.change` | lessons are proposed for the napkin |
| `run.wait`, `run.end` | the run waits for the person; the run ends |
| `agent.stuck` | a writer is stuck (a stronger writer takes over, or the free-mode ladder) |
| `routine.manual`, `routine.timer` | the person (`mush run`) or a timer (`mush poll`) starts a routine |
| `proof.fail` | the proof check finds a test goal that is not met, or a fixed test file that changed |

A **hook** is When → Does: `[hooks.<name>]` with `on = ["<event>", ...]`, an optional `match`, and either `run` (a **command hook**: one line on the host, with `repo` and `timeout`, and the trust rule below) or `flow` (a **flow hook**: a flow; its agents run in Docker). `match` narrows it: `flow`, `area`, `files` (globs over the changed files), `model` (text or a list) and `try` (at least that try). `off = true` turns a hook off. When an event of a run matches, mush runs the hook in the run's folder and waits; the matching hooks run in name order, and the first that does not end `done` stops the rest. A flow hook's Start node gives the event (its text, files, model, try) to the flow as its input. A failed hook on `task.start` stops the run; on `agent.done` in a step flow its output is the gate output of that attempt (the writer tries again); in free mode it goes back to the agent; on `run.wait` and `run.end` it is only logged. A hook run never starts another hook. One flow can serve several hooks with different When parts. The run record keeps every event and every hook with why it ran or not (`triggers`); the Activity feed shows them, the run view has an "Events and triggers" box, and a flow hook's run shows under its run.

The **built-in hooks** are mush's own: `task-on-run` and `goal-on-start` (`task.start`; the old name `intake` still works), `debts-on-done`, `gate-on-done`, `proof-on-done` and `review-on-done` (`agent.done`, free mode, see below), `yes-on-push` and `ship-check` (`before.push`), `yes-on-memory` (`memory.change`) and `lessons-on-end` (`run.end`: a review finding kept in two tasks is proposed as a rule in `mush calibrate`, or as a check when a rule already says it; next to a check, a task that cleans up the old cases is proposed too). Only `off` can be set on them (`[hooks.review-on-done] off = true`); `proof-on-done`, `yes-on-push`, `ship-check` and `yes-on-memory` cannot be turned off.

**Test goals and proof** (`plans/proof.md`). With `[proof] goals = true` (off by default until an eval shows that it pays), a run fixes its test goals before the code. In `do` the free agent does it in its first turn, in its own session (no extra call): it ends that turn with `GOALS` and the goals, or `GOALS: NONE`; a DONE before the goals is sent back once. In `build` (after the approved plan) and `fix` (after the reproduction test) the **goals step** does it (node type `goals`, role `goals`, skills `test` and `verify`). It writes the goals and a test for each `test` goal; it may change only test files (other files are undone). mush runs each goal test where the gate runs: each must fail on the current code. Two tries; then, or when the goals agent says the plan and the task disagree, or when a task that changes code gets only `judge` goals, the person decides (`--yes` goes on; with no terminal the run waits). A reply `RESULT: NONE` (only docs, nothing to check) leaves the run without goals. The goals show on the screen at once. `--goals <goals.toml>` on `mush do`, `build` and `fix` gives the goals instead (the goals step then keeps them). `[proof] goals = true` turns the goals on. The file holds `task`, `input`, `output` and one `[[goal]]` per thing the result must do: `id`, `text` and `check` — `test` (`run` is the test command; the files in `test` are fixed), `command` (`run`, and `pass`: `exit <n>` or `contains: <text>`; default `exit 0`) or `judge` (the goal judge, role `goal-judge`, a model other than the writer when there is one, gives MET or NOT MET with evidence for each). mush keeps the goals in the run folder (`goals.toml`, each version in `goals/v<n>.toml`, a copy of each fixed test file), which no agent container mounts; the agent reads them in its prompt. A test file must exist in the trail when the goals are fixed. After the agent says DONE and the gate passes, `proof-on-done` runs: a changed fixed test file is put back and fails the check; each `test` and `command` goal runs where the repo's gate runs (its first target that can run here, never cached). A failure raises `proof.fail`, and the failed goals with their output go back to the agent (in a step flow, as the gate output of that attempt). The run record keeps each check (`goals.checks`). Only the person changes the goals: `mush goals set <run> <goals.toml>` or "Change the goals" in the run's "Test goals" box; each change is a new version (`goals/v<n>.toml`, `goals/hashes.json`), and the next check and the agent's next turn use it. `mush goals <run>` shows the goals and their last check. The old `[triggers] off = [...]` list still works; `mush migrate` moves it.

**The move (`mush migrate`).** The When of the shape before hooks moves into `[hooks]`, comments kept, the old file as `mush.toml.pre-hooks.bak`: a Start node's `on` and `match` become a flow hook named after the flow; `on_wait = "<hook>"` (or `{ hook, remind_every }`) adds `on = ["run.wait"]`, `match.flow` (and `remind_every`) to that command hook; `on_end` adds `on = ["run.end"]`. A hook used by both with different flows is split (`<hook>-end`). Moving the When does not stop runs that wait.

A failed `before.push` trigger stops the push (`mush pr` says why); `mush pr` finds the run that made the trail (the newest one), and a trail that no run made has no triggers.

A **routine** is a flow hook on `routine.manual` and/or `routine.timer`: only the person (`mush run <hook> "<input>"`, or "Run now" in the Hooks tab, which opens a terminal) or a timer (`mush poll <hook>`) starts it, never an agent. A routine is always a flow hook, never a command hook. A Connect node that writes outside always asks the person, and `--yes` is never that yes. A Slack Connect node uses a configured Slack source (`target`, or the only one): a read gives ids, titles and links; a write posts the run's latest text to each of its `channels`, each after the person's yes, through the source's model with only `slack_search_channels` and `slack_send_message` (role `post`). `since = "last run"` on a read keeps the ids it saw in `.mush/routines/<flow>-<node>.json` and gives only new items.

### Free mode

`mush do "<task>"` runs the built-in `do` flow, the default for any task: one agent node with `free = true` (a write agent; `turns`, default 30; `loop`, default 2) and the `free` role.

- **The goal** (the built-in `goal-on-start` on `task.start`). Before any code, the agent reads what it needs and ends its first turn with `GOAL` and `## Goal`, `## Not part of it` and `## Done when`. The person says yes or what to change (`--answer "yes"` on resume; nobody there: the run waits). The yes saves the goal in the run and, when it has none, in the task (`mush tasks goal`). There is no question when the task has a goal, when its text has a "Done when", or with `--yes`; then the agent only checks that the task is clear. A question goes with `ASK:`, at most 3 numbered questions with a recommended answer each (more go back to the agent). Each agent of the run gets the goal.
- **Another task** (the built-in `task-on-run`). A chat that works on one task and starts a run with `--task <other>` stops with "This leaves T022 and starts T018. Continue?" before anything starts. After the person's yes the agent runs the command again with `--leave-task`. `--yes` does not answer it. There is no question when the chat worked on that task before.
- **The work.** One agent session does the whole task in a trail. Each reply starts with `DONE`, `PUSH`, `ASK: <question>` or `STUCK: <why>`.

- **Session.** Claude and Codex continue one session between turns: the session folder of the run (`session/<cli>`) is mounted at `/run/mush/session` and linked to the CLI's own session folder after the login is in place; Claude gets `--session-id`, then `--resume`; Codex `exec resume <thread id>`. A resumed turn gets only the news; a new session (the first turn, another CLI, a stronger model) gets the whole prompt with the news at the end.
- **DONE.** The checks run in this order, and the first failure stops the rest: the built-in `gate-on-done` (no gate when only docs changed: `[triggers] docs`, default `*.md`, `docs/*`, `plans/*`, `memory/*`, `notes/*`; in a hub only the repos that changed), the built-in `proof-on-done` (the check of each feature that the change touches, see Feature map; then the fixed test goals when the run has them, else a judge that is not the writer compares the change with the agreed goal, with what is not part of it, and with each "Done when"; a judge that cannot run is a warning, not a failure), the built-in `review-on-done` (as in the build flow: one reviewer against the task and its "Done when", and for a risky change a second of the other model family; the judge verifies the findings; none for docs only), then the workspace's `agent.done` triggers. A failed check goes back to the agent as its next input. All pass: the person accepts the change (`--yes` accepts). `[hooks.review-on-done] off = true` turns a built-in check off.
- **PUSH** is DONE with a note to push with `mush pr <trail>`. **ASK** asks the person (`--answer work=<text>` on resume, or a terminal); nobody there: the run waits.
- **Stuck.** `STUCK`, a check that failed `loop` times, a failed call, no change for 3 turns (`NO_PROGRESS`), or a trail that switches between the same two states for 6 turns (`PING_PONG`) climbs the repair ladder: a stronger model (its `escalate`, a higher effort, or the best other writer of the plan ranking) in a new session with the full brief and a handoff; then the premise check on that model (one try); then the person (the run waits).
- Lessons in a `## Lesson` section raise `memory.change` with the built-in `yes-on-memory` (it cannot be turned off): the person keeps them in the napkin or not; `--yes` keeps them; with nobody to ask they stay in the run (`proposed_lessons`). Lessons of the step flows go to the napkin on their own, as before.

## Pull requests

`mush pr [trail]` pushes a trail's branch and opens its PR. First the built-in **ship-check** (it cannot be turned off): the gate result must be for the commit that goes out (else the gate runs again, and a fail stops the push), no secret in the branch diff, the files outside the task's areas are shown, and a `## How it was checked` part (the gate and what it skipped, the review group and why, the review rounds, the "Done when") is added to a body from the commits. `mush babysit [trail]` brings the open PR to merge-ready: it reads the state on the host, reports a conflict (never resolves it), reruns a red check that the PR does not touch once after the person's yes, gives the open threads and the red checks to a `mush do` run in the trail, and pushes the fix through ship-check after a yes. It never merges and never posts. `mush build` and `mush fix` end with a trail to review and commit; `mush pr` is the next step. It needs a clean trail with at least one commit that the base branch does not have (in a hub, `--repo` when more than one repo has commits). The title and body come from the commits, or from `--title` and `--body-file`. mush shows them and pushes only after a yes. The push goes through the `pre-push` stamp check, and the title and body through the no-attribution check.

**Extra checks** find problems before human reviewers see the PR. A draft PR notifies no reviewer and cannot be merged, so the council can review the real PR, with its real title, body and diff. Before the push, mush asks:

```
Run extra checks before the PR opens? (draft → council review → fix → repeat until no findings → ready) [y/N]
```

- No: the PR opens ready for review, as usual.
- Yes: the loop below.
- `[flows.pr] extra_checks = "ask" | "always" | "never"` sets the default for the workspace; `[repos.<repo>] extra_checks` sets it for one repo of a hub. The default is `"ask"`.
- `--yes`, and every run with no person at a terminal, asks nothing: they use the setting, and `"ask"` counts as `"never"`.

The loop:

1. Push the branch and open the PR as a draft, with the approved title and body.
2. `mush review --council` reviews the draft. Refuted and accepted findings of earlier rounds go to the reviewers and the judge as known decisions, so the council does not raise them again. A finding that matches one of them keeps its decision without a question.
3. mush shows each finding with its own check: `confirmed` (the judge verified it against the code), `not checked` (the judge marked it unconfirmed), and the judge's refuted list. A council can be wrong; for example, a reviewer can use the wrong date for "today".
4. The person decides each finding: fix it with the fix flow, change it with the build flow (no reproduction test, for example a document), change the PR text, refute it, or accept it as a known limit. A refute or an accept needs a reason. A fix runs on the same trail with the gates and becomes one commit; the round's commits are pushed to the draft together. A new PR text is shown as a diff and edited only after a yes.
5. When something changed, go back to step 2.
6. When a review has no findings, or only refuted or accepted ones, mush asks: `The council found no open issues. Set PR #N ready for review and request <reviewers>? [y/N]`. Yes: `gh pr ready`, then the reviewers are requested. No, or nobody to answer: the PR stays a draft.

`max_rounds` (default 3) limits the reviews. When the limit is reached with fixes that no review has seen, or a fix run does not finish, or nobody can decide a finding, mush stops and lists the open findings; the PR stays a draft. Reviewers are `[flows.pr] reviewers` (musher ids or GitHub logins), else the lead who must approve the diff's areas; never the person who opens the PR.

Each round is recorded in `.mush/prs/<repo>-<number>.json`: the review run, the commit it reviewed, the findings, and the decision and reason for each. `<repo>-<number>.md` is the report of all rounds. Running `mush pr` again on the same PR continues the rounds, so the limit holds across runs.

mush never sets a PR ready and never requests reviewers without a yes: both notify other people.

## Workspaces

| Mode | Layout |
|---|---|
| 0 repos | `mush init` in an empty folder creates the repo and `mush.toml`. |
| 1 repo | `mush.toml` at the repo root, like `pyproject.toml`. |
| N repos | A hub folder with `mush.toml` and `[repos]`; clones under `.mush/repos/`, trails under `.mush/trails/<name>/<repo>`. |

The verbs are identical in all three modes.

What a workspace keeps (in the hub for N repos, in the repo for 0 or 1):

| Folder | Holds | Shared |
|---|---|---|
| `memory/` | rules, decisions, debts, the napkin, the dictionary, the index, the log and the schema | committed |
| `plans/active/`, `plans/completed/` | plans: a `mush plan` run that the leads approve is copied here with its risk register | committed |
| `docs/` | the project's own documents, research, specs | committed |
| `.mush/` | clones, trails, runs, gate cache, stamps, PR rounds, memory log, the knowledge graph with the code-map, the history from GitHub and Notion, summaries, the answers to its proposals, archive, local tasks, data sets (all of it on the Storage page) | local, git-ignored |

One project is one workspace. Projects never share a `.mush/`, and an agent sees only one trail of one workspace, so the work of one project cannot reach another.

## Gates and environments

The harness puts one prefix before the gate command:

| `env` | Runs |
|---|---|
| `none` | `<check>` |
| `mise` | `mise exec -- <check>` |
| `pixi` | `pixi run <check>` |
| `nix` | `nix develop -c <check>` |
| `docker` | `docker run --rm --network none --read-only <image> <check>` |

Default: `mise` for development, `docker` for gates. A native Windows or macOS target uses a host gate (`env = "mise"`) or CI.

A docker gate's `image` is a Dockerfile in the repo, a pinned image name, or `hub:<path>`: a Dockerfile kept in the workspace, for a repo the team does not change. It builds with its own folder as the context, and every file in that folder is a cache input. `services` takes `hub:<path>` the same way: a compose file in the workspace, whose folder is a cache input.

A host gate's checks run in a temporary copy of the tree, so they get the workspace root in `MUSH_WORKSPACE`: a tool kept in the workspace, such as a Python environment under `.mush/env/` or a script under `gates/`, is `%MUSH_WORKSPACE%\...` (Windows) or `$MUSH_WORKSPACE/...`. What such a tool holds is not a cache input, which is one more reason `env = "none"` is never cached. A docker check does not get it: a host path means nothing in the container.

### Closing the gaps to Nix

| Gap | Cover |
|---|---|
| Reproducibility | Images pinned by digest, repo lockfiles, apt snapshot date. `mush check` refuses unpinned `FROM` and installs. *(custom: pin lint)* |
| Hermetic tests | `--network none --read-only`; dependencies install at build time. |
| Result cache | Hash of the git tree, the Dockerfile text (or the pinned image name), the commands, the dependencies' trees and `mush.lock`; a stored pass skips the run. Two builds of one Dockerfile get different image ids, so the id is no input. A host gate is cached only with its lockfile (`mise.lock`, `pixi.lock`, `flake.lock`); `env = "none"` never. *(custom: from the CC verify stamps)* |
| Locked sources | `mush.lock`: each repo's commit and each gate's images; `mush lock` updates it. A repo's gate gets its `after` dependencies at their locked commits (or from the same trail), under `.mush-deps/<repo>` and `MUSH_DEP_<REPO>`; `mush check` warns when a clone is not at its locked commit. *(custom)* |
| Cross-repo builds | `docker buildx bake` in `after` order; Compose for services. |
| Shared cache | BuildKit registry cache. |

Known limit: an image rebuilt later may differ; the pinned digest does not. A repo that needs bit-for-bit builds keeps `env = "nix"`.

## Enforcement

| Rule | Where |
|---|---|
| Every agent sees only what mush mounts | every agent call runs in the sandbox container (see Sandbox) |
| Writer edits only its trail | the trail is the only writable mount; mush also checks the diff |
| No secrets in a diff | mush scans added lines; a hit blocks the run |
| Weakened tests flagged | mush flags removed tests, new skips, fewer asserts |
| Push only a gated tree | git `pre-push` hook checks the stamp |
| No attribution: no `Co-authored-by` trailer for anyone, no "Generated with" line, no agent or collaborator credit | git `commit-msg` hook; mush checks PR bodies before it opens or edits a PR |
Tool hooks (Claude, Codex) are optional comfort only. No rule depends on them.

## Feature map

`features/<repo>.toml` in the workspace says what the app of a repo does and how to check each part (`mush/features.py`). An agent that does not know what the app must do cannot check its own work. The file is optional. Each `[[feature]]` has `id`, `what` (what it does for its user), `files` (globs of its code in the repo), and optional `how` (how a user reaches it) and `check` (one command that uses it).

- The prompt of the writer has the map; the goal judge gets the features that the change touches.
- `proof-on-done` runs the `check` of each touched feature where the gate runs (at most 6). One that fails goes back to the agent.
- `mush features [repo]` shows the maps; `mush features check <repo> [id]...` runs the checks on the clone.

## Sandbox

**The writer has the tools of the gate** (`mush/sandbox/writer.py`). For a repo with a docker gate, the image of a writer is the gate's image plus the agent CLIs in `/opt/mush`, last on PATH. A short trial without network starts each CLI first; a gate image that cannot carry them gives a warning and the plain agent image. In a run with several repos it is the first repo that has such a gate. Mounts, network and rights do not change. A gate that runs on the host (`env = "none"`) gives no tools.

Every agent call runs in a container, for every provider and every role. The container is the access limit, so it is the same for Claude, Codex, Cursor and API agents. The provider's own sandbox is off inside it (a spike checks whether it can run as a second layer).

```toml
[sandbox]
engine = "docker"           # docker | podman
install_hosts = ["pypi.org", "files.pythonhosted.org"]   # optional; default: PyPI, npm, crates.io, Go proxy
```

| Call | Mounts | Network |
|---|---|---|
| reader (propose, judge, review, assess) | trail read-only; skills read-only at `/mush/skills` (claude, codex, cursor) | Headroom only (a Cursor agent: the Cursor hosts instead) |
| writer, tester | trail read-write; skills read-only at `/mush/skills` | Headroom only (a Cursor agent: the Cursor hosts instead) |
| install (no agent) | trail read-write | package registries only; after a writer's `DEPENDENCY:` line it updates the lockfile (`uv lock`, `npm install --package-lock-only`; `[sandbox] install` adds commands) |
| gate (no agent) | a copy of the trail; writable temp and output | none, except the gate's services |
| collect (task sources) | nothing | Headroom and the connector hosts of that source (`via = "claude"`: `api.anthropic.com`, `mcp-proxy.anthropic.com`) |

- One image holds the pinned agent CLIs (`claude`, `codex`, `cursor-agent`).
- Logins reach the container as a read-only copy of the credential file, or as a token variable (`CLAUDE_CODE_OAUTH_TOKEN`, `CURSOR_API_KEY`) passed by name. A login the CLI refreshed is written back to the host file, unless that file changed during the call.
- Host access is denied by default: no home folder, no other projects, no host Python or global packages.
- A timeout or cancel kills the container, which ends every child process.

### Clean

What no mush run uses anymore goes after the work, after the person's yes.

```toml
[clean]
after_run = "ask"           # after a verb that used the engine: "ask" (default), "yes" (no question) or "no"
image_days = 14             # mush images not used for this long go; never the current agent image
cache_days = 7              # build cache not used for this long goes (docker, `builder prune --all`)
```

- **Ownership:** each mush process holds a lock file, `~/.mush/live/<token>.lock`, for its whole life and labels its containers and networks `mush.owner=<token>`. When another process can take the lock, the owner ended, also after a crash or a kill. Containers and networks of a live run are never touched; ones from before the label count as left over after 6 hours.
- **The list:** left-over containers with their anonymous volumes, left-over networks with the gate services on them, unused anonymous volumes and untagged images (any tool: nothing can use them again), mush images not used for `image_days` (`~/.mush/images.json` records each use), and build cache not used for `cache_days` (`builder prune --all`; without `--all` buildkit keeps nearly everything). The cache prune is offered once every `cache_days` (`~/.mush/cache-pruned` records the last one), and mush says how much it freed. Its size is not shown before: there is no dry run, and `buildx du` sizes do not tell what a prune frees (records under images in use stay). There is no size cap: `--max-used-space` and `--keep-storage` freed nothing on Docker Desktop 29.9 (2026-12-05). A proxy takes its volumes with it (`rm -v`).
- **When:** after a verb that found the engine, mush shows the list and asks once, but only for left-over containers or networks, 20 or more volumes, at least 1 GiB of images, or a cache prune that is due. `mush clean` shows the list every time; `--yes` removes without asking; `--dry-run` only lists.
- **No terminal** (an agent runs mush): nothing is removed and nothing waits. mush prints the list and tells the agent to show it to the person and run `mush clean --yes` only after their yes.
- An item still in use stays and is named; a failed clean never changes the verb's result.

## Plugins (not in the core)

Review lessons (`mush learn`; comments that are no rule become napkin lessons), change maps, thread judging, settings UI, council stats. Each is added when a workspace asks for it. A workspace turns a plugin on with `[plugins] use = ["stats", "learn", "threads"]`. Built in: `mush stats` (wins, gate passes and tokens per agent; per review job and agent, the confirmed findings per 1,000 tokens), `mush learn` (accepted review comments become rule notes, each after a yes), `mush threads <pr>` or `mush review <pr> --threads` (two sceptics per conversation, a judge on a split, a drafted reply posted only after a yes). Other packages add plugins through the entry point group `mush.plugins`.

Two built-in plugins keep what a session knows after it ends:

- `mush data [list|backup|verify] [name]`: local data sets that git must not hold (vectors, indexes, caches of client documents), declared as `[data.<name>]` with a `path` in the workspace (usually `.mush/data/<name>`), an optional `budget_gb`, `sensitive` and `rebuild`. `backup` copies new and changed files to `[data] backup` (a folder outside the workspace) with a manifest of hashes, and never deletes there; `verify` checks the copy against its hashes and the workspace. No agent container mounts a data set.
- `mush sessions`: Claude Code and Codex save every session on disk; a session can end at any time, so mush reads them later instead of at their end. It finds the sessions whose working folder is in the workspace, quiet for `[sessions] quiet_minutes` (default 10), and not read yet. The `digest` role (a text role; default: the `note` agent) lists the durable facts and open tasks from the person's and the agent's words; tool output is left out and known secret patterns are redacted. Each fact goes through the `mush note` flow and each task into the local tasks, each after a yes. mush keeps only how far each file was read, never the text. With the plugin on, every verb prints one line when sessions wait; `mush sessions --pending` prints it for a SessionStart hook. `mush sync` (and so `mush init`) adds that hook to `.claude/settings.local.json`, the person's own Claude Code settings: git ignores the file through `.git/info/exclude`, because the hook names the local Python. Sync removes the hook when the plugin is off, keeps every other setting, and does not touch a file it cannot read as settings JSON (it warns instead).

## Non-goals

A general agent platform, long-running chatting agents, storing secrets, production deploys.

## Open questions (spike)

1. ~~Headroom endpoints~~ **Proved 2026-11-26 (S2).** Claude: `ANTHROPIC_BASE_URL=<headroom>`. Codex: `-c openai_base_url=<headroom>/v1` (WebSocket `/v1/responses`). See `notes/headroom-s2.md`.
2. ~~Cursor base URL~~ **Answered 2026-11-26 (S2).** `cursor-agent --endpoint` exists, but it speaks Cursor's own RPC protocol, which Headroom does not serve. Cursor agents go direct to the Cursor hosts: the one exception to "Headroom only".
3. mise on native Windows for the current stacks.
4. Docker bind-mount speed on Windows: copy vs. volume.
5. Implementation language: Python with `uv` (reuse the CC council runner and providers) — recommended.
6. Package name free on GitHub / PyPI?
7. ~~Sources via claude.ai connectors~~ **Proved 2026-11-26.** `claude -p --setting-sources user --permission-mode dontAsk --allowedTools <trello read tools>` read the Trello boards (4 turns, 23 s). A Slack tool and a Trello tool not in the list were denied (`permission_denials`). Notes: the source prompt must name the exact tools (the model picked a tool that was not allowed), and the reply came inside a code fence, so mush must strip it before it checks the schema.
8. Which Trello labels or lists map to areas on the pv board?

## Migration from the CC

1. Build the core; prove it in 1-repo and 0-repo mode.
2. Move one di_CC repo's gate from Nix to Docker; compare results with the Nix gate.
3. When they match, move the rest; di_CC and pv_CC stay on Nix in WSL until then.
4. Retire the CC kit.

## Local intelligence pilot

A new run chooses the pilot with `MUSH_INTELLIGENCE=1` or `enabled=true` in
`mush.intelligence.toml` beside the workspace's `mush.toml`. The environment value
`0` overrides the file for new runs. The run keeps its own configuration and
handoff format on resume. Use a new run to change a budget. Existing A1 and A3
environment variables still work independently. An example workspace configuration follows.

```toml
enabled = true
context = true
skills = true
retrieval = true
tracking = true
stalls = false
deduplicate = false
sharing = false
semantic = false
optional_skills = []

[defaults]
limit = 32000
output = 8192
margin = 1600

[resources]
mode = "observe"
max_parallel_agents = 4
max_parallel_writers = 1
minimum_free_ram_gb = 3
max_background_workers = 2
pause_background_indexing_on_pressure = true
wait_seconds = 300
```

### Context, skills and inspection

- The planner estimates the final styled input for each flow attempt. Model-specific values in
  `[models.<alias>]` override `[defaults]`. Set `tools`, `session` and `encoding` only when known.
  A resumed session reserves 8,000 tokens by default and a tool-capable call reserves 4,000.
  Only locally loaded tokenizers are used. Opaque CLI prompts and future reads remain unknown.
  An overflowing mandatory request pauses with a shortfall. Split the work or start a new run
  with a verified model capacity. The planner does not relax an approval, gate or tool boundary.
- Put optional metadata in `mush.skill.toml` next to a skill's SKILL.md. Supported string arrays
  are `requires`, `recommends`, `conflicts`, `languages`, `frameworks`, `tasks`, `roles`, `risks`,
  `exclude`, `jobs`, `references`, `examples` and `near_misses`. The optional positive integer
  `budget` is a soft token ceiling. Specify complete skill IDs in `optional_skills` or
  `allow_skills`. An allowlist must include mandatory dependencies. Set job names without the skill prefix.
  Task signals are substring matches. Examples and near misses document intent. Keep test cases independent.
- In the desktop app, open a page and choose **Inspector** in the page bar. The workspace
  browser has the same control in its header. Select a role or saved flow step and, if available,
  a job. The local preview freezes settings and skills in a temporary directory. It never dispatches
  the request. Missing inputs have labels. Optional example output uses the normal handoff renderer.
  Example output and a pasted diff are for simulation only. Actual orchestration can add fixed goals,
  session history, wrapper text and upstream results that the preview cannot predict.
- Compare the previous preview against another preview or a recorded attempt. Required sources cannot
  be excluded. Apply is available with planning enabled and normal live settings. Pins and exclusions
  expire in 24 hours. They attach to one new matching task and area set. A step-specific choice waits
  for the matching flow and is limited to its step, role, model and selected job. Within that run it
  can affect more than one matching attempt. One pending selection per task and area set is stored.
  Applying again replaces it. Invalidated evidence requires a fresh review.
- Calls store metadata under the private run's `context/plans`. Unknown usage and prices are null.
  Provider cache hits and the local rendering cache are independent. No proxy is added or reconfigured.
  The inspector's access observations depend on visible tool events. A path reference does not prove a read.
  Outcomes summarizes a bounded sample of recent records. Missing records have no implied outcome.

### Knowledge and shared guidance

The graph keeps source revisions, reverse evidence dependencies and a local vector table.
Use e.g. `evidence: [worker.py::timeout]` to track a named symbol where code mapping supports it.
Otherwise prefer file-level evidence. A changed claim needs review. Source files still govern project
rules. The Evidence view records review decisions separately from the rebuildable index. A reviewed
fact is not a project rule. Search combines scope-filtered word, file, symbol and related evidence.
Semantic search requires a host-supplied offline adapter with a revision and an encode method that
accepts a deadline. A single background encoder limits pending work. A timed-out call falls back to
lexical search. A stuck adapter may retain its memory until it returns or its host exits. See `mush.intelligence.retrieval.register_local` and `index_pending`.
There is no bundled embedding model, download, remote embedding service or background vector daemon.

Sharing defaults off. The terminal command `python -m mush.intelligence.sharing publish` takes
`--destination`, `--owner`, `--kind` (glossary, convention or skill), `--name`, `--body`,
`--scope` (an area) and `--version`. Supply only reviewed, generalized prose. Inspect the preview,
then repeat with `--confirm ID`. In the destination, run the same module with `inbox`, then
`accept --confirm ID`. The source can use `revoke --confirm ID`. Both sides use the same local
OS account. The registry identifies workspaces by their resolved paths. Never reuse a registered
directory for another project before withdrawing approvals. Accepted guidance is advisory text.
Revocation prevents future retrieval. It cannot retract previously sent prompts or existing history.
The destination may use `withdraw --confirm ID`. The origin can inspect `outbox`. Withdraw superseded
versions before issuing another version with the same name, scope and destination.

For a locally approved dependency check, select `--kind dependency` with the normalized package as
`--name` and omit the body. The origin verifies approval and tests the check. The destination checks
the named area and tests it again before acceptance. Enable sharing in the destination. New matching
runs freeze accepted identifiers. Each gate rechecks current authorization and adds the eligible
package names to local checks. Revocation or unavailable registry excludes the shared check, while
local checks remain mandatory. This is a separate publication. Undoing an origin edit does not revoke
a previously published version. No executable code or task history is shared.

**Evidence** can follow paths in Impact for three hops, up to 32 edges per expanded node and 240
results. Area filters also constrain intermediate nodes. A truncated result is a sample. Selected
pilot evidence, dependent revisions, dispositions and the project rule set are checked again at
admission. If they changed while waiting, refresh the step before dispatching.


### Execution, calibration and rollback

- Flow and model advice never selects a flow or model. The graph scheduler keeps its prerequisites.
  Pilot writers take a workspace lease. Optional deduplication is limited to matching solo investigation
  calls within a run. Independent council reviews stay separate. Enabling stalls can pause oscillation
  and require interactive reconciliation of an observed external action after a failed call.
- Admission is local to one OS user. Adaptive mode throttles on three low RAM samples, with a 0.5 GiB
  recovery margin. Missing RAM data limits admission. Gate work stays outside the agent pool. Inspector
  can pause new calls without stopping an active provider. Resume a paused queue before starting more work.
  Resources shows up to 20 waiting local non-writer requests. Cancellation checks workspace ownership
  and admission state in the same transaction. Cancelling a queued agent pauses the affected run.
- Calibration stages a bounded edit and checks the target before applying and undoing. An interrupted
  journal is reconciled on the next decision. Preserve any conflicting edits for manual review. Reject
  or regenerate legacy proposals lacking target revisions. Existing upstream suggestions remain manual.
  Two different tasks reporting the exact signature `FAIL forbidden dependency: package-name` can propose
  an additional check in `mush.dependencies.json` for new declarations in requirements.txt. The check
  is additive to the existing flow gate. It is not a full dependency resolver or a standalone CI policy.
- For a pending workspace guidance edit, the explicit local command
  `python -m mush.intelligence.trials ID --flow build --run-trusted-checks` uses A2's historical
  evaluation tasks. For a project skill, also supply `--cases cases.json` with at least five positive
  and five negative objects containing task, role, expected and optional files, required and combination
  arrays. Run only with trusted hidden checks and authorized model accounts. This command can execute
  local checks and incur model charges. A regression vetoes the compared proposal. Evaluation never approves
  an edit. Use Calibration to inspect, approve, reject and undo. Interpret associations as hypotheses.
- Disable the pilot for new runs, drain active work and reverse approved changes through Calibration before
  reverting source patches. Preserve private history and settings. The legacy UI reads older sessions.

### Model history and prices

Inspector filters out blocked and unavailable candidates and checks mandatory capacity. Pass fractions
require ten distinct task observations of first attempts with direct gate results. They match model
revision, role, access, task profile, language group, size range, flow, step and gate revision. A preference
requires separated 95% Wilson intervals against every alternative with adequate data. These associations
cannot establish that changing models would cause a better result. Model selection remains unchanged.

For API models only, optionally specify `[usd_per_million.my_alias]` in `mush.intelligence.toml`.
Supply all four numeric fields `fresh`, `cached`, `write` and `output` using your own rates in USD per
million tokens. Enable `MUSH_OBSERVE_CALLS=1` for usage capture. The estimate deducts writes from
fresh input before charging writes separately. Incomplete counts leave costs unknown unless the write
and fresh rates coincide and the only missing field is the write count. No account prices are inferred.

### Archive safety

For every run, both legacy and pilot, save and archive publication share a per-run OS lock in
`.state.lock`. Keep this file in place. Compression runs outside the lock. Before publishing the
archive Mush verifies the plain state byte for byte under the lock. If another save changed it, or
the lock is busy, packing is deferred. The state and archive formats are unchanged. Stop older
processes before upgrading so all participants honor the lock.

### File-specific previews and limits

When the task names a relative path with a directory and extension, pilot retrieval looks up
complete indexed file identifiers within scope. It narrows weak matches on words such as
“test” and “run” for that query. Up to 32 paths are recognized and up to 30 eligible direct
matches compete for the normal graph and prompt budgets. Missing direct evidence in a preview
does not establish that a file is absent from disk. Mush does not open arbitrary paths from text.

An empty context limit uses the model settings or the estimated default. The initial budget
check now includes required sources and explicit pins along with the mandatory instructions.
The shortfall is measured against the full context window after reserving output, tools,
session and safety margin. Simulated limits do not increase a provider's real capacity.
