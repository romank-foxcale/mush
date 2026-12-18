---
when: you look for where the code is hard to change, before a big change or from time to time
input: the repo or an area of it, the git log, notes, the glossary file (if any)
returns: ranked deepening candidates, each with files, problem, change, benefit, a before and after sketch, a test plan and a strength badge; a top pick; or none
---

## Goal

Find the places where shallow modules make the code hard to change, and say how to make them deeper. Deepening pays back only where the code keeps changing, so look there first. The person picks a candidate; its interface is designed later with `shapes`.

## Steps

1. **Scope by hot spots.** When the task names an area, take it. Otherwise read the recent history (for example `git log --name-only -n 200`) and count how often each file changed. Start with the files that change most. When the changes are spread with no hot spot, widen the scope. When you cannot run commands, take the area from the task and say so. Done when the scope is named with its evidence (the counts, or the task).
2. **Read the decisions and the words.** Read the decision notes and the glossary file in the scope. A candidate that a decision note rejected comes back only when the friction is real; then mark it. Done when each decision note in the scope is listed.
3. **Walk the code and note friction.** Look for:
   - one idea spread over many small modules, so a reader jumps between files;
   - a shallow module, with an interface nearly as large as its body;
   - small pure functions split out only for tests, while the bugs live in how callers use them;
   - one decision kept in two modules, or a module that knows the inside of another;
   - code that a test cannot reach through its interface.
   Apply the deletion test to each suspect: when you delete it, does the complexity go away (a pass-through) or come back in many callers (it earns its place)? Done when each candidate has its deletion-test result with `path:line`.
4. **Describe each candidate.** Give the files, the problem in terms of locality and leverage, the change in plain words, the benefit (and which tests become possible), and a before and after sketch of a few lines (a call tree or boxes). Give the test plan from the dependency category: in-process, local stand-in, remote but owned, or external. Give a badge: Strong, Worth exploring, or Speculative. Do not propose an interface yet. Done when each candidate has every field and a badge.
5. **Rank and pick one.** Rank by badge, then by how often the files change. Name the one to do first, and why. "No candidate" is a valid result. Done when the list is ranked and the top pick has its reason, or you wrote "none".

## Stop

Stop when the list is ranked. Do not change code and do not design the interface: the person picks a candidate, then `shapes` designs it. Old tests of the shallow modules are deleted only after tests at the new interface exist; say this in the test plan.

## Report

The output format of your role, when the input gives one, wins. Otherwise:

```
## Scope
<area> - <evidence: change counts or the task>
## Candidates
1. [Strong | Worth exploring | Speculative] <name>
   Files: path, path
   Problem: <locality / leverage>
   Change: <plain words>
   Benefit: <...>; tests: <dependency category and test plan>
   Before: <sketch>  After: <sketch>
   Decision note: <path, and why the friction justifies a new look> | none
## Top pick
<name>: <why first>
Skipped: none
```

End with the `Skipped:` list: each step you did not do, with the reason, or `Skipped: none`.
