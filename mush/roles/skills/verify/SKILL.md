---
name: verify
description: Use when a change claims a behaviour and needs proof by someone other than its writer (prove), when a running app (web, API, CLI, worker) must be driven like a user to find bugs (qa), when a performance or quality number is claimed, compared or used for a decision (number), or when one metric must improve over many attempts (climb). Skip for a claim that cannot fail, such as "the code is cleaner": ask for a claim that can.
---

# Verify

Prove that a change does what it claims, on the real thing, with evidence that someone else can check. An author checks what they meant to build, and a proxy can be green while the behaviour is wrong.

## Rules for every job

- **Three verdicts.** A verdict is `VERIFIED`, `NOT VERIFIED` or `INCONCLUSIVE`. Inconclusive is not done, and a result on the wrong surface is inconclusive. Do not soften a negative result: a clear `NOT VERIFIED` is useful.
- **The real thing, not a proxy.** "It compiles", "the tests are green", "the agent says it works", "the file changed" and a passing mock are not proof of a behaviour. Run the feature, read the stored value, look at the output. When a check passes too easily, suspect the way you observed it before you trust the system.
- **Baseline and treatment.** Compare the old state and the new state with the same command, data, warm-up and environment. One look at the new state alone cannot show that the change caused the result.
- **Not the writer.** In mush, the verdict comes from an agent that did not write the change. Green CI and an approving bot review are not verdicts.
- **Fresh evidence.** Evidence covers the tree it ran on. A later change to code, tests, prompts or configuration needs a new run. After a rebase, a verdict stays only when `git patch-id` of the change is the same.
- **No commands, no verdict.** When your step cannot run commands, do not give `VERIFIED`. Give the exact commands and the output each verdict needs, and the verdict `INCONCLUSIVE: not run`.
- **Never weaken the check.** Do not edit a test, a threshold, a journey or a harness to reach `VERIFIED` (`test`).
- **Report only.** Do not edit product code in these jobs, except a writer in `climb` or in the fix mode of `qa`. Keep evidence in a scratch folder, not in the repository. Write `<REDACTED>` in place of each secret before you show a command, an output or an artifact.
- **Kill only what you started.** Stop an app or process that you started, by its id. Do not drive or stop an instance that the person uses.

## Jobs

- prove: use when a change claims a behaviour and needs proof by someone other than its writer. Returns one verdict line, the claim in a form that can fail, and the baseline and treatment evidence.
- qa: use when a running app (web, API, CLI, worker) must be driven like a user to find bugs. Returns each behaviour as passed, failed or blocked, each failure with an exact replay command and evidence, and the rules not covered.
- number: use when a performance or quality number is claimed, compared or used for a decision. Returns faster, slower, no measurable difference or inconclusive, with the number, unit, run count, range and limiter.
- climb: use when one metric must improve over many attempts toward a target. Returns the baseline and final metric, the attempts kept and reverted, each kept change, the decision log and the next best idea.

Methods adapted from cursor/plugins pstack (principle-prove-it-works, principle-explain-the-number, benchmark-checklist, shipping, figure-it-out, hillclimb, create-verification-skill) and cursor-team-kit (verify-this), MIT License.
Methods adapted from garrytan/gstack (qa, benchmark), MIT License.
