---
when: a change touched a public surface (command, flag, option, API, config, file layout) and the docs may be stale
input: the diff against the base, the commits, the docs of the repo
returns: the factual fixes made, the coverage map with its gaps, and the questions for the person
---

## Goal

Keep the docs true after a change. Fix the facts that the diff proves wrong, and show the gaps and the judgment calls to the person.

## Steps

1. Pin the change: the diff against the merge base, the commits and the changed files. List each public item that is new, changed, renamed or removed: a command, a flag, an option, an environment variable, an endpoint, an exported function, a config key, a file that a user edits. Done when each item is on the list with its `path:line`.
2. Find the docs: the README, the docs folder, the agent instructions files, CONTRIBUTING, ARCHITECTURE, the docstrings of public items, the help text and the examples. Done when each doc file is listed.
3. Build the coverage map: for each item, the doc that covers it in each mode. An item with no coverage is a critical gap. An item with reference only is a common gap. Done when each item has a row:

   ```
   item          reference      how-to         tutorial  explanation
   --dry-run     README#flags   -              -         -
   ```

4. Check the drift. Search the docs for each renamed or removed name, and for each old path, command and default. Check each diagram (ASCII, Mermaid) for parts that were renamed, split, moved or removed. Done when each old name has no hit in the docs, or each hit is on the fix list.
5. Sort each needed change. Factual: a path, a count, a flag, a table row, a link, an example that no longer matches the code. Judgment: narrative, positioning, a design rationale, the security model, a removed section, a new section, a diagram, or a rewrite of more than about 10 lines. Done when each change has one of the two classes.
6. Apply the factual changes. Read the whole file before you edit it. Keep each edit small and in the voice of the file. Done when each factual change is made and has one note line, for example "README: added --dry-run to the flags table; job count 7 -> 9".
7. Run each example that you changed or that names a changed item. Done when each one runs with the output that the doc shows, or is listed as untested with the reason.
8. Check across docs. One fact in two docs must agree: keep one home and link to it from the other. Each doc is reachable from the README or the agent instructions file. Done when no contradiction is left, or each one left is a question for the person.
9. Do not write missing pages in this job. Put each critical gap in the report as work for `docs#write`. Put each judgment change in the report as a question, with your proposal. Done when each gap and each judgment change is in the report.

## Stop

When the change touched no public surface, report `Docs: no public change` and edit nothing. Do not edit a changelog entry in this job: that is `ship#release`.

## Report

```
Fixed:
- <file>: <what changed>
Coverage map:
<the table of step 3>
Gaps: critical: <items> | common: <items> | none
Drift: <doc or diagram>: <old name> | none
Ask: <file>: <decision> (proposal: <text>) | none
```

End with the `Skipped:` list: each step you did not do, with the reason. Write `Skipped: none` when you did every step.
