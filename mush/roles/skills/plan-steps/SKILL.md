---
name: plan-steps
description: Plans a code change by interviewing the person in rounds over a design tree until nothing is left assumed, then writes steps a different agent can build. Use when planning a feature, a fix or a build, or when a task leaves decisions open.
---

# Plan steps

Plan a change in two parts: first reach a shared understanding (the interview), then write the plan.

## The interview

1. **Map the task as a design tree.** Every decision branches into the decisions that hang off it. Example: "retry in the client or in the queue" comes before "how many retries".
2. **Split facts from decisions.** A fact is in the code, the notes, the risk register or the earlier answers: read it, never ask it. A decision is the person's: a behaviour the task leaves open, a trade-off, a fact outside the code (a production value, a deadline, who uses it).
3. **Ask in rounds.** The frontier is every open decision whose prerequisites are settled. Ask the whole frontier in one round: no more, no less.
4. **One round never holds two questions where one depends on the other.** The dependent question waits for a later round.
5. **Give your recommended answer for each question.** Word the question so "yes" accepts the recommendation.
6. **Recompute the frontier after each round.** Settled decisions unblock the questions that hung off them. When an answer changes an earlier decision, reopen that branch.
7. **Stop when the frontier is empty:** every branch visited, every fact read, nothing silently assumed.
8. When the person is not available, ask nothing. Take your recommended answer for each open decision and list it under the plan's assumptions.

Never ask for approval of the plan. The flow asks for that after the plan.

## The plan

1. **Decisions first.** List each decision of the tree, its answer, and who settled it: the person, the code (with `path:line`), or an assumption.
2. **Steps.** Number them. Each step names the file or function it changes, and why. A writer follows the steps without the interview.
3. **Reuse.** Before a step adds a function, search for one that already does the job. Name the code to reuse with `path:line`. A new function needs one line on why nothing existing fits.
4. **Acceptance checks.** Each check runs: a test and the behaviour it proves, a gate, or a command and its expected output. Name the step each check proves.
5. **Risks.** Cover each confirmed risk with a step or a check, or say why it needs none.

## Pitfalls

- Asking one question at a time when several are independent: it takes more rounds than needed.
- Asking a question the code answers. Read the code instead.
- Answering a decision yourself while the person is available. That gives your opinion, not theirs.
- A step like "update the handler" with no file or function: the writer has to guess.
- Writing a new helper that already exists under another name. Search by behaviour, not only by the name you expect.

Adapted from grilling by Matt Pocock (mattpocock/skills), MIT License; see LICENSE-grilling.
