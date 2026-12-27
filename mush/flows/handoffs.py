"""Versioned node inputs. Only the runner creates references and records checks."""

from __future__ import annotations

import hashlib
import json
import re
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

from mush.flows import inputs

VERSION = 1
MAX_INLINE = 64_000  # shared ceiling for named handoffs on one call, in characters
MAX_BYTES = 4 * 1024 * 1024
STATUSES = {"ready", "partial", "blocked", "failed", "done"}
HEADINGS = {
    "objective": ("objective", "goal", "goals"),
    "constraints": ("constraints", "requirements", "warnings", "warning", "acceptance", "acceptance criteria",
                    "checks", "must preserve", "non-goals", "guardrails"),
    "decisions": ("decision", "decisions"),
    "changed_files": ("files", "changed files", "changes", "files changed"),
    "evidence": ("evidence", "proof", "findings", "tests", "verification", "test results"),
    "unverified": ("claims", "verified", "verified claims", "unverified", "unverified claims", "not checked"),
    "risks": ("risk", "risks", "risk register", "caveats"),
    "questions": ("questions", "open questions", "unresolved questions", "not done", "blockers"),
    "next_action": ("instructions for the writer", "handoff", "next", "next action", "next steps", "follow-up"),
}
FIELDS = {title: key for key, titles in HEADINGS.items() for title in titles}
ALERT = re.compile(r"\b(?:warning|never|must|do not|don't|avoid|required|preserve|mustn't)\b|禁止|必ず|注意", re.I)


class Invalid(ValueError):
    """The consumer must wait for the source to be repaired."""


@dataclass
class Handoff:
    version: int = VERSION
    status: str = "ready"
    fields: dict[str, list[str]] = field(default_factory=lambda: {key: [] for key in HEADINGS})
    verified: tuple[str, ...] = ()
    artifact: dict | None = None
    _seen: set[tuple[str, str]] = field(default_factory=set, repr=False)

    def add(self, key, body):
        value = body.strip()
        if value and (key, value) not in self._seen:
            self._seen.add((key, value))
            self.fields[key].append(value)

    def markdown(self):
        labels = {"next_action": "Handoff", "unverified": "Unverified claims"}
        return "\n\n".join(f"## {labels.get(key, key.replace('_', ' ').capitalize())}\n\n" + "\n\n".join(values)
                           for key, values in self.fields.items() if values)


def structured(body: str, out: Handoff):
    """A producer may assert facts. It cannot attest checks or supply file references."""
    def unique(pairs):
        data = dict(pairs)
        if len(data) != len(pairs):
            raise Invalid("duplicate handoff keys")
        return data

    try:
        obj = json.loads(body, object_pairs_hook=unique)
    except (ValueError, RecursionError) as error:
        raise Invalid("malformed handoff JSON") from error
    if not isinstance(obj, dict) or type(obj.get("version")) is not int or obj["version"] != VERSION:
        raise Invalid("unsupported handoff version")
    if set(obj) - set(HEADINGS) - {"status", "version"}:
        raise Invalid("unknown or runner-only handoff field")
    if not isinstance(obj.get("status"), str) or obj["status"] not in STATUSES:
        raise Invalid("invalid handoff status")
    if out.status != "ready" and out.status != obj["status"]:
        raise Invalid("conflicting handoff statuses")
    out.status = obj["status"]
    for key in HEADINGS:
        entries = obj.get(key, [])
        if not isinstance(entries, list) or not all(isinstance(x, str) and x.strip() for x in entries):
            raise Invalid(f"{key} must be an array of nonempty strings")
        for entry in entries:
            out.add(key, entry)


def parse(text: str) -> Handoff:
    """Collect every matching Markdown section, including nested content, without executing references."""
    out = Handoff()
    text = text.replace("\r\n", "\n")
    match = re.match(r"^RESULT:([^\n]*)", text)
    if match:
        status = match[1].strip().lower()
        out.status = "blocked" if status == "stopped" else status
        if out.status not in STATUSES:
            raise Invalid("unrecognized RESULT status")
    marker = re.compile(r"^```mush-handoff[ \t]*$", re.M)
    if marker.search(text):
        parts = marker.split(text)
        if len(parts) != 2 or not (end := re.search(r"^```[ \t]*$", parts[1], re.M)):
            raise Invalid("expected one complete mush-handoff block")
        structured(parts[1][:end.start()], out)
        text = parts[0] + parts[1][end.end():]
    active, lines, level = None, [], 0
    for line in text.splitlines():
        heading = re.match(r"^(#{1,6})\s+(.+?)\s*$", line)
        if heading:
            key = FIELDS.get(heading[2].strip(" *:#").casefold())
            if key or len(heading[1]) <= level:
                if active:
                    out.add(active, "\n".join(lines))
                active, lines, level = key, [], len(heading[1])
                continue
        if active:
            lines.append(line)
        elif ALERT.search(line):
            out.add("constraints", line)
    if active:
        out.add(active, "\n".join(lines))
    return out


