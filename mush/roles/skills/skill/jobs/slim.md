---
when: a skill has grown, a blind test shows that it gives no gain, or a rule in it keeps being missed
input: the skill folder, the steps and roles that use it, the skill check result, saved runs that used it, the blind test result when given
returns: the proposed cuts, moves and edits, each with its level and reason; the size per level before and after; the eval tasks and the blind test plan or result
---

## Goal

Make a skill smaller and better at the same time. Each line in a skill costs tokens in every call that loads it, and a line that changes no decision only dilutes the lines that do. A cut ships only when a blind test shows that the output did not get worse, because a smaller skill that loses quality is not a gain.

## Steps

1. **Measure the levels.** Count the lines of the description, `SKILL.md`, each job and each reference. List what depends on the text: the steps and roles that name the skill or a job, the tests that assert it, the other skills that link it. Done when each level has its size and each consumer is named.
2. **Classify each line.** Read each line of `SKILL.md` and of each job. Give it one class: restates what the code, the types or the model already know; a rule that code can check (a format, a count, a name, a size); a judgement call; a story (an incident, a motivation). Done when each line has one class.
3. **Ask what each line changes.** For each judgement-call line, name the decision an agent makes differently because of it. A line with no such decision is a cut. A list of cases becomes the idea behind them; a list of "do not" lines becomes one positive test. Done when each kept line names the decision it changes.
4. **Fix it below the skill first.** Move each rule that code can check to its check: the script part of the skill check, the type contract, a test or the error text of the tool. Propose the check, and delete the prose only when the check exists and fails on a real violation. Done when each checkable rule has a check or a Backlog entry.
5. **Put each fact on its level.** Use the lowest level that still reaches the agent before it needs the fact: the description holds one trigger per job; `SKILL.md` holds what every job needs; a job holds what its task needs; `references/` holds what some cases need, behind a line that says when to read it. Move a story to the commit message. Keep the safety lines for writes, data that leaves the machine and paid calls inline. Done when each moved fact has its new level.
6. **Edit, do not append.** When a change adds meaning, change the line that already covers the idea. Add a new line only with evidence: a failure in a saved run or a step that needs it. Done when no idea lives in two places and each added line has its evidence.
7. **Write the eval tasks before the cut.** Pick 3 to 5 saved steps that used the skill, one per job that changes, and one task per "do not" rule that the cut touches. Fix them before you write the cut. Done when the tasks are listed with their run and step ids.
8. **Plan the blind test.** Give the command `mush skills compare <skill> --runs <run>/<step>,...` for the tasks. The cut ships only when no task that passed before fails after. When you cannot run it, write "blind test: not run" and propose only the moves to checks, not the cuts. Done when the plan or the result is in the report.

## Stop

Stop when each line is kept, cut, moved or edited. Do not save the skill: the person decides on each change. When the skill is already lean (each line changes a decision and sits on its level), say so and give its size.

## Report

```
## Size
<level>: <before> -> <after> lines
## Changes
- <file>:<line> · <cut | move to <level> | move to check <name> | edit>: <reason or the decision it changes>
## Eval tasks
- <run>/<step>: <what it tests>
## Blind test
<the command, or the result: tasks passed before and after>
## Backlog
- <check to build>: <what it replaces>
```

End with the `Skipped:` list: each step you did not do, with the reason, or `Skipped: none`.
