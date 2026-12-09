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
| **Agent** | A named provider + model pair you plug in, e.g. `sol` = Codex with GPT-6.1 Sol, `luna` = Codex with another model. One provider can give many agents. One adapter contract: prompt + folder + access in; text + diff + tokens out. |
| **Role** | What an agent does in a flow: `propose`, `judge`, `write`, `review`, `assess`. A role is a prompt plus an access level. |
| **Flow** | One pipeline shape: ask N agents in parallel → judge them anonymously → (you approve) → one agent writes → gate. |
| **Workspace** | Where the code lives: 0, 1 or N repos. |
| **Gate** | A command that proves the code works, run in an environment backend. |
| **Area** | A part of the workspace with a lead musher: the whole workspace, a repo, or paths inside a repo. Areas nest. |
| **Note** | One rule, decision or debt in `notes/`, scoped to an area. Agents get the rules of the areas they touch. |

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
| `mush review <pr>` | Team reviews a PR; the judge verifies each finding and drafts the review comments to copy (`#<n> path:line:` blocks, also in the run's `comments.md`). |
| `mush pr [trail]` | Push a trail's branch and open its PR. First asks whether to run extra checks (see Pull requests). |
| `mush check` | Run the gates. A pass stamps the tree; push needs a stamp. |
| `mush lock` | Write `mush.lock`: each repo's commit and each gate image. |
| `mush team` | Show the areas, their leads and the hierarchy. |
| `mush note "<text>"` | An agent drafts a note from what was learned; you confirm it. |
| `mush notes [area]` | The generated index: one line per note. |
| `mush napkin [add <lesson> \| drop <id>]` | The lessons mush learned (`notes/napkin.md`, see The napkin). |
| `mush sync` | Write the guide to the mush verbs and the active rules into one generated block of `AGENTS.md`, and the `mush` skill for Claude Code. `mush init` runs it too. |
| `mush next [area]` | Your next tasks from Trello, Notion meetings, Slack and chat, filtered by the areas you lead. |
| `mush health` | The subscriptions that are down after a usage limit or a broken login, in every hub (see Fallback). `mush health clear [subscription]` ends a mark. |
| `mush clean` | Show what the container engine keeps that no mush run uses, and remove it after your yes (see Clean). Other verbs offer it after the work. |

Common flags: `--solo` (one agent, no council), `--dry-run` (no model call), `--agent <name>`. Flow flags: `--yes` (approve the judge's plan; never a high security finding), `--area <area>` (the areas the task belongs to; the diff is checked against them), `--trail <name>`, `--resume <run>`, `--group NC|C` (build: the group of the change instead of the planner's). A stopped run resumes when you run the same command again. `mush status [run]` shows the runs and their progress.

## Config: `mush.toml`

```toml
[defaults]
base_url = "http://localhost:8787"     # e.g. a Headroom proxy; per-agent value wins

[agents]
claude = { cli = "claude", model = "claude-opus-5-5", effort = "high", fallback = ["gpt"], escalate = "opus" }   # fallback: tried in order when it fails
opus   = { cli = "claude", model = "claude-opus-5-5", effort = "max" }   # the stronger agent: `claude` escalates to it
gpt    = { cli = "codex",  model = "gpt-6.1-sol", base_url = "http://localhost:8787/v1", fallback = ["claude"] }
grok   = { cli = "cursor", model = "grok-4.7-high", login = "wsl:~/.config/cursor/auth.json", fallback = ["gpt", "claude"] }  # login: only when not in the usual place
glm    = { api = "openai", model = "<model>", base_url = "<endpoint>", key_env = "ZAI_API_KEY" }

luna   = { cli = "codex",  model = "<another codex model>" }   # same provider, another model

[roles]
planner  = "gpt"            # writes the build plan (and the plan of `mush plan`)
critique = ["claude", "grok"]  # check the build plan; default: every CLI agent except the planner
propose = ["claude", "gpt", "grok"]   # the proposers of a flow with a `propose` step (`fix`, or an override)
judge   = "luna"            # roles name agents, so the judge can be another model of the same provider
write   = "claude"          # never the planner; "winner" (default): the winning proposal's agent, else the least-used writer
review  = ["claude", "gpt", "grok"]
assess  = ["claude", "gpt"]
triage  = "glm"             # cheap model: turns meeting notes and messages into tasks

[flows]                     # council on or off per flow; off = one agent, no judge
plan   = { council = true }
build  = { council = true }
fix    = { council = false, agent = "gpt" }
review = { council = true, comments = "Japanese" }   # comments: language of the drafted review comments (default English)
pr     = { extra_checks = "ask", max_rounds = 3, reviewers = ["dana"] }   # see Pull requests

[napkin]
max_lines = 40              # the lessons kept; the ones seen least and longest ago drop out first

[notes]
max_summary_chars = 160     # above it, a warning: the summary goes into every prompt of its area
max_body_bytes = 2048       # above it, a warning: split the note into linked notes

[style]
file = "plain"              # how agents write: "plain" (built in), "none", a path, or an https URL (see Style)

[repos]                     # omit for 0 or 1 repo
api = { url = "github.com/acme/api" }
web = { url = "github.com/acme/web", after = ["api"] }

[dev]
env = "mise"                # tools on the host for daily coding

[gate]                      # the default gate of every repo; this table is the target "linux"
env      = "docker"         # none | mise | pixi | nix | docker
image    = "Dockerfile.test"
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

Notes keep what the team decided and learned, so a new session does not start from zero. They are committed Markdown files in `notes/`: in the repo for 0 or 1 repo, in the hub for N repos.

```markdown
---
kind: rule                # rule | decision | debt
area: db                  # omit for the whole workspace
status: active            # active | superseded (with superseded_by)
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

The napkin keeps short lessons so the team does not make the same mistake twice. It is one committed file, `notes/napkin.md` (in the hub for N repos), one line per lesson: `- [<id>] <lesson> (seen <n>, last <date>, from <source>)`.

- **In, on its own (no question):** a lesson for each finding the build review judge confirmed, a lesson from a writer whose retry fixed what an earlier attempt broke, and lessons from accepted human review comments (`mush learn`). `mush napkin add "<lesson>"` adds one by hand.
- **Out:** every role prompt gets the napkin, the lessons seen most first.
- **Counting:** a lesson that comes back (the same words, or the judge names its `[id]`) counts again. At 2, mush suggests `mush note "<lesson>"`, which makes it a rule after the person's yes.
- **Size:** at most `[napkin] max_lines` lines (default 40); the ones seen least and longest ago drop out first. People may edit or delete any line (`mush napkin drop <id>`).
- It is not a note: `mush notes` and `mush check` skip it, and a run resumes after the napkin changed.

Dropped from the CC: the kit and project layers (mush's own docs ship with the package), the hand-kept index, blocking hooks, `verified_at`, and the glossary as a kind.

## Task sources

`mush next` collects tasks from where the team actually puts them. Each source returns items as `{id, title, link, source, area?, assignee?, due?, status}`.

A source is read **through an agent that has the connection** (`via`), not through API code in mush. mush gives that agent a fixed prompt and the JSON schema above, allows only the connector's read tools, and checks the reply against the schema. Any agent that can use MCP tools can be `via`:

| `via` | Where the connection lives |
|---|---|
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
board   = "<board name or id>"
area_by = "label"                     # label "db" → area db; or "list"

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

### Writing back

- A task from chat or from triage goes to Trello as a card **only after you confirm** the exact card; else it stays in `.mush/tasks.toml` (local, git-ignored).
- mush never posts to Slack or Notion on its own.

### Privacy

- With `via = "claude"`, mush holds no tokens: the connectors stay in your Claude account.
- mush stores ids, titles and links. It never stores message bodies or meeting transcripts; the triage call sees them in memory only.

## Agents

Each adapter maps the same fields to its CLI or API:

| Field | claude | codex | cursor | api |
|---|---|---|---|---|
| `model` | `--model` | `-m` | `--model` | request body |
| `effort` | `--effort` (`low`, `medium`, `high`, `xhigh`, `max`) | `-c model_reasoning_effort=...` (`minimal`, `low`, `medium`, `high`, `xhigh`, `max`) | not allowed: the effort is in the model name | not allowed |
| `base_url` | `ANTHROPIC_BASE_URL` | `-c openai_base_url=...` (the `OPENAI_BASE_URL` variable is ignored) | none: Cursor's own protocol; calls go direct to the Cursor hosts, not through Headroom | request URL |
| read-only | trail mounted read-only; tools Read, Grep, Glob | trail mounted read-only | trail mounted read-only | no tools, no files |
| write | trail mounted read-write; adds Edit, Write | trail mounted read-write | not allowed | not allowed |
| tokens | from CLI output | from CLI output | from CLI output | from response |

Every call is a new container with an empty context, has a tool-call cap and a timeout, and is killed with its container. The provider sandboxes are off: the container is the limit (plan D1). An api agent's request runs from the container with `curl`; its key is passed by variable name.

### Fallback

A failed call must not stop a run when another agent can do the job. `fallback` lists the agents to try after this one, in order; their own fallbacks come after them, each agent once.

- Any failed call goes to the next agent: an error, a usage limit, a timeout or the tool-call cap. A reply in the wrong format does not: it gets the format reminder, as before.
- A fallback keeps the flow rules. It must be able to do the call (only claude and codex write; an api agent only gets text). The writer does not review its own change, the planner does not critique its own plan, and the planner writes only when no other agent in the chain can.
- A failed writer's edits are undone before its fallback writes (files that git ignores stay). The fallback writer keeps the change: it also gets the review's fixes.
- An agent that failed once is not asked again in that run while it has a fallback.
- **Health, shared by every hub** (`~/.mush/health.json`). A subscription is a CLI and its login (two claude agents with other models share one), or an api and its key. Each failed call gets a class:

  | Class | Example | What mush does |
  |---|---|---|
  | quota | usage limit, 429, quota exceeded | the subscription is down until its reset: the time in the error, else 1 hour (at least 5 minutes, at most 8 days) |
  | login | OAuth token revoked, not logged in | the subscription is down for 7 days, or until `mush health clear` |
  | transient | 5xx, overloaded, connection reset | the same agent once more after 20 s, then the next agent |
  | stuck | mush's timeout, the tool-call cap | the next agent; only this run skips the agent |
  | other | anything else | the next agent; only this run skips the agent |

  Every run in every hub skips a subscription that is down, without a call, while the chain has another agent. A successful call clears its subscription's mark. `mush health` lists the marks; `mush health clear [subscription]` ends one or all.
- The last agent of the chain keeps the old handling: its failure counts as a failed call.
- Each switch is one line in the run log and again at the end of the run:
  `5. REVIEW (BREAK CHECK): Cursor: grok-4.7-high -> Codex: gpt-6.1-sol high. REASON: usage limit reached (down until 14:00)`
- **Escalation.** `escalate` names one stronger agent, for example the same model with a higher `effort` (`sonnet = { ..., escalate = "opus" }`). It gets the step when the agent is stuck:
  - the call timed out or hit the tool-call cap: the stronger agent goes before the fallbacks;
  - the gate failed on every write attempt but the last: the stronger writer does the last attempt and keeps the change;
  - the reply had no format line, also after the reminder: the stronger agent gets one try.

  A usage limit is not stuck: it goes to the fallbacks, because the stronger agent is often on the same subscription. The stronger agent keeps the flow rules, as a fallback does. The switch line says `REASON: stuck: ...`.
- Only flow calls (plan, build, fix, review) have fallbacks. `triage`, `note` and `digest` do not yet.

### Skills

A skill is a plain folder with a `SKILL.md` (the Agent Skills format) in `mush/roles/skills/`. A role names its skills in its front matter (`skills: [lean-code, tdd]`). mush puts them into the prompt itself, so nothing depends on a CLI's own skill loader and any model gets them.

- An agent that can read files (READ or WRITE through claude, codex or cursor) gets a short list: the name, the one-line `description` and the path of each skill. mush mounts the skills folder read-only at `/mush/skills` in that call. The agent opens a `SKILL.md` only when the task needs it, and other files next to it only when the `SKILL.md` points to them.
- An agent that cannot read files (TEXT, COLLECT and every api agent) gets the full skill bodies inline, as `# Skill: <name>`.
- The prompt order is: role text, skills, input, then the style.
- A prompt holds one marker line for the skills until `agents.call` knows the access and the agent kind. It fills the marker in, and no marker reaches a model.

### Style

The style says how every agent writes, for the person and for other agents. One file is used everywhere: at the end of every agent prompt that mush sends (`agents.call`; not for COLLECT calls, which return JSON only), and in the generated block of `AGENTS.md`, which Claude Code, Codex and Cursor read in the workspace.

- `[style] file` picks it: `"plain"` (the default, built in), `"none"`, a Markdown file the team writes (a path from the workspace root, or with `~`), or an https URL to a shared file. A GitHub page link to a file works; mush reads its raw form.
- `plain` (`mush/styles/plain.md`) is based on ASD-STE100 (about 80% strict) and an answer-first shape: short by default, details only when asked; the result or the next action first; at most 5 items in a list; one fact per sentence; every "not", "never", "no" and "only" kept; code, commands, paths and errors copied exactly.
- A URL is fetched by `mush sync` into `.mush/style.md`; runs read that copy. When the fetch fails, sync warns and keeps the copy.
- At most 8 KiB, because it goes into every prompt.
- A broken style never stops a run: agents get `plain`, and `mush sync` and `mush doctor` name the error.
- A fixed reply format of a role wins over the style.

## Flows

Built-in flows are short files; a workspace can override them in `.mush/flows/`.

```toml
# build
steps = [
  { draft = "draft" },
  { ask = "critique" },
  { approve = true },
  { write = "write", retries = 2, gate = true },
  { loop = "check", rounds = 3 },
]
```

| Flow | Steps |
|---|---|
| `plan` | `assess` ×N → judge → risk register → plan interview (the planner asks only what the code cannot answer; `--yes` lets it decide) |
| `build` | plan (one planner) → critique (one critic; none for S) → approve → write (another agent) → gate → review loop (the break check is also the security review). See Build: plan, write, review. |
| `fix` | `propose` ×N (diagnose) → judge → approve → failing test (must fail) → fix (test unchanged) → gate |
| `review` | `review` ×N → judge verifies each finding → one review |

**Council on or off.** `[flows].<flow>.council` sets the default per flow; `--council` / `--solo` override it for one run. Solo runs one agent (`agent`, else the first in the role list): no judge, the same approve → write → gate steps.

**Every reply counts or says why.** Each role's reply starts with a fixed format line. Text before that line is cut. A reply with no such line is asked once more with a format reminder; if it still has none, it is dropped and kept in the run folder (`dropped-<call>.md`). When a council judges fewer replies than it asked for, the report starts with a "council degraded" warning, so a half council never reads like a full one.

**A writer is judged on its own edits.** A trail can hold work that is not committed yet. A write step compares the trail after the agent with the trail just before it, so "the test-first agent changed only tests" and "the writer changed nothing" are about that agent's edits only. The diff the run reports and the gate still cover the whole trail against its last commit.

### Build: plan, write, review

One agent plans, other agents check the plan, a different agent writes, and fresh agents review the result. The same agents fill every step; only their job changes. No agent reviews its own work in the context it wrote it in.

1. **Plan.** `[roles] planner` writes the plan and its group: `NC` (no critic, one reviewer: text only, or one small change on no risky path) or `C` (one critic, two reviewers: everything else). `--group` sets it instead.
2. **Critique.** The first agent of `[roles] critique` checks the plan for one job, `PLAN CHECK`: does the plan do what the task asks, and how does it fail? `NC`: no critique.
3. **Final plan.** No judge call. When the critic reports problems, the writer gets the plan with the problems under `## Plan critique`. The writer checks each against the code, applies the ones that hold, and refutes the rest with a `path:line`. The person sees the plan and the problems at approval. A workspace that wants a plan judge adds `{ judge = "plan-judge" }` after the critique in its own `build` flow.
4. **Approve**, then **write**: the writer is never the planner when another agent can write. The writer's reply ends with a handoff note (assumptions, places it is not sure of).
5. **Gate.** Review starts only on a change that passes the gate.
6. **Review loop.** Fresh reviewers (`[roles] review`) get one job each and only the inputs that job needs:

   | Job | Sees | Answers |
   |---|---|---|
   | `BREAK CHECK` | diff, code | How does this break, lose data or leak? It is also the security review: injection, secrets, trust boundaries, authorization, unsafe defaults, dependencies. |
   | `TASK CHECK` | task, plan, handoff note, diff | Does this do what the task asks (read the task first: a plan can misread it)? Is every plan step done, and done right? |
   | `RECHECK` | the last findings, the fix diff | Is each finding fixed? Did a fix break something? |

   - `NC`: one `BREAK CHECK`. `C`: both jobs. A diff on a risky path (a path word such as `auth`, `secret`, `migration`, `payment`, `deploy`, or a CI or compose file) or a large diff (more than 25 files or 800 changed lines) is reviewed as `C`. Which agent gets which job changes from run to run.
   - **Senior bar.** A finding must be fixed before merge: it breaks (`[BREAK]`), it misses the task (`[TASK]`), it loses or corrupts data or damages the codebase (`[DATA]`), it leaks or opens a security hole (`[LEAK]`), or it breaks a rule (`[RULE]`). Each needs a real impact. Everything smaller is a nit: listed, never blocking. `LGTM` is a normal result.
   - When every reviewer says `LGTM`, there is no judge call. Otherwise the judge verifies each finding against the code, drops the refuted ones, and numbers the rest (`F1`, `F2`) with the reviews that found them.
   - **Fixes.** The writer of the change gets the confirmed findings, each with the judge's `Fix:` line, and fixes them; then the gate runs. The reviewers do not propose or check fixes: that cascade cost up to a third of a build's tokens, and the gate and the recheck catch a wrong fix.
   - Round 2 and later: the first finder rechecks only the fix diff. The loop ends at `LGTM`, or stops after `rounds` (default 3) with the open findings in the run's `review.md`; the edits stay in the trail.
   - **A job that drops out is not an agreement.** When a critic's or reviewer's call fails or times out, its job goes once more to another agent of the list. A job that still has no reply is listed as `not checked` at plan approval, and at the end of the build the person must accept the change without it; `--yes` never does.
   - Solo: the one agent plans, writes and reviews (`BREAK CHECK`, then `RECHECK`), with no judge.
   - **No separate security step.** The `BREAK CHECK` covers security, and a `[LEAK]` finding that is still open after the last round stops the run like any other. A workspace that wants a separate security review adds `{ ask = "security", judge = "judge" }` to its own `build` flow; then a `high` finding needs the person, also with `--yes`.

**Tokens and time.** Every reviewer of a round gets the same context pack first (rules, napkin, areas, changed files, diff) and its job last, so the providers can cache the shared part. Independent calls run in parallel. A clean review ends the loop at once. `mush stats` shows, per job and agent, the findings the judge confirmed per 1,000 tokens, so a job that never finds anything can be dropped with evidence.

**One provider only.** A council does not need several providers: `propose = ["sol", "luna"]` with `judge = "luna"` mixes models of one provider. `propose = ["sol", "sol"]` runs independent calls of the same model, with the least diversity.

## Pull requests

`mush pr [trail]` pushes a trail's branch and opens its PR. `mush build` and `mush fix` end with a trail to review and commit; `mush pr` is the next step. It needs a clean trail with at least one commit that the base branch does not have (in a hub, `--repo` when more than one repo has commits). The title and body come from the commits, or from `--title` and `--body-file`. mush shows them and pushes only after a yes. The push goes through the `pre-push` stamp check, and the title and body through the no-attribution check.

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
| `notes/` | rules, decisions, debts | committed |
| `plans/active/`, `plans/completed/` | plans: a `mush plan` run that the leads approve is copied here with its risk register | committed |
| `docs/` | the project's own documents, research, specs | committed |
| `.mush/` | clones, trails, runs, gate cache, local tasks, data sets | local, git-ignored |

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

## Sandbox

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
