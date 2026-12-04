# Plan: links between notes and a size limit for each note

Status: agreed 2026-12-04; built in one PR. Design in `SPEC.md` § Notes.

## Why

Notes are the memory of the team. SPEC already keeps the prompt small: agents get only the rules of the areas they touch, `AGENTS.md` lists one line per rule, and the napkin has at most 40 lines. Two gaps are left:

1. **Notes stand alone.** A rule often depends on a decision, and a debt often waits for a decision. Now an agent sees the rule but does not know that the decision exists. Only `superseded_by` links two notes.
2. **A note can grow without a limit.** The summary goes into every role prompt of its area. A long summary costs tokens in each call, and a long body is read in full when an agent opens it. Memory that grows without a limit is the reason agents start to skip or forget rules.

The goal is a small graph: notes are the nodes, `related` links are the edges. An agent loads one note and sees its links. It follows a link only when its work needs it.

## Decisions

| # | Decision | Rejected alternative |
|---|---|---|
| N1 | A new optional key `related: [notes/x.md, ...]`: note paths from the workspace root, as in `superseded_by`. | `[[name]]` links in the body: two places to look, and harder to validate. A typed edge (`depends_on`, `blocks`): more keys, and the body already says why. |
| N2 | Back links are computed when the notes load, never stored. A link in one note is enough for both notes to show it. | Links written on both sides: the two sides drift apart. |
| N3 | One hop only. A rule line in a prompt or in `AGENTS.md` names its linked notes by path; mush does not put their text into the prompt. | Load the linked notes into the prompt: the prompt grows with the graph, which is the problem this plan solves. |
| N4 | `mush notes <path>` shows one note: its fields, its body, and its links in both directions with their summaries. `mush notes [area]` stays the index. | A graph viewer in mush: Understand-Anything or another tool can draw the graph from the same files. |
| N5 | Size limits in `[notes]`: `max_summary_chars` (default 160) and `max_body_bytes` (default 2048). Above a limit, validation warns and names the note; it does not refuse. | An error: existing notes would break `mush sync` after an upgrade. |
| N6 | Validation errors: a `related` path that is not a note, a link to the note itself. Validation warnings: a link to a superseded note (link its successor), a note above a size limit. | Silent links: a broken link makes the graph lie. |
| N7 | The `note` role drafts `related` when the new note depends on an existing note, after the person's yes, like every other field. | Links only by hand: people forget them. |

## Steps

1. `mush/notes.py`: add `related` to `KEYS`; parse it as a list; compute back links in `load` (a `links` and a `linked_from` field on `Note`).
2. `validate`: the N6 errors; a new `warnings()` for N5 and N6 warnings, printed by `mush notes`, `mush sync` and `mush check`, as `evidence_changed` is now.
3. `render`: a rule with links gets ` see also: notes/a.md, notes/b.md` after its path. The `short` form of `AGENTS.md` stays as it is.
4. `mush notes <path>`: the N4 view. An argument that ends in `.md` is a path; any other argument is an area.
5. `mush/config.py`: `[notes] max_summary_chars` and `max_body_bytes`, whole numbers of 1 or more.
6. `mush/roles/note.md`: the drafter may propose `related` from the note index it gets.
7. `SPEC.md` § Notes: the `related` key in the example, the one-hop rule, the size limits and the new view.

## Tests

- A `related` path that is not a note, and a link to the note itself, are errors.
- A back link appears on the other note without a write.
- A link to a superseded note and a note above each limit give one warning each, and `mush sync` still writes.
- A rule line with links names them; the text of a linked note is not in the role prompt.
- `mush notes notes/x.md` shows the links in both directions; `mush notes <area>` is unchanged.
- The config keys refuse 0 and text.

## Not in this plan

- Embeddings, a graph database or a search index. The notes stay plain Markdown files in git.
- A size limit for the whole `notes/` folder. Area scope and the one-line index already keep the prompt bounded.
- Links from the napkin. A lesson seen twice becomes a note, and links start there.

## Done

- All 7 steps. One addition: a superseded note keeps its own links, but they do not show as back links on the notes it names (history, not a current link).
- Tests in `tests/test_notes.py` and `tests/test_config.py`.

## Not done yet

- Not run with real agents: the `note` role was not asked to propose `related` in a real run.
