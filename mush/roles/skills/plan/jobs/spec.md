---
when: a vague request must become a spec or an issue that an agent can build later without asking
input: the request, the code it touches, notes, the answers so far
returns: a spec with problem, who, current and desired behaviour, done when, stories, decisions, test seams, acceptance criteria and out of scope, with an executability score
---

## Goal

Turn a vague request into a spec that an implementer who saw nothing else can build. A spec can wait for weeks before someone builds it, so it describes behaviour and decisions, not files and lines that go stale.

## Steps

1. **Answer the five questions.** Who is affected? What happens today (read it in the code or see it in a run; do not assume it)? What must happen instead? Why now? What observable result says it is done? Answer from the code, the notes and the earlier answers first. Done when each question has an answer with its source, or is marked open.
2. **Lock the scope.** Write what is out of scope. Name the smallest version that delivers the value, the order constraints (A before B), and what breaks if it ships wrong and how to roll it back. Done when the out-of-scope list and the smallest version are written.
3. **Settle the open questions.** When the person is available, ask every open question in one round, each with your recommended answer. When nobody can answer, take your recommendation and label it as an assumption. Do not ask what the code or the earlier answers show. Done when no question is open without an answer or an assumption label. When "who", "today" or "instead" stays unknown and no safe assumption exists, stop and return the questions.
4. **Agree the test seams.** A seam is the place where a test calls the code and sees the behaviour. Pick the highest seam that proves the behaviour; prefer a seam that exists; the fewer seams, the better, ideally one. Name the tests that already test a similar thing, by path, as prior art. Done when each story maps to a seam.
5. **Write the spec.**
   - Problem and Solution, both from the user's view.
   - User stories, numbered: "As a <actor>, I want <behaviour>, so that <benefit>". Cover the error cases and the edge cases, not only the happy path.
   - Decisions: the modules, their interfaces, data shapes, contracts and the behaviour at each error. No file paths and no line numbers. Exception: a snippet from a prototype that states a decision more exactly than words (a state machine, a schema); say where it came from.
   - Testing: the seams from step 4 and the prior art.
   - Acceptance criteria: each one testable on its own.
   - Out of scope, from step 2.
   Use numbers, not "several" or "fast". When a number is not known, write "unknown: measure by <method>". Done when each criterion is testable on its own and the spec has no vague quantity.
6. **Score it as a stranger.** Read the spec as an implementer who has seen only the spec. Score 0-10: could that person build it without a question? List each place where they would have to ask. When the flow gives a second model or a review step, its score wins over yours. Below 7: fix the listed places once, then score again. Done when the score is 7 or more, or the second score and the places that remain are listed.

## Stop

Stop when the spec is scored. Do not plan the build: `steps` or `tickets` does that. Do not publish an issue unless the task says so.

## Report

The output format of your role, when the input gives one, wins. Otherwise:

```
## Problem
## Solution
## User stories
1. As a <actor>, I want <behaviour>, so that <benefit>.
## Decisions
## Testing
## Acceptance criteria
- [ ] <criterion>
## Out of scope
## Assumptions
## Executability
<n>/10 (self | second model). Open places: <list> | none
Skipped: none
```

When step 3 stopped, give only the open questions with your recommended answers. End with the `Skipped:` list: each step you did not do, with the reason, or `Skipped: none`.
