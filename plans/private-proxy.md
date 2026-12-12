# Plan: private, low-latency compression proxy

Status: draft, 2026-12-11. This plan proposes work; it does not authorize a release or claim that the targets have been met.

## Goal

Build and verify a local proxy that can replace Headroom for the user's Claude and Codex workflows. It must protect private data, add less delay, use bounded resources, and achieve net token savings close to or better than the installed Headroom on the same work. Keep task success at least as good as the direct provider route.

Test concise English, caveman-style text, and phonetic shorthand as separate research ideas. Use them only if tests show useful net savings without unacceptable loss of meaning. The proxy does not depend on their success.

## Scope and decisions

- Start with Claude's Anthropic Messages route and Codex's OpenAI Responses route, including streaming, WebSocket, subscription login routing, and the routes used by the current mush sandbox. Verify the exact client versions in S1. Cursor remains direct until its separate protocol is studied; do not claim it is covered.
- Build the first candidate in Rust. Evaluate Headroom's Rust code at a pinned revision before deciding what to reuse. A new implementation, a small reuse, and a fork are all possible outcomes. Do not assume Rust alone makes the proxy fast or safe.
- The default build has no ML model, model runtime, model download, telemetry, update check, remote compression service, or content logging. Provider calls still leave the machine for the configured provider.
- Bind to loopback by default. Any non-loopback deployment needs explicit configuration and authentication. Never silently turn off a configured security control.
- Forward unknown routes and content unchanged where safe. Do not rewrite source code, diffs, commands, paths, identifiers, credentials, tool schemas, structured tool calls, images, or signed content in the first release.
- Keep originals and cache entries in bounded memory by default. No prompt or tool-output persistence by default. If a later feature needs persistent originals, treat it as a separate opt-in design with its own limits and tests.
- Compression failure, timeout, overload, or an unknown format returns the original request when forwarding is safe. Authentication, destination validation, and security-policy failures fail closed. Never retry a request after it might have reached the provider unless the protocol makes that safe.
- Preserve provider cache boundaries and stable prefixes. Report net session cost and task success, not just the number of characters removed.
- Do not store secrets or full conversations in this repository. Use synthetic or explicitly approved data for tests. Store only aggregate measurements and sanitized fixtures.

## Current evidence and limits

