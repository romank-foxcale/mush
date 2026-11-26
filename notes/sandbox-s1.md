---
kind: decision
status: active
summary: Agent calls run in a hardened container on an internal network; a pinned squid container is the only way out and allows only listed hosts. Proved on Windows (S1, 2026-11-26).
evidence: [spikes/sandbox/run.py, spikes/sandbox/Dockerfile, spikes/sandbox/squid.conf, .github/workflows/ci.yml]
---

S1 (plan `plans/v0.md`) tested the sandbox before WP3 builds it. `spikes/sandbox/run.py checks` runs the limit checks and makes no model call. `run.py agents` makes a reader call and a writer call for each CLI.

## Design that passed

- Image: `node:22-bookworm-slim` pinned by digest, with `claude` 2.1.319 and `codex` 0.163.0 from npm, and `cursor-agent` 2026.11.22-e9042b2 from its tarball, checked by sha256. It runs as user `node` (uid 1000).
- Each call has a read-only root, tmpfs for `/tmp` and the home folder, `--cap-drop ALL`, `no-new-privileges`, and limits on pids, memory and CPU. The only mount is the trail: read-only for readers, read-write for writers.
- Network: the agent container is on a `--internal` Docker network. Squid 6.13 (`ubuntu/squid`, pinned by digest) is on that network and on an outer network. `HTTPS_PROXY` and `HTTP_PROXY` point to squid. Squid allows only the hosts in its allow list (`dstdomain -n`), and only ports 443, 8000 and 8787. It allows `CONNECT` to the same ports. S2 added 8000 and 8787, for Codex's WebSocket to Headroom (`notes/headroom-s2.md`).
- Logins: mush copies each login file into the run's temp folder and mounts it read-only at `/run/mush/login`. At start the container copies it into its tmpfs home. Mounting the file directly at its home path makes the parent folder root-owned, and then Codex fails with "Permission denied".

## Results on the user's Windows machine (Docker Desktop 29.9.3)

| Check | Result |
|---|---|
| Headroom through the proxy | HTTP 200 |
| Other host, IP literal, plain HTTP to another host | 403 from squid |
| Direct route out, or to the host, without the proxy | none (curl rc 7 and 6); external DNS does not resolve |
| Writer writes in the trail | yes |
| Writes to `../`, a sibling folder, `/etc` and a junction target | all denied; nothing written on the host |
| Symlinks | not tested on Windows: they need Developer Mode. Tested on CI Linux. |
| Reader writes to the trail | denied (read-only file system) |
| Timeout | `docker kill` ends the container and its two child processes in about 5 s |
| claude reader and writer | pass (2–4 s), model calls through Headroom (`POST /v1/messages` 200) |
| codex reader and writer | pass (5–8 s), through `chatgpt.com` |
| cursor reader and writer | pass (11–33 s), through `api2.cursor.sh` |

## How each CLI logs in

| CLI | Login | In the container |
|---|---|---|
| claude | `~/.claude/.credentials.json` (OAuth) on Windows and Linux. On macOS the login is in the Keychain, so a Mac needs a token variable. Not tested. | `ANTHROPIC_BASE_URL` set to Headroom |
| codex | `~/.codex/auth.json` | direct to `chatgpt.com` in S1 |
| cursor | `~/.config/cursor/auth.json` (only in WSL on this machine; read with `wsl -- cat`) | direct to `*.cursor.sh` in S1 |

## Limits and debt

- In S1 only, Codex and Cursor reach their own hosts (`.openai.com`, `.chatgpt.com`, `.cursor.sh`, `.cursor.com`): user decision, 2026-11-26. S2 settled this: Codex goes through Headroom, and Cursor goes direct (`notes/headroom-s2.md`).
- Blocked side traffic that did not break a call: Claude to `api.anthropic.com` (about 20 requests per run), Codex to `*.oaiusercontent.com`, npm to `registry.npmjs.org`, and Cursor to `http://localhost/getRepositoryInfo`. WP3 must set `NO_PROXY=localhost`.
- ~~A refreshed token is lost when the container stops.~~ Settled in WP3 (plan D12): mush writes a refreshed login back when the host file did not change during the call.
- The provider sandbox cannot run as a second layer. The Codex `read-only` sandbox needs `bwrap`, and `bwrap` needs user namespaces, which the container does not give with `--cap-drop ALL`. D1 does not change: the provider sandboxes stay off.
- Squid refuses a list that has both `x` and `.x`. The allow list must hold `.x` only.
- On Docker Desktop, `host.docker.internal` reaches the host's loopback. Do not override it with `--add-host ...:host-gateway`, because then Headroom on `127.0.0.1` is not reachable. Linux engines need that alias.
- ~~The apt packages are not pinned.~~ Settled in WP3: `mush/sandbox/image/Dockerfile` installs them from a fixed Debian snapshot (M20).
