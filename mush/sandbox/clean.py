"""Clean up the container engine after the work: what no mush run uses anymore goes, after the person's yes.

Ownership: each mush process that starts containers holds a lock file, ~/.mush/live/<token>.lock, for its whole life,
and labels its containers and networks `mush.owner=<token>`. A lock that another process can take means its owner
ended, so its containers and networks are left over. Items from before the owner label (no token) count as left over
after LEGACY_HOURS. Containers and networks of a live run are never touched.

What a clean removes:
- left-over mush containers (with their anonymous volumes) and networks, and the gate services on those networks
- unused anonymous volumes and untagged images (any tool: nothing can use them again)
- mush images not used for `image_days` (default 14), never the current agent image
- build cache not used for `cache_days` (default 7), offered once every cache_days; docker only. A gate built in
  the last week stays fast.

`[clean] after_run` ("ask", the default; "yes"; "no") says what happens after a verb that used the engine.
"""

from __future__ import annotations

import json
import os
import re
import time
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

from mush.sandbox.engine import LABEL, OWNER_KEY, Engine, image_tag

STATE = Path.home() / ".mush"
LEGACY_HOURS = 6  # a mush container or network with no owner token is left over after this
DEFAULTS = {"after_run": "ask", "cache_days": 7, "image_days": 14}
ASK_BYTES = 1024**3  # cache or images below this alone are not worth a question

_owner: tuple[str, object] | None = None


# ------------------------------------------------------------ ownership


def _lock(handle) -> None:
    handle.seek(0)
    if os.name == "nt":
        import msvcrt

        msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
    else:
        import fcntl

        fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)


def _unlock(handle) -> None:
    handle.seek(0)
    if os.name == "nt":
        import msvcrt

        msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
    else:
        import fcntl

        fcntl.flock(handle.fileno(), fcntl.LOCK_UN)


def live_dir() -> Path:
    return STATE / "live"


def owner() -> str:
    """This process's token; its lock file is held until the process ends (also when it is killed)."""
    global _owner
    if _owner is None:
        live_dir().mkdir(parents=True, exist_ok=True)
        token = uuid.uuid4().hex[:12]
        handle = open(live_dir() / f"{token}.lock", "a+b")  # noqa: SIM115 (held for the life of the process)
        _lock(handle)
        _owner = (token, handle)
    return _owner[0]


def owner_args() -> list[str]:
    return ["--label", f"{OWNER_KEY}={owner()}"]


def alive(token: str) -> bool:
    """True when the process with this token still runs. A dead owner's lock file is removed."""
    path = live_dir() / f"{token}.lock"
    if not re.fullmatch(r"[0-9a-f]{12}", token) or not path.is_file():
        return False
    try:
        handle = open(path, "a+b")  # noqa: SIM115
    except OSError:
        return True
    try:
        _lock(handle)
    except OSError:
        handle.close()
        return True
    _unlock(handle)
    handle.close()
    path.unlink(missing_ok=True)
    return False


# ------------------------------------------------------------ image use


def _uses_file() -> Path:
    return STATE / "images.json"


def _uses() -> dict[str, float]:
    try:
        data = json.loads(_uses_file().read_text(encoding="utf-8"))
        return {k: float(v) for k, v in data.items()} if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def mark_used(tag: str) -> None:
    """Record that a run used this mush image now; the image age rule counts from the last use, not the build."""
    uses = _uses()
    uses[tag] = time.time()
    try:
        _uses_file().parent.mkdir(parents=True, exist_ok=True)
        _uses_file().write_text(json.dumps(uses, indent=1, sort_keys=True), encoding="utf-8")
    except OSError:
        pass  # a record is a hint; it never stops a run


# ------------------------------------------------------------ the plan


@dataclass
class Plan:
    containers: list[tuple[str, str]] = field(default_factory=list)  # (id, name)
    networks: list[tuple[str, str]] = field(default_factory=list)
    volumes: list[str] = field(default_factory=list)
    images: list[tuple[str, str, int]] = field(default_factory=list)  # (id, name, bytes)
    cache_due: float | None = None  # days since the last cache prune (inf: never); None: not due
    cache_args: list[list[str]] = field(default_factory=list)

    @property
    def leftovers(self) -> bool:
        return bool(self.containers or self.networks)

    @property
    def empty(self) -> bool:
        return not (self.containers or self.networks or self.volumes or self.images or self.cache_args)

    def worth_asking(self) -> bool:
        """Left-over containers or networks, 20 or more volumes, 1 GiB of images, or a cache prune that is due."""
        images = sum(size for _, _, size in self.images)
        return self.leftovers or len(self.volumes) >= 20 or images >= ASK_BYTES or bool(self.cache_args)


