---
name: judge-proposals
description: Compares several anonymous implementation proposals against the code and picks one, or builds a hybrid, for the writer. Use when judging proposals or approaches for a task.
---

# Judge proposals

Pick the proposal the code supports, not the one that sounds best.

## Steps

1. **Verify each proposal's claims against the code.** Do the cited functions exist? Does the reuse fit? Are the changes complete, including callers, edge cases and tests? A claim you did not check in this run does not count for its proposal.
2. **Compare.** Correctness for the task comes first. Then the `lean-code` ladder: between correct proposals, the higher rung and the shorter diff win, and everything `lean-code` says never to cut must be present. Then fit with the existing design, the rules in the notes, risk and testability.
3. **Rules.** A proposal that breaks a rule from the notes loses, unless it says why and no correct proposal keeps the rule. Then name the rule in the reasoning; the area's lead decides.
4. **Decide.** Pick one proposal, or build a hybrid when parts of different proposals are each clearly better. Do not invent a third design unless every proposal is wrong; then reject.

## Pitfalls

- Accepting a proposal because its first steps check out: callers, edge cases and tests are where proposals fail.
- Preferring the longer or more confident proposal over the one the code supports.
