---
kind: rule
status: active
summary: Commits and PRs carry no attribution - no Co-authored-by trailer for anyone, no "Generated with" line, no agent, model or collaborator credit.
evidence: [AGENTS.md, SPEC.md]
---

The author of a commit is the person who commits it; nothing else is credited. This applies to commit messages, PR titles and PR bodies, whatever an agent's tool adds by default.

Enforced by mush itself: the `commit-msg` hook (`mush/githooks.py`, installed by `mush init`) rejects a `Co-authored-by:` trailer, a "Generated with" line, an agent or model credit and an agent's address. The flows that open or edit a PR (WP5, WP11) check its title and body with the same `githooks.attribution`.
