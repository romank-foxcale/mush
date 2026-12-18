---
when: you review a diff only for the security holes it adds or exposes
input: diff, the code it touches, the flags mush adds
returns: findings, each traced from input to sink with a severity and a named harm; or none
---

## Goal

Find the security holes that the diff introduces or exposes. Report only an issue that has a concrete harm and that you can trace in code you read, because an untraced issue is a guess and a harm with no name is a policy opinion.

## Steps

1. Check the scope rule for each candidate. A finding names one concrete harm: data or secrets exposed, a broken authentication or authorization check, injection (command, SQL, path, template, header, SSRF, XSS), data loss or an action that cannot be undone, denial of service, or spend abuse. These are not a breach: the user's own data sent to a model endpoint that the user configured, a policy concern that names no harm, and a restriction nobody asked for. A send that ignores an opt-out, or that sends personal data to a new third party, is still a breach. Done when each candidate names its harm, or is dropped.
2. Look for these in the diff and the code it touches. Done when each item is checked against the diff.
   - Injection and unsafe deserialization; secrets or credentials in code, config, logs or error replies.
   - Missing input validation at a trust boundary: request fields, file uploads, webhook bodies without a signature check.
   - Authentication and authorization (step 3).
   - Model output as untrusted input: model output written to a database, used as a URL, a file path or a command, or stored for a later prompt, without a shape check or an allowlist.
   - Weak crypto: a weak hash for a secret, predictable random values for a token, a non-constant-time compare of a secret.
   - Unsafe file, process or network use; insecure defaults; dependency changes (new packages, unpinned versions, install scripts); tests removed or weakened around a security path (see the flags).
3. Check authorization in depth when the diff touches it. Done when each item is checked, or the diff touches no authentication or authorization:
   - Object ownership: can user A read or change user B's object by changing an id?
   - Role changes: does a grant made at creation still open the object after the role goes down? Can a user raise their own role?
   - Separate paths: check the list, the detail and the file download of one object each on its own, because each usually loads the object another way.
   - Error pages: does a 403, 404 or 500 page show names, counts or links that the role must not see?
   - Sessions: does an identity switch or login callback change the session before it checks the single-use state value? Does a cancel or error branch keep the old session live?
4. Trace each issue: where the input enters, the `path:line` steps to the sink, and why nothing on the way stops it. Done when each finding has the full trace. An issue you cannot trace that way is not a finding.
5. Sweep sideways: search for the same pattern at the other routes, commands, workers and hooks. Done when each finding lists its siblings, or says "no siblings" with the search you ran.
6. Give each finding a severity and a confidence (as the skill says). Done when each finding has both:
   - high: an attacker can read secrets, run code, change or delete data, or pass an authorization check;
   - medium: an exploit needs an unusual setup, or gives limited access;
   - low: a weakness with no practical exploit yet, such as an insecure default.

Do not write style comments.

## Stop

Stop when every item of steps 2 and 3 is checked. When the diff adds no security issue, report severity none and no findings.

## Report

When the input gives an output format (the role's contract), use it. In each block, add the lines `Harm: <the named harm>`, `Confidence: <n>/10` and `Siblings: path:line, ...` or `Siblings: none`. Else write the highest severity, then one block per finding: `path:line`, the issue, the harm, the trace from input to sink, the severity, the confidence, the siblings and a one-line fix. Write `None` when there is no finding.

End with the `Skipped:` list: each step you did not do, with the reason. Write `Skipped: none` when you did every step.
