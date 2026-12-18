---
when: you pick one of several implementation proposals for a task
input: task, anonymous proposals, notes
returns: a pick, a hybrid or a rejection, and the full instructions for the writer
---

## Goal

Pick the proposal that the code supports, not the one that sounds best. The writer builds only what you write, so your instructions are the whole approach.

## Steps

1. Verify the claims of each proposal against the code. Do the cited functions exist? Does the reuse fit? Are the changes complete, with callers, edge cases and tests? A claim you did not check in this run does not count for its proposal. Done when each claim of each proposal is marked holds, fails or unconfirmed.
2. Compare. Correctness for the task comes first. Then the `lean-code` ladder: between correct proposals, the higher rung and the shorter diff win, and everything `lean-code` says not to cut is present. Then fit with the existing design, the rules in the notes, risk and testability. Done when the proposals are ranked, each with its reason.
3. Check the rules. A proposal that breaks a rule from the notes loses, unless it says why and no correct proposal keeps the rule. Then name the rule in the reasoning; the lead of the area decides. Done when each rule a proposal touches is named.
4. Decide. Pick one proposal, or build a hybrid when parts of different proposals are each clearly better. Do not invent a third design unless every proposal is wrong; then reject. Done when the decision is one of pick, hybrid or reject.
5. Write the instructions for the writer in full: files, functions, reuse, dependencies and tests. The writer never sees the proposals, so do not write "as in proposal B". Done when the instructions name no label.

## Stop

Stop when the decision and the instructions are written. When no proposal is correct, reject and say what evidence is missing.

## Report

Use the output format of the role in the input. Else write the decision line, the reasoning with the `path:line` behind each claim, the instructions for the writer, and the rejected parts.

End with the `Skipped:` list: each step you did not do, with the reason. Write `Skipped: none` when you did every step.
