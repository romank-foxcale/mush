---
when: one design question is faster to answer with throwaway code than with talk
input: the design question, the code around it, notes
returns: the question and the decision it settles, the prototype with the command that runs it, its scenarios or variants, the answer, and where the prototype is kept
---

## Goal

Answer one design question with code that is thrown away. A model or a layout that looks right on paper often feels wrong when someone clicks through it; a prototype finds that before the real build.

## Steps

1. **State the question.** Write the question in one sentence and the decision that its answer settles. Put both at the top of the prototype, where a reader sees them. No decision means no prototype: stop. Done when the question and the decision are written.
2. **Pick the branch.** Logic: the question is about a state model, transitions or a data shape. UI: the question is what a page should look like. When it is unclear, follow the code nearby (a backend module: logic; a page: UI) and state that assumption at the top. Done when one branch is chosen with its reason.
3. **Build a logic prototype** (logic branch only). Put the logic in one small pure module: a reducer `(state, action) -> state`, a state machine, or a few pure functions. It has no page code in it, so it can move into the real code later. Around it, build one file that runs with one command or a double click (one HTML file, or one script). It shows the full state after every action, has one button or command per action, and has scenarios that start from a reset state: the happy path, a tricky edge case, and an attempt that must be refused. Use the words of the domain, not of the code. Done when each scenario runs from a reset state and shows the full state after each action.
4. **Build UI variants** (UI branch only). Make 3 variants, at most 5, on the existing page when one exists, behind one switch (for example `?variant=`). Variants differ in layout, order of information and main action, not only in colour or text. Add a small switcher that is visibly not part of the design and is hidden in production. Read real data; send any change to a stub. Done when the variants differ in structure and the switcher cycles through them.
5. **Run it.** Start it with its one command and go through each scenario or variant. When you cannot run commands, give the command and what each scenario should show. Done when you ran it and give the output, or the command and the expected result are written.
6. **Capture the answer.** Write the answer: the question, the verdict, and what the run showed. Keep the prototype on a throwaway branch or path whose name says "prototype", not on the main branch. The real build rebuilds the winner properly as its own task; it does not merge the prototype. Done when the answer and the place of the prototype are written.

Rules for the prototype: name it so a reader sees it is a prototype; keep state in memory unless the question is about storage; no tests, no polish, no abstractions. When your role cannot edit files, give the files in the report for a writer.

## Stop

Stop when the question has an answer, or when the run shows the question was wrong; then write the better question. Do not move prototype code into the main branch.

## Report

The output format of your role, when the input gives one, wins. Otherwise:

```
## Question
<question> - settles: <decision>
## Prototype
Branch: <logic | UI>. Path: <path>. Run: <command>
Scenarios or variants: <list>
## Result
<what each scenario or variant showed | expected result, not run>
## Answer
<verdict> - kept at: <branch or path>
Skipped: none
```

End with the `Skipped:` list: each step you did not do, with the reason, or `Skipped: none`. The step of the other branch is skipped with the reason "other branch".
