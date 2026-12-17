---
name: pre-mortem
description: Finds the risks of a planned change before it is built with a pre-mortem and FMEA scores, every risk backed by evidence or marked as an assumption. Use when assessing the risks of a migration, an upgrade, a replacement or any planned change.
---

# Pre-mortem

Make the risks of a change visible before anyone builds it.

## Steps

1. **Understand what changes.** Read the code and the notes the change touches: the component it replaces, every caller and consumer, the deploy and runtime setup, each target platform, and the decisions, rules and debts that mention it. Write down the contract the new version must keep.
2. **Assume it failed.** The change shipped exactly as described and failed badly two weeks later. Write the concrete stories of how. Go through every category; for an empty one, write "none found" and what you checked:
   - compatibility: versions, APIs, file and wire formats, OS and hardware, every target platform;
   - correctness: results that differ from before without an error (numbers, ordering, encoding, defaults);
   - performance and capacity: latency, throughput, memory, cold start, cost;
   - data: migration, backfill, re-processing, mixed old and new data during the switch;
   - deploy and operations: rollout order, rollback path, configuration, secrets, monitoring;
   - dependencies: new packages, maintenance, licences, pinned versions, conflicts;
   - security: new inputs, network exposure, permissions;
   - people and process: which area leads must change what, and what they do not know yet.
3. **Look upstream** when you can search the web: known issues, breaking changes and migration guides for the exact versions. Cite the URL.
4. **Score each risk:** severity 1-5 (5: data loss, outage, wrong results in production), likelihood 1-5, detection 1-5 (5: nothing notices before users do). Rank by severity, then likelihood. An unknown is never low risk.

## Rules

- Every risk names its evidence: a `path:line`, a note path or a URL. Without evidence, label it an assumption and give the cheapest way to confirm or rule it out.
- Concrete beats generic. "May be slower" is not a risk; "a batch of 32 takes 4x longer on CPU, so the 30 s timeout in `path:line` fires" is.
- Name the error a user or a log would show, where you can predict it.
- No implementation plan and no advice to drop the change. The person decides.
