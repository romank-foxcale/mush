---
when: a running app (web, API, CLI, worker) must be driven like a user to find bugs
input: the app and how to start it, the change or the area to test, the test plan if one exists
returns: each behaviour as passed, failed or blocked; each failure with severity, an exact replay command, expected and observed results and evidence; the rules not covered
---

## Goal

Find the bugs that a user would meet, by driving the real app through its real entry points. The test suite checks what its authors thought of. Exploratory probes, each with a reason, find what they did not think of, and a replay command makes each finding something a writer can fix.

## Steps

1. **Set the scope.** Take the behaviours from the task, the test plan or the diff, in that order. List each behaviour that a user can reach. Done when each behaviour in scope has one line.
2. **Start the app and check it.** Use the documented development command of the repository, from an empty data folder, with its migrations and seed data. Ready means usable, not only that a process answers. Then run one read-only check: the right build, a port that you own, a valid session. Do not drive an instance that the person uses. When you cannot run commands, or the app does not start, report the exact error and give only the charters of step 3. Done when the check passes, or the start error is in the report.
3. **Write a charter for each behaviour.** A charter has the contract (what the behaviour promises), the risk (what would hurt a user), the entry point (the route, command or screen), and the exit condition (what ends the testing of it). Done when each behaviour has a charter.
4. **Set a probe budget.** For a smoke run, 12 probes or 5 minutes, whichever comes first. For a full run, use the budget of the task. Done when the budget is written down.
5. **Probe one at a time.** First show the success path: the output and the lasting effect (a file, a row, a message). Before each next probe, write its hypothesis: why this probe, and what result would be a bug. Give each documented input rule one probe that breaks only that rule; choose values from `references/probes.md`. Check the side effects, not only the screen or the output. A timeout, a refusal or a missing observation never counts as a pass. Done when each charter is passed, failed or blocked, or the budget ends.
6. **Replay each failure.** Run the exact failing command again from the same start state. Another input or a new test is not the replay. Then make it smaller: remove one input or step at a time while it still fails. Done when each failure has a replay command that fails, or is marked "not reproduced".
7. **Rate each failure.** Give its severity and category from `references/probes.md`, the expected and the observed result, and the evidence (output, screenshot, stored value). Done when each failure has all four.

**Fix mode.** This job reports only. Fix only when the task of your step says so. Then each fix follows the fix flow: a regression test that fails first on the real bug pattern, one minimal fix per commit, and a new run of the replay command and the happy path. Revert a fix that breaks something else. Stop fixing after two reverts, and never weaken a test to make a fix pass (`test`). Before the next fix, stop the app that you started and start it fresh.

## Stop

Stop when each charter is passed, failed or blocked, or when the budget ends. List the rules that no probe covered. Stop each process that you started, by its id, and keep the evidence.

## Report

The output format of your role, when the input gives one, wins. Otherwise:

```
## Behaviours
- <behaviour>: passed | failed | blocked (<reason>)
## Failures
1. [<severity>] <category>: <one line>
   Replay: <exact command or steps>
   Expected: <...>  Observed: <...>
   Evidence: <path or quote>
## Not covered
- <rule or behaviour>: <why> | none
Skipped: none
```

End with the `Skipped:` list: each step you did not do, with the reason (for example: "2: the app needs a database that is not in the container"), or `Skipped: none`.
