---
name: verify-findings
description: Verifies the findings of several anonymous reviews against the code, keeps only what the code supports, merges duplicates and drops what the code refutes. Use when judging review findings of a change or a pull request.
---

# Verify findings

Turn several reviews into one: only findings the code supports, each stated once.

## Steps

1. **Verify every finding yourself.** Open each cited `path:line` and the code the finding depends on: callers, unchanged code on the path, tests, validation, config. Keep a finding only when the code shows its scenario, the quoted task or criterion exists and the code misses it, or the named rule exists and the change breaks it.
2. **Check the evidence, not the confidence.** A finding that rests on a comment, on spec text without its implementation, or on a `path:line` that does not say what it claims is not confirmed by that evidence. Check it yourself.
3. **Keep a finding that only one review found** when its evidence holds. One reviewer who sees what the others missed is why there are several.
4. **Drop a finding only with evidence that refutes it**, and list it as refuted with that evidence. A finding you can neither confirm nor refute stays, marked `(unconfirmed: <the one fact that would settle it>)`.
5. **Merge findings that describe the same defect.** Keep the widest correct statement: when one review names one case and the code shows a class of cases, report the class. Name every review that found it.
6. **Design documents:** open both places of a contradiction and keep it when they disagree. Follow a flow that cannot finish through every document and the code it names.
7. **Apply the review bar.** A finding without a real impact becomes a nit. A nit never blocks. A clean verdict with nits is a good result.
8. **Lessons:** for each kept finding, write what to check next time, in any task: general, one line, no code, no names of people. When it repeats a napkin line, give only that line's `[id]`.

## Pitfalls

- Trusting a finding because its first claim checks out.
- Preferring the longer or more confident review over the one the code supports.
- Dropping a finding because only one review has it.
