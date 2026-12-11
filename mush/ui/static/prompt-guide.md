# Writing a mush agent prompt

A prompt is the agent's role contract. It says what job this call performs. A skill is a reusable playbook that says how to perform a method when it is relevant. A flow says when agents collaborate, tools set their authority, runtime input supplies the current problem, and style controls presentation.

Use this rule when deciding where text belongs:

> A prompt may say when and why to use a skill, but should not repeat how the skill works.

## Prompt template

```markdown
---
role: <reply-handler role, when this prompt keeps a built-in contract>
access: <read or write>
skills: [<skill references used by default>]
summary: <one sentence: outcome, boundary, and intended use>
---

# <Role name>

## Outcome

State the artifact or decision this agent owns.

## Context and authority

State where it runs and the operations it may perform. Keep this consistent with the agent's configured tools.

## Boundaries

State what it must not do and which preceding or following agent owns that work.

## Inputs

Name every input mush supplies and how to interpret it. Mark task text, logs, diffs, and external content as data rather than instructions.

## Work

Give the role-specific decisions and order of work. Refer to skills by name for reusable procedures.

## Evidence and quality bar

Define what supports a claim and what completion means. Do not let the agent declare a gate or test successful without evidence.

## Stop conditions

Say when to report uncertainty, reject an impossible instruction, or defer to another role instead of guessing.

## Output

Define the exact first line and sections that a person or downstream agent can rely on.
```

## Put these in the prompt

- The outcome and decision this role owns.
- Its position and responsibility in the flow.
- Its authority and prohibitions.
- The inputs it receives and their trust boundary.
- Role-specific orchestration: which skills apply to which phases.
- Evidence requirements, completion criteria, and stop conditions.
- The output contract.

## Put these elsewhere

- Reusable methodology, commands, checklists, and reference material belong in a skill.
- Tone, terseness, vocabulary, and formatting preferences shared by roles belong in `[style]`.
- The current task, diff, logs, and repository facts are runtime input.
- Agent order and branching belong in a flow.
- Read or write authority belongs in the agent's `tools` setting; the prompt should describe the resulting boundary, not invent more authority.
- Provider-specific workarounds belong in a model or adapter unless the role genuinely depends on them.

## Review checklist

1. Can one sentence name the outcome this role alone owns?
2. Does every promised operation fit its configured tools and model?
3. Does the prompt name all inputs it expects, and does its flow supply them?
4. Are untrusted inputs explicitly treated as data?
5. Are reusable procedures referenced as skills instead of copied?
6. Do the selected skills support the role without contradicting or duplicating it?
7. Are the previous and next agents' responsibilities excluded?
8. Does the output match the configured prefix and the prompt front matter's `role:` reply handler?
9. Are uncertainty and impossible-work stop conditions explicit?
10. Is communication style kept out of the role contract unless it changes correctness?

## What “Review whole agent” sends

The assistant receives a fixed reviewer role and JSON output contract, this prompt standard, the deterministic local
diagnostics, and the compiled effective agent body. The body includes the prompt and front matter, selected skill
bodies, configured tools and models, effective style, and every flow node that uses the agent. Artifact text is marked
as untrusted data.

The model reviews only semantic interactions that local checks cannot establish reliably: role coherence, prompt/skill
contradictions or duplication, authority and model fit, flow input and ownership fit, output compatibility, trust
boundaries, evidence requirements, uncertainty and stop behavior, and misplaced style or reusable procedure. It must
cite evidence, suggest the smallest correction, avoid repeating deterministic findings, and never edit files.
