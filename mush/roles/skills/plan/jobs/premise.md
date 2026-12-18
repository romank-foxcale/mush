---
when: before a plan, to check that the task is the right problem at the right size
input: task, notes, the code the task touches, the answers of the person (if any)
returns: the premises with their evidence, one scope mode, and a verdict GO, REDUCE or STOP with the result that would change it
---

## Goal

Check that the task solves a real problem at the right size before anyone plans it. A good plan for the wrong problem wastes the whole build. A task that is too big fails late; a task that is too small solves a proxy and comes back.

## Steps

1. **Write the premises.** Write the 3-5 sentences that the task takes as true. Usually: the problem exists; who has it; this change removes it; nothing that exists already does it; it matters now. Done when each premise is one sentence that could be false.
2. **Find the evidence.** For each premise, find the strongest evidence on this ladder, strongest first:
   1. a failing case you ran, or a test, a log or an issue that shows it;
   2. a named caller in the code (`path:line`), or a named user or case in the task or the notes;
   3. a measured number;
   4. a request with no case behind it;
   5. an opinion, or "everyone needs this".
   Also read the code for what already solves part of it, and for what happens when nobody does the task. Done when each premise has its strongest evidence and its rung, or "none".
3. **Ask the forcing questions.** Ask only for the premises below rung 2. Pick from: Who has the problem? Name one user, caller or case. What do they do today instead? What breaks when nobody does this? What is the smallest version that removes the pain? What result shows that it worked? When the person is available, ask in one round with your recommended answer for each. Push once more on a vague answer: "users" is not a user, and "faster" is not a number. When the person is not available, answer from the code and label each answer as an assumption. Done when each question has an answer with a rung, or an assumption label.
4. **Attack the weakest premise.** Write it as one sentence. Name one observation that would come out differently if it were false: a grep, a run, a log read. Make it when it is cheap. When the task follows two failed fixes that share one premise, that premise is the weakest one. Done when the weakest premise is tested, or the cheapest test for it is named.
5. **Choose one scope mode.**
   - expand: the task names a proxy, or a small addition removes much more of the pain. List each addition on its own line; the person adds it, you do not.
   - hold: the task is right as asked.
   - reduce: the pain is real, but a smaller cut removes most of it. Name what the cut keeps and what it defers.
   Done when one mode is chosen with the evidence for it.
6. **Give the verdict.** GO: the premises hold; plan the task (with the additions the person accepts). REDUCE: plan the smaller cut. STOP: a premise is false, or the code already solves it; name the evidence. Take a position: no "it depends", no "consider". Name the one result that would change the verdict. Done when the verdict and the result that would change it are written.

## Stop

Stop at the verdict. Do not write the plan: that is the `steps` job. STOP is advice with evidence; the person decides.

## Report

The output format of your role, when the input gives one, wins. Otherwise:

```
## Premises
1. <premise> - <evidence> (rung <n> | none | assumption)
## Weakest premise
<premise> - <the observation> - <result, or the cheapest test>
## Scope
<expand | hold | reduce>: <why>. <additions, or keeps / defers>
## Verdict
<GO | REDUCE | STOP>: <one line>. Would change if: <result>.
Skipped: none
```

End with the `Skipped:` list: each step you did not do, with the reason, or `Skipped: none`.
