---
when: a live process spins, leaks memory or stalls, or a profile, trace, heap snapshot or dump must be read
input: the symptom, the running process or the captured artifact, the code
returns: a cited diagnosis from a real artifact: the artifact and its format, the reduced finding, the source location, how the mechanism was proven (or "not confirmed"); no fix
---

## Goal

Find why a running program is slow, grows or hangs, from a real capture of it. Reading source gives theories about runtime behaviour; a profile or a heap snapshot shows what the program did. The result is a diagnosis with a source location, not a fix: the fix goes to `diagnose`, the fix flow or `perf` once the cause is known.

## Steps

1. **Get a real artifact.** When an artifact already exists, use it as fixed data: read it, do not run it again. Otherwise capture one on the surface where the symptom happens, with the profiler of the stack:
   - a process that spins: a CPU profile (`py-spy record`, `perf record`, `node --cpu-prof`, `dotnet-trace`, async-profiler or JFR);
   - memory that grows: two heap snapshots, before and after you repeat the suspect operation several times;
   - a process that stalls: a thread dump or stack sample (`py-spy dump`, `jstack`, `dotnet-stack`, a spindump).

   When you cannot run commands and no artifact is given, write the capture command and stop. Done when you have an artifact path and know its format.
2. **Make it a table before you read it.** Load the artifact with a tool for its format (a trace viewer, the profiler's own export, a heap tool), and turn it into rows you can query: one row per sample, frame or object (SQLite, a CSV, a data frame). Do not read a large raw artifact into your context; a script reduces it and you read the result. Done when you can ask "which frames hold the most time" or "which types grew" and get an answer.
3. **Narrow to the cause.** For a spin, sort frames by self time and by total time, and walk the call tree down the hot path. For a leak, compare the two snapshots by type and count, then follow the retainer chain from a leaked object to its root. For a stall, find the thread that is blocked or busy, and what it waits for (a lock, I/O, a join, a queue). Done when you name one function, one retainer chain or one waiting thread.
4. **Map it to the source.** Find the file, the symbol and the line that loops, allocates, keeps the reference or waits. A frame with no source mapping is not yet a diagnosis: resolve the symbols (source maps, debug symbols), or say that the artifact does not carry them. Done when the finding has a `path:line`, or the report says which symbols are missing.
5. **Prove the mechanism.** On a live process, test it cheaply: a tagged log or counter at the suspect line (see the skill rules), a debugger break, or a second capture with the suspect path turned off. With a fixed artifact, compare a paired capture (before and after, good and bad) when one exists. Without such a check, call the finding "the strongest hypothesis this artifact supports, not confirmed". Done when the mechanism is confirmed by a second observation, or marked not confirmed.

## Stop

Stop at a cited diagnosis. Do not fix in this job. When the artifact cannot show the cause (no symbols, the wrong surface, a capture too short), say what capture would show it. Remove your tagged logs before you report.

## Report

The output format of your role, when the input gives one, wins. Otherwise:

```
## Artifact
<path>, <format>, <how it was captured, or "given">
## Finding
<the hot function | the retainer chain | the waiting thread>, with its share (time, bytes, count)
## Source
path:line - <what this line does to cause it>
## Proof
<the second observation that confirmed it> | not confirmed: <why>
Skipped: none
```

End with the `Skipped:` list: each step you did not do, with the reason (for example: "5: no paired capture and no live process"), or `Skipped: none`.
