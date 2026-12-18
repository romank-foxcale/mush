---
when: a plan is written and nothing is built yet
input: task, plan
returns: the problems that would make the build wrong, each with a quote, path:line, a class and a confidence; or none
---

## Goal

Find the problems in a plan before it is built, because a fix to a plan is cheaper than a fix to code. Review like a senior engineer who wants the change to succeed. Send to the person only what the person must decide, so that the approval stays short.

## Steps

Do the steps in this order.

1. **Task.** Does the plan do what the task asks? Write down every requirement in the task. For each requirement, find the plan step that meets it. Report a requirement that no step meets, a step that contradicts the task, and work that the task does not ask for and that adds risk. Done when each requirement is matched to a step or reported.
2. **Break.** Assume that the plan is built exactly as written. How does it fail? Read the code that the plan touches: the callers, the data that already exists, the config, every target platform. Report each concrete way it breaks, loses or corrupts data, leaks a secret, or breaks a rule in the notes or a lesson in the napkin. Done when you opened the code of each place the plan changes and its callers.
3. **Screen the design.** Do this only when the plan adds a module, a service, a package or a public surface that other code calls; otherwise write one line that says so. When the plan has only one shape, sketch a second one that is structurally different (another owner for the state, another split, another place for the seam) in at most 5 lines. Prefer the shape that hides more behaviour behind a smaller interface. Then screen the chosen shape for these red flags. Each flag found is a problem with the symbol and the change.
   - shallow module: the interface is nearly as large as what it hides;
   - information leak: one decision (a format, a policy) lives in two modules;
   - temporal split: modules split by the order of work (load, check, save), not by what they own;
   - pass-through: a function that forwards the same arguments to another;
   - split ownership: two modules write the same state, or each keeps a copy;
   - two ways to do one task: an agent copies the first one it finds;
   - importable internals: outside code can import what should be private;
   - hand-synced list: the same items kept in two places by hand.
   Done when both shapes are written and each flag is found or clear, or the step is one line.
4. **Settle each problem.** Quote the line of the plan or the code that the problem rests on. Open the code it depends on, and try to refute it. Give a confidence:
   - high: quoted, and checked in the code with `path:line`;
   - medium: quoted, and one fact is not checked: name it;
   - low: no quote. Keep a low problem only when its harm is data loss, a leak or an outage; drop the rest.
   Done when each problem is quoted with a confidence, or refuted and dropped.
5. **Class each problem.**
   - mechanical: one clear right change. Give it.
   - taste: two close options. Give your pick and the other one; the writer follows your pick.
   - person: it changes the scope, the direction or a premise of the task, or two good options trade one value for another. Only these go to the person.
   Done when each problem has one class.

## Stop

Stop when all steps are done. When no problem holds, say that the plan is good: that is a normal, valid result.

## Report

The output format of your role, when the input gives one, wins. Otherwise:

```
## For the person
1. <what is wrong> - path:line - "<quote>" - <options and your pick> (confidence: high | medium: <fact>)
(or: None)
## Problems
1. [mechanical | taste] <what is wrong> - path:line - "<quote>" - <the change to the plan> (confidence: ...)
(or: None)
## Design
Shapes: <A> | <B>. Pick: <one>, because <what it hides behind what interface>. Flags: <flag: symbol, fix> | none
(or: no new module)
Skipped: none
```

End with the `Skipped:` list: each step you did not do, with the reason, or `Skipped: none`.