def settings(config_data: dict) -> dict:
    table = config_data.get("clean", {})
    return {**DEFAULTS, **(table if isinstance(table, dict) else {})}


def _created(text: str) -> float | None:
    """`2026-12-04 03:11:10 +0000 UTC` (docker) or an ISO time (podman) -> epoch seconds."""
    match = re.match(r"(\d{4}-\d\d-\d\d)[ T](\d\d:\d\d:\d\d)(?:\.\d+)?\s*([+-]\d{2}:?\d{2}|Z)?", text.strip())
    if not match:
        return None
    zone = (match[3] or "+0000").replace("Z", "+0000").replace(":", "")
    return datetime.strptime(f"{match[1]} {match[2]} {zone}", "%Y-%m-%d %H:%M:%S %z").timestamp()


def _left_over(token: str, created: str, now: float) -> bool:
    if token:
        return not alive(token)
    when = _created(created)
    return when is not None and now - when > LEGACY_HOURS * 3600


def _lines(eng: Engine, *args: str) -> list[list[str]]:
    result = eng.run(*args, check=False)
    return [line.split("\t") for line in result.stdout.splitlines() if line.strip()] if result.returncode == 0 else []


_UNITS = {"b": 1, "kb": 1000, "mb": 1000**2, "gb": 1000**3, "tb": 1000**4,
          "kib": 1024, "mib": 1024**2, "gib": 1024**3, "tib": 1024**4}


def size_bytes(text: str) -> int:
    match = re.match(r"\s*([\d.]+)\s*([kmgt]?i?b)", text.strip(), re.I)
    return int(float(match[1]) * _UNITS[match[2].lower()]) if match else 0


_AGO = {"second": 1, "minute": 60, "hour": 3600, "day": 86400, "week": 7 * 86400, "month": 30 * 86400,
        "year": 365 * 86400}


def ago_seconds(text: str) -> float:
    """`32 hours ago`, `About an hour ago`, `Less than a second ago` (docker's human times) -> seconds."""
    match = re.search(r"(\d+|an?|about an?)\s+(second|minute|hour|day|week|month|year)s?\s+ago", text.lower())
    if not match:
        return 0.0
    count = int(match[1]) if match[1].isdigit() else 1
    return count * _AGO[match[2]]


def _pruned_file() -> Path:
    return STATE / "cache-pruned"


def _cache(eng: Engine, rules: dict, now: float) -> tuple[float | None, list[list[str]]]:
    """The cache prune, once every cache_days: it removes records not used for cache_days. Its size is not known
    before: there is no dry run, and `buildx du` sizes do not tell what a prune frees (records under images in
    use stay; on 2026-12-05 du showed 7.9 GB of old private records, the prune freed 0 B). `--all` is needed:
    without it buildkit kept nearly everything (0 B, with it 2.5 GB). A size cap (`--max-used-space`,
    `--keep-storage`) freed nothing on Docker Desktop 29.9, so there is none. Returns (days since the last
    prune, the commands), or (None, []) when it is not due."""
    if eng.name != "docker":
        return None, []
    try:
        last = float(_pruned_file().read_text(encoding="utf-8").strip())
    except (OSError, ValueError):
        last = None
    days = float("inf") if last is None else (now - last) / 86400
    if days < int(rules["cache_days"]):
        return None, []
    hours = f"until={int(rules['cache_days']) * 24}h"
    return days, [["builder", "prune", "-f", "--all", "--filter", hours]]


def _mark_pruned(now: float) -> None:
    try:
        _pruned_file().parent.mkdir(parents=True, exist_ok=True)
        _pruned_file().write_text(f"{now:.0f}\n", encoding="utf-8")
    except OSError:
        pass


def plan(eng: Engine, config_data: dict, now: float | None = None) -> Plan:
    rules, now = settings(config_data), now or time.time()
    out = Plan()
    fmt = "{{.ID}}\t{{.Names}}\t{{.Label \"" + OWNER_KEY + "\"}}\t{{.CreatedAt}}"
    for cid, name, token, created in _lines(eng, "ps", "-a", "--filter", f"label={LABEL}", "--format", fmt):
        if _left_over(token, created, now):
            out.containers.append((cid, name))
    fmt = "{{.ID}}\t{{.Name}}\t{{.Label \"" + OWNER_KEY + "\"}}\t{{.CreatedAt}}"
    for nid, name, token, created in _lines(eng, "network", "ls", "--filter", f"label={LABEL}", "--format", fmt):
        if _left_over(token, created, now):
            out.networks.append((nid, name))
            for cid, cname in _lines(eng, "ps", "-a", "--filter", f"network={nid}", "--format", "{{.ID}}\t{{.Names}}"):
                if all(cid != c for c, _ in out.containers):
                    out.containers.append((cid, cname))  # a gate service of a run that ended
    out.volumes = [row[0] for row in _lines(eng, "volume", "ls", "-q", "--filter", "dangling=true",
                                            "--filter", "label=com.docker.volume.anonymous")]
    current, uses, cutoff = image_tag(), _uses(), now - int(rules["image_days"]) * 86400
    fmt = "{{.ID}}\t{{.Repository}}:{{.Tag}}\t{{.CreatedAt}}\t{{.Size}}"
    for iid, name, created, size in _lines(eng, "image", "ls", "--filter", "dangling=true", "--format", fmt):
        out.images.append((iid, "<untagged>", size_bytes(size)))
    for iid, name, created, size in _lines(eng, "image", "ls", "--filter", f"label={LABEL}", "--format", fmt):
        if name == current or name.endswith(":<none>") or any(iid == i for i, _, _ in out.images):
            continue
        last = uses.get(name) or _created(created) or now
        if last < cutoff:
            out.images.append((iid, name, size_bytes(size)))
    out.cache_due, out.cache_args = _cache(eng, rules, now)
    return out


