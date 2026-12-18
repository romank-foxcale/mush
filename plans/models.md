# Plan: models, limits and cost (draft, 2026-12-18)

Status: draft, the person's questions answered (2026-12-18). Nothing is built. This is job 6 in `plans/triggers.md`.

## Goal

The person does not choose models or juggle subscriptions. mush picks the best model for each job, knows how much of each subscription is used and when it resets, and moves work so that no limit stops a run and no paid usage is lost. The person sets only a few rules, if they want.

## What exists today

| Part | Today |
|---|---|
| Models | `[models.<name>]` in each hub, written by hand: `cli` or `api`, `model`, `effort`, `fallback`, `escalate` |
| Which model a step uses | The node's `model`, else the agent's default model, written by hand |
| Fallback | A hand-written list per model. A failed call goes to the next entry |
| Limits | mush learns about a limit only when a call fails. The subscription is then marked down until the reset time in the error (`~/.mush/health.json`, shared by every hub) |
| Tokens | Every call records its tokens (input, cached, output); the Activity tab sums them |

The hubs today use 3 subscriptions: Claude (Opus 5.5, Sonnet 5.5), Codex (gpt-6.1-sol) and Cursor (grok-4.7-high-fast). Two hubs copy the same 6 model entries and their fallback lists by hand.

## What the providers tell us (checked 2026-12-18)

| Provider | Where | What |
|---|---|---|
| Claude CLI 2.1.352 | `rate_limit_event` in the `stream-json` output of every call | `five_hour` and `seven_day` windows: `utilization` (0 to 1), `resetsAt`, `status`; `isUsingOverage` and `overageStatus` (paid extra usage); the cost at list price per call (`total_cost_usd`) |
| Codex CLI 0.163.0 | Not in `exec --json`; in the session log (`~/.codex/sessions/.../rollout-*.jsonl`), `rate_limits` | `primary` (300 minutes) and `secondary` (10,080 minutes = 7 days): `used_percent`, `resets_at`; `credits` |
| Cursor | The `result` event (checked 2026-12-18 in the mush container) | Tokens only; no windows |
| API models | The response | Tokens; the price per token is known, so mush computes the cost |

The provider numbers include the person's own use outside mush (the same account). This is why mush reads them, and does not only count its own tokens.

## Words

- **Subscription:** one CLI and its login (two Claude models share one), or one API key.
- **Window:** a limit period of a subscription, for example 5 hours or 7 days. Each window has a used share and a reset time.
- **Pace:** the share of a window that should be used by now if use is even. Example: 2 hours into a 5-hour window, the pace is 40%.
- **Job class:** the kind of work a call does: `plan`, `write`, `review`, `judge` or `light` (triage, digests, note drafts, summaries, the memory lint).
- **Ranking:** for each job class, the models from best to worst.

## How it works

### 1. Know the limits

1. After each call, mush reads the windows from the provider (table above) and writes them to `~/.mush/usage.json`. Every hub shares this file, as it shares `health.json` today.
2. A subscription with no report (Cursor, if it has none) gets an estimate: mush counts its own tokens per window and learns the limit from the first limit error.
3. A window's data older than its reset time is treated as empty (the window reset).
4. `mush usage` and the Usage view show each subscription: each window, its used share, its pace, its reset time and mush's share of it.

### 2. Pick the model for each call

A node can still name a model; then nothing changes. A node with no model (or `model = "auto"`) gets the model that mush picks:

1. Start from the ranking of the node's job class.
2. Remove the models that cannot do the call: only `claude` and `codex` write; the flow rules stay (the writer does not review its own change).
3. Remove the models whose subscription is down (`health.json`) or above its limit rules (below).
4. Take the first model left.

**The limit rules** (per window):

| Rule | Example |
|---|---|
| **Keep a reserve for the person.** mush does not use the last 20% of any window: the 5-hour and the 7-day windows, for Claude and for Codex | At 80% of the week or of the 5 hours, mush stops using Claude; the person keeps 20% for their own work |
| **Follow the pace for easy work.** A `light` job skips a subscription that is ahead of its pace by more than 15 points | At 60% used and a 40% pace, triage moves from Claude to Codex |
| **Hard work goes first.** `plan`, `write` and `judge` ignore the pace rule; only the reserve stops them | A hard fix still gets Opus at 60% |
| **Use it before it resets.** A window that resets within 1 hour with more than 30% unused moves up one place for every job class | Codex resets in 40 minutes at 20% used: reviews go to Codex first |
| **No paid extra usage, ever.** mush never uses Claude's overage, Codex credits or another paid extra | `isUsingOverage` true: Claude counts as down for mush |

**API models** cost money for each token. mush does not pick them by itself. A node that names an API model by hand still uses it.

### 3. Fallback and escalation lists

1. When a model has no `fallback` list, mush builds one: the next models of the same ranking that pass the rules above, at most 3.
2. When a model has no `escalate`, mush uses the same model with a higher `effort`, then the first model above it in the `plan` ranking.
3. A hand-written `fallback` or `escalate` always wins.
4. The switch line in the run log stays, and says why: `REVIEW: Claude: claude-opus-5-5 -> Codex: gpt-6.1-sol. REASON: Claude 7-day window at 81% (reserve 20%), resets Sun 09:00`.

### 4. The ranking

