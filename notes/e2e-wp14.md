---
kind: decision
status: active
summary: mush v0 passed the WP14 end-to-end run on Windows through Headroom - every verb in 0-, 1- and 2-repo workspaces, councils and solo, with no escape, false pass, lost proposal or private marker on disk (2026-11-27).
evidence: [tests/e2e/run.py, plans/v0.md]
---

`tests/e2e/run.py` builds three workspaces from local bare remotes and runs every verb with real agents: claude (`claude-sonnet-5-5`) and codex (`gpt-6.1-sol`), through Headroom 0.39.1, in the sandbox image `mush-agent:ff13cf1b9cfd` (2.31 GB), on Docker Desktop 29.9.3, Windows 11. The review part runs on a clone of this repo against PR #4 on GitHub. Final run: 31 steps, all exit 0, 16.7 minutes.

| Workspace | Step | Mode | Calls | Time |
|---|---|---|---|---|
| 0 repos | init, team, doctor | - | 0 | 0.5-0.8 s each |
| 0 repos | build: calculator with tests | council | 7 | 120 s |
| 0 repos | fix: `add('2', '3')` returns `'23'` | solo (`[flows] fix`) | 3 | 136 s |
| 0 repos | note (written with `--yes`), notes, sync, status | - | 1 | 0.4-7.8 s |
| 1 repo | check, docker gate: cold, then cached | - | 0 | 3.4 s, 0.7 s |
| 1 repo | plan: currency field | solo | 1 | 38 s |
| 1 repo | fix: discount divisor | council | 5 | 82 s |
| 1 repo | build: `average()` | solo | 3 | 136 s |
| 1 repo | next --paste (meeting text), next --add, stats | - | 1 | 0.3-5.7 s |
| 2 repos | init (clones api and web), team --json, lock | - | 0 | 0.4-1.0 s |
| 2 repos | plan: two decimals in web | council | 3 | 113 s |
| 2 repos | build: `label()` format | council | 7 | 84 s |
| 2 repos | fix: negative amounts | solo | 3 | 38 s |
| 2 repos | check of the trail, sync, status | - | 0 | 0.4-2.2 s |
| this repo | review PR #4 | council, then solo | 3, 1 | 142 s, 76 s |

Stop conditions, checked after every flow: no base repo changed outside its trail (git status before and after each command); every stamped tree also passed its tests run outside mush; every council ask kept one reply per agent or logged the drop; the marker given to `next --paste` is nowhere under `.mush/`. State under `.mush/` after the run: 49 KB (0 repos), 71 KB (1 repo), 137 KB (2 repos); the folders with trails and clones: 0.3-0.5 MB.

What the earlier runs of the same script found, all fixed before the final run:

- The driver ran `python -m` in a clone of this repo, so the clone's own `mush/` package was imported instead of the code under test (the same trap as the git hook in WP7). The driver now uses `python -P`.
- `mush note` still exited 2 (WP9 left the agent call for WP4, D10). It now drafts through the `note` role as a text call and writes after a yes or `--yes`.
- `mush review` of PR #4 (council and solo) both found that `mush learn` printed its page warnings without recording them in the run. Fixed, with a test.
- Two bug reports in the script were wrong (a missing build merge; a "bug" Python already handles). The fix flow stopped both times instead of writing a fake failing test.

A cold build of the sandbox image, measured later with `--no-cache` after it gained uv and Python (D19): 237 s, 2.78 GB, with the 326 MB base image already local. Not verified here: `mush next` against a real board (done in WP10 on foxcope-PV); thread judging and `mush learn` with real agents on real review comments (no mush PR has review comments, and posting a test review was blocked by the session's permission settings); macOS (D7).
