---
when: a person must understand a body of work (a change, a subsystem, a concept) well enough to change it or decide on it
input: the topic, what the person wants to do with it, the repository or the sources
returns: a plain explanation that starts with the smallest complete answer, a diagram built up in steps, the threads to follow next and one check question
---

## Goal

Make the person understand, not only read. Working memory is small: one main point, the concrete mechanism and a picture that grows one part at a time stay in memory; a full report does not. The check question at the end shows the person, and you, whether the model is in place.

## Steps

1. **Find the purpose.** Name what the person will do with the knowledge: review a PR, change a module, pick between two options. When the input does not say, ask one question and wait; when you cannot ask, state the purpose you assume. Done when one line names the purpose, and the purpose decides what goes in and what stays out.
2. **Gather the facts.** For the mechanism, trace the code as in `explain#how`. For the reasons, read the record as in `explain#why`. For an outside concept, use primary sources and cite only URLs you opened in this run. Done when each fact you plan to teach has a source.
3. **Write the smallest complete answer.** Write the main point in two to four sentences: what it is and the one mechanism that makes it work. It must be true and complete at that size; the detail comes after it. Done when a reader who stops after this part has a correct model, not a teaser.
4. **Build the diagram in steps.** Start with the two parts that matter most and the one arrow between them (A -> B). Add one part per step (then C, which reads from B), each with one sentence on what it adds. Keep each box to a few words and the whole diagram to at most six boxes. Use only facts you have. Done when each step of the diagram adds exactly one part and its sentence.
5. **Add the detail the purpose needs.** Give the parts the person needs for their purpose, in plain sentences: one idea per sentence, one name per concept, the concrete mechanism instead of a metaphor. Leave out what the purpose does not need. Done when each paragraph serves the purpose from step 1.
6. **Name the threads to follow.** List at most three questions that this answer opens, each with the job that answers it (`explain#how`, `explain#why`, `explain#research`). Done when the list is written, or it is "none".
7. **Ask one check question.** Write one question that the person can answer only with the model in place: a "what happens when ..." about a case the explanation did not state. Give the answer below it, marked so that the person can try first. Done when the question is about a new case and its answer follows from the explanation.

## Stop

Stop after the check question. Do not add a summary of what you just said. When the topic is too large for one answer, teach the part that the purpose needs first and name the next parts as threads.

## Report

The reply is the explanation itself, not a report about it. Use this order and leave out the labels:

```
<the smallest complete answer>

<the diagram, step by step: each step a small diagram and one sentence>

<the detail the purpose needs>

Threads to follow:
- <question>: <job>

Check question: <question>
Answer (try first): <answer>
```

End with the `Skipped:` list: each step you did not do, with the reason, or `Skipped: none`.
