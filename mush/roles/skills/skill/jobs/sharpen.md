---
when: the task of a run or the task text of a flow step is vague, too narrow or points at a guessed cause
input: the task text, what the person wants, the repository and the notes when given
returns: the questions a top professional would add, then the task rewritten in the 5-part template (goal, known, constraints, done when, proof), and the choices left for the person
---

## Goal

Make a task deeper, not bigger. A vague task gets a vague result, and a task that dictates the how or names a guessed cause narrows the agent's search to the wrong place. A good task states the goal, what is known, the real limits, a check that can pass or fail and the proof to show, and leaves the how to the agent.

## Steps

1. **Restate the need.** Say in plain words what the person wants and what is wrong now. When the task text holds a theory of the cause, set it aside as a hypothesis. Done when one line states the need without a cause or a method in it.
2. **Ask what a top professional would add.** Answer four questions: what a top professional in this field would do here that the task does not ask for; the rawest material they would start from (the log, the source, the data, not a summary of it); the methods and tools they would use; and what, other than the agent or the person, would show the result is right (a test, a benchmark, a user, a spec). Done when each question has a concrete answer.
3. **Name the expert terms.** Give the 2 to 5 terms that name this problem in its field, each with one plain sentence. The rewrite uses them, because the right term finds the right sources and methods. Done when each term has a meaning, or the list says the task already uses them.
4. **Fill the 5 parts.** Write the goal (what is wrong or wanted), known (the facts, files, logs and links the person has), constraints (the real limits, such as "reproduce first" or "no change to the API"), done when (a check that can pass or fail; "make it better" and a duration are not checks) and proof (what the reply must show: command output, a before and after number, a stored value). Done when each part is filled, or marked as missing with the question that fills it.
5. **Remove the how.** Delete each step-by-step instruction, each list of skills to use and the guessed cause from the goal. Keep a method only when it is a real constraint. Done when the task says what to reach and not how to reach it.
6. **Settle forks by experiment.** For each open choice, decide who settles it. A choice that an experiment or a prototype can settle goes into the task as "try both and recommend from what you observed". A product or preference choice that no experiment settles goes to the person. Done when each fork is in the task or on the list for the person.

## Stop

Stop when the rewritten task is written. Do not start the task. When the task already has all 5 parts and no how, say so and give at most one change.

## Report

```
## What a top professional would add
- Would do: <...>
- Rawest material: <...>
- Methods and tools: <...>
- Outside proof: <...>
## Terms
- <term>: <one sentence>
## Task
Goal: <...>
Known: <...>
Constraints: <...>
Done when: <...>
Proof: <...>
## For the person
- <preference choice>: <the options>
```

End with the `Skipped:` list: each step you did not do, with the reason, or `Skipped: none`.
