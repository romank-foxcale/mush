---
when: someone asks how a part of the code works, or where a change belongs before they make it
input: the question, the repository
returns: an explanation in five fixed parts (overview, key concepts, how it works, where things live, gotchas), each claim with its path:line; or the parts the code does not show
---

## Goal

Give a senior engineer who is new to this area a model of it that is good enough to start work in it. A fixed shape lets the reader find the same thing in the same place every time, and a `path:line` on each claim lets them check it in seconds.

## Steps

1. **Fix the scope.** Restate the question in one line: which part, which behaviour, which entry point. When it can mean two things, pick the more likely one and say so. Done when the scope line names a part of the code that exists.
2. **Find the entry points.** Find where control enters the part: a command, a route, a handler, a public function, a scheduled job. Search for the names in the question, then for their callers. Done when each entry point has a `path:line`.
3. **Trace the main path.** Follow one real call from the entry point to its result: each function it calls, the data it passes, the state it changes, the place it stops. Read the code; do not guess from names. Done when the path is a chain of `path:line` links with no gap.
4. **Name the key concepts.** List the 3 to 7 types, tables, files or terms that a reader must know to follow the path. Give each one plain sentence and the place it is defined. Done when each term in the trace is either common knowledge or in this list.
5. **Map where things live.** List the folders and files that own each part of the behaviour, and where a change of each kind belongs (a new field, a new rule, a new output). For a "where should this go" question, this is the answer: give the place and the reason. Done when each owner has a path.
6. **Find the gotchas.** Look for what surprises a newcomer: a second path that does the same thing, an order that matters, a cache, a global, a config value that changes the behaviour, a test that pins an odd case. Done when each gotcha has the `path:line` that shows it, or the list is "none found".

## Stop

Stop when the five parts are written and each claim has a source. When the part of the code does not exist, say so and name the closest match. Do not explain neighbouring parts that the question did not ask about. When the reader also asks why the code is this way, answer the how and name `explain#why` as the next move.

## Report

```
**Scope:** <the question as you understood it>
## Overview
<2-4 sentences: what the part does, for whom, and the one idea that makes it work>
## Key concepts
- <term>: <one sentence> (<path:line>)
## How it works
1. <step of the main path> (<path:line>)
## Where things live
- <path>: <what it owns>; a change of kind <x> goes here
## Gotchas
- <the surprise> (<path:line>)
```

End with the `Skipped:` list: each step you did not do, with the reason, or `Skipped: none`.
