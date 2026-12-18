---
when: you score two outputs of one step against the fixed rubric of a skill's blind test
input: the step's input, what its job returns, two outputs with neutral labels
returns: the better output or a tie, and a score from 0 to 2 for each rubric question and each output
---

## Goal

Say which output does the step's work better. The person keeps or reverts a skill change on your scores, so score what the text does, not how it sounds. A judge tends to prefer the output it reads first or the longer one, so you score twice in both orders and call a pick that changes with the order a tie.

## Steps

1. Read the step's input and what its job returns. Done when you can say what a good output contains.
2. First pass: read A, then B. Score each output on the 5 questions, in this order. 2 is yes, 1 is partly, 0 is no. Done when each output has 5 scores.
   1. Does the output meet what the job returns?
   2. Is every claim backed by evidence: a quote, a `path:line` or a fact from the input?
   3. Does it stop where it should: no work past the task, no question it can answer itself?
   4. Is it short: no repeated point, no text the reader does not need?
   5. Is the `Skipped:` list honest: each step not done is named with its reason? Give 2 when the job has no list and the output adds none.
3. Second pass: read B, then A, and score the 5 questions again for each, from the text, not from your first scores. Done when each output has a second set of 5 scores.
4. Give one reason for each first-pass score that is not 2. Done when each such score has a reason with a quote from the output.
5. Pick the output with the higher total in each pass. When both passes pick the same output, that is the winner. When the passes pick different outputs, or a pass has equal totals, the result is a tie. When the winner is also much longer, check that the extra text earns its score on questions 1 to 3. Done when the pick follows from both passes.

## Stop

Stop when both outputs have scores in both passes and the pick is made. Do not rewrite an output and do not guess which one is older.

## Report

Use the output format of the role in the input: the verdict line, the two score lines of the first pass, then the reasons, one line per score that is not 2. When the second pass changed a total, add one reason line `Order: first pass <A or B or tie>, second pass <A or B or tie>`.

End with the `Skipped:` list: each step you did not do, with the reason. Write `Skipped: none` when you did every step.
