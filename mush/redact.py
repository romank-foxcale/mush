"""Mask values that look like secrets before mush writes text to disk (the Activity step log).

It is a safety net, not a guarantee: a secret in an unknown shape stays. Each match keeps its first 4 characters
(enough to tell two keys apart) and the rest becomes `****`.
"""

from __future__ import annotations

import re
from typing import Any

MASK = "****"

TOKENS = re.compile(
    r"(?:sk-ant-[A-Za-z0-9_-]{16,}"            # Anthropic
    r"|sk-(?:proj-)?[A-Za-z0-9_-]{20,}"        # OpenAI
    r"|gh[pousr]_[A-Za-z0-9]{20,}"             # GitHub tokens
    r"|github_pat_[A-Za-z0-9_]{20,}"
    r"|xox[abprs]-[A-Za-z0-9-]{10,}"           # Slack
    r"|AKIA[0-9A-Z]{16}"                       # AWS access key id
    r"|AIza[0-9A-Za-z_-]{30,}"                 # Google API key
    r"|eyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}"  # JWT
    r")")
BEARER = re.compile(r"(?i)\b(bearer|token)\s+([A-Za-z0-9._~+/=-]{16,})")
NAMED = re.compile(  # KEY=value, KEY: value, "key": "value" where the name says it is a secret
    r"""(?i)(["']?[A-Za-z0-9_.-]*(?:secret|password|passwd|token|api[_-]?key|access[_-]?key|private[_-]?key|auth)[A-Za-z0-9_.-]*["']?\s*[:=]\s*["']?)([^\s"',;]{6,})""")
PEM = re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*?-----END [A-Z ]*PRIVATE KEY-----", re.S)


def _keep(secret: str) -> str:
    return secret[:4] + MASK


def text(value: str) -> str:
    value = PEM.sub("-----BEGIN PRIVATE KEY-----" + MASK + "-----END PRIVATE KEY-----", value)
    value = TOKENS.sub(lambda m: _keep(m.group(0)), value)
    value = BEARER.sub(lambda m: f"{m.group(1)} {_keep(m.group(2))}", value)
    return NAMED.sub(lambda m: m.group(1) + (m.group(2) if m.group(2).endswith(MASK) else _keep(m.group(2))), value)


def deep(value: Any) -> Any:
    """The same value with every string masked (dicts and lists are copied)."""
    if isinstance(value, str):
        return text(value)
    if isinstance(value, dict):
        return {k: deep(v) for k, v in value.items()}
    if isinstance(value, list):
        return [deep(v) for v in value]
    return value