def gb(value: int) -> str:
    return f"{value / 1000**3:.1f} GB"


def summary(p: Plan, config_data: dict) -> list[str]:
    rules = settings(config_data)
    lines = []
    if p.containers:
        lines.append(f"{len(p.containers)} left-over container(s) of mush runs that ended: "
                     + ", ".join(name for _, name in p.containers[:5]) + (" ..." if len(p.containers) > 5 else ""))
    if p.networks:
        lines.append(f"{len(p.networks)} left-over network(s) of mush runs that ended")
    if p.volumes:
        lines.append(f"{len(p.volumes)} unused anonymous volume(s) (any tool)")
    if p.images:
        lines.append(f"{len(p.images)} image(s), {gb(sum(s for _, _, s in p.images))}: untagged, or mush images not "
                     f"used for {rules['image_days']} days: "
                     + ", ".join(name for _, name, _ in p.images[:5]) + (" ..." if len(p.images) > 5 else ""))
    if p.cache_args:
        last = "never cleaned by mush" if p.cache_due == float("inf") else f"last cleaned {p.cache_due:.0f} days ago"
        lines.append(f"build cache not used for {rules['cache_days']} days (any tool; {last}; the size is known "
                     "only after the prune)")
    return lines


def apply(eng: Engine, p: Plan, say=lambda line: None) -> list[str]:
    """Remove the plan's items; returns the problems (an item in use stays and is named)."""
    problems = []

    def run(*args: str, what: str) -> str:
        result = eng.run(*args, timeout=1800, check=False)
        if result.returncode != 0:
            problems.append(f"{what}: {result.stderr.strip()[-300:]}")
        return result.stdout

    for cid, name in p.containers:
        run("rm", "-f", "-v", cid, what=f"container {name}")
    for nid, name in p.networks:
        run("network", "rm", nid, what=f"network {name}")
    for chunk in range(0, len(p.volumes), 100):
        run("volume", "rm", *p.volumes[chunk:chunk + 100], what="volumes")
    for iid, name, _ in p.images:
        run("image", "rm", iid, what=f"image {name}")
    for args in p.cache_args:
        before = len(problems)
        out = run(*args, what="build cache")
        if len(problems) == before:
            _mark_pruned(time.time())
            freed = next((line.split(":", 1)[1].strip() for line in out.splitlines()
                          if line.lower().startswith("total:")), "")
            say(f"build cache: freed {freed or 'an unknown amount'}")
    for lock in live_dir().glob("*.lock") if live_dir().is_dir() else []:
        alive(lock.stem)  # removes the lock files of ended runs
    return problems


def offer(eng: Engine, config_data: dict, confirm, say, forced: bool = False, dry_run: bool = False,
          yes: bool = False) -> int:
    """After the work: show what is unused and remove it after a yes. forced: `mush clean`, which always shows the
    plan; after a verb only a plan worth asking about is shown. Returns 0, or 1 when a removal failed."""
    rules = settings(config_data)
    if not forced and rules["after_run"] == "no":
        return 0
    p = plan(eng, config_data)
    if p.empty or not (forced or p.worth_asking()):
        if forced:
            say("nothing to clean")
        return 0
    say("Unused container engine items:\n" + "\n".join(f"- {line}" for line in summary(p, config_data)))
    if dry_run:
        return 0
    answer = True if yes or (not forced and rules["after_run"] == "yes") else confirm("Remove them?")
    if answer is None:
        say("not removed: there is no terminal to ask. An agent: show this list to the person, and run "
            "`mush clean --yes` only after their yes")
        return 0
    if not answer:
        say("not removed")
        return 0
    problems = apply(eng, p, say)
    for problem in problems:
        say(f"not removed: {problem}")
    say("removed" if not problems else "removed the rest")
    return 1 if problems else 0
