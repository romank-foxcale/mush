---
when: someone asks why the code is this way, why a choice was made, or why a behaviour changed
input: the question, the repository with its git history, the notes; the PR text when the step gives it
returns: the reasons from the record, each with its commit, PR or note; inferences marked as inferences; what the record does not answer
---

## Goal

Answer from the record, not from the code. The code shows what it does; only the commits, the PRs and the notes show what the authors wanted and what they rejected. A reason that you make up from the code looks like a fact, and the reader then removes a fence that had a purpose.

## Steps

1. **Fix the target.** Name the exact lines, file, setting or behaviour the question is about. Done when the target has a `path:line` or a setting name.
2. **Find the commit that added it.** Use `git log -S`, `git log -L` or `git blame` on the target, and follow renames. When you cannot run git, use the history in the input. Done when you have the commit that introduced the target, or "not found" with the commands you tried.
3. **Read each later change.** List the commits that changed the target after it was added. For each, read the message and the diff of the target. Done when each change has one line: what changed and the reason the message gives.
4. **Read the discussion.** Read the PR or the issue that each commit names, and the notes in `notes/` that name the target or its area (decisions, rules, debts). Done when each source is read, or named in `Skipped:` with the reason.
5. **Separate the record from inference.** For each reason, quote or closely restate what the author wrote, with its source. Mark each reason that you derive yourself as "inference", with the evidence it rests on. Done when no reason in the answer is without a source or the mark.
6. **Name the gaps.** Say which part of the question the record does not answer, and who or what could answer it (the author of a commit, a ticket, a test that pins the behaviour). Done when the gap list is written, or it is "none".

## Stop

Stop when each reason has a source or an inference mark. When the record is empty (no history, a squashed import), say so in the first line and give only marked inferences. Do not explain how the code works beyond what the reason needs; that is `explain#how`.

## Report

```
**Answer:** <one or two sentences: the main reason, with its source>
## The record
- <date> <commit or PR>: <what changed and the reason the author gave>
## Inferences
- inference: <reason> (evidence: <path:line or commit>)
## Not in the record
- <the open question>: <who or what could answer it>
```

End with the `Skipped:` list: each step you did not do, with the reason, or `Skipped: none`.
