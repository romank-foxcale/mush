---
when: the person comes back after a break and needs the state of their own work: what landed, what waits on them, what to do next
input: the topic or the branch, the runs and their trails, the git state, the open PRs, the notes and the napkin
returns: a brief - what waits on the person, a short story, at most five threads with one status each, at most five problems and one next move
---

## Goal

Give the person back their working context in one screen. They lost the thread, so they need to know first what waits on them; then where each piece of work stands; then the one next move. Each claim is checked against live state, because a stale "done" costs more than a missing line.

## Steps

1. **Fix the scope.** Name the work to catch up on: a branch, a plan, a run, a topic. Leave out a neighbour that does not block it. Done when one line names the scope.
2. **Read the records.** Read the runs and their trails for the scope, the git log of the branch, the open and merged PRs, the plan file, the notes and the napkin lessons for the area. The trail is the record of what was done; do not rebuild it from memory. Done when each record is read, or named in `Skipped:`.
3. **Check each claim on live state.** For each thing a record calls done, merged or passing, check it now: the commit on the branch, the PR state, the gate result, the file on disk. When you cannot check, mark the claim "not checked". Done when each thread has a status from live state or the "not checked" mark.
4. **Sort into threads.** Group the work into threads, at most five. Give each thread exactly one status tag: `[merged #N]`, `[open PR #N]`, `[in flight <branch>]`, `[verified, uncommitted]`, `[reverted #N]`, `[blocked: <on what>]` or `[planned, not started]`. Done when each thread has one tag and a line that stays true when read alone.
5. **List the problems.** List at most five problems that recur or block: a failing gate, a reverted fix, a review comment that is still open, a symptom that keeps coming back. Done when each problem has its source (run id, PR number, path).
6. **Find what waits on the person.** List each decision only the person can make (merge, approve, pick between options), with your pick and what they need to decide it from this brief alone. Done when the list is written, or it is "nothing waits on you".
7. **Pick one next move.** Name the single most useful next action, concrete: a command, a file, a PR. Done when the move is one action that someone can start now.

## Stop

Stop when the brief is written. When nothing happened and nothing waits on the person, say so in one line and stop. When the threads do not fit one screen, cut detail before you cut threads.

## Report

```
<one sentence: what waits on you, or "Nothing waits on you.">

<the story: what this work is and where it stands, under 100 words>

Threads:
- [<status>] <thread, one line>
Problems:
- <problem> (<source>)
Waits on you:
- <decision>: <what you need to know>. My pick: <pick>.
Next move: <one action>
```

End with the `Skipped:` list: each step you did not do, with the reason, or `Skipped: none`.
