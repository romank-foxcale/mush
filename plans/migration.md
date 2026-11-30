# Plan: migrate di_CC and pv_CC to mush

Status: started 2026-11-30. This plan replaces the v0 non-goal "mush is not used with di or pv". It follows `SPEC.md`, "Migration from the CC".

## Progress

| Package | State | Evidence |
|---|---|---|
| M0 | in progress | Read-only inventory on 2026-11-30 (Facts). Open: the user pushes or keeps the unpublished work; content hashes of `.cc-local`; one backup restore |
| M1-M7 | not started | |

## Outcome

- di and pv work runs through mush hubs, with Docker gates that give the same results as the Nix gates.
- No local data, unpublished commit, dirty file or untracked file is lost.
- The CC kit is retired only after a restore from backup is proved.

## Non-goals

- Changes to the upstream foxcale repos beyond normal feature work. In di they stay read-only for the CC (di decision 0007) until the user decides otherwise.
- Moving `.cc-local` data. It stays where it is; mush does not read or write it.
- Other CCs (`houidori_CC`, `jarvis_CC`, `map_CC`, `personal_CC`, `poc-pv_CC`, `rc_CC`).

## Facts (read-only checks, 2026-11-30)

Both CCs are in WSL Ubuntu at `~/Projects/<name>`, on Nix flakes; the upstream repos are flake inputs (`flake = false`).

| | di_CC | pv_CC |
|---|---|---|
| Size | 833 MB; `.cc-local/data` 608 MB | 343 MB; `.cc-local/evidence` 83 MB |
| Upstream repos | `foxcope-inspector-{ai,backend,processor,frontend}-2.0` (`develop`); `ai` also pinned at a FLAR commit | `foxcope-PV-{backend,frontend,edge}` (`develop`) |
| Gates | `nix/projects/*.nix`; `ai.nix` is 1,457 lines with Windows-Python targets; backend and processor on Gradle | `pv-backend`: `mvn package` with a throwaway PostgreSQL 18; fails if a database test is skipped. `pv-frontend`, `pv-edge` |
| Local data (`localData`) | 8 entries, budget about 40 GB, tagged `irreplaceable` and `sensitive` (embeddings, OpenSearch, FLAR replay, and more) | none declared |
| Backup | `%USERPROFILE%/cc-backups`, push on | not declared |
| Worktrees | 13 (all `ai`) | 29 (mostly PR reviews) |
| Unpublished work | CC repo: **37 commits not pushed**, untracked `plans/active/ai-layer-build.md`. `zone-map` and `flar-keyword-feedback`: HEAD on no remote branch. `flar-e1-full-pool` and `flar-embeddings`: 2 changed files each | CC repo: changed `plans/active/pv-beta-db.md`. `db-6`: no upstream branch |

Comparison on di tasks (PR #9, `notes/cc-comparison-di.md`): a frozen Docker gate for `ai` ran both CC and mush results; four tasks gave similar code size and higher coverage for mush.

## Decisions

| # | Decision | Alternative rejected |
|---|---|---|
| G1 | Preserve first: no step deletes or moves anything in a CC until M0 is done and M7 is reached. | Clean up while migrating (risks M01, M10). |
| G2 | di before pv, and `ai` first: it already has a Docker gate from the comparison. | pv first (no Docker gate yet; PostgreSQL service needed). |
| G3 | The Nix gate stays the reference until the Docker gate matches it on the same commits. | Switch on trust. |
| G4 | CC rules and decisions move to mush notes through a written conversion map, one row per note. | Bulk copy (risk M31). |

## Unknowns (ask the user)

| Unknown | Impact |
|---|---|
| Where the hubs live: native Windows (where mush runs today) or WSL | Paths, Docker bind-mount speed (SPEC question 4) |
| Whether mush may push trail branches to the foxcale repos, or only to forks | Write access; di decision 0007 |
| How to handle the 37 unpushed di_CC commits and the unpublished worktrees | M0 cannot finish without it |
| Which Trello labels or lists map to areas on the pv board (SPEC question 8) | `mush next` for pv |
| The Windows targets in `ai.nix`: keep them as a second gate target or drop them | M1 scope |

## Work packages

| # | Package | Done when |
|---|---|---|
| M0 | Inventory and preservation (M01, M02, M10). List all local work; push or bundle it (`git bundle` into the backup folder) as the user decides; hash every `localData` path; restore one backup into a disposable folder and compare hashes. | Every item in "Unpublished work" is on a remote or in a verified bundle; hashes recorded |
| M1 | di `ai` gate in Docker (SPEC step 2). Start from the comparison's gate image; port the checks of `ai.nix` that are gates, not tools (requirements parse, tests). Run both gates on the last 10 `develop` commits and one seeded failure. | Same pass/fail and same test counts on every commit; the seeded failure fails both |
| M2 | di `backend`, `processor`, `frontend` gates in Docker, compared the same way. | As M1 |
| M3 | pv gates in Docker: `pv-backend` with a PostgreSQL 18 service and the "no skipped database test" check; `pv-frontend`, `pv-edge`. | As M1; a skipped database test fails the Docker gate |
| M4 | Notes conversion (M31): the conversion map for each CC's rules, decisions and debts into mush notes with areas. | The user approves the map; `mush notes` lists every converted note |
| M5 | CI replacement (M32): each migrated repo has a PR check that runs the Docker gate; a seeded failure is rejected. | One red and one green PR check per repo |
| M6 | Cutover: one mush hub per CC (`mush init <urls>`), `[areas]` and leads; one real task per CC end to end. | One merged PR per CC made through mush |
| M7 | Retirement: archive the CC repo read-only; keep `.cc-local` and the backup tools until a replacement backup is proved (M02). | Restore proved after retirement; nothing deleted from `.cc-local` |

## Order

M0 first and alone. Then M1, M4 in parallel. Then M2, M3. Then M5, M6 per CC (di first). M7 last, one CC at a time.
