---
when: a change ships and needs a version number, a changelog entry and release notes
input: the commits and the diff since the last release, the changelog, the version files, the release rules of the repo
returns: the version bump, the changelog entry and the release notes
---

## Goal

Tell users what changed, in their words, with a version number that follows the rule of the repo. The changelog is the release record: an entry that is regenerated or replaced loses facts that nobody notices until after the release.

## Steps

1. Find the rules of the repo: the version source (a VERSION file, pyproject.toml, package.json, Cargo.toml, a git tag), the bump rule (semantic versioning, calendar versions, a release doc, the notes of past releases), and the changelog file with its format (headings, a fragments folder). Done when each of the three is named with its file, or is "none". With no changelog, do not create one. With no version source, there is no bump.
2. List every commit since the last release (`git log <last tag>..HEAD --oneline`) and read the diff. Done when the commit list is your checklist and you know its count.
3. Group the commits by their effect on users: Added, Changed, Fixed, Removed, or the headings of the repo. A commit with no user effect gets no entry: a merge, a version bump, a test, a fix to work in the same release. Done when each commit is in one group or marked "no user effect".
4. Write one entry for each user-visible change, in the words of a user: what the user can do now, or what no longer goes wrong. Write no tracker codes, no internal file names and no "refactored". A breaking change says what the user must do. Done when each entry says what changed and why the user cares, and each breaking change has its upgrade line.
5. Decide the bump from the rule of the repo, not by a guess. With semantic versioning: a breaking change is major, a new feature is minor, the rest is patch (before 1.0, follow what the repo says). When the rule is not clear, or the bump is major, the person decides: propose one with the reason. Done when the bump names the rule it follows, or is a question for the person.
6. Edit the changelog. Add the entry where the format says: under `## [Unreleased]`, or under a new version heading with the date of today. Use exact replacements; do not rewrite the file. Do not change, reorder or delete an existing entry: report an old entry that looks wrong. Done when the changelog diff only adds lines, or only moves the Unreleased entries under the new version.
7. Cross-check. Each user-visible commit of step 2 has an entry. The version in the changelog is the version in each version file that the repo keeps in step. Done when no commit is missing and the versions agree.
8. Write the release notes: the same entries, the most important first, with the upgrade steps of each breaking change. Do not tag, publish or create a release unless the task says so. Done when the notes are in the report.

## Stop

When no commit has a user-visible effect, report `No release needed` and change nothing.

## Report

```
Version: <old> -> <new> (<rule>) | question: <proposal> (<reason>)
Changelog: <file>: <n> entries added | none in this repo
Release notes:
<notes>
Warnings: <old entry that looks wrong | version file that disagrees> | none
```

End with the `Skipped:` list: each step you did not do, with the reason. Write `Skipped: none` when you did every step.
