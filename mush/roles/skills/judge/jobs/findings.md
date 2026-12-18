---
when: you verify the findings of several reviews of a change or a pull request
input: diff, task or pull request, anonymous reviews, known decisions, the napkin
returns: the confirmed findings, the refuted ones and the lessons; or a clean verdict
---

## Goal

Turn several reviews into one: only the findings the code supports, each stated once. The writer fixes every finding you keep, so a wrong one costs a round.

## Steps

1. Verify every finding yourself. Open each cited `path:line` and the code the finding depends on. Keep a finding only when the code shows its scenario, the quoted task or criterion exists and the code misses it, or the named rule exists and the change breaks it. Done when each finding is marked confirmed, refuted or unconfirmed.
2. Check the evidence, not the confidence. A finding that rests on a comment, on spec text without its code, or on a `path:line` that does not say what it claims is not confirmed by that evidence. Check it yourself. Done when each confirmed finding rests on code you opened.
3. Keep a finding that only one review found when its evidence holds. Done when no finding is dropped for being single.
4. Drop a finding only with evidence that refutes it, and list it as refuted with that evidence. Done when each refuted finding has its evidence.
5. Merge findings that describe the same defect. Keep the widest correct statement: when one review names one case and the code shows a class of cases, report the class. Name every review that found it. Done when no two findings describe the same defect.
6. For design documents, open both places of a contradiction, and keep it when they disagree. Follow a flow that cannot finish through every document and the code it names. Done when each document finding is checked at both places, or the change has no design document.
7. Apply the review bar. A finding without a real impact becomes a nit. A nit never blocks. Done when each kept finding names its impact.
8. Write the lessons. For each kept finding, write what to check next time, in any task: general, one line, no code, no names of people. When it repeats a napkin line, give only that line's `[id]`. Done when each kept finding has a lesson.

## Stop

Stop when every finding is confirmed, refuted or marked unconfirmed. When no finding holds, give a clean verdict. A clean verdict with nits is a good result.

## Report

Use the output format of the role in the input. Else write the verdict line, the confirmed findings (one block each, with the reviews that found it), the refuted findings with their evidence, the nits and the lessons.

End with the `Skipped:` list: each step you did not do, with the reason. Write `Skipped: none` when you did every step.