- The user reports Headroom growing from about 0.9 GB to 8–9 GB and ML compression saving 5–6% with 1–10 seconds of added delay on another PC. These are observations, not yet reproduced here. It is not yet known whether the growth is disk, process memory, or both.
- Headroom documents an opt-out usage beacon and local Kompress inference, with optional remote inference. See [proxy documentation](https://github.com/headroomlabs-ai/headroom/blob/main/docs/content/docs/proxy.mdx) and [Kompress source](https://github.com/headroomlabs-ai/headroom/blob/main/crates/headroom-core/src/transforms/kompress.rs).
- Relevant reports include [slow ML compression](https://github.com/headroomlabs-ai/headroom/issues/5105), [low net savings](https://github.com/headroomlabs-ai/headroom/issues/4918), [unbounded caches](https://github.com/headroomlabs-ai/headroom/issues/4479), [deleted originals remaining in SQLite](https://github.com/headroomlabs-ai/headroom/issues/5136), and [diff corruption](https://github.com/headroomlabs-ai/headroom/issues/5050). Open and closed states can change. Closure alone does not prove a fix is present in the user's version.
- [notes/headroom-s2.md](../notes/headroom-s2.md) records mush's existing routing tests. Repeat them with the current clients; do not assume older results still hold.
- The earlier research did not inspect every issue or linked fix. S0 must finish that audit before we choose components.

## Measures and provisional targets

Freeze the test protocol and target thresholds after S1 and before tuning. These initial targets are hypotheses, not measured results.

| Measure | Initial target or rule |
|---|---|
| Net token savings | At least 90% of Headroom's measured net input-token savings on the same workload, including extra retrieval calls. Also report absolute savings and each workload separately. If Headroom has no positive net savings, compare against direct calls and do not claim parity from a ratio. |
| Cost | No increase in total provider cost versus direct calls for the agreed workload, including cache reads/writes, output, and extra calls. Report actual billing when available; otherwise label estimates and prices. |
| Added delay | With local provider stubs and the agreed request mix, proxy processing below 50 ms at the 90th percentile and below 200 ms at the 99th percentile; report pass-through and compression separately. Measure end-to-end time and time to first response in real calls as well. |
| Quality | No regression in deterministic task checks, protected facts, or protocol correctness; record repeated real-agent task outcomes and uncertainty. Do not infer equal quality from a small sample. |
| Disk | No prompt or tool-output persistence by default. No automatic model downloads. Any logs have fixed size and retention limits. |
| Memory | Every owned cache and queue has an enforced byte or item cap. A long-run test must reach a stable plateau under the configured limits. Set a process-memory target after the pass-through baseline. |
| Privacy | Observed outbound connections match configured provider destinations. No beacon, update check, remote inference, or unexpected DNS request in the default build. |
| Reliability | No lost stream events, invalid tool calls, secret leakage, or mutation of protected blocks in the protocol suite. Timeout and overload tests must show bounded work and safe fallback. |

Report distributions and raw denominators. A percentile target alone does not excuse a stuck request. For each result state hardware, OS, versions, configuration, sample size, warm or cold state, and known limits.

## Work packages

### S0: Complete the Headroom audit

1. Pin a Headroom commit and record the installed version separately. Export all open and closed issue metadata with pagination and record the total, retrieval date, and any access gaps. Classify every issue by relevance; read the bodies and discussion of relevant issues. Track duplicates and issues that have no linked fix.
2. For each relevant issue, record the affected version and path, reproducer, linked pull request and commit, tests, release containing the fix, and remaining risk. Verify merged status from the repository; do not equate a closed issue with a fix. Prioritize latency, memory, disk, privacy, security, content loss, provider caching, streaming, and Windows.
3. Inspect the current Python and Rust proxy entry points, compression transforms, store, telemetry, network destinations, dependencies, and licenses. Trace which code runs in the user's configuration. Compare the Rust proxy's actual features with the routes in S1.
4. Make a component decision table: reuse, adapt, or implement separately, with reasons, maintenance costs, dependencies, and required Apache 2.0 notices. Check third-party code and model licenses independently. Keep required license notices even though commit and PR attribution is prohibited by this repo's rules.

**Done:** a dated issue inventory and source audit in `notes/`, with all pagination accounted for, linked evidence, unresolved gaps, and a recommendation for the code base. No claim of a full audit if access or history is incomplete.

### S1: Measure the current setup

1. Record OS, hardware, Headroom and client versions, active options, provider routes, model configuration, and telemetry settings without recording secrets. Identify whether 0.9–9 GB is resident memory, virtual memory, cache files, database files, logs, or a combination. Measure each directory and process separately over time; do not delete user data.
2. Run direct, Headroom pass-through, Headroom default, and Headroom with ML disabled on the same synthetic and approved real workloads. Include cold start, warm sessions, concurrency, long requests, idle time, and a long run. Measure CPU, process memory, disk growth, time to first response, total time, provider usage and cache reads, failures, and task outcomes.
3. Capture protocol behavior with local stubs and sanitized fixtures, including Anthropic messages and Codex Responses HTTP, SSE and WebSocket, authentication, cancellation, reconnects, tool calls, and errors. Verify the current mush container route and Codex subscription route. Do not save authorization headers, private bodies, or full conversations.
4. Build a representative test set: JSON, logs, search results, plain prose, long tool output, source code, diffs, errors, mixed content, Unicode and Windows CRLF. Include short and large requests and repeated prefixes. Separate calibration cases from held-out cases. Record the task and expected facts for each.

**Done:** reproducible baseline report, a likely source or clearly stated unknown for growth, measured workload distributions, and an agreed test protocol. If the user's machine or provider access is unavailable, finish local work and mark the missing results unverified.

### S2: Shorthand experiment

1. Compare unchanged text, concise English, caveman style, phonetic spelling, and a simple rule-based baseline. Include the cost and delay of producing each form. Do not use a model-based encoder without counting its calls and latency. If testing a dictionary-based encoder, define its rules and include any decoding instructions in token counts.
2. Use the same held-out facts and coding tasks across forms. Include negation, conditions, uncertainty, numbers, time order, similar-sounding words, names, Unicode, errors, and multi-turn context. Protect exact code, commands, paths, identifiers, schemas and quoted strings. Test at least the actual Claude and Codex models in use where access permits.
3. Count tokens with the correct provider tokenizer or provider-reported usage; identify approximations. Measure total input and output tokens, cache impact, generation cost, encoder time, end-to-end time, exact fact retention, and task success. Repeat model trials, randomize order, and report sample sizes and variation.
4. Set the acceptance threshold before tuning: no failed protected-fact checks or deterministic task checks; show a useful net token reduction and no material task-success regression on held-out work. If evidence is too small to establish the latter, mark it inconclusive. A phonetic form that uses fewer characters but more tokens fails the savings check.

**Done:** a comparison report with examples, counts, errors, and a decision for each method: reject, research further, or opt-in trial. Do not enable lossy shorthand by default on the basis of this experiment alone.

### WP1: Minimal pass-through proxy

Build a small Rust service with explicit provider routes, safe authentication forwarding, TLS validation, streaming, WebSocket support, cancellation, and bounded request and connection handling. Keep unknown fields and event order intact. Reuse upstream code only after S0's review. Provide local health and aggregate metrics without request content. Choose limits from S1 and document them.

Test against local provider stubs: HTTP status and headers, SSE event boundaries and errors, WebSocket frames and close codes, client disconnect, upstream timeout, malformed bodies, large bodies, concurrent calls, and exact protected content. Verify credentials cannot reach a different upstream, cleartext transport is refused unless explicitly supported for a local test, and redirects cannot leak credentials. Check network destinations at startup and during failures.

**Done:** direct and proxy paths pass the protocol suite; real Claude and Codex calls work through the mush sandbox; pass-through overhead and resource use are recorded. No compression claims yet.

### WP2: Bounded storage and resource control

Add one shared resource budget for queues, request buffers, and any in-memory caches, with per-entry and total limits, expiry, and clear eviction behavior. Handle full queues, oversized requests, disconnects, and shutdown without orphaned work. No body persistence. Bound metric label cardinality and log rotation. A timeout must stop or bound actual work, not merely stop waiting while work accumulates.

**Done:** long-run and overload tests demonstrate stable bounds, safe fallback, no stored private markers on disk, and no unbounded background tasks. Report OS-level peak memory as well as application counters.

### WP3: Safe compression

Add one transform at a time, selected from S0 and S1 evidence. Begin with deterministic structure-aware candidates, such as exact repeated log lines or structured repeated records, only where the meaning and protocol permit it. Define a reversible representation or an explicit and tested recovery mechanism before removing content. Do not assume a model can reconstruct missing data. Skip ambiguous, mixed, protected, small, or net-negative cases.

Preserve provider cache markers and a stable frozen prefix. Apply a single end-to-end compression deadline; check that output actually saves provider tokens before using it when an accurate count is available. Avoid repeated or recursive compression. Compare the actual provider-token count and cache behavior, not byte size alone.

**Done:** per-transform correctness, adversarial, mutation and performance tests pass. Compare each enabled transform with direct and Headroom baselines on held-out data. Disable or remove any transform that breaks protected facts, loses task quality, or adds unacceptable net cost or delay.

### WP4: Security, privacy and supply chain

Review data flow and trust boundaries: clients, local users, proxy, provider, logs, optional stores and dependencies. Pin dependencies and build inputs; audit licenses and known dependency vulnerabilities. Validate bind addresses, upstream hosts and TLS, secret handling, redirect behavior, header filtering, access to health and metrics, and resource exhaustion. Use network observation to verify default egress. Run tests with fake credentials and private markers; search logs, temporary files, crash output and test artifacts for them.

**Done:** findings have fixes or recorded decisions, security tests fail when the protection is deliberately removed, and the default data and network behavior is documented. Recheck after any change to routing or dependencies.

### WP5: End-to-end comparison and rollout

Run the frozen benchmark on direct, installed Headroom, and the candidate proxy, with the same models and tasks. Include the mush sandbox, real Claude and Codex calls, Windows and the supported macOS/Linux environments. Record versions, configuration, total cost, cache effects, token counts, delay percentiles, task success, errors, CPU, peak memory and disk use. Perform a long run and a restart. Repeat enough trials to show variability; report inconclusive results honestly.

Start as an explicit opt-in with a pass-through switch and a documented rollback to the previous proxy. Do not change mush defaults until the protocol, security and performance gates pass. Document configuration, limits, troubleshooting, privacy, compatibility and any feature gaps. Preserve the user's existing Headroom files and settings.

**Done:** the acceptance targets are met or any shortfall is stated and the rollout remains opt-in. Record what ran, what did not, and the evidence in `notes/`.

## Dependencies and order

S0 and S1 establish the design and baseline. S2 can run independently once the test corpus and measurement rules are defined. WP1 follows the protocol and code-base decisions from S0/S1; WP2 follows WP1; WP3 follows WP2 and the baseline. WP4 starts with WP1 and is repeated after major changes. WP5 follows all required gates. Shorthand is an optional output of S2, not a prerequisite for WP1–WP5.

## Stop conditions and open decisions

- Stop release on credential leakage, unexpected outbound traffic, protected-content loss, broken provider authentication or streaming, unbounded resource growth, or a security control that fails open.
- If rule-based compression cannot approach Headroom's measured net savings without harming quality, report the gap. Consider a separate opt-in model experiment only after measuring its full cost; do not silently add ML to the default build.
- If exact token counts are unavailable, report the estimator and its error against available provider usage. Do not label estimates as billed tokens.
- Select the final product name, packaging and whether this lives inside mush or as a separate repository after S0/S1. Keep the first implementation isolated until that decision. Define the supported platforms and upstreams from the actual baseline.
- Decide whether optional persistent recovery is needed only after testing the memory-only design. Its retention, deletion, encryption, crash behavior and disk cap need a separate review.
- This plan does not promise a better result in every possible workload. It defines the measurements needed to know where the candidate is better, equal, worse, or unverified.
