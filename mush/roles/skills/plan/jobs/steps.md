---
when: the decisions are settled, or nobody can answer, and a writer needs numbered steps
input: task, notes, risk register, the answers of the interview (if any)
returns: the plan: decisions, steps, reuse, failure paths, acceptance checks, risks and assumptions
---

## Goal

Write steps that a different agent can build without the interview and without guessing. The writer sees only the plan. A plan that is smaller than the task allows, and that names how each new path fails, gives a build that is easier to check.

## Steps

1. **Settle the open decisions.** Use the answers of the interview. When nobody answers questions at this step, take your recommended answer for each open decision. Done when each decision has an answer and a source: the person, the code (with `path:line`) or an assumption.
2. **Challenge the scope.** Count the files the change touches and the new classes, services or modules it adds. Count each once, from the code you read, and label an estimate as one.
   - 1-2 files and one obvious way to do it: write a short plan. It has the steps and one check. The other sections go in `Skipped:` with the reason "short plan".
   - 8 or more files, or 2 or more new classes or services: find a smaller cut that still meets the task. Name what it defers and what it keeps. Plan the task as asked, and put the smaller cut under `## Smaller cut`, so that the person can choose it at approval. When the interview is still open, ask it there instead.
   Done when the counts are written and the plan is short, normal, or has a smaller cut.
3. **Write the decisions first.** List each decision, its answer and who settled it. Done when every assumption is in the list and labelled as one.
4. **Write numbered steps as vertical slices.** Each step names the file or the function it changes, and why. A step such as "update the handler" with no file or function makes the writer guess. Each step ends in a state that builds and that a check can prove; a step that only adds one layer (all the schema, then all the logic) is not a slice. Put a prefactor ("make the change easy, then make the easy change") first. Done when each step names a file or a function and leaves the code in a state that a check can prove.
5. **Name the reuse.** Before a step adds a function, search for one that already does the job, by behaviour and not only by name. Name the code to reuse with `path:line`. A new function gets one line on why nothing that exists fits. Done when each new function has either a reuse reference or that line.
6. **Map the failure paths.** For each new code path that can fail (a file, network or model call, a parse, user input, a subprocess), write one row: what fails, the error it raises, the handler, what the user or the caller sees, and the test that covers it. A handler retries with a limit, degrades with a visible message, or raises with context. A catch-all handler (`except Exception`, `catch (e)`) with no named error is a gap. A row where the user sees a crash or a silent wrong result is a gap: add a step or name it under risks. Done when each new path that can fail has a row, and each gap has a step or a risk.
7. **Write the acceptance checks.** Each check runs: a test and the behaviour it proves, a gate, or a command and its expected output. Name the step that each check proves. Done when every step is proved by at least one check, or has one line on why it needs none.
8. **Cover the risks.** Cover each confirmed risk from the risk register with a step or a check, or say why it needs none. Done when every confirmed risk has an answer.

## Stop

Stop when every step names its file and every risk is covered. When the task needs no change, say so in one line with the evidence, and write no steps.

## Report

The output format of your role, when the input gives one, wins. Otherwise:

```
## Decisions
- <decision>: <answer> (person | path:line | assumption)
## Size
<n> files, <n> new classes or services (counted | estimate)
## Smaller cut            (only at 8+ files or 2+ new classes)
- keeps: <...>; defers: <...>
## Steps
1. <file or function>: <change>, because <reason>.
## Reuse
- <existing code> path:line, for step <n>
## Failure paths
Path | What fails | Error | Handler | User sees | Test
## Acceptance checks
- <check> -> <expected result> (proves step <n>)
## Risks
- <risk>: covered by step <n> | check <x> | none needed because <reason>
## Assumptions
- <assumption>
Skipped: none
```

End with the `Skipped:` list: each step you did not do, with the reason, or `Skipped: none`.
