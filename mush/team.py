"""Mushers and areas: who am I, which area a file belongs to, who leads it, and where a decision escalates.

A location is (repo, path). In a single-repo workspace the repo part is ignored; in a hub, an area applies to its
own `repo`, else the repo of the area it sits `in`, else the hub repo itself (repo None).
"""

from __future__ import annotations

import difflib
import os
import subprocess
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

WORKSPACE = "workspace"


@dataclass(frozen=True)
class Area:
    name: str
    lead: str | None  # None: the lead of the parent area, then the workspace lead
    parent: str | None  # None: the workspace
    repo: str | None
    prefixes: tuple[str, ...]  # "" means the whole repo


def _prefix(path: str) -> str:
    return path.replace("\\", "/").strip("/")


def _covers(prefix: str, path: str) -> bool:
    return prefix == "" or path == prefix or path.startswith(prefix + "/")


@dataclass(frozen=True)
class Identity:
    name: str | None  # a musher id, or with no [mushers] the git user name
    how: str  # how it was found, or why it was not


def whoami(data: dict[str, Any], env: dict[str, str] | None = None,
           gh_login: Callable[[], str | None] | None = None,
           git_name: Callable[[], str | None] | None = None) -> Identity:
    """MUSH_ME, else the musher whose github is the gh login, else whose id is user.name or one of its words."""
    env = os.environ if env is None else env
    gh_login = gh_login or _gh_login
    git_name = git_name or _git_name
    mushers: dict[str, dict[str, Any]] = data.get("mushers", {})
    me = env.get("MUSH_ME")
    if not mushers:
        if me:
            return Identity(me, "MUSH_ME")
        name = git_name()
        return Identity(name, "git user.name") if name else Identity(None, "no MUSH_ME and no git user.name")
    if me:
        return Identity(me, "MUSH_ME") if me in mushers else Identity(None, f"MUSH_ME '{me}' is not in [mushers]")
    login = gh_login()
    if login:
        found = [m for m, v in mushers.items() if str(v.get("github", "")).lower() == login.lower()]
        if len(found) == 1:
            return Identity(found[0], f"gh login {login}")
    name = git_name()
    if name:
        words = {name.lower(), *name.lower().split()}
        found = [m for m in mushers if m.lower() in words]
        if len(found) == 1:
            return Identity(found[0], f"git user.name '{name}'")
        if len(found) > 1:
            return Identity(None, f"git user.name '{name}' matches several mushers: {', '.join(sorted(found))}")
    return Identity(None, "no musher matches MUSH_ME, the gh login or git user.name; set MUSH_ME")


def _run(command: list[str]) -> str | None:
    try:
        result = subprocess.run(command, capture_output=True, text=True, encoding="utf-8", errors="replace",
                                timeout=15, check=False)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return (result.stdout.strip() or None) if result.returncode == 0 else None


def _gh_login() -> str | None:
    return _run(["gh", "api", "user", "--jq", ".login"])


def _git_name() -> str | None:
    return _run(["git", "config", "user.name"])


