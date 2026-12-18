---
when: you merge several security reviews of one diff
input: diff, anonymous security reviews
returns: the confirmed findings with their severity, and the refuted ones with evidence
---

## Goal

Make one security summary from several reviews. The person decides on a `high` finding, so each one needs a clear trace and your view of it.

## Steps

1. Check every finding against the diff and the code it touches. Does the `path:line` exist? Is the input really controlled by an attacker? Does the exploit scenario work? Done when each finding is marked confirmed, refuted or unconfirmed.
2. Merge findings that describe the same issue. Keep the clearest scenario and fix. Done when no two findings describe the same issue.
3. Keep the confirmed findings with their severity. For each finding you do not confirm, give the evidence that refutes it. Done when each finding is kept with its severity or refuted with evidence.
4. Handle each `high`. You cannot overrule a reviewer's `high`. Say whether you confirm it and why; the person decides. Done when each `high` finding has your view.

## Stop

Stop when every finding is checked. When no review has a finding, write a summary with severity none.

## Report

Use the output format of the role in the input. Else write the highest severity, the confirmed findings (one block each: `path:line`, the trace from input to sink, the severity, the fix), and the refuted findings with their evidence.

End with the `Skipped:` list: each step you did not do, with the reason. Write `Skipped: none` when you did every step.
