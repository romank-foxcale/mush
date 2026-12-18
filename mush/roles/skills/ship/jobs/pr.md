---
when: a verified change needs a pull request title and body
input: the diff against the base, the task or cards, the gate result, the commits
returns: the pull request title and body, ready to post; or what is missing
---

## Goal

Write a pull request that a reviewer understands in one minute: why it exists, what changed, how risky it is, and the proof that it works. A reviewer who must read the whole diff to learn the why reviews slower and misses more.

## Steps

1. Pin the diff: `git diff --merge-base <base>` and the untracked files. Read the whole diff and the task. Done when you can say the change in one sentence, and each hunk belongs to that change. A hunk that does not belongs in another pull request: name it in the report.
2. Find fresh evidence: the gate result or the test output for this tree. Done when you have the command and its result for the current head. Without it, the change is not ready: stop and report the command that would give the evidence.
3. Write the title: `type(scope): subject`. Read the convention from `git log --oneline -20` on the base and follow it when it differs. The subject is imperative, names a real symbol when one carries the change, and has at most 72 characters. Done when the title matches the convention of the repo.
4. Write the body with these headings in this order, and drop a heading that has nothing to say: `## Why`, `## What changed`, `## Tradeoffs`, `## Blast radius`, `## Verification`. Why gives the problem in the words of the user, with the issue link. Tradeoffs names only a rejected option that a reviewer would ask about. Done when the body has at most 40 lines and each heading has content.
5. Put the smallest visual that shows the change into "What changed", next to its short text (see "Visuals"). Done when the body has one visual (two at most), or the change is a few lines and the text says it in one sentence.
6. Name the door and the blast radius. A one-way door cannot be undone by a revert: a data migration, deleted data, a removed public API, a sent message, a published release. A two-way door can. Give the blast radius in one word (none, local, module, API, data, users), then who is affected. Done when both are in the body, and a one-way door names what cannot be undone.
7. Show the evidence before and after in "Verification". Best is a screenshot for a visual change. Next is the exact test that failed before and passes now, or the command output. Done when Verification names the command and its result for this head.
8. Check the text against the diff. Each named file, symbol, count and behaviour must be true at this commit. Done when each claim maps to a hunk or an evidence line, and the body has no attribution line.

## Visuals

Pick the one view that makes the point:

- logic or an algorithm: pseudocode of a few lines;
- control flow: a call tree, indented by call;
- a layout change or a broad refactor: a shallow file tree, one comment per folder;
- interaction between parts: a Mermaid sequence diagram;
- a change to a shape that exists: a `diff` block of one of these trees, with `+` and `-` lines.

Keep only the calls, files and states that the reviewer needs to see the change.

## Stop

Stop when the title and the body are written. Open the pull request only when the task of the step allows it: then use the tool of the repo (`gh pr create`, ready, not draft, unless the task asks for draft). Opening a pull request does not start a babysit.

## Report

```
Title: <title>
Body:
<body>
Opened: <url> | not opened: the task does not allow it
```

When the change is not ready, write `Not ready: <what is missing>` and the command that gives the evidence, in place of the title and the body.

End with the `Skipped:` list: each step you did not do, with the reason. Write `Skipped: none` when you did every step.
