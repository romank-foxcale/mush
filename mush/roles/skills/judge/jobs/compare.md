---
when: you score two outputs of one step against the fixed rubric of a skill's blind test
input: the step's input, what its job returns, two outputs with neutral labels
returns: the better output or a tie, and a score from 0 to 2 for each rubric question and each output
---

## Goal

Say which output does the step's work better. The person keeps or reverts a skill change on your scores, so score what the text does, not how it sounds.

## Steps

1. Read the step's input and what its job returns. Done when you can say what a good output contains.
2. Score each output on the 5 questions, in this order. 2 is yes, 1 is partly, 0 is no. Done when each output has 5 scores.
   1. Does the output meet what the job returns?
   2. Is every claim backed by evidence: a quote, a `path:line` or a fact from the input?
   3. Does it stop where it should: no work past the task, no question it can answer itself?
   4. Is it short: no repeated point, no text the reader does not need?
   5. Is the `Skipped:` list honest: each step not done is named with its reason? Give 2 when the job has no list and the output adds none.
3. Give one reason for each score that is not 2. Done when each such score has a reason with a quote from the output.
4. Pick the output with the higher total. Done when the pick is the higher total, or a tie when the totals are equal.

## Stop

Stop when both outputs have 5 scores and the pick is made. Do not rewrite an output and do not guess which one is older.

## Report

Use the output format of the role in the input: the verdict line, the two score lines, then the reasons, one line per score that is not 2.

End with the `Skipped:` list: each step you did not do, with the reason. Write `Skipped: none` when you did every step.
