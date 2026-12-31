"""The image of a writer: the tools of the repo's gate plus the agent CLIs (SPEC: Sandbox).

An agent that cannot run the tests works blind. So a writer of a repo with a docker gate gets that gate's image, with
the CLIs of the mush agent image added in /opt/mush. That folder is last on PATH: the gate's own tools always win. The
mounts, the network and the rights of the call stay those of a writer.

A gate image that cannot carry the CLIs (another C library, no bash) is found by a short trial, and the writer then
gets the plain agent image.
"""

from __future__ import annotations

import hashlib
import tempfile
from pathlib import Path

from mush.sandbox import clean
from mush.sandbox.engine import AGENT_PLATFORM, LABEL, Engine, SandboxError

REPO = "localhost/mush-writer"
PLACE = "/opt/mush"
CLIS = ("claude", "codex", "cursor-agent")
# --link keeps a copied layer independent of its base, so all writer images share one copy of the CLIs
DOCKERFILE = f"""FROM {{agent}} AS mush
USER root
RUN mkdir -p {PLACE}/bin {PLACE}/lib/node_modules \\
 && cp -a /usr/local/lib/node_modules/@anthropic-ai /usr/local/lib/node_modules/@openai {PLACE}/lib/node_modules/ \\
 && cp -a /opt/cursor-agent {PLACE}/cursor-agent \\
 && cp /usr/local/bin/node /usr/local/bin/uv /usr/bin/git /usr/bin/rg {PLACE}/bin/ \\
 && cp -P /usr/local/bin/claude {PLACE}/bin/claude \\
 && ln -s ../cursor-agent/cursor-agent {PLACE}/bin/cursor-agent \\
 && printf '#!/bin/sh\\nexec {PLACE}/bin/node {PLACE}/lib/node_modules/@openai/codex/bin/codex.js "$@"\\n' > {PLACE}/bin/codex \\
 && chmod 0755 {PLACE}/bin/codex

FROM {{gate}}
USER root
COPY --link --from=mush {PLACE} {PLACE}
COPY --link --from=mush /usr/local/bin/mush-entry /usr/local/bin/mush-entry
ENV PATH="${{{{PATH}}}}:{PLACE}/bin"
USER 1000:1000
WORKDIR /trail
CMD []
ENTRYPOINT ["/usr/local/bin/mush-entry"]
"""


def tag_for(agent: str, gate_id: str) -> str:
    text = DOCKERFILE + agent + gate_id
    return f"{REPO}:{hashlib.sha256(text.encode()).hexdigest()[:12]}"


def trial(eng: Engine, tag: str) -> str:
    """'' when every CLI and git start in the image, else what failed. No network, no mounts, no login."""
    script = "for x in " + " ".join((*CLIS, "git", "rg")) + '; do "$x" --version >/dev/null 2>/tmp/e || { echo "$x: $(head -c 300 /tmp/e)"; exit 1; }; done'
    result = eng.run("run", "--rm", "--label", LABEL, *clean.owner_args(), "--network", "none", "--read-only", "--cap-drop", "ALL", "--tmpfs", "/tmp:rw,exec",
                     "--tmpfs", "/home/node:rw,exec,mode=1777", "-e", "HOME=/home/node", *eng.user_args(), tag,
                     "sh", "-c", script, check=False, timeout=180)
    return "" if result.returncode == 0 else (result.stdout + result.stderr).strip()[-400:] or f"exit code {result.returncode}"


def ensure(eng: Engine, agent: str, gate_ref: str) -> str:
    """The writer image on this gate image; built once per agent image and gate image. SandboxError: it cannot be."""
    gate_id = eng.run("image", "inspect", "--format", "{{.Id}}", gate_ref).stdout.strip()
    tag = tag_for(agent, gate_id)
    if eng.run("image", "inspect", tag, check=False).returncode != 0:
        base = f"{REPO}-base:{gate_id.removeprefix('sha256:')[:12]}"   # FROM takes a name, not an image id
        eng.run("tag", gate_id, base)
        with tempfile.TemporaryDirectory(prefix="mush-writer-") as empty:
            file = Path(empty) / "Dockerfile"
            file.write_text(DOCKERFILE.format(agent=agent, gate=base), encoding="utf-8", newline="\n")
            eng.run("build", "--platform", AGENT_PLATFORM, "--label", LABEL, "-t", tag, "-f", str(file), empty, timeout=1800)
        if problem := trial(eng, tag):
            eng.run("rmi", tag, check=False)
            raise SandboxError(f"the agent CLIs do not start on the gate image: {problem}")
    clean.mark_used(tag)
    return tag