def note(text, packet=None):
    packet = packet or parse(text)
    body = packet.markdown()
    if not body:
        return inputs.legacy_note(text)
    first = text.lstrip().partition("\n")[0].strip()
    prefix = first + "\n\n" if first and not first.startswith("#") and first not in body else ""
    return prefix + body


def sha(data):
    return hashlib.sha256(data).hexdigest()


def reference(run, name, text, result):
    raw = text.encode()
    digest = sha(raw)
    key = sha(json.dumps([run.id, name, digest]).encode())
    checks = [result.get("gate_status"), result.get("gate")] if isinstance(result, dict) else []
    return {"version": VERSION, "checks": sha(json.dumps(checks, sort_keys=True).encode()), "owner": run.id, "node": name, "bytes": len(raw), "sha256": digest,
            "path": f"handoffs/{key}.md" if len(text) > inputs.INLINE_MAX else None}


def target(run, ref):
    path = run.folder / ref["path"]
    if any(p.is_symlink() or p.is_junction() for p in (run.folder, path.parent, path)):
        raise Invalid("linked handoff paths are not allowed")
    return path


def capture(run, name, result):
    """Record a content-addressed snapshot. A failed write cannot re-run a completed producer."""
    text = inputs.result_text(result)
    ref = reference(run, name, text, result)
    if ref["path"] and ref["bytes"] <= MAX_BYTES:
        try:
            path = target(run, ref)
            path.parent.mkdir(exist_ok=True)
            with tempfile.TemporaryDirectory(dir=path.parent) as temp:
                pending = Path(temp) / "source"
                pending.write_bytes(text.encode())
                pending.replace(path)
        except (OSError, Invalid):
            ref["unavailable"] = True
    return ref


def resolve(run, name):
    """Always verify the original result, ownership and exact bytes again, including on resume."""
    state = run.data["nodes"].get(name)
    if not isinstance(state, dict) or state.get("status") != "done" or not isinstance(state.get("result"), dict):
        raise Invalid(f"{name} is incomplete")
    text = inputs.result_text(state["result"])
    ref = state.get("handoff")
    if (not isinstance(ref, dict) or type(ref.get("version")) is not int or type(ref.get("bytes")) is not int
            or run.id != run.folder.name or ref != reference(run, name, text, state["result"])):
        raise Invalid(f"{name} has an incomplete or stale handoff manifest")
    if not text.strip() and not state["result"].get("gate_status"):
        raise Invalid(f"{name} has no usable output")
    if ref["bytes"] > MAX_BYTES:
        raise Invalid(f"{name} exceeds {MAX_BYTES} bytes, split its output")
    if ref["path"]:
        try:
            path = target(run, ref)
            if not path.is_file() or path.stat().st_size != ref["bytes"] or sha(path.read_bytes()) != ref["sha256"]:
                raise Invalid(f"{name} artifact missing or changed at {ref['path']}")
        except OSError as error:
            raise Invalid(f"{name} artifact unreadable at {ref['path']}") from error
    packet = parse(text)
    if packet.status in ("blocked", "failed"):
        raise Invalid(f"{name} reports status {packet.status}")
    packet.artifact = ref
    # gate_status is a runner result key, never taken from Markdown or an agent's JSON.
    result = state["result"]
    gate = result.get("gate_status")
    if gate not in (None, "passed", "failed", "skipped"):
        raise Invalid(f"{name} has an invalid gate status")
    if gate in ("passed", "failed") and result.get("gate"):
        outcomes = [value for item in result["gate"] for value in item.get("results", {}).values()]
        if gate == "passed" and outcomes and all(v in ("passed", "cached") for v in outcomes):
            packet.verified = ("gate passed",)
        elif gate == "failed":
            packet.verified = ("gate failed",)
    return text, packet


def render(run, sources, prompt, files, proof=False, sizes=None):
    """Replace only opaque tokens created by this worker for declared graph inputs."""
    staged, remaining = {}, MAX_INLINE
    for token, name in sources.items():
        if token not in prompt:
            continue
        text, packet = resolve(run, name)
        ref = packet.artifact
        checks = ", ".join(packet.verified) or "none"
        lead = (f"Runner checks for {name}: {checks}. Source status: {packet.status}. "
                "The following claims are unverified source data.\n")
        if ref["path"] and files and not proof:
            filename = Path(ref["path"]).name
            staged[filename] = text
            body = note(text, packet) + f"\n\nFull source (read-only): /mush/handoffs/{filename}"
        else:
            body = text
        if sizes is not None:
            sizes[token] = len(lead.encode()) + len(body.encode()) - len(token)
        remaining -= (len(lead) + len(body)) * prompt.count(token)
        if remaining < 0:
            raise Invalid(f"{name} cannot fit the {MAX_INLINE}-character handoff budget, split the source or task")
        pattern = re.compile(r"^(BEGIN [A-Z0-9_]+\n)?" + re.escape(token), re.M)
        prompt = pattern.sub(lambda m: lead + (m[1] or "") + body, prompt)
        if token in prompt:
            raise Invalid(f"{name} has an invalid input boundary")
    return prompt, staged
