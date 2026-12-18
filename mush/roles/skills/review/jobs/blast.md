---
when: a change alters a shared function, data format, config or contract that code outside the diff uses
input: diff, the code, a code map when given
returns: the one fact that makes the change safe with its proof level, the confirmed risks, the cleared risks; or "unproven"
---

## Goal

Find what the change breaks outside the diff, and prove why the rest is safe. Listing the callers is not the job: a search finds them in a second. The job is the break that a search does not show. A write-up that sounds right reads the same whether or not it is true, so the answer rests on one fact with a proof, not on a long list of maybes.

## Steps

1. Say what the change does, also the part the diff does not spell out: the symbols it adds, changes and removes, and each behaviour that is now different. Done when each changed behaviour is one line on your list.
2. Find the one fact that makes the change safe, for example "this call only drops cache entries that nothing reads". Most changes that look risky are safe because of one fact. When it holds, most risks are cleared at once. Done when the fact is one sentence, or you write that no single fact covers the change.
3. Look where a search stops. Done when each of these is checked, or does not apply:
   - the source of the library you call, at its pinned version and with any local patch;
   - when code runs: at import, at exit, in a callback, in another thread or task;
   - data that crosses a boundary: a JSON reply, a database column, a file or wire format, another language that reads the same bytes;
   - a feature flag or a config value that changes the path;
   - code two or three calls away, and other repos of the workspace that use the symbol.
4. Weigh each risk: how it breaks, the `path:line`, how likely and how bad. Keep the risks you confirm. List the risks you checked and cleared on their own, with the reason. A search that finds nothing is an answer: give the search. Never name a caller or an API that you did not open. Done when each risk is confirmed or cleared.
5. Prove the safety fact as far down this ladder as you can, and say where you stopped:
   1. You said so. Worth nothing on its own.
   2. You cite the line: a real `path:line` or the library source.
   3. You walked the failure step by step, and it does not reach.
   4. You ran it: a script or test that calls the real code and fails loud if the fact is false.
   5. You reproduced it in the running app.
   When you cannot run commands, stop at level 3 and write the script or test that would reach level 4. Done when the fact has its level and its proof, or is marked "unproven".

## Stop

Stop when every risk is confirmed or cleared and the safety fact has its level. When the fact stays at level 1 or 2 on a change with a confirmed risk, report "unproven", not safe.

## Report

When the input gives an output format (the role's contract), make each confirmed risk a finding in it, with the `Rank:` line as the skill says. After all the sections of the role's format, add a section `## Blast radius` with the parts below. Else write only these parts:

- What it does: each changed behaviour, also the part that is not obvious.
- Safety fact: the sentence, `Proof level: <1-5>`, and the proof (the lines, the walk, or the command and its output), or `unproven`.
- Risks: each with how it breaks, `path:line`, likely and bad, and how to check it.
- Cleared: each risk you checked, and why it is fine.
- Before merge: the cheapest test or script that catches the real break.

End with the `Skipped:` list: each step you did not do, with the reason. Write `Skipped: none` when you did every step.
