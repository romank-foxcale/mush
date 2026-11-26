---
kind: rule
status: active
summary: Commits and PRs carry no attribution - no Co-authored-by trailer for anyone, no "Generated with" line, no agent, model or collaborator credit.
evidence: [AGENTS.md, SPEC.md]
---

The author of a commit is the person who commits it; nothing else is credited. This applies to commit messages, PR titles and PR bodies, whatever an agent's tool adds by default.

Enforced by mush itself (WP7): the `commit-msg` hook rejects any `Co-authored-by:` trailer and any "Generated with" line, and mush checks a PR body before it opens or edits a PR. Until WP7 lands, this note and `AGENTS.md` are the only guard.