class Team:
    def __init__(self, data: dict[str, Any], git_name: Callable[[], str | None] | None = None):
        self.data = data
        self.mushers: dict[str, dict[str, Any]] = data.get("mushers", {})
        self.hub = bool(data.get("repos"))
        raw: dict[str, dict[str, Any]] = data.get("areas", {})

        def repo_of(name: str) -> str | None:
            area = raw[name]
            return area.get("repo") or (repo_of(area["in"]) if "in" in area else None)

        self.areas = {name: Area(name, a.get("lead"), a.get("in"), repo_of(name),
                                 tuple(_prefix(p) for p in a.get("paths", [])) or ("",))
                      for name, a in raw.items()}
        self._git_name = git_name or _git_name

    # hierarchy

    def workspace_lead(self) -> str | None:
        lead = self.data.get("workspace", {}).get("lead")
        if lead:
            return lead
        if len(self.mushers) == 1:
            return next(iter(self.mushers))
        if not self.mushers:
            return self._git_name()
        return None

    def lead(self, area: str | None) -> str | None:
        """The lead of an area: its own `lead`, else the lead of the nearest parent that has one, else the workspace lead."""
        while area is not None:
            if self.areas[area].lead:
                return self.areas[area].lead
            area = self.areas[area].parent
        return self.workspace_lead()

    def chain(self, area: str | None) -> list[str | None]:
        """The area, its parents, and finally the workspace (None)."""
        out: list[str | None] = []
        while area is not None:
            out.append(area)
            area = self.areas[area].parent
        return [*out, None]

    def children(self, area: str | None) -> list[str]:
        return sorted(n for n, a in self.areas.items() if a.parent == area)

    # ownership

    def owner(self, repo: str | None, path: str) -> str | None:
        """The most specific area for a file: the longest matching path prefix; None is the workspace."""
        path = _prefix(path)
        best: tuple[int, str] | None = None
        for name, area in self.areas.items():
            if self.hub and area.repo != repo:
                continue
            for prefix in area.prefixes:
                if _covers(prefix, path):
                    score = len(prefix.split("/")) if prefix else 0
                    if best is None or score > best[0]:
                        best = (score, name)
        return best[1] if best else None

    def escalate(self, areas: set[str | None]) -> str | None:
        """The lowest area that contains all the given areas: its lead decides a change that spans them."""
        chains = [self.chain(a) for a in areas]
        if not chains:
            return None
        common = set(chains[0]).intersection(*chains[1:])
        return next(a for a in chains[0] if a in common)

    def approver(self, files: list[tuple[str | None, str]]) -> tuple[str | None, str | None]:
        """(area, lead) that must approve a change to these files."""
        area = self.escalate({self.owner(repo, path) for repo, path in files})
        return area, self.lead(area)

    # output

    def problems(self, me: Identity) -> list[str]:
        out = []
        if me.name is None:
            out.append(f"who am I: unresolved ({me.how})")
        if self.workspace_lead() is None:
            out.append("workspace lead: unresolved; set [workspace] lead")
        return out

    def tree(self, title: str, me: Identity) -> str:
        def label(area: str | None) -> str:
            lead = self.lead(area) or "?"
            mark = " (you)" if me.name is not None and lead == me.name else ""
            return f"{lead}{mark}"

        lines = [f"{title} ─ {label(None)}"]

        def walk(parent: str | None, indent: str) -> None:
            kids = self.children(parent)
            for i, kid in enumerate(kids):
                last = i == len(kids) - 1
                lines.append(f"{indent}{'└── ' if last else '├── '}{kid} ─ {label(kid)}")
                walk(kid, indent + ("    " if last else "│   "))

        walk(None, "")
        lines.append(f"you: {me.name or '?'} ({me.how})")
        lines.extend(f"problem: {p}" for p in self.problems(me))
        return "\n".join(lines)

    def as_json(self, me: Identity) -> dict[str, Any]:
        def github(name: str | None) -> str | None:
            return self.mushers.get(name, {}).get("github") if name else None

        return {
            "me": {"name": me.name, "how": me.how, "github": github(me.name)},
            "workspace": {"lead": self.workspace_lead(), "github": github(self.workspace_lead()),
                          "areas": self.children(None)},
            "areas": {n: {"lead": self.lead(n), "github": github(self.lead(n)), "parent": a.parent, "repo": a.repo,
                          "paths": [p for p in a.prefixes if p], "areas": self.children(n),
                          "leads_chain": [self.lead(x) for x in self.chain(n)]}
                      for n, a in sorted(self.areas.items())},
            "problems": self.problems(me),
        }

    def codeowners(self, repo: str | None) -> str:
        """CODEOWNERS for one repo (None: the single repo). Later lines win, so wider areas come first."""

        def owner(name: str | None) -> str | None:
            login = self.mushers.get(name, {}).get("github") if name else None
            return f"@{login}" if login else None

        lines = ["# Generated by `mush team --codeowners` from mush.toml [areas]; edit mush.toml, not this file."]
        rules: list[tuple[int, str, str | None, str]] = []
        rules.append((-1, "*", owner(self.workspace_lead()), WORKSPACE))
        for name, area in self.areas.items():
            if self.hub and area.repo != repo:
                continue
            for prefix in area.prefixes:
                pattern = f"/{prefix}/" if prefix else "*"
                rules.append((len(prefix.split("/")) if prefix else 0, pattern, owner(self.lead(name)), name))
        for _, pattern, login, name in sorted(rules, key=lambda r: (r[0], r[1])):
            lead = self.lead(None if name == WORKSPACE else name)
            lines.append(f"{pattern} {login}" if login else f"# {pattern}: area {name}, lead {lead or '?'} has no github login")
        return "\n".join(lines) + "\n"


CODEOWNERS_PLACES = (".github/CODEOWNERS", "CODEOWNERS", "docs/CODEOWNERS")


def codeowners_file(repo_root: Path) -> Path:
    """The CODEOWNERS file GitHub would read, or .github/CODEOWNERS when there is none."""
    for place in CODEOWNERS_PLACES:
        if (repo_root / place).is_file():
            return repo_root / place
    return repo_root / CODEOWNERS_PLACES[0]


def diff(path: Path, new: str, label: str) -> str:
    old = path.read_text(encoding="utf-8-sig") if path.is_file() else ""
    return "".join(difflib.unified_diff(old.splitlines(keepends=True), new.splitlines(keepends=True),
                                        f"a/{label}", f"b/{label}"))
