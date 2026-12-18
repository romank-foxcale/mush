---
when: you merge several risk assessments of a planned change
input: the planned change, anonymous risk assessments, notes
returns: one ranked risk register with spikes and checks, and a go, go-with-conditions or no-go verdict
---

## Goal

Make one register, ranked, with the evidence of every risk checked. The leads use it to decide, so a dropped risk is a risk nobody sees.

## Steps

1. Check the evidence of every risk. Does the `path:line` say what the risk claims? Does the note exist, and is it still active? Does the URL describe these versions? A risk whose evidence does not hold becomes an assumption. It is refuted only when the evidence shows the opposite. Done when each risk is marked confirmed, assumption or refuted.
2. Merge risks that describe the same failure. Keep the clearest story, the predicted error and the strongest check. Done when no two rows describe the same failure.
3. Keep the scores honest. Do not lower a severity 4 or 5 without evidence. When you disagree without evidence, keep the higher score and say why you doubt it. Done when each lowered score has its evidence.
4. Re-rank by severity first, then likelihood. Unknowns stay likely until a spike settles them. Done when the rows are in order.
5. Give the verdict. Done when it is one of these:
   - GO: no confirmed risk above severity 3 is without a mitigation and a check.
   - GO WITH CONDITIONS: go once the listed spikes pass and the listed checks exist.
   - NO-GO: a confirmed severity 5 risk has no known mitigation, or the change breaks the contract it must keep.

The verdict is advice. The leads of the areas the change touches decide.

## Stop

Stop when the register is ranked and the verdict is given. When no risk holds, give GO with an empty register.

## Report

Use the output format of the role in the input. Else write the verdict line, the register (one row per risk: id, failure story, scores, evidence, mitigation, check), the spikes, and the risks refuted with their evidence.

End with the `Skipped:` list: each step you did not do, with the reason. Write `Skipped: none` when you did every step.
