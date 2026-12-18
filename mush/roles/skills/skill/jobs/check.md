---
when: you review a skill that is added or changed, before the person saves it
input: the text of SKILL.md and every job file of the skill, the script check result when given
returns: findings, each with the file, the line, the problem and a suggested change; or none
---

## Goal

Find what makes a reader or a model use the skill wrongly. The script check finds the format errors. You find what only a reader can see. You do not edit the skill: the person decides on each change.

## Steps

1. Read the `when` lines and the job lines of `SKILL.md` only. For each job, write one realistic task that should pick it. Done when you can say, for each task, which job a reader picks from the `when` lines alone. Report each task that fits two jobs or none.
2. Look for a word with two meanings: one word used for two things, or two words for one thing. Done when each key term has one meaning across all files.
3. Check each step of each job. Done when each step has a "Done when" check that a reader can make. A step with no check, or with a check that nobody can make ("Done when it is good"), is a finding.
4. Check each job for a stop condition. Done when each job says when to stop and what to return when there is nothing to do.
5. Check each report. Done when each job gives the exact shape of the reply and ends with the `Skipped:` list.
6. Look for a fixed script where a goal would do: a step that dictates how to think, a fixed number of passes, a "double-check" ritual. Done when each such step has a finding with the goal that replaces it.
7. Look for a rule in prose that code could check: a format, a count, a name, a size. Done when each such rule has a finding that names the check (the type contract or the skill check).
8. When the input has the script check result, do not repeat its findings. Done when no finding repeats a script result.

## Stop

Stop when every file is read and every step is done. When the skill has no problem, report none. Do not report style that does not change how a reader uses the skill.

## Report

Write one block per finding:

```
### <file>:<line> · <the problem>
Why: what a reader or a model does wrong because of it.
Change: the suggested text, or what to remove.
```

Write `None` when there is no finding.

End with the `Skipped:` list: each step you did not do, with the reason. Write `Skipped: none` when you did every step.
