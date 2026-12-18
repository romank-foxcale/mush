---
name: design
description: Use when a new module, boundary or contested design has more than one valid shape and one must be picked (shapes), when you look for where the code is hard to change, before a big change or from time to time (deepen), when a term is ambiguous or a decision that is hard to reverse must be recorded (domain), or when throwaway code answers one design question faster than talk (prototype). Skip when the shape is settled and a writer needs steps: use plan.
---

# Design

Design decides the shape of the code before the code: where the seams are, what each module hides, and what words the team uses. A wrong shape costs every later change; a better shape found now costs a sketch.

## Words

Use these words with these meanings, so that every agent and the person mean the same thing.

- **Module**: anything with an interface and an implementation: a function, a class, a package.
- **Interface**: everything a caller must know to use the module: the signature, and also its invariants, its order rules, its errors, its config and its cost.
- **Depth**: how much behaviour a caller gets per thing it must learn. A deep module hides much behind a small interface. A shallow module has an interface nearly as large as what it hides.
- **Seam**: the place where the interface lives, where behaviour can change without an edit at the caller.
- **Adapter**: a concrete thing that fills a seam (a real database, an in-memory fake).
- **Leverage** is what callers get from depth. **Locality** is what maintainers get: a change, a bug and its test stay in one place.

## Rules for every job

- **The deletion test.** Imagine you delete the module. When its complexity comes back in many callers, it earns its place. When the complexity goes away, it was a pass-through.
- **The interface is the test surface.** Tests call the module where callers call it. A test that must reach past the interface means the shape is wrong.
- **One adapter is a guess; two adapters make a seam.** Add a seam only when something varies across it (for example production and test).
- **The pick rule.** Prefer the shape where each piece of state has one owner, each task has one way to do it, and callers must know the least.
- **Evidence.** Only code and notes you opened in this run are evidence. Cite code as `path:line`. A claim you cannot check is an assumption: label it.
- **Use the project's words.** Read the decision notes and the glossary file (when the repo has one) before you name a module. Do not propose again what a decision note rejected, unless the friction is real; then say so.
- **The person decides.** A design job gives a pick with its reasons; it does not build the pick. Only `prototype` writes code, and that code is thrown away.

## Jobs

- shapes: use when a new module, a boundary or a contested design has more than one valid shape. Returns the rubric, two or more shapes scored on it, and a pick, a hybrid with grafts, or a reframe.
- deepen: use when you look for where the code is hard to change, before a big change or from time to time. Returns ranked deepening candidates, each with a before and after sketch, a test plan and a strength badge.
- domain: use when a term is ambiguous or a decision that is hard to reverse must be recorded. Returns glossary entries, decision notes to confirm, and the conflicts found.
- prototype: use when one design question is faster to answer with throwaway code than with talk. Returns the question, the prototype and how to run it, and the answer.

Adapted from codebase-design, domain-modeling and prototype by Matt Pocock (mattpocock/skills), MIT License; see LICENSE-codebase-design.

Methods adapted from mattpocock/skills (improve-codebase-architecture), MIT License.

Methods adapted from cursor/plugins pstack (arena, architect, principle-minimize-reader-load), MIT License.

Methods adapted from garrytan/gstack (plan-eng-review: two shapes before one, the red flags), MIT License.
