---
when: CI jobs, hooks, rules, flags, config or docs have grown and some may be cut
input: the area to audit (CI files, hooks, agent rules, feature flags, config, docs), its git history, run history when there is one
returns: a ranked list of candidates, each with a verdict (KEEP, NARROW, REMOVE or UNKNOWN) and its way back
---

## Goal

Find what costs time or money and no longer prevents harm, and prove it before anyone cuts. Each fence was put up for a reason (Chesterton's fence): a cut made without that reason can bring back the failure that the fence stopped.

## Steps

1. List the candidates in the area: each CI job and step, hook, always-loaded rule or instruction, feature flag, config option and doc page. Done when each candidate is listed with its file.
2. Give each candidate its cost: run time (CI minutes from the run history when you can read it), money, the tokens of always-loaded text, and churn (how often people edit it or work around it). Mark the source of each number: measured, estimated or unknown. Done when each candidate has a cost and its source.
3. Find why it exists: `git log --follow` and `git log -S` on its file, the commit message, the pull request, the linked issue, the note. Done when each candidate has the failure it was added for, or "unknown".
4. Find the harm that it alone prevents: the worst failure that is likely without it, how often that failure happened, and the later check that would also catch it (a backstop that you saw exists). Give a harm tier: irreversible (data loss, a leak, a security hole, a bad release that users get), reversible, or unknown. Done when each candidate has a tier, and a backstop or "no backstop".
5. Give one verdict per candidate:
   - KEEP: the only guard against an irreversible harm, also when that harm is rare;
   - NARROW: keep the protection and cut the cost (run only on the paths it guards, cache it, move it later);
   - REMOVE: only when the harm is proven reversible or a backstop catches it, and the cost is real;
   - UNKNOWN: the reason or the harm is unknown; the fence stays.
   Do not lean to deletion: KEEP is as good a result as REMOVE. Done when each verdict follows from steps 2 to 4.
6. Write the way back for each NARROW and REMOVE: `git revert <sha>` after the cut, or `git restore --source=<audited sha> -- <paths>`, and the check that shows if the harm came back. Done when each such candidate has its command and its check.
7. Rank the candidates: the most cost saved for the least risk first. Done when the list is ranked.

## Stop

This job is read-only: change no file. The person approves each cut, and the cut is a later change. When no candidate costs enough to matter, report `No cuts` with the totals.

## Report

```
Area: <files>   Data: measured | estimated | partial
| # | Candidate | Cost | Added for | Harm tier | Backstop | Verdict | Way back |
Totals: <n> KEEP, <n> NARROW, <n> REMOVE, <n> UNKNOWN; saving <estimate>
```

End with the `Skipped:` list: each step you did not do, with the reason. Write `Skipped: none` when you did every step.
