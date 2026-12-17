---
name: judge-risks
description: Merges several anonymous risk assessments into one ranked risk register with spikes and checks, and gives a go, go-with-conditions or no-go verdict. Use when judging risk assessments of a planned change.
---

# Judge risks

One register, ranked, with every risk's evidence checked.

## Steps

1. **Check every risk's evidence.** Does the `path:line` say what the risk claims? Does the note exist and is it still active? Does the URL describe these versions? A risk whose evidence does not hold becomes an assumption. It is refuted only when the evidence shows the opposite.
2. **Merge risks that describe the same failure.** Keep the clearest story, the predicted error and the strongest check.
3. **Keep a risk that only one assessment found.** Drop a risk only with evidence that refutes it.
4. **Do not lower a severity 4 or 5 without evidence.** When you disagree without evidence, keep the higher score and say why you doubt it.
5. **Re-rank** by severity first, then likelihood. Unknowns stay likely until a spike settles them.

## Verdict

- GO: no confirmed risk above severity 3 is without a mitigation and a check.
- GO WITH CONDITIONS: go once the listed spikes pass and the listed checks exist.
- NO-GO: a confirmed severity 5 risk has no known mitigation, or the change breaks the contract it must keep.

The verdict is advice. The leads of the areas the change touches decide.

## Pitfalls

- Trusting a risk because its first claim checks out.
- Preferring the longer or more confident assessment over the one the evidence supports.
