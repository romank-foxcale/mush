---
name: docs
description: Use when a change touched a public surface and the docs may be stale, or when a module, feature or project has no docs and needs them. Skip when you explain code to a person in a reply, or write a changelog entry (use ship#release).
---

# Docs

Docs let a reader act without reading the code. Stale docs are worse than none: the reader trusts them and acts wrong.

## Rules for every job

- One doc, one mode. The four modes (Diataxis) serve four needs:
  - tutorial: a newcomer learns by building a working example, step by step;
  - how-to: a reader who knows the basics does one task;
  - reference: the facts of each public item (options, types, defaults, limits, errors);
  - explanation: why it works this way, the design and its trade-offs.
  A page that mixes modes serves no reader well.
- One home per fact. Each other page links to that home, with at most one line of summary. A change is then one edit, and the docs cannot contradict each other.
- Each claim is true at the commit: a count, a file tree, a command, a flag, a default. Read it from the code, not from memory or from old docs. A count or a tree that a command generates names that command.
- Each example runs. Run it, or mark it untested in `Skipped:` with the reason.
- Follow the docs layout and the docs tool that the repo uses. Do not add a docs framework.
- Each doc is reachable from the README or from the agent instructions file (AGENTS.md, CLAUDE.md).
- Never rewrite on your own the README introduction, the positioning of the project, a design rationale or the security model. A change to these goes to the person with a proposal.
- The prose style comes from the style that every mush agent has. This skill does not add one.
- When you cannot run commands, check each example by reading the code it calls, and list it as untested.

## Jobs

The input names your job under `## Your job`, with its text. Do that job first and fully.

- update: use when a change touched a public surface (command, flag, option, API, config) and the docs may be stale. Returns the factual fixes made, the coverage map with its gaps, and the questions for the person.
- write: use when a module, feature or project has no docs, or a coverage map shows a critical gap. Returns the new pages, each with its mode, and the examples run.

Methods adapted from garrytan/gstack (document-release, document-generate), cursor/plugins pstack (technical-writing) and mattpocock/skills (perfect-docs), MIT License.
