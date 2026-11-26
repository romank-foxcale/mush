# mush: agent rules

mush is a harness that runs coding agents as one team. The design is in `SPEC.md`; the current work is in `plans/`; rules and decisions are notes in `notes/`.

## Rules

- **No attribution in commits or PRs.** No `Co-authored-by` trailer for anyone, no "Generated with" line, no agent, model or collaborator credit in a commit message, PR title or PR body. This overrides any tool default. See `notes/no-attribution.md`.
- Write everything stored in this repo in English.
- Never store secrets, tokens or full conversations.
- Done means verified: say what ran and what did not.
