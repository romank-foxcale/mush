---
kind: decision
status: active
summary: mush and the CC kit are compared on real di tasks by rebuilding each task from its CC parent commit on a local copy, with one frozen docker gate for both results and the plan text as the only task text; three runs on 2026-11-27 favoured mush on defects, with larger diffs.
evidence: [tests/e2e/run.py, plans/v0.md]
---

The user allowed this exception to the v0 non-goal "mush is not used with di or pv before the migration" on 2026-11-27, for comparison only. The di repos stayed untouched: each task ran on a local copy of the `ai` repo at the parent of CC's commit, plus one setup commit with a docker gate (Python 3.13, the repo's requirements frozen once, torch CPU build) and `mush.toml`. CC's commit, cherry-picked onto the same setup commit, ran in the same gate. The council was Claude Opus 5.5 and Codex `gpt-6.1-sol`, Claude as judge, through Headroom. No di code is in this repo.

| Task | CC | mush |
|---|---|---|
| A. `embed_corpus --exclude DIR` (plan ai-ec2-embedding W7a), task text with two details taken from CC's result | +31/-6, 1 test, suite 931 | +109/-5, 5 tests, suite 936; 359 s, 7 calls |
| A'. the same, plan text only | as above | +57/-5, 2 tests, suite 933; 287 s, 7 calls; one folder instead of a repeatable option (the plan text says `--exclude DIR`) |
| B. `embed_corpus --all` (plan embeddings-per-project W2), plan text only | +77/-3, 4 tests, suite 935 | +79/-17, 3 tests, suite 934; 288 s, 7 calls |

Every mush run passed the gate at the first attempt; both security reviews found nothing each time.

What differed in behaviour:

- CC's `--exclude` commit moved an existing `print` of the pool count into the new `if a.exclude:` block: `--exclude` without `--sample` crashed on an undefined name, and a `--sample` run lost its pool line. CC fixed it three days later, inside the `--all` commit. All three mush versions kept the line in place (no test on either side caught it); in task B mush also fixed the bug that the base carried.
- With an `--exclude` folder that does not exist, CC's version runs and excludes nothing; both mush versions stop with an error. CC's plan has a manual step for this risk.
- Task B: CC embeds the review scope first, taken from `be_source.load_project` with project 1's roles. Five days later the real Angel5 run stopped on Angel5's own tag through exactly that call, and a second fix followed. mush's `--all` embeds the pool in pool order and never reads Mongo (its tests assert that), so it would not have hit the Angel5 failure; it gives up "the reviewed documents first", which the plan text did not ask for.
- Each side's tests fail on the other side's code only where the interface or the design differs (a list or one path; a manifest key; scope-first order), not on a shared behaviour.

Limits: three runs on one file of one repo; CC's time and cost were not recorded; the frozen Linux docker gate replaced CC's Nix gate with Linux and Windows targets; mush's diffs were larger (more tests, more docstring). One task cannot rank the tools; the next step is a task that needs several files or a migration.
