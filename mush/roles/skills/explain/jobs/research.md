---
when: the answer lives in outside sources - official docs, specs, standards, upstream source code or first-party APIs - and not in this repository
input: the question, what the answer is for, the places the repository keeps notes
returns: findings from primary sources, each claim with the URL opened in this run, the expert terms of the field, the open questions; saved as one notes file when the step can write
---

## Goal

Answer a question from the sources that own the facts, so that a plan or a change rests on what is true now and not on what a model remembers. A claim with a URL that you did not open, or a blog post that repeats the docs, is how wrong facts reach code.

## Steps

1. **Frame the question.** Restate the question and what the answer is for. When it can name more than one problem, list the two or three problems it could be, each with the term that names it, and pick the most likely one with the reason. Done when one question, its purpose and its terms are written.
2. **Name the expert terms.** Give the terms that people in the field use for this problem, ranked by how much each changes the answer, each with one plain sentence. These are your search terms and the reader's vocabulary. Done when each term has a meaning and you know which source defines it.
3. **Find the primary sources.** Find the source that owns each fact: the official docs, the spec or standard, the upstream source code at a named version, the first-party API reference, the changelog. A secondary write-up is a lead to its primary source, not a source. Done when each fact you need has a primary source, or is named as a gap.
4. **Open and read each source.** Open each URL in this run and read the part that holds the fact. Note the version or date the source applies to. Cut each citation you could not open or that does not say what you need. When you have no web access, say so in the first line; do not answer from memory as if it were a source. Done when each citation is a URL you opened, with the version or date.
5. **Write the findings.** Write each claim in one or two sentences with its citation. Mark a claim that you derive from two sources as "inference". Note each place where sources disagree, and which one you trust and why. Done when no claim is without a citation or the mark.
6. **Save the file.** Save the findings as one Markdown file where the repository already keeps such notes (for example `notes/` or `docs/research/`); follow its naming. When the step cannot write, return the file text and the path you propose. Done when the file exists and its path is in the report, or the text and the proposed path are in the reply.

## Stop

Stop when the question has an answer with citations, or when the sources do not answer it. Then say which source could, and do not fill the gap from memory. Do not research neighbouring questions; list them as open questions.

## Report

```
**Answer:** <one or two sentences, with the main citation>
**File:** <path saved, or "not saved: <reason>; proposed path <path>">
## Terms
- <term>: <one sentence>
## Findings
- <claim> (<URL>, <version or date>)
## Disagreements
- <source A> vs <source B>: <which one you trust and why>
## Open questions
- <question>: <which source could answer it>
```

End with the `Skipped:` list: each step you did not do, with the reason, or `Skipped: none`.
