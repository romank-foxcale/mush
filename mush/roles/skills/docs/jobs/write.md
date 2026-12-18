---
when: a module, feature or project has no docs, or a coverage map shows a critical gap
input: the target (module, feature, project or list of gaps), its code and tests, the existing docs
returns: the new pages or sections, each with its mode, and the examples run
---

## Goal

Write docs that let a reader use or change the target without reading its code. Read the whole target first: docs written after reading half a feature describe half a feature.

## Steps

1. Name the target and its readers: a user of the tool, a caller of the API, or a contributor. Find the docs layout and tool of the repo. Done when the target, the readers and the place for the files are named. Make a new docs folder only when the repo has none.
2. Read the whole surface: the entry points, each public item of the target from end to end (not only the signatures), its tests (they show the intended behaviour and the edge cases), its callers, its dependencies, the comments that give a why, and the existing docs. Done when you can fill the concept map:

   ```
   Target:       <name>
   Purpose:      <one sentence: the problem it solves>
   Concepts:     <3-5 ideas a reader must hold>
   Surface:      <commands, functions, options, endpoints>
   Uses / used by: <modules>
   Edge cases:   <from the tests and the code>
   Decisions:    <each "why" that is not obvious>
   ```

3. Plan the pages by mode. A feature that users touch: how-to and reference, and a tutorial when it is the way into the tool. A flag, a config option or an endpoint: reference and how-to. An internal module: reference and explanation. A design choice: explanation. A workflow of many steps: tutorial or how-to. Give each fact one home. With more than 5 new pages, ask the person first. Done when each page has a mode, a title and the facts it owns.
4. Order the concepts. In a tutorial or an explanation, a concept appears only after the section that teaches it, or the mention links to its home. Done when no page uses a concept before its home without a link.
5. Write the pages, reference first, because it fixes the words the other pages use:
   - reference: each public item with its types, defaults, limits and errors, taken from the code;
   - explanation: the problem first, then the approach, the trade-offs by name, and the options that were rejected (from the history);
   - how-to: the title "How to ...", the prerequisites, numbered steps with exact commands, how to verify the result, and the failures with their fixes when the task can fail;
   - tutorial: from a clean state to a working result, with each command shown.
   Done when each planned page is written in its mode, and each fact whose home is elsewhere is a link.
6. Run each example and command from a clean state. Done when each one runs with the output that the page shows, or is marked untested with the reason.
7. Link the pages. Link each new page from the README, the docs index or the agent instructions file. Link each mention of a public item to its reference home. Done when each new page is reachable and each link resolves.

## Stop

When the target already has docs that cover it, do not write new ones: report that `docs#update` is the job. Do not document internal items as public API.

## Report

```
Pages:
- <path> (<mode>): <what it covers>
Concepts: <concept>: <its home>   (one line each)
Examples: <n> run, <n> untested: <which, why>
Linked from: <files>
Ask: <question for the person> | none
```

End with the `Skipped:` list: each step you did not do, with the reason. Write `Skipped: none` when you did every step.
