---
when: the task leaves decisions open and the person can answer questions
input: task, notes, risk register, the answers so far
returns: one round of questions, each with a recommended answer; or the plan (plan#steps) when nothing is open
---

## Goal

Reach a shared understanding with the person before anyone writes code. A wrong guess at a decision costs a whole build, and a question costs one round.

## Steps

1. **Map the task as a design tree.** Each decision branches into the decisions that depend on it. Example: "retry in the client or in the queue" comes before "how many retries". Done when every open decision is a node, and each node names the decisions it depends on.
2. **Split facts from decisions.** A fact is in the code, the notes, the risk register or the earlier answers: read it. A decision belongs to the person: a behaviour the task leaves open, a trade-off, or a fact outside the code (a production value, a deadline, who uses it). Done when no question in your list has an answer in the code or in the answers so far.
3. **Find the frontier.** The frontier is every open decision whose prerequisites are settled. Done when each decision on the frontier has all its prerequisites settled, and no two questions in it depend on each other.
4. **Ask the whole frontier in one round.** Ask no more and no fewer questions than the frontier holds. Give your recommended answer with each question. Word each question so that "yes" accepts the recommendation. Done when each question has one recommended answer.
5. **After each round, compute the frontier again.** A settled decision unblocks the questions that depend on it. When an answer changes an earlier decision, open that branch again. When an answer settles what a term means and the repo has a glossary file, give the entry in the shape of `design#domain`, so the next session uses the same word. Done when every answer is placed in the tree.

## Stop

- Stop when the frontier is empty: every branch is visited, every fact is read, and nothing is assumed without a label. Then write the plan with the `steps` job.
- When the person is not available, ask nothing. Take your recommended answer for each open decision, list it as an assumption, and write the plan.
- Do not answer a decision yourself while the person is available: that gives your opinion, not theirs.
- Do not ask for approval of the plan.

## Report

The output format of your role, when the input gives one, wins. Otherwise:

```
## Questions
1. <question>? Recommended: <answer>. (Depends on: <settled decision>, or nothing.)
...
Skipped: none
```

When nothing is open, give the plan in the shape of the `steps` job instead. End with the `Skipped:` list: each step you did not do, with the reason, or `Skipped: none`.
