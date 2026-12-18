---
when: a new module, a boundary or a contested design has more than one valid shape and one must be picked
input: the task or the design question, the code it touches, notes; in a council, the shapes of the proposers
returns: the frame, the rubric, two or more shapes scored on it, and a pick, a hybrid with named grafts, or a reframe
---

## Goal

Pick the shape of a module from real alternatives, not from the first idea. The first shape is usually the one that came to mind first, not the best one. A shape picked now costs a sketch; a shape changed later costs every caller.

## Steps

1. **Frame the problem.** Write the constraints that any shape must meet. List the callers that will use it (`path:line`) and the dependencies it needs. Give each dependency its category, because the category decides the test plan:
   - in-process: pure code and memory; test it directly;
   - local stand-in: a dependency with a local fake (an in-memory file system, SQLite for a database); test with the fake;
   - remote but owned: your own service over the network; a port with a real and an in-memory adapter;
   - external: a service you do not control; an injected port and a mock.
   Done when the constraints, the callers and the dependency categories are written with evidence.
2. **Write the rubric first.** Write 3-6 criteria that a shape can pass or fail on this task, for example "the common caller needs one call" or "the retry state has one owner". Write it before any shape. When other agents make the shapes, they get the task and the frame, not the rubric, so that they design for the task and not for the score. Done when 3-6 criteria are written and none names a shape.
3. **Make the shapes.** Make at least two shapes that are structurally different: another owner for the state, another split of the work, or another place for the seam. A small fix inside the first shape is not a second shape. Give each shape one constraint: (a) at most 1-3 entry points; (b) support many uses; (c) make the most common call trivial; (d) ports and adapters at each seam. In a council, give each proposer one of these constraints. For each shape write, in at most 15 lines: the interface (signatures, invariants, order rules, errors), one usage example from the main caller, what it hides, its adapters and test plan, and its trade-off. Do not write bodies. Done when each shape has these five parts.
4. **Screen the shapes.** Apply the deletion test to each new module. Look for these flags: a shallow module, one decision in two modules, modules split by the order of work and not by what they own, a pass-through function, two writers of one state, two ways to do one task, internals that outside code can import, and a list kept by hand in two places. Done when each flag found names the symbol, or each shape is marked clear.
5. **Score each criterion.** Score each shape on each criterion with one line of reason. Do not give one overall feeling. When a judge in the flow scores too (`judge#proposals`), compare: agreement confirms the pick; disagreement means the rubric was unclear or one side is biased, so read both reasons again. Done when the table has a score and a reason in each cell.
6. **Decide.** When the shapes agree, say so and pick that shape. When one shape wins, take it as the base: the one a maintainer can extend most easily without breaking an invariant. Then take 1-2 ideas from each other shape and rewrite them into the base, so the result is one design and not a paste. When the shapes differ widely and none wins, the frame was wrong: find the missing constraint and frame again; do not average the shapes. Done when the decision is a pick, a hybrid with each graft and its source, or a reframe with the missing constraint.

## Stop

Stop at the decision. Reframe once; when the shapes still differ widely, stop and give the person the two strongest shapes and the constraint that splits them. Do not write the build steps: that is `plan#steps`.

## Report

The output format of your role, when the input gives one, wins. Otherwise:

```
## Frame
Constraints: ... Callers: path:line ... Dependencies: <name> (<category>)
## Rubric
1. <criterion>
## Shapes
A (<constraint>): interface / usage / hides / adapters and tests / trade-off
B (<constraint>): ...
## Scores
Criterion | A | B | ...
## Flags
- <shape>: <flag> at <symbol>, fix: <change> | none
## Decision
<pick A | hybrid: base A + <idea> from B | reframe: <missing constraint>>, because <reason>.
Skipped: none
```

End with the `Skipped:` list: each step you did not do, with the reason, or `Skipped: none`.
