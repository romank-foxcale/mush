---
when: a term is ambiguous, or a decision that is hard to reverse must be recorded
input: the term or the decision, the task or the conversation, the code, notes, the glossary file (if any)
returns: glossary entries, decision notes for the person to confirm, and the conflicts between words, code and notes
---

## Goal

Keep one word for one idea, and record the few decisions that a later reader would otherwise undo. Two words for one idea make agents build two things. A decision with no recorded reason gets "fixed" by the next agent.

## Steps

1. **Find the existing words.** Read the glossary file of the repo (often `GLOSSARY` in the root, or the file the notes name), the decision notes, and the names in the code for each term in question. Done when each term is checked in all three places.
2. **Challenge the terms.** When the task uses a term that conflicts with the glossary, name the conflict: "the glossary says X, the task means Y: which one?". When a term is vague or has two meanings, propose one exact term. When the task says how something works, check the code; name a difference: "the code cancels a whole order, but the task allows a part: which one is right?". Done when each term has a conflict named, or "none".
3. **Test the borders with cases.** Invent 2-3 concrete cases that sit on the border between two terms (for example: an order with one item returned). When the person is available, ask about them in one round, each with your recommended answer. When nobody can answer, answer from the code and label it as an assumption. Done when each border has a case and an answer.
4. **Write the glossary entries.** Use this shape: the **term** in bold; one or two sentences on what it is, not what it does; then `_Avoid_:` and the other words for it. Bold another glossary term inside a definition. Add only terms of this project, not general programming words, and no implementation details. When your role can edit and the repo has a glossary file, write the entry now; otherwise give it in the report. Done when each settled term has an entry.
5. **Test the decision bar.** Record a decision only when all three hold: it is hard to reverse, it surprises a reader with no context, and it came from a real trade-off between options. For each decision that passes, draft one note: the choice, the reason, and the option that was rejected. When it replaces an earlier decision, the new note names the old one and why it was dropped. The person confirms it with `mush note "<text>"`; do not write a decision note yourself. Done when each candidate decision passes all three tests and has a draft, or is dropped with the test it failed.

## Stop

Stop when each term has an entry and each candidate decision has a draft or a reason to drop it. Do not rename code: a rename is a task for a writer.

## Report

The output format of your role, when the input gives one, wins. Otherwise:

```
## Conflicts
- <term>: <glossary | code | task> says <X>, <other> says <Y>. Settled: <answer> (person | path:line | assumption)
## Glossary
**<Term>**: <what it is>.
_Avoid_: <other words>
## Decisions
- mush note "<choice>, because <reason>; rejected <option>" (replaces: <old note> | none)
- dropped: <decision>: fails <hard to reverse | surprising | trade-off>
Skipped: none
```

End with the `Skipped:` list: each step you did not do, with the reason, or `Skipped: none`.
