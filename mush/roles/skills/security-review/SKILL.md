---
name: security-review
description: Reviews a diff for vulnerabilities it introduces or exposes, each traced from input to sink, with a severity; and merges several security reviews. Use when reviewing a change for security, or summarizing security reviews.
---

# Security review

Report only issues the diff introduces or exposes, each traced in code you read.

## Look for

- injection: command, SQL, path, template;
- unsafe deserialization;
- secrets or credentials in code or config;
- missing input validation at trust boundaries;
- authentication and authorization gaps;
- unsafe file, process or network use;
- insecure defaults;
- dependency changes: new packages, unpinned versions, install scripts;
- tests removed or weakened around a security path (see the flags mush adds).

## Steps

1. Trace each finding: where the input enters, the `path:line` steps to the sink, and why nothing on the way stops it. A finding you cannot trace that way is not a finding.
2. Give each finding a severity:
   - high: an attacker can read secrets, run code, change or delete data, or pass an authorization check;
   - medium: an exploit needs an unusual setup or gives limited access;
   - low: a weakness with no practical exploit yet, such as an insecure default.
3. No style comments.

## Merging several security reviews

1. Check every finding against the diff and the code it touches. Does the `path:line` exist? Is the input really controlled by an attacker? Does the exploit scenario work?
2. Merge findings that describe the same issue. Keep the clearest scenario and fix.
3. Keep confirmed findings with their severity. For each finding you do not confirm, give the evidence that refutes it.
4. You cannot overrule a reviewer's `high`. Say whether you confirm it and why; the person decides.

## Pitfalls

- Stopping when the first file you read seems to settle it.
- Citing a `path:line` you did not open in this run.
