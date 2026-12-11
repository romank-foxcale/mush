---
kind: decision
status: active
summary: mush and the CC kit are compared on real di tasks by rebuilding each task from its CC parent commit on a local copy, with one frozen docker gate for both results, the plan text as the task, and code lines and changed-line coverage measured the same way; four tasks on 2026-11-27 gave similar code size, higher coverage and fewer defects for mush.
evidence: [tests/e2e/run.py, plans/v0.md]
---

The user allowed this exception to the v0 non-goal "mush is not used with di or pv before the migration" on 2026-11-27, for comparison only. The di repos stayed untouched: each task ran on a local copy of the `ai` repo at the parent of CC's commit, plus one setup commit with a docker gate (Python 3.13, the repo's requirements frozen once, torch CPU build) and `mush.toml`. CC's commit, cherry-picked onto the same setup commit, ran in the same gate. The council was Claude Opus 5.5 and Codex `gpt-6.1-sol`, Claude as judge, through Headroom. No di code is in this repo.

## How it is measured

- Code lines: lines added and removed in production `.py` files, without tests, blank lines, comments, docstrings or whitespace-only changes (`git diff -w`).
- Coverage: the share of the added production statements that the full test suite executes (coverage.py in the gate image).

## Results

| Task | Files | CC code | CC coverage | mush code | mush coverage | mush run |
|---|---|---|---|---|---|---|
| A. `embed_corpus --exclude` (ai-ec2-embedding W7a), text with two CC details | 1 | +9 / -3 | 2 of 6 (33%) | +14 / -3 | 8 of 8 (100%) | 359 s, 7 calls |
| A'. the same, plan text only | 1 | +9 / -3 | 33% | +11 / -3 | 4 of 6 (67%) | 287 s, 7 calls |
| B. `embed_corpus --all` (embeddings-per-project W2) | 1 | +13 / -1 | 10 of 12 (83%) | +13 / -4 | 10 of 11 (91%) | 288 s, 7 calls |
| C. TEI backend, overlap, seeded sample (ai-ec2-embedding W4) | 3 | +103 / -17 | 66 of 85 (78%) | +136 / -14 | 103 of 114 (90%) | 612 s, 7 calls |

Every mush run passed the gate at the first attempt; the security reviews found nothing. Suites: A 931 (CC) / 936 (mush), A' 933, B 935 / 934, C 795 / 801 (base 783). Tokens for C: 288k new input, 1.78M cached, 63k output.

## What differed in behaviour

- A: CC's commit moved an existing `print` of the pool count into the new `if a.exclude:` block, so `--exclude` without `--sample` crashed on an undefined name; CC fixed it three days later. It sat in the statements no test ran. All mush versions kept the line in place; in B mush also fixed it in the base. With an `--exclude` folder that does not exist, CC's version excludes nothing; mush's versions stop with an error.
- B: CC embeds the review scope first, read from Mongo with project 1's roles; five days later the real Angel5 run stopped on Angel5's own tag through that read, and a second fix followed. mush's `--all` embeds the pool in pool order and never reads Mongo (its tests assert that); it gives up "the reviewed documents first", which the plan text did not ask for.
- C: both changed the same three files. Only mush tests W4's acceptance check directly ("the overlap writes the same rows as the sequential job"); mush also refuses a TEI server that runs another model and a resumed sample with another seed, and resumes after a failed batch. CC strips trailing whitespace before TEI tokenises, which keeps TEI's vectors close to the local model's; mush does not, a possible fidelity gap under D8. CC draws the sample from `pool_no` 1, which the task text did not state; mush draws from the whole index, which differs only if the index holds more than pool 1.
- Each side's tests fail on the other side's code only where the interface or the design differs; in C the function names differ, so cross-running the tests says nothing.

## Limits

Four runs on one repo. CC's time and cost were not recorded. The frozen Linux docker gate replaced CC's Nix gate with Linux and Windows targets. CC had the whole plan and its history; mush had the work package and the decisions it names.
