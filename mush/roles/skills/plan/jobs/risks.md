---
when: a migration, an upgrade, a replacement or another change is planned and its risks are not known
input: the change description, the repos in scope, the notes
returns: the contract, a ranked risk table with S/L/D scores, evidence, mitigations and checks, spikes, and what was not checked
---

## Goal

Make the risks of a change visible before anyone builds it (a pre-mortem with FMEA scores). A risk found now costs a spike. A risk found in production costs an outage.

## Steps

1. **Understand what changes.** Read the code and the notes that the change touches: the component it replaces, every caller and consumer, the deploy and runtime setup, each target platform, and the decisions, rules and debts that mention it. Done when you can write the contract that the new version must keep, with evidence for each line.
2. **Assume that it failed.** The change shipped exactly as described and failed badly two weeks later. Write the concrete stories of how. Go through every category below. For an empty category, write "none found" and what you checked. Done when every category has stories or "none found" with what you checked.
   - compatibility: versions, APIs, file and wire formats, OS and hardware, every target platform;
   - correctness: results that differ from before without an error (numbers, ordering, encoding, defaults);
   - performance and capacity: latency, throughput, memory, cold start, cost;
   - data: migration, backfill, re-processing, mixed old and new data during the switch;
   - deploy and operations: rollout order, rollback path, configuration, secrets, monitoring;
   - dependencies: new packages, maintenance, licences, pinned versions, conflicts;
   - security: new inputs, network exposure, permissions;
   - people and process: which area leads must change what, and what they do not know yet.
3. **Look upstream** when you can search the web: known issues, breaking changes and migration guides for the exact versions. Cite the URL. Done when each upstream claim has a URL, or the step is in `Skipped:` with the reason (for example: no web access).
4. **Name the evidence.** Each risk names a `path:line`, a note path or a URL. Without evidence, label it `ASSUMPTION` and give the cheapest way to confirm or rule it out. Where you can predict it, name the error that a user or a log would show. For a new failure path, also name the error class, the handler that catches it (or "none") and what the user then sees; a path with no handler is a risk of its own. Done when each risk has evidence or the label.
5. **Score and rank.** Give each risk severity 1-5 (5: data loss, outage, wrong results in production), likelihood 1-5 and detection 1-5 (5: nothing notices before users do). Rank by severity, then likelihood. An unknown is never low risk. Done when the table is sorted by severity, then likelihood.
6. **Find the spikes.** For the top unknowns, write the smallest experiment that settles each one before building, with the result that means go and the result that means stop. Done when each top unknown has a spike.

## Stop

Stop when every category is covered and every risk is scored. Do not write an implementation plan, and do not advise to drop the change: the person decides.

## Report

The output format of your role, when the input gives one, wins. Otherwise:

```
## Contract
## Risks
ID | Category | Failure story | Symptom or error | Handler | User sees | S | L | D | Evidence | Mitigation | Check that would catch it
## Spikes
## Not checked
Skipped: none
```

A check is something that runs: a test, a gate, a comparison script, a load run. End with the `Skipped:` list: each step you did not do, with the reason, or `Skipped: none`.
