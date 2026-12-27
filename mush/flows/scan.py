"""Scan a writer's diff (SPEC Enforcement): a secret in an added line blocks the run; weakened tests are flagged.

Findings name the file, the line and the kind, never the secret itself, so the run log holds no secret.
"""

from __future__ import annotations

import re
from collections import Counter
from dataclasses import dataclass, field

SECRETS = [
    ("private key", re.compile(r"-----BEGIN (?:RSA |EC |DSA |OPENSSH |PGP |ENCRYPTED )?PRIVATE KEY-----")),
    ("AWS access key", re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b")),
    ("GitHub token", re.compile(r"\b(?:gh[pousr]_[A-Za-z0-9]{36,}|github_pat_[A-Za-z0-9_]{40,})\b")),
    ("Slack token", re.compile(r"\bxox[abprs]-[A-Za-z0-9-]{10,}")),
    ("API key", re.compile(r"\bsk-(?:ant-|proj-)?[A-Za-z0-9_-]{20,}")),
    ("Google API key", re.compile(r"\bAIza[0-9A-Za-z_-]{35}\b")),
    ("credential", re.compile(r"(?i)\b[\w.-]*(?:api[_-]?key|secret|token|passw(?:or)?d)[\w.-]*[\"']?\s*[:=]\s*"
                              r"[\"']([^\"'\s]{16,})[\"']")),
]
PLACEHOLDER = re.compile(r"(?i)^(?:x+|\*+|<.*>|\$\{.*\}|\{\{.*\}\}|.*(?:example|placeholder|changeme|dummy|"
                         r"fake|your[_-]).*)$")
TEST_FILE = re.compile(r"(?i)(^|/)(tests?|__tests__|spec)/|(^|/)test_[^/]*$|_test\.\w+$|\.(test|spec)\.\w+$|"
                       r"Tests?\.\w+$")
TEST_DEF = re.compile(r"^\s*(?:async\s+)?def\s+(test\w*)|^\s*(?:it|test)\(\s*[\"'`](.+?)[\"'`]|"
                      r"^\s*func\s+(Test\w+)|^\s*(?:pub\s+)?fn\s+(test_\w+)")
SKIP = re.compile(r"pytest\.mark\.(?:skip|xfail)|pytest\.skip\(|unittest\.skip|@skip\b|\b(?:it|test|describe)\."
                  r"(?:skip|todo)\(|\bx(?:it|describe|test)\(|\bt\.Skip(?:Now|f)?\(|#\[ignore\]|@Disabled\b|"
                  r"\.only\(")
ASSERT = re.compile(r"\bassert|\bexpect\(|\.should\b|\bt\.(?:Error|Fatal)f?\(|\bself\.assert\w+\(")


@dataclass
class Change:
    path: str
    added: list[tuple[int, str]] = field(default_factory=list)  # (line number in the new file, text)
    removed: list[str] = field(default_factory=list)


def changes(diff: str, *, paths_only: bool = False) -> list[Change]:
    """The files of a unified git diff with their added and removed lines. A binary or mode-only change has no
    lines but is still listed."""
    found: list[Change] = []
    current: Change | None = None
    old_path = ""
    line_no = 0
    in_hunk = False
    # Path-only callers need just the headers, even for a multi-megabyte patch.
    lines = (m[0].rstrip("\r") for m in re.finditer(r"^(?:diff --git |--- |\+\+\+ |@@).*", diff, re.M)) if paths_only else diff.splitlines()
    for line in lines:
        if line.startswith("diff --git "):
            current = Change(line.rsplit(" b/", 1)[-1])
            found.append(current)
            in_hunk = False
        elif current is None:
            continue
        elif not in_hunk and line.startswith("--- "):
            old_path = line[4:].removeprefix("a/")
        elif not in_hunk and line.startswith("+++ "):
            new = line[4:]
            current.path = old_path if new == "/dev/null" else new.removeprefix("b/")
        elif line.startswith("@@"):
            match = re.match(r"@@ -\d+(?:,\d+)? \+(\d+)", line)
            line_no = int(match.group(1)) if match else 0
            in_hunk = True
        elif paths_only:
            continue
        elif line.startswith("+"):
            current.added.append((line_no, line[1:]))
            line_no += 1
        elif line.startswith("-"):
            current.removed.append(line[1:])
        elif line.startswith(" "):
            line_no += 1
    return found


def files(diff: str) -> list[str]:
    return sorted({change.path for change in changes(diff, paths_only=True)})


def secrets(diff: str) -> list[str]:
    """`path:line: kind` for each added line that holds a secret."""
    hits = []
    for change in changes(diff):
        for number, text in change.added:
            for kind, pattern in SECRETS:
                match = pattern.search(text)
                if match and not (match.groups() and PLACEHOLDER.match(match.group(1))):
                    hits.append(f"{change.path}:{number}: {kind}")
                    break
    return hits


def is_test(path: str) -> bool:
    return bool(TEST_FILE.search(path))


def weakened(diff: str) -> list[str]:
    """Removed tests, new skips and fewer asserts, one line each."""
    flags = []
    for change in changes(diff):
        removed_names = Counter(n for line in change.removed if (m := TEST_DEF.match(line)) for n in m.groups() if n)
        added_names = Counter(n for _, line in change.added if (m := TEST_DEF.match(line)) for n in m.groups() if n)
        gone = sorted((removed_names - added_names).elements())
        if gone:
            flags.append(f"{change.path}: removed test(s) {', '.join(gone)}")
        skips = [number for number, line in change.added if SKIP.search(line)]
        if skips:
            flags.append(f"{change.path}: new skip or only at line(s) {', '.join(map(str, skips))}")
        if is_test(change.path):
            before = sum(len(ASSERT.findall(line)) for line in change.removed)
            after = sum(len(ASSERT.findall(line)) for _, line in change.added)
            if before > after:
                flags.append(f"{change.path}: fewer asserts ({before} removed, {after} added)")
    return flags
