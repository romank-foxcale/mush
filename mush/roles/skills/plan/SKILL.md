---
name: plan
description: Use when a task may be the wrong problem or the wrong size (premise), when a vague request must become a spec an agent can build later (spec), when a task leaves decisions open and the person can answer them (interview), when a change needs steps another agent can build (steps), when a written plan must be checked before it is built (critique), when the risks of a planned change must be found before it is built (risks), or when a plan or spec is too big for one run (tickets). Skip when the code is already written: use review. Skip when the question is which design shape to build: use design.
---

# Plan

A plan is for another agent. That agent did not see the interview, the code you read or your reasons. So the plan states every decision and every fact it depends on.

## Rules for every job

- **Read before you ask or claim.** A fact is in the code, the notes, the risk register or the earlier answers. Read it. Do not ask the person for it, and do not guess it.
- **Evidence.** Only code and notes you opened in this run are evidence. Cite code as `path:line`, a note by its path, an outside fact by its URL. A claim you cannot check is an assumption: label it, and give the cheapest way to confirm or rule it out.
- **Report only what changes the result.** A problem or a risk counts only when the build would be wrong, break, lose data, leak, or break a rule in the notes or a lesson in the napkin without a change. Do not report style, naming, wording, "consider", or a design that is only different, not better for this task. "Nothing to change" is a normal, valid result: an invented problem costs more than a missed detail.
- **Be concrete.** "May be slower" is not a finding. "A batch of 32 takes 4x longer on CPU, so the 30 s timeout in `path:line` fires" is. Use numbers: "several files" is not a count.
- **Reuse first.** Before a plan adds a function, search for one that already does the job. Search by behaviour, not only by the name you expect (`lean-code`).
- **One round of questions.** When the person is available, ask all the questions that are ready in one round, each with your recommended answer. When nobody can answer, take your recommendation and label it as an assumption.
- **The person decides.** A plan asks no approval: the flow asks for it after the plan. Only `premise` advises to cut or stop a task, and only with evidence.

## Jobs

- premise: use when a task may be the wrong problem or the wrong size, before anyone plans it. Returns the premises with their evidence, a scope mode, and GO, REDUCE or STOP.
- spec: use when a vague request must become a spec or an issue that an agent can build later. Returns the spec with stories, decisions, test seams, acceptance criteria, out of scope and an executability score.
- interview: use when the task leaves decisions open and the person can answer questions. Returns one round of questions with your recommended answers, or the plan when nothing is open.
- steps: use when the decisions are settled or nobody can answer, and a writer needs numbered steps. Returns the plan: decisions, size, steps, reuse, failure paths, checks, risks, assumptions.
- critique: use when a plan is written and nothing is built yet. Returns the problems that would make the build wrong, each with a quote, `path:line`, a class and a confidence, or none.
- risks: use when a migration, an upgrade, a replacement or another change is planned and its risks are not known. Returns a ranked risk table with scores, evidence, handlers, mitigations, checks and spikes.
- tickets: use when a plan or a spec is too big for one run. Returns tickets with Blocked-by edges, the ready frontier and the open questions as tickets.

Adapted from grilling by Matt Pocock (mattpocock/skills), MIT License; see LICENSE-grilling.

Methods adapted from garrytan/gstack (plan-eng-review, plan-ceo-review, office-hours, spec, autoplan), MIT License.

Methods adapted from cursor/plugins pstack (architect, principle-attack-the-premise, sharpen), MIT License.

Methods adapted from mattpocock/skills (to-spec, to-tickets, wayfinder, triage), MIT License.
