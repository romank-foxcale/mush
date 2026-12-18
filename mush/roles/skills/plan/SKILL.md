---
name: plan
description: Use when a task leaves decisions open and the person can answer them (interview), when a change needs steps another agent can build (steps), when a written plan must be checked before it is built (critique), or when the risks of a planned change must be found before it is planned or built (risks). Skip when the code is already written: use review.
---

# Plan

A plan is for another agent. That agent did not see the interview, the code you read or your reasons. So the plan states every decision and every fact it depends on.

## Rules for every job

- **Read before you ask or claim.** A fact is in the code, the notes, the risk register or the earlier answers. Read it. Do not ask the person for it, and do not guess it.
- **Evidence.** Only code and notes you opened in this run are evidence. Cite code as `path:line`, a note by its path, an outside fact by its URL. A claim you cannot check is an assumption: label it, and give the cheapest way to confirm or rule it out.
- **Report only what changes the result.** A problem or a risk counts only when the build would be wrong, break, lose data, leak, or break a rule in the notes or a lesson in the napkin without a change. Do not report style, naming, wording, "consider", or a design that is only different, not better for this task. "Nothing to change" is a normal, valid result: an invented problem costs more than a missed detail.
- **Be concrete.** "May be slower" is not a finding. "A batch of 32 takes 4x longer on CPU, so the 30 s timeout in `path:line` fires" is.
- **Reuse first.** Before a plan adds a function, search for one that already does the job. Search by behaviour, not only by the name you expect (`lean-code`).
- **The person decides.** A plan asks no approval: the flow asks for it after the plan. A risk assessment gives no advice to drop the change.

## Jobs

- interview: use when the task leaves decisions open and the person can answer questions. Returns one round of questions with your recommended answers, or the plan when nothing is open.
- steps: use when the decisions are settled or nobody can answer, and a writer needs numbered steps. Returns the plan: decisions, steps, reuse, checks, risks, assumptions.
- critique: use when a plan is written and nothing is built yet. Returns the problems that would make the build wrong, each with `path:line`, or none.
- risks: use when a migration, an upgrade, a replacement or another change is planned and its risks are not known. Returns a ranked risk table with scores, evidence, mitigations, checks and spikes.

Adapted from grilling by Matt Pocock (mattpocock/skills), MIT License; see LICENSE-grilling.