1. mush ships a default ranking for each job class (`mush/models.toml`), with the models it knows. A new mush version updates it.
2. The person can change the order per hub or for every hub (`~/.mush/models.toml`) in the Usage view, by dragging.
3. mush records how each model does per job class: the gate passed on the first try, the judge picked its reply, its review finding was confirmed, it needed an escalation, its time and tokens. The Usage view shows these numbers next to the ranking.
4. mush never changes the ranking by itself. When the numbers say that a lower model does better in a job class (enough calls, a clear gap), the Usage view proposes the change, and the person approves it.

### 5. One model list for every hub

The subscriptions are the same in every hub. The models move to `~/.mush/models.toml` (shared). A hub's `[models.*]` still works and wins for that hub. `mush migrate` offers to move identical entries out of the hubs.

## Settings

```toml
# ~/.mush/models.toml (every hub), or [usage] in a hub's mush.toml
[usage]
reserve      = 0.2      # the share of every window (5 hours and 7 days) that mush leaves for the person
pace_margin  = 0.15     # how far ahead of the pace a `light` job may go

[rank]                  # change the order; models not listed keep the default order
write  = ["claude", "gpt"]
review = ["gpt", "claude", "cursor"]
light  = ["sonnet", "cursor"]
```

## The Usage view (UI)

1. One card per subscription: each window as a bar with the used share, the pace line, the reserve line and the reset time.
2. Below the bar: how much mush used, by hub and by job class.
3. The ranking per job class, with the numbers from step 4 of How it works, and drag to reorder.
4. The model switches of the last 7 days, with their reasons.
5. The cost: list-price cost of subscription calls (to compare models), and real money for API calls that a node names by hand.

## Steps

1. Read the windows: Claude from `rate_limit_event`; Codex from its session log (the log is in the container, so mush reads it before the container is removed); check what Cursor reports. Write `~/.mush/usage.json`. Done when: `mush usage` shows the real windows of Claude and Codex after one call of each.
   Done 2026-12-18: `mush/usage.py`, `mush usage`. Checked with one real call per subscription through the mush container: Claude (sonnet) and Codex (gpt-6.1-sol, through Headroom) report both windows; Cursor reports only tokens, so it needs the estimate (step 2). Codex: `--ephemeral` is off and a shell prints the last `rate_limits` line of the session log.
2. The rules and the pick: job classes on the built-in agents and flows, `model = "auto"`, the limit rules, the generated fallback and escalation lists. Done when: with a test `usage.json` (Claude at 85% of the week), a review step picks Codex, and the switch line gives the reason.
   Done 2026-12-18: `mush/pick.py`, `mush/ranking.toml` (not `~/.mush/models.toml`: that file is the UI model catalog), `[usage]` and `[rank]`, `model = "auto"`. The limit rules apply to every call; the generated fallback and escalation only to auto steps (a named model keeps its own lists, so councils of named models do not change). Checked: with Claude at 85% of its week, a review step goes to Codex with the reason in the switch line (`tests/test_pick.py`).
3. The ranking and the records: `mush/models.toml`, the per-model numbers per job class, the shared `~/.mush/models.toml`. Done when: the numbers of the last 30 days of one hub show per model and job class.
   Done 2026-12-18: `mush/records.py`, `mush usage models [days]`, the person's `[rank]` in `~/.mush/models.toml`. Checked on the last 30 days of hub A: plan, write, review and judge numbers per model (a judge pick is recorded in few runs, so `picked` is small).
4. The Usage view. Done when: the view shows the 3 subscriptions with real data, and a drag changes the ranking.
   Done 2026-12-18: `mush/ui/usage_api.py`, the Usage tab (up and down buttons instead of drag). Checked with a headless screenshot on the data of hub A and API tests; the buttons were not clicked in a browser.
5. Move the hubs: `mush migrate` moves the identical model entries to `~/.mush/models.toml`, and the hand-written fallback lists that only repeat the ranking are removed. Done when: 2 hubs run with no `[models.*]` of their own and pick the same models as before at low use.
   Done 2026-12-18, after the person agreed to two changes:
   1. `auto` keeps the provider mix: a council gets one model per provider of the ranked models; a planner or a judge gets another provider than the writer's; an auto review council leaves out the writer, an auto critique council the planner. A dry run on hub A with every agent on `auto` gives the same providers as its hand-set models (planner and judges gpt, writer claude, critique claude and cursor, review gpt and cursor).
   2. No shared model list: each hub keeps its `[models.*]` (a list outside `mush.toml` breaks the UI pages that read the file). The ranking (`[rank]` in `~/.mush/models.toml`) and the limits (`~/.mush/usage.json`) are shared.
   The hubs switch their agents to `model = "auto"` after the merge (the hubs run mush from main).

## Decisions (2026-12-18)

1. The reserve is 20% of every window: the 5-hour and the 7-day windows, for Claude and for Codex.
2. Never paid extra usage: no Claude overage, no Codex credits, no API spending picked by mush.
3. The default ranking: `plan` and `write`: Opus 5.5, then gpt-6.1-sol; `review`: a mix of Claude, Codex and Cursor; `light`: Sonnet 5.5, then Cursor.

## Risks

- The provider reports are not a documented API. A CLI update can change or remove them. mush reads them with care, and falls back to the limit errors that it handles today.
- The Codex numbers are in a log file inside the container. If the log moves, Codex falls back to the estimate.
- An even pace is a guess about the person's own use. The reserve covers most of the error; the person can change both numbers.
