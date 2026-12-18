---
when: accepted review comments from merged pull requests must become candidate rules, or the existing rules need a check for stale and conflicting ones
input: the accepted review comments (key, location, diff hunk, conversation), the existing rules (note path and summary), the area list; the repository when you can read files
returns: the comments that repeat an existing rule, the candidate rules with their route, the lessons, and the stale or conflicting rules
---

## Goal

Find the shortcomings that the team keeps fixing in review, and turn each into a rule that someone can check a diff against. A comment is accepted when the line changed before merge or the sceptics judged it valid. Most comments become nothing, and that is the expected result: a vague or one-off rule costs every future prompt its tokens.

## Steps

1. **Match the existing rules.** A comment repeats an existing rule when that rule, applied to the comment's diff hunk, would have flagged the same problem. A related topic is not enough. Each comment matches at most one rule. Done when each comment has one rule or none.
2. **Find the candidates.** Among the comments that match no rule, find the same kind of shortcoming in at least two comments, best on different PRs. Write each as a summary that someone can check a diff against and tell a violation from correct code. "Be careful with errors" is too vague; "Every early return in `client/` closes the handle it opened" is a rule. Done when each candidate has at least two comment keys and a checkable summary.
3. **Pick the area and the route.** Choose the most specific area that holds all supporting comments, or the whole workspace. Use route `check` when a lint, a type check or a test can catch every violation without judgement, with a one-line idea that names the tool or the test. Otherwise use route `note`. Done when each candidate has an area and a route.
4. **Drop what is not a rule.** Drop one-off bugs, typos, comments that make sense for one PR only, and style preferences that no rule can check. Done when each remaining candidate is a practice, not an event.
5. **Write the lessons.** A comment that matches no rule and is in no candidate can still teach something for the next change. Write it as one general line: what to do or check next time, with no code and no names. Typos, style and one-off bugs are no lessons. Done when each lesson names its comment keys.
6. **Flag stale and conflicting rules.** A rule is stale when every path in its evidence is gone from the repository (only when you can read files). Two rules conflict when one says to do what the other forbids for the same code, or when a candidate is the opposite of an existing rule. Done when each flag names the rule paths and the reason, or the list is empty.
7. **Try to break each candidate.** Would its own supporting comments count as violations of the rule as you wrote it? Would correct code in the same area pass it? Narrow or drop each candidate that fails. Done when each kept candidate passes both questions.

## Stop

Stop when each comment is matched, in a candidate, in a lesson or dropped. Write nothing to the notes: each candidate becomes a rule only after the person's yes, and the person decides on each stale or conflicting rule (remove, keep or update).

## Report

The output format of your role, when the input gives one, wins. Otherwise:

```
## Matches
- <comment key> -> <note path>
## Candidates
- <kebab-name> (<area or workspace>, route <note | check>): <summary>
  Why: <why the rule exists and where it does not apply>
  Check idea: <tool or test, for route check>
  Comments: <key>, <key>
## Lessons
- <one general line> (<keys>)
## Flags
- STALE <note path>: <the evidence paths that are gone>
- CONFLICT <note path> vs <note path or candidate>: <the opposite instructions>
```

End with the `Skipped:` list: each step you did not do, with the reason, or `Skipped: none`.
