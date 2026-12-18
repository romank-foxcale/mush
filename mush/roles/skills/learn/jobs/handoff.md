---
when: work stops (a pause, a context limit, the end of a day) and another session or agent must continue it
input: the session or the run so far, the branch and the git state, the plan, the run ids, the open PRs
returns: a checkpoint of 20 to 30 lines - date and HEAD, active decisions, reversals, open promises with the exact next step, workspace - and where it is saved
---

## Goal

Leave a checkpoint that a session with no context can resume from without repeating a dropped approach. A narrative recap hides the two things that matter most: which choices are binding now, and which ones were tried and dropped. The next session cannot see your reasons, so they go in the checkpoint.

## Steps

1. **Stop at a safe boundary.** Finish the current small step or back out of it. Start nothing new. Take no action that cannot be undone to pause: no push and no PR unless one is already open. Done when the work is at a boundary and no command is still running.
2. **Make the work durable.** List each uncommitted file. Commit only when the task allows commits; then make one `wip:` commit on the current branch, and say in its body when the tree is broken. Otherwise name the files in the workspace part. Done when each change is in a commit or named in the checkpoint.
3. **Write the active decisions.** List each choice that binds the next session, one line each. When a choice changed during the session, write only the current one. Done when no line holds a choice that was replaced.
4. **Write the reversals.** For each approach that was tried and dropped, write `<dropped> -> <current> (<reason>)`. These stop the next session from trying it again. Done when each dropped approach has its reason, or the part says "None."
5. **Write the open promises.** List each open item, starting with `Open.`, with the exact next step: a file, a symbol, a command or a deliverable. End each with how you know its state: `(checked)` when you checked it on the real artifact in this session, `(read)` when you read the code, `(assumed)` otherwise. Done when each item has a next step that someone can start and a mark.
6. **Write the workspace.** Give the branch, the HEAD commit, the key files and the artifacts: the plan file, the run ids, the PR numbers, the notes. Point at each one by path, id or URL; never copy its content. Done when each artifact is a pointer.
7. **Stamp and save.** Put the date and time and the HEAD commit at the top, with the line "Every claim was true at this time; re-check state before acting on it." Remove secrets and personal data. Save the checkpoint where the task says; with no place given, return it as the reply. Done when the checkpoint has 20 to 30 lines and its place is known.

## Stop

Stop when the checkpoint is saved or returned. Do not continue the work. When the person said "keep going", this job does not apply: do not pause.

## Report

```
## Checkpoint: <3-6 word title>
<date time> · branch <branch> · HEAD <short hash>
Every claim was true at this time; re-check state before acting on it.
### Active decisions
- <decision>
### Reversals / do not repeat
- <dropped> -> <current> (<reason>)
### Open promises
1. Open. <exact next step> (<checked | read | assumed>)
### Workspace
- Uncommitted: <files, or none>
- Artifacts: <paths, run ids, PRs>

Saved: <path, or "in this reply">
First action on resume: <the first open promise>
```

End with the `Skipped:` list: each step you did not do, with the reason, or `Skipped: none`.
