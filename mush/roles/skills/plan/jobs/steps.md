---
when: the decisions are settled, or nobody can answer, and a writer needs numbered steps
input: task, notes, risk register, the answers of the interview (if any)
returns: the plan: decisions, steps, reuse, acceptance checks, risks and assumptions
---

## Goal

Write steps that a different agent can build without the interview and without guessing. The writer sees only the plan.

## Steps

1. **Settle the open decisions.** Use the answers of the interview. When nobody answers questions at this step, take your recommended answer for each open decision. Done when each decision has an answer and a source: the person, the code (with `path:line`) or an assumption.
2. **Write the decisions first.** List each decision, its answer and who settled it. Done when every assumption is in the list and labelled as one.
3. **Write numbered steps.** Each step names the file or the function it changes, and why. A step such as "update the handler" with no file or function makes the writer guess. Done when each step names a file or a function.
4. **Name the reuse.** Before a step adds a function, search for one that already does the job, by behaviour and not only by name. Name the code to reuse with `path:line`. A new function gets one line on why nothing that exists fits. Done when each new function has either a reuse reference or that line.
5. **Write the acceptance checks.** Each check runs: a test and the behaviour it proves, a gate, or a command and its expected output. Name the step that each check proves. Done when every step is proved by at least one check, or has one line on why it needs none.
6. **Cover the risks.** Cover each confirmed risk from the risk register with a step or a check, or say why it needs none. Done when every confirmed risk has an answer.

## Stop

Stop when every step names its file and every risk is covered. When the task needs no change, say so in one line with the evidence, and write no steps.

## Report

The output format of your role, when the input gives one, wins. Otherwise:

```
## Decisions
- <decision>: <answer> (person | path:line | assumption)
## Steps
1. <file or function>: <change>, because <reason>.
## Reuse
- <existing code> path:line, for step <n>
## Acceptance checks
- <check> -> <expected result> (proves step <n>)
## Risks
- <risk>: covered by step <n> | check <x> | none needed because <reason>
## Assumptions
- <assumption>
Skipped: none
```

End with the `Skipped:` list: each step you did not do, with the reason, or `Skipped: none`.
