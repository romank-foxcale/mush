---
when: a plan or a spec is too big for one run and must be split into tickets
input: the plan or the spec, the code it touches, notes
returns: tickets in dependency order, each with what it delivers, acceptance criteria and Blocked by; the ready frontier; the open questions as tickets
---

## Goal

Split work that is too big for one run into tickets that fresh agents can build one at a time. A ticket that is a thin path through every layer can be checked alone; a ticket that is one layer cannot be checked until the last one lands.

## Steps

1. **Read the plan and the code.** Read the plan or the spec in full, and the code it touches. Look for a prefactor: a change that makes the rest easy ("make the change easy, then make the easy change"). Done when each prefactor is named, or you wrote "none".
2. **Cut tracer-bullet slices.** A tracer bullet is a narrow but complete path through every layer the work needs: data, logic, interface and tests. Each slice delivers one behaviour that a check can prove alone, and fits one fresh run: one agent, one context. Prefactor tickets come first. Do not cut by layer (all the schema, then all the logic). Done when each ticket delivers a behaviour that a check can prove alone.
3. **Sequence a wide change.** A wide change is one mechanical change (a rename, a new type for a shared symbol) that breaks many callers at once, so no slice can stay green. Split it in three: expand (add the new form beside the old one), migrate (move the callers in batches, per package or folder, each batch one ticket), contract (delete the old form when no caller is left). Done when no ticket leaves the build red, or you wrote "no wide change".
4. **Mark the fog.** A part that you cannot state exactly yet becomes a question ticket: a research ticket, a spike, or a decision for the person. It blocks the tickets that depend on its answer. Do not guess its content as a task. Done when each unknown is a question ticket, and no task ticket depends on a guess.
5. **Draw the edges.** Each ticket says "Blocked by": only the tickets that must finish before it can start, or "none". A migrate batch is blocked by expand; contract is blocked by every batch. Check that the edges have no cycle. The ready frontier is every ticket with no open blocker: a flow runs those next. Done when the edges have no cycle and the frontier is listed.
6. **Check the size.** Split a ticket that does not fit one run. Merge two tickets that cannot be checked apart. When the person is available, ask once about the size and the edges, with your recommendation. Done when each ticket fits one run and has its own check.

Describe each ticket by behaviour, not by file and line: a ticket can wait for weeks. The run that builds it makes its own plan (`steps`).

## Stop

Stop when every ticket has its edges and its check. Do not build a ticket. Do not open issues unless the task says so.

## Report

The output format of your role, when the input gives one, wins. Otherwise:

```
## Tickets
01 <title> [task | prefactor | expand | migrate | contract | question]
   Delivers: <the behaviour, from the user's view>
   Accept: <check> ; <check>
   Blocked by: none | 0n, 0m
## Ready now
- 01, 03
## Questions (fog)
- 0n: <the question> -> unblocks 0m
Skipped: none
```

End with the `Skipped:` list: each step you did not do, with the reason, or `Skipped: none`.
