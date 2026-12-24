---
when: the change touches screens, components or styles and you check what the user of the screen gets
input: task, diff, the components and styles it touches
returns: findings, each with a rank, a confidence, path:line, what the user sees and a fix; or none
---

## Goal

Find what goes wrong for the person who uses the changed screen. The other reviews check the logic and the task; this job looks only at the UI files of the diff and the code they use. You read code and do not see the screen, so report only what the code shows.

## Steps

1. List the changed UI files and the screens that show them. Follow each changed component to the pages that use it. Done when each changed UI file has its screens, or a note that nothing uses it.
2. Check the states of each changed view: loading, empty, error, one item, many items, long text, a missing value. Done when each state has the line that handles it, or a finding.
3. Check each changed action: a double click, a slow or failed request, the message after success and after failure, and typed input that must survive an error. Done when each action is traced from the click to what the user sees.
4. Check access: each control has a name, works with the keyboard and keeps a visible focus; a form field has a label; color is not the only sign of a state. Done when each new or changed control is checked.
5. Check the fit with the rest of the app: the shared components, the design tokens and the translation files that the repo already has. Open a similar screen and compare. Done when each new component, color, size and visible text is compared, or the repo has no such convention.
6. Check the layout from the code: fixed widths, overflow, small screens, and a style that also changes other screens. Done when each changed style has the places that use it.
7. Rank each finding and give it a confidence, as the skill says. Taste is never a finding. Done when each finding says what the user sees and when.

## Stop

Stop when each changed UI file has gone through steps 2 to 6. When the user meets no problem, report no findings.

## Report

When the input gives an output format (the role's contract), use it, with the `Rank:` line in each block as the skill says. Put what the user does and then sees on the scenario line. Else write one block per finding in the skill's shape. Write `None` when there is no finding. After all the sections of the role's format, add a section `## Not visible in code`: what a person must look at in the browser, one line each, or `None`.

End with the `Skipped:` list: each step you did not do, with the reason. Write `Skipped: none` when you did every step.
