---
when: a run or a session had friction or a repeated mistake, and the environment should change so that it does not come back
input: the session text or the run trail, the gate and review results, the existing notes, rules and skills, the repository's check commands
returns: proposals sorted into Accepted, Rejected and Backlog; each accepted one with its mistake class, evidence, fix level and the reason a higher level does not work
---

## Goal

Change the environment, not the prose. A mistake that an agent repeats comes back in the next session unless something stops it: a structure that makes it impossible, a check that fails on it, or, last, a note for a judgement call. Each proposal names the highest level that works, because a note is the level that nothing enforces.

## Steps

1. **Collect the friction.** Read the whole session or trail. List the corrections the person gave, the commands and quirks the agent had to discover, the context the person supplied that the agent could have fetched, the checks that were skipped or not run on the real result, the gate and review failures, and the skill or job that should have been used. Done when each item has its place in the trail (turn, step or run id).
2. **Group into mistake classes.** Join items that are the same kind of mistake. A class counts when it occurs at least twice, in this trail or in the napkin and the notes. A single item that cost a lot goes to the list as a one-off, with the reason. Done when each class has at least two items, or the one-off reason.
3. **Pick the category.** For each class, name where the environment failed: navigation (the agent could not find the file), an automated check (a lint, a type or a test could have caught it), a review rule (the reviewer missed it), steering text (a long or dead instruction), tool economy (an expensive call), or information access (a log or a service the agent could not read). Done when each class has one category.
4. **Pick the highest fix level.** Try in this order and stop at the first that works: (1) architecture: one owner per piece of state, one supported way per task, the wrong import fails; (2) a type, a lint or a CI check whose error names the fix; (3) a behaviour test; (4) a note or a rule, only for a judgement call. First read the repository's own check commands and CI: a check that exists but is not wired or is broken is the finding. Done when each class has a level and one sentence on why each higher level does not work.
5. **Prove each new check.** For a check or a test, name the real past mistake it would have caught (the commit, the diff or the trail step) and state how it fails on it. When you can run it, run it on that mistake; when you cannot, state the expected failure from the code. Done when each proposed check has its proof or its expected failure.
6. **Filter for durability.** Keep a proposal only when it holds in six months, changes what a future agent does, and is not already said by a note, a rule or a skill. Read those first. A skill that should have been picked gets a change to its `when` line, not a new rule. Done when each proposal passed the filter or moved to Rejected with the reason.
7. **Sort for the person.** Put each proposal in Accepted (the change, its level, its target file), Rejected (the reason) or Backlog (a check that needs work you cannot do now). For an accepted note, give its kind, its area and its summary. Done when each class is in exactly one list.

## Stop

Stop when each class is sorted. Do not edit any file: the person approves each change. When the trail has no repeated mistake and no costly one-off, say "No change needed" and give the one fact that would change that.

## Report

```
## Accepted
- <class> (<n> times: <trail refs>): <the change>. Level: <architecture | check | test | note>. Higher level: <why not>. Proof: <the past mistake it fails on>. Target: <path>
## Rejected
- <proposal>: <reason>
## Backlog
- <check to build>: <what it needs>
```

End with the `Skipped:` list: each step you did not do, with the reason, or `Skipped: none`.
