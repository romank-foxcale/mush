---
kind: decision
status: active
summary: A collect call through claude.ai connectors runs in the sandbox with no mount; it needs Headroom, api.anthropic.com and mcp-proxy.anthropic.com, and no host of the connected app (S3, 2026-11-26).
evidence: [spikes/collect/run.py, spikes/sandbox/run.py]
---

S3 (plan `plans/v0.md`) ran the Trello read probe from the S1 sandbox on the user's Windows machine. The command was `claude -p --setting-sources user --permission-mode dontAsk --allowedTools mcp__claude_ai_Trello__trelloReadMember --output-format stream-json --verbose`, with `ANTHROPIC_BASE_URL` set to Headroom, no mount, and the login file copied in as in S1.

| Allowed hosts besides Headroom | Result |
|---|---|
| `.trello.com` | The tool fails. Claude Code cannot load the connector list: squid blocks `api.anthropic.com`, and no request goes to Trello. |
| `api.anthropic.com`, `mcp-proxy.anthropic.com` | Pass in 9 s and 4 turns. `trelloReadMember` returns data. `trelloSearch`, which is not in the allow list, is in `permission_denials`. |

What this means for WP10:

- For `via = "claude"`, the "connector hosts" are `api.anthropic.com` (connector list and login) and `mcp-proxy.anthropic.com` (tool calls). The connected app's own host (`mcp.trello.com`) is never reached from the container. Claude's model calls still go through Headroom.
- `ToolSearch` runs without being in `--allowedTools`. Claude Code needs it to load the schemas of the connector tools. It only loads schemas and calls no tool.
- `trelloReadMember get_me` returns no board count. The probe only checks that the allowed tool returns data and that the other tool is denied. It keeps no names, titles or text (M17).
- A blocked request to `http-intake.logs.us5.datadoghq.com` (telemetry) did not break the call. WP3 can turn this telemetry off with an environment variable.

Limit: an agent in a collect call can reach `api.anthropic.com` directly, and that traffic does not go through Headroom. The risk is small, because the call has no mount and only the connector's read tools. WP10 keeps this.
