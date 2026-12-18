---
when: a job file has no flow file, and the Skills tab must draw its logic as a graph
input: the text of one job file (or of a SKILL.md with no jobs) and its numbered steps
returns: the JSON of one flow file and nothing else
---

## Goal

Draw the logic of one job as a small flowchart, so a person sees how the job works at a glance. The graph shows short labels; the person clicks a node to read the full step. So the flow holds only the shape, and it draws only what the text says.

## Steps

1. Read the whole job file: the Goal, every step, the Stop and the Report. Done when you can say in one line what the job gets and what it returns.
2. Write the input node: one node of kind `input`, with what the job gets as its label. Done when the flow has exactly one input node, and it is first.
3. Write one node per step, in the order of the steps. A step is a node of kind `step` with `"step": n`, where n is its number in the list. A step that is itself a question ("Is it one line?") is a node of kind `decision` with its `step`. Done when each step number has a node.
4. Add a decision only where the text has one: "if", "when", "until", "repeat", "stop when", "keep ... or ...". Give each way out an edge label of 1-3 words ("yes", "no", "none"). Done when each decision quotes a condition that is in the text, in its `detail`.
5. Add the loops: an edge back to an earlier node where the text repeats ("repeat for the next", "after each round", "one level at a time"). Done when each loop points to a node above it.
6. Add the ends. The normal end is a node of kind `end`: the report, for example "Report: cause + fix". Where the text lets the job end without a result ("say so", "report none", "stop there"), add a node of kind `fail` with `"side": true`. Done when every path reaches an end or a fail node.
7. Shorten every label to 2-5 plain words, at most 32 characters, sentence case, no full stop. Done when no label is longer than 32 characters.

## Stop

Stop when every step has a node and every node has a path to an end. When the file has no numbered steps, draw only the input, the goal as one `step` node with a `detail`, and the end.

## Report

Reply with the JSON only: no sentence before it, no code fence. The shape:

```
{"nodes": [{"id": "in", "kind": "input", "label": "Bug report"},
           {"id": "s1", "kind": "step", "step": 1, "label": "Read the whole error"},
           {"id": "d1", "kind": "decision", "label": "Cause found?", "detail": "Stop when one cause is left."},
           {"id": "e1", "kind": "end", "label": "Report: cause + fix"},
           {"id": "f1", "kind": "fail", "side": true, "label": "No cause", "detail": "Say what was checked."}],
 "edges": [["in", "s1"], ["s1", "d1"], ["d1", "e1", "yes"], ["d1", "f1", "no"]]}
```

Node kinds: `input`, `step`, `decision`, `end`, `fail`. Ids are unique. Each edge names two ids. A node with a `step` number has no `detail`: the page shows the step text from the job file.

The flow has no `Skipped:` list, because the reply is JSON only. Skipped: none of the steps can be left out; a step with no node is a problem that the script check finds.
