---
kind: decision
status: active
summary: Claude and Codex agents reach their models only through Headroom; Cursor agents cannot and go direct to the Cursor hosts, the one named exception to plan D2 (S2, user decision 2026-11-26).
evidence: [spikes/headroom/run.py, spikes/sandbox/squid.conf, SPEC.md]
---

S2 (plan `plans/v0.md`) ran each CLI in the S1 sandbox on the user's Windows machine. Headroom was the only allowed host, except where the table says otherwise. The squid access log and the Headroom log (`~/.headroom/logs/proxy-8787.log` in WSL; metadata only) show where each call went.

| CLI | Setting | Result | Upstream seen in Headroom |
|---|---|---|---|
| claude | `ANTHROPIC_BASE_URL=http://<headroom>:8787` | pass, 3–4 s | `https://api.anthropic.com/v1/messages` |
| codex | env `OPENAI_BASE_URL=<headroom>/v1` | fail: Codex ignores the variable and goes to `chatgpt.com`, which squid blocks | — |
| codex | `-c openai_base_url="<headroom>/v1"` | pass, 4.7–5.6 s over WebSocket (11 s over HTTPS if WebSocket is blocked) | `/v1/responses` (WebSocket), forwarder `openai_responses_ws`; with the ChatGPT login, Headroom forwards to `https://chatgpt.com/backend-api/codex/responses` |
| cursor | `CURSOR_API_ENDPOINT=<headroom>` | fail: `cursor-agent` uses Cursor's own RPC protocol (`/aiserver.v1.*`); Headroom answers 404 | — |
| cursor | no Headroom; `.cursor.sh` and `.cursor.com` allowed | pass, 11 s | not in Headroom |

Decisions:

- The Codex adapter (WP4) sets `-c openai_base_url=...`. `headroom wrap codex` sets `OPENAI_BASE_URL`, which this Codex version ignores.
- Squid allows `CONNECT` to ports 443, 8000 and 8787. Codex opens its WebSocket to Headroom with `CONNECT`. The host allow list still applies.
- Cursor stays a supported agent (user decision, 2026-11-26). Its calls go straight to `.cursor.sh` and `.cursor.com`, so they get no compression and no Headroom log entry. WP3 gives Cursor calls these hosts and Headroom. `mush doctor` (WP4) names every Cursor agent as "direct, not through Headroom".
- In S1, Codex was allowed to reach the OpenAI hosts. That exception ends now: Codex agents get Headroom only.

Checks for `mush doctor` (WP4, M14 and M23):

- Headroom answers `/health`.
- The Anthropic upstream: `upstream.url` in the Headroom health reply.
- The Codex upstream: Headroom has no OpenAI upstream setting (`openai_api_url` is null), so it forwards a ChatGPT login to `chatgpt.com/backend-api/codex`. Doctor reports this route; it cannot be read from `/health`.

Limits:

- These results hold for Headroom 0.39.1, `claude` 2.1.319, `codex` 0.163.0 and `cursor-agent` 2026.11.22. A version change can change the routes. The image pins the versions (M20).
- Blocked side traffic that does not break a call: Claude to `api.anthropic.com`, and Codex to `chatgpt.com` and `ab.chatgpt.com`.
- Codex with an API key (not a ChatGPT login) was not tested.
