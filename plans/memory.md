# Plan: one memory (draft, 2026-12-18)

Status: built (PR #56, merged 2026-12-18). The di and pv hubs are migrated.

## Goal

mush keeps what it knows in one structure with three layers. Agents find the right fact with fewer tokens. People can read, change and delete each fact in one place. Run records take at least 10 times less disk.

## What we measured (2026-12-18)

| Hub | `.mush/runs` | runs | `notes/` + `plans/` |
|---|---|---|---|
| hub A | 5.7 MB | 42 | 32 KB + 688 KB |
| hub B | 3.2 MB | 21 | 100 KB + 96 KB |
| hub C | 1.8 MB | 14 | 8 KB + 48 KB |

- The knowledge (notes, napkin, plans, memory log, archive index) is KB, except the plans of hub A (688 KB). It is not too large. It is in too many places: 9 memory items in `mush/storage.py`, 5 memory sources, 2 indexes (`.mush/memory/*.jsonl`, `.mush/archive/index.jsonl`).
- The bulk is run records. In hub A, `state.json` is 4.0 MB of 5.7 MB: `results` 1.76 MB, `diff` 1.38 MB, `nodes` 0.91 MB.
- `diff` copies what git already has. `results` repeats node outputs that `nodes` and `.mush-context/` also hold.
- Snapshots: 45 prompt files, only 10 different. Each run copies the same config, prompts and styles.
- zlib alone makes `state.json` 4.5 times smaller (4.0 MB to 0.89 MB).
- Clones and trails are the largest folders, but they are git working copies, not memory. hub A also has `.mush/env` (1.2 GB, a Python environment) and `.mush/data` (658 MB, a data set with its own backup). This plan does not touch them.

So "x100 smaller" is real only for run records, with dedup plus compression plus no git copies. For knowledge the goal is "x10 fewer tokens per prompt", not disk.

## What the research says

- **LLM wiki (Karpathy):** raw sources (immutable) / a wiki the LLM writes / a schema file. Operations: ingest, query, lint. `index.md` is read first; `log.md` is append-only. It works without vectors up to some hundred pages. [gist](https://gist.github.com/karpathy/442a6bf555914893e9891c11519de94f)
- **Its known limit:** a benchmark in the gist comments: wiki alone 0.64, wiki plus its cited sources 0.79, best retrieval 0.89. Compiling drops details. So each fact must link to its raw source, and recall must be able to open it.
- **Files beat complex stores for one team of coding agents:** Letta reports file storage is competitive with special retrieval; LongMemEval-V2 keeps raw trajectories as files and lets an agent search them; SOMEM keeps markdown topic files and derives graph and timeline views in code. Vendor scores (Mem0, Zep) are not comparable to each other.
- **Time matters:** Zep's temporal graph: a fact has a valid-from and can be superseded, not deleted. Retrieval that ignores time returns old facts.
- **Consolidation offline:** Letta "sleep-time" / "dreaming": a cheap model merges, dedupes and prunes memory between tasks, not in the hot path.
- **Search:** qmd = SQLite FTS5 (BM25) + optional vectors + rerank. Python's sqlite here has FTS5 (3.50.4), so BM25 needs no new dependency.

## Design

### Layer 1: raw (local, immutable, compressed)

- `.mush/raw/objects/<sha256>` : every large text (prompt, reply, node output, chat, PR text), compressed (zstd if present, else gzip). The same text is stored once.
- A run folder keeps only a small `state.json` with hashes, not texts. A diff is a pair of commits (`base..head` in the trail), not a copy. A diff is copied into an object only when its commits can be lost (trail removed, branch not pushed).
- A snapshot is a manifest of hashes. The 45 prompt copies become 10 objects.
- Retention stays as it is (`keep_days`, `archive`), but the archive is now the object store: no zip per run.

### Layer 2: knowledge (committed, one folder, one fact per file)

`memory/` replaces `notes/`, `notes/napkin.md` and the memory log for facts:

```
memory/
  SCHEMA.md          kinds, areas, rules for writing a fact (layer 3)
  dictionary.md      the person's words and their exact terms
  index.md           generated: one line per fact, by area and kind
  log.md             generated, append-only: ## [2026-12-18] learn | 2 facts from PR #49
  db/migrations-in-deploy.md
  gates/docs-only-push-skips-check.md
```

One fact file:

```
---
kind: rule | decision | lesson | debt | fact
area: db
summary: Migrations run in the deploy job only.
since: 2026-12-02
status: active | superseded | retired
superseded_by: db/migrations-v2.md
sources: [run:20261202-1004-fix-1a2b, pr:api#49]
---
Why: ...
```

- `sources` links to layer 1, so an agent can open the raw text when the summary is not enough.
- A changed fact is not overwritten. The old file gets `status: superseded` and a link. Agents read only `active`.
- Plans stay in `plans/` (decided 2026-12-18). A plan is a work item, not a fact. `learn` turns a finished plan's decisions into facts.
- The napkin becomes facts with `kind: lesson`. Its cap becomes a budget per kind.

### Layer 3: schema (committed, the person owns it)

`memory/SCHEMA.md` plus `[memory]` in `mush.toml`: the kinds, the areas, the token budget per prompt, what each node type reads by default. People customize memory here, not in code.

### The dictionary (committed, one file)

`memory/dictionary.md` maps the words the person uses to the exact terms the agents need. One table row per word:

```
| word | means | area | not |
|---|---|---|---|
| zone map | `zone-map` data set: embeddings per drawing zone | ai | not the UI map |
| the gate | the host gate `check` of the repo (`mush.toml` [gates]) | gates | not the pre-push hook |
| make it lean | apply the `lean-code` skill | code | |
```

- **Prompts.** Before a prompt is built, mush finds the dictionary words in the task and the chat brief. It adds a short `## Terms` section with only the matched rows. It never rewrites the person's text.
- **Recall.** A matched word also adds its term to the BM25 query, so "zone map" finds facts that say `zone-map`.
- **Learn.** When an agent asks what a word means, or the person corrects a term, the learn flow proposes a row. The person approves, as for facts.
- **Lint.** It finds a word with two meanings in one area, and a term that no longer exists in code or settings.

### Operations

1. **Save (ingest).** The save node of note, learn, triage and digest writes fact files, then updates `index.md` and `log.md`. The person approves, as now.
2. **Recall.** A node gets `index.md` lines of its areas first (cheap), then the top facts by BM25 within the budget. A derived index `.mush/memory.db` (SQLite FTS5) covers facts and layer-1 texts. It is git-ignored and rebuilt from files. A miss can search raw with `mush memory find --raw`.
3. **Lint (consolidate).** A system flow `memory-lint` on a cheap model. When it runs (decided 2026-12-18):
   - On its own after every 20 runs since the last lint.
   - On demand (`mush memory lint`, a button in the Memory view), but only when more than 5 runs ended since the last lint. Else mush says how many runs ended and when lint is possible.
   - A run here is one run of a work flow (build, fix, plan, review, pr) that ended: one folder in `.mush/runs`. A message is not a run. System flows (note, learn, triage, digest, skill-check, memory-lint) do not count.
   - `.mush/memory-lint.json` keeps the time and the run count of the last lint.

   It looks for: duplicates, contradictions, superseded facts still active, facts with no source, facts never recalled in 90 days. It proposes changes; the person approves.
4. **Use count.** Recall writes which facts it gave to which step (local). Lint uses it to find dead facts. The UI shows it.

### For the person

- The Storage tab gets a **Memory** view: one list of facts, filter by kind, area and status, edit inline, retire, and "where from" opens the source run or PR.
- `mush memory list | find | show | forget | lint | migrate`.
- `mush memory migrate` moves `notes/` and `napkin.md` into `memory/` once, and runs into the object store. It is idempotent and keeps a backup.

## Steps

1. Done 2026-12-18. Eval first: 30 questions from real hub history (3 hubs) with the expected fact. Measure recall@5 and tokens per prompt with the current memory. Done when: a baseline number is in this plan.

   Built: `mush memory eval [file]` (`mush/memory_eval.py`, tests in `tests/test_memory_eval.py`). The question sets stay in each hub, in `.mush/eval/memory.jsonl` (local, not in this repo).

   Baseline, 30 questions (A 12, B 16, C 2), 121 memory items:

   | Method | Found | Tokens per prompt (mean, chars/4) |
   |---|---|---|
   | current (active rules of the areas + whole napkin) | 19/30 | ~1,090 |
   | current + history | 19/30 | ~1,800 |
   | BM25 top 5, one summary line each | 29/30 | ~260 |

   What it shows:
   - All 11 misses of today's memory are decisions and debts. `notes.rules_for` gives only `kind: rule`, so agents never get a decision in the prompt.
   - Today's prompt grows with each rule and lesson. BM25 top 5 stays near 260 tokens.
   - The one BM25 miss: "resume a benchmark safely" did not match lessons that say "measurement window" and "resume state". The dictionary must fix this kind of miss.
   - Limit: one person wrote the questions and knew the facts. Step 4 adds questions taken from real run tasks.

   Fix 2026-12-18: role prompts now get the active decisions and debts of their areas too (`notes.PROMPT_KINDS`); AGENTS.md still lists rules only. After the fix: current 30/30 at ~1,520 tokens per prompt; BM25 top 5 still 29/30 at ~260. So step 4 is now about cost: the same recall with about 6 times fewer tokens.
2. Layer 1, first part, done 2026-12-18: ended runs pack `state.json` to `state.json.xz` (`runs.pack_ended`, at the start of each run; readers use `runs.read_state`).

   Why not the object store: on the real runs, an object store with exact dedup saved x3.5; xz of the whole `state.json` saved x5.5 with far less code. Half of the bytes are diffs that are near-copies, not exact copies.

   Measured on copies of the hub runs (states read back equal, the run list is the same):

   | Hub | runs folder before | after | |
   |---|---|---|---|
   | hub A | 5.24 MB | 2.01 MB | x2.6 |
   | hub B | 3.03 MB | 1.20 MB | x2.5 |
   | hub C | 1.63 MB | 0.53 MB | x3.1 |

   `state.json` alone: x5.5. The rest is snapshots (hub A: 0.72 MB), events and step files. Not reached: x10. Options: pack the whole ended run folder (snapshot, events, outputs) into one file; one pack for all runs (x9 on states in a test); diffs as commit pairs.

3. Done 2026-12-18. Layer 2 and 3: `memory/` folder, `dictionary.md`, `SCHEMA.md`, `index.md`, `log.md`, `mush memory migrate`, `mush memory index`; the `## Terms` section in prompts.

   Checked on copies of the hubs: A 6 facts and 15 lessons, B 21 and 40, C 2 and 0, all still there after the migration; no new validation error. The eval gives the same result after the migration. One dictionary row in hub A (`benchmark` -> measurement window, resume state) fixed the one BM25 miss: BM25 top 5 is now 30/30 at ~260 tokens.

   Not done here: the napkin stays one file (`memory/napkin.md`), not one fact per lesson; `sources` and `since` keys are not added (`evidence` stays). The hubs are not migrated yet: run `mush memory migrate` in each hub, then `mush sync`, then commit.

   Found and fixed: a note cites `.mush/runs/<id>/state.json` as evidence; the evidence check now accepts the packed `state.json.xz`.
4. Done 2026-12-18. Recall with FTS5 and budgets (`mush/recall.py`, `[memory] recall = "search" | "all"`, `budget`, default 300).

   Every rule of the task's areas and every lesson learned in this run always go in; decisions, debts, notes of other areas and lessons go in by BM25 within the budget. Stop words are left out of the query (before: "the" matched every fact). The eval got 11 questions from real run tasks (A 5, B 5, C 1), labelled by hand.

   | Method (41 questions) | Found | Tokens per prompt |
   |---|---|---|
   | all (before) | 37/41 | ~1,410 |
   | recall, budget 100 / 200 / 300 / 400 | 40 / 41 / 41 / 41 | ~396 / 485 / 569 / 633 |
   | BM25 top 5 only (no rules) | 40/41 | ~255 |

   `all` misses 4 real tasks of hub B whose runs named no matching area; recall finds them because it searches every area. The floor is the rules: they always go in (hub B: ~500 tokens of rules).
5. Done 2026-12-18. `memory-lint` system flow (`mush/memorylint.py`, role `memory-lint`, `mush memory lint`) and use counts (`.mush/memory/use.jsonl`, written by recall). Every 20 ended work runs it starts in the background; on demand only after more than 5. On the hub copies the script check found one real duplicate (a lesson that repeats a note) and 16 facts with no evidence. The agent review was not run on the hubs (a model call).
6. Done 2026-12-18. The Memory tab in `mush ui` (`mush/ui/memory_api.py`): facts and lessons with filters and use counts, fact detail (evidence, links, log, runs that used it), edit with the note check, Retire (new status `retired`), drop a lesson, New fact, the dictionary table, the lint panel with the on-demand rule, and Migrate. Checked with API tests and a headless Edge screenshot on the memory of hub B; the click paths (detail, save, dictionary) are covered by the API tests, not clicked in a browser.

## Not in this plan

- Vectors and embeddings. Add them only if step 4 shows BM25 misses. qmd is the candidate.
- A knowledge graph database. The links in front matter give the graph; the UI can draw it.
- Clones and trails.

## Decisions

Decided 2026-12-18: the folder is `memory/`; plans stay in `plans/`; add the dictionary; lint every 20 runs and on demand after more than 5 runs.
