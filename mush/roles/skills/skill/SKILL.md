---
name: skill
description: Use when you write a new skill from a source text such as a web page, a README or docs, when you review a mush skill for problems a reader or a model would hit, when you draw the flow graph of a job, when a skill has grown and must get smaller with no loss, or when a task text is vague and must be rewritten. Skip when you only use a skill for a task.
---

# Skill

A skill tells an agent how to do one area of work. A person reads it, changes it and sees which steps use it, so it must be easy to read and to check.

## The format of a mush skill

- A skill is one folder. Its `SKILL.md` has front matter with `name` (the folder name) and `description` (one line).
- The description starts with "Use when". It names one trigger per job, and adds "Skip when" when that helps a reader pick.
- The body of `SKILL.md` holds the rules that every job needs, once. Then one line per job: `- <job>: use when <trigger>. Returns <what>.`
- A job is one file, `jobs/<job>.md`. Its front matter has `when`, `input` and `returns`, one line each.
- The body of a job has four parts, in this order:
  1. Goal: one or two sentences, with the reason.
  2. Steps: each step ends with "Done when …", a check that a reader can make.
  3. Stop: when to stop, and what to return when there is nothing to do.
  4. Report: the exact shape of the reply. It ends with the `Skipped:` list: each step not done, with the reason, or `Skipped: none`.
- Long material goes to `references/<name>.md`. The job names the file and says when to read it.
- Size: `SKILL.md` stays at most 120 lines, each job at most 150 lines.

## Style

- Give the goal, the reason and the done criteria. Do not write a fixed script where a goal would do.
- Do not use capital-letter boosters (words such as "must" or "never" in capitals), a "law" that no reason can change, a "double-check" step or scripted inner thoughts. They cost tokens and lower quality.
- Use simple English: short sentences, active voice, one idea per sentence. Use one word for one thing.
- A rule that code can check goes into the type contract or into the skill check, not into prose.
- A new skill or job needs a reason: a failure seen in a real run, or a step in a built-in flow that needs it.

## Jobs

- from-source: use when you write one SKILL.md from a source text such as a web page, a README or docs. Returns the text of one SKILL.md and nothing else.
- check: use when you review a skill that is added or changed, before the person saves it. Returns findings, each with a suggested change, or none.
- flow: use when a job file has no flow file and the Skills tab must draw its logic. Returns the JSON of one flow file and nothing else.
- slim: use when a skill has grown, a blind test shows that it gives no gain, or a rule in it keeps being missed. Returns the cuts, moves and edits with their reasons, the size before and after, and the blind test plan or result.
- sharpen: use when the task of a run or of a flow step is vague, too narrow or points at a guessed cause. Returns the task rewritten in the 5-part template and the choices left for the person.

Methods adapted from garrytan/gstack (write-skill), cursor/plugins pstack (no-prose, sharpen, reframe, poteto-help), MIT License.
