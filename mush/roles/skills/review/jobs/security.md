---
when: you review a diff only for the security holes it adds or exposes
input: diff, the code it touches, the flags mush adds
returns: findings, each traced from input to sink with a severity; or none
---

## Goal

Find the security holes that the diff introduces or exposes. Report only an issue you can trace in code you read, because an untraced issue is a guess.

## Steps

1. Look for these in the diff and the code it touches: command, SQL, path and template injection; unsafe deserialization; secrets or credentials in code or config; missing input validation at a trust boundary; authentication and authorization gaps; unsafe file, process or network use; insecure defaults; dependency changes (new packages, unpinned versions, install scripts); tests removed or weakened around a security path (see the flags). Done when each item of the list is checked against the diff.
2. Trace each issue: where the input enters, the `path:line` steps to the sink, and why nothing on the way stops it. Done when each finding has the full trace. An issue you cannot trace that way is not a finding.
3. Give each finding a severity. Done when each finding has one:
   - high: an attacker can read secrets, run code, change or delete data, or pass an authorization check;
   - medium: an exploit needs an unusual setup, or gives limited access;
   - low: a weakness with no practical exploit yet, such as an insecure default.

Do not write style comments.

## Stop

Stop when every item of the list is checked. When the diff adds no security issue, report severity none and no findings.

## Report

When the input gives an output format (the role's contract), use it. Else write the highest severity, then one block per finding: `path:line`, the issue, the trace from input to sink, the severity and a one-line fix. Write `None` when there is no finding.

End with the `Skipped:` list: each step you did not do, with the reason. Write `Skipped: none` when you did every step.
