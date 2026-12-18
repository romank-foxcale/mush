# Skill coverage: mush built-in skills vs gstack, pstack, mattpocock/skills

Date: 2026-12-18. Sources: local shallow clones of garrytan/gstack, cursor/plugins (pstack and siblings), mattpocock/skills (deprecated/ skipped); every file under mush/roles/skills/; plans/skills.md.
Abbreviations: gs = gstack, ps = pstack, mp = mattpocock/skills.
Read depth: gstack priority skills read with sub-files; design-*, ios-*, browser and setup skills skimmed (tooling). pstack: all skills and playbooks; statechart, setup-pstack, poteto-help, ketchup-video and benny reproduce-and-fix read in part. mattpocock: all files except agents/openai.yaml.

## A. Inventory

### A1. gstack (69 rows)

| Skill | Need it covers | What makes it strong (concrete technique) |
|---|---|---|
| gstack (root SKILL.md) | Route a request to the right gstack skill | Router only: one description per skill with "Use for:" trigger phrases; tooling, not a method |
| review | Pre-landing review of a branch diff | Two passes (CRITICAL classes first: SQL, races, LLM trust boundary, shell injection, enum completeness, gate integrity); `[CRITICAL\|INFORMATIONAL] (N/10) path:line`; report >=7, 5-6 with caveat; CRITICAL only with 4-gate evidence (path:line, verbatim quote, reachable trigger + trace, caller/guard checked); 4 regression classes checked before "clean"; fix-first AUTO-FIX vs ASK |
| qa | Test site/API/CLI/worker, then fix | Charter per behavior, probe budget (5 min / 12 probes for review smoke; 180 s quick, 900 s full browser); replay exact failing command before repair; regression test must fail before fix; one commit per fix; stop after 2 reverts, re-evaluate every 5 fixes, hard cap 50 fixes; weighted health score with before/after delta |
| qa-only | Same exploration, report only | Same shared exploratory section and evidence recorder, but "never fix anything or change product tests"; writes only reports, evidence and owned fixtures |
| ship | Branch to PR: tests, coverage, review, version, changelog, push | 22-step route with STOP gates; "IRON LAW: no completion claims without fresh verification evidence"; reviewed-tree hash compared to current tree, any behavior change re-runs steps 5-11.5; coverage audit with star ratings and value card; only blocker findings block |
| land-and-deploy | Merge PR, wait for deploy, verify prod | Readiness gate before the irreversible merge: review freshness (0 commits CURRENT, 1-3 RECENT, 4+ STALE, post-review "fix/refactor" or >5 files = STALE); one watcher call, not a poll loop; deploy wait bounded at 20 min with explicit A/B; revert offered, never automatic |
| canary | Post-deploy production watch | Baseline-first; alert on change not absolutes; alert only when a pattern persists on 2 consecutive checks; levels: load failure CRITICAL, new console error HIGH, >2x load time MEDIUM, new 404 LOW |
| benchmark | Web performance regression check | 5 runs per page, median + range; thresholds: timing >50% or >500 ms = REGRESSION, >20% WARNING; bundle >25% REGRESSION, >10% WARNING; delta inside run spread = OK; 7-question "vet the number" before any claimed delta |
| benchmark-models | Compare AI models on a skill or prompt | Same prompt through 2-3 providers, speed/cost/quality table; auth preview before spend; wrapper over a binary |
| build-check | Run repo checks and fix until green while coding | One line per check `CHECK <name> <VERDICT> <secs>`; FAIL / UNMAPPED / ZERO_RUN / TOO_BROAD / ENV verdicts; "possibly pre-existing" only if red on first run before any edit; never weaken a test or config; stop on non-shrinking error count, not a run counter |
| plan-eng-review | Lock architecture, data flow, edge cases, tests of a plan | Scope challenge (>=8 files or >=2 new classes triggers complexity question); "two shapes before one" design-twice + 8 design red flags; confidence table 1-10 with pre-emit gate (cannot quote the line => confidence forced to 4-5); test plan artifact; outside-voice challenge |
| plan-ceo-review | Founder/strategy review: right problem, right scope | 4 explicit modes (EXPANSION, SELECTIVE, HOLD, REDUCTION), each scope change needs approval; premise challenge, dream-state map (now -> plan -> 12 months); Error & Rescue map (codepath, failure, exception class, handler, user result, test); temporal interrogation hour 1 -> 6+; 11 review sections |
| plan-design-review | Design completeness of a plan before build | Rate each of 7 dimensions 0-10, say what a 10 looks like, fix, re-rate ("Now 8/10, still missing X"); below 7/10 offer a mockup of the 10 version |
| plan-devex-review | Developer-experience review of a plan | DX rubric 0-10 with gap method; TTHW tiers (<2 min champion, >10 min red flag); persona interrogation, first-time developer roleplay, competitive benchmarking, hall-of-fame file read one pass at a time |
| autoplan | Run CEO, design, DX, eng plan reviews in one pipeline | Strict order CEO -> design (if UI) -> DX (if dev-facing) -> eng last; 6 decision principles; findings classed Mechanical (auto-decide), Taste (surface at final gate), User Challenge (never auto-decided); small-feature gate (<=3 low-risk files -> fast path) |
| office-hours | Validate an idea or product before building | Hard gate: no code, only a design doc/memo; reality check first ("one paying user or one person who used it this week, name them"); evidence ladder prepay > contract > paid pilot > priced LOI > unpriced LOI > praise; 6 forcing questions routed by stage; anti-sycophancy banned phrases; mandatory assignment + KILL/CONTINUE line with date and falsifiable test |
| spec | Turn vague intent into a backlog-ready issue | 5 strict phases; Phase 1 needs who/current/desired/why now/done-when; Phase 3 must cite code before asking; dedupe against open issues; outside model scores executability 0-10, >=7 passes, <7 gets one revise round; redaction always runs |
| retro | Weekly engineering retrospective from git | Computed metrics: sessions by 45-min gap (deep 50+, micro <20), fix ratio flag >50%, hotspots (5+ changes), PR size buckets, focus score, revert + 48h same-file follow-up "second look" list, shortcut-debt ledger, history file for week-over-week trend |
| learn | Manage per-project learnings | JSONL with type, kebab key, one-sentence insight, confidence 1-10, files; latest entry per key wins; prune flags STALE (file gone) and CONFLICT (same key, opposite insight) and asks per entry |
| write-skill | Write or slim an agent skill | Level table (description / SKILL.md / references / tool --help / tool errors); 5-step edit ladder stopping at first that works ("fix it below the skill" first, "earn its place" needs evidence); size bill before/after in commit, >10% growth = diet due |
| test-audit | Find low-value or duplicate tests | 4-question test value bar; low-value catalog (assertion-free, self-comparison, copied fixtures, grep tests, test-only exports...); retention bar of contracts; 8-field retirement card; mutation knockout pre-filter (SURVIVED functions); 8-min discovery budget; one approval question per owner batch |
| deslop-shared-libs | Find code worth deduplicating | At most 5 ideas, best 3; needs >=2 verified first-party callers with lines; lines removed/added/saved stated separately incl. tests; check open PRs for overlap within a page budget; zero findings is valid; strictly read-only |
| complexity-killer | Rank safe cuts in CI, hooks, rules, docs | Chesterton's fence verdict KEEP / NARROW / REMOVE / UNKNOWN on 5 axes (cost, unique harm, safe cut, reversal recipe, provenance); harm tiers tier1_irreversible / tier2_reversible / unknown; deterministic auditor, zero LLM spend; read-only |
| document-release | Update docs after a change ships | Coverage map per public surface item x Diataxis quadrant (reference/how-to/tutorial/explanation), zero = critical gap, reference-only = common gap; diagram drift check; explicit "only stop for / never stop for / NEVER do" lists; CHANGELOG edit-only, never regenerated |
| document-generate | Write docs for a feature or project | Research the whole surface first, then write per Diataxis quadrant; inline vs standalone vs both question; follows existing docs framework |
| health | Code quality dashboard over time | Weighted 0-10 composite (typecheck 22%, lint 18%, tests 28%, dead code 13%, shell 9%, gbrain 10%) with per-tool thresholds; checker exit code captured before any parser; skipped categories => "partial coverage"; history JSONL, trend over last runs; never fixes |
| careful | Guard against destructive commands | PreToolUse hook: "ask" on rm -r outside scratch, DROP/TRUNCATE, force-push, reset --hard with work, cloud deletes; hard deny tier (rm of /, ~, force-push to default branch, disk wipe); scratch allowlist; project patterns can only add, never suppress |
| guard | Careful + freeze in one | Combines destructive-command warnings with a directory edit boundary chosen by the user |
| freeze | Restrict edits to one directory | Hook blocks (not warns) Edit/Write/NotebookEdit outside the path; boundary written through one serializing helper |
| unfreeze | Remove the freeze boundary | Tooling, not a method |
| modernize | Decide what to do with an aging PR | Read PR as 3 sentences (problem, change, what must be true); textual + conceptual drift check on the base; exactly one verdict MODERNIZE / REWORK / CLOSE; range-diff proof that every changed hunk is explained; push with lease pinned to observed SHA |
| port | Incremental language/engine port | Consent matrix by side effect; slices capped at 5,000 source lines; a slice is a draft until typecheck AND runtime/parity tests pass; mutation audit "caught === reachable"; byte parity per case; ratchet on refused calls |
| eval-plan | Preregistered paid evals | Preregistration (bars, arms, decoys, stop rules) frozen at pilot start; zero-cost dry run; priced pilot of 3 items/arm with error band; owner approval before full run; quick-look mode <=$100 publishes no number and ends PROCEED/REVISE/KILL |
| codex | Second opinion from another model | Three modes (review, adversarial challenge, consult); auth/model/version probe before building prompts; output shown verbatim, not summarized |
| digital-twin | Headless E2E against local service fakes | Buy-before-build tiers (official simulator > spec proxy > cassettes > tiny local twin); loopback-only BASE_URL, fail closed; RFC 9457 errors; `no_claim` for what twins cannot prove; completion only with an E2E receipt line |
| diagram | English to editable diagram | Always a triplet (.mmd, .excalidraw, .svg+.png); 5-15 nodes, split if more; short node labels, detail on edges; offline render |
| context-save | Save working state for later | 20-30 line checkpoint: Active Decisions (replace, never keep superseded), Reversals / Do-Not-Repeat with reason, Open Promises with exact next step, Workspace |
| context-restore | Resume from a checkpoint | One call; project identity check (remote, root); newest by filename timestamp not mtime; HEAD drift reported; honors reversals immediately; transcript-mining fallback |
| merge-queue | Inventory open PRs and landing order | Read-only; report leads with "Land now" (eligibility is not consent) then "Finish next" with one action and evidence per blocker; dry-run drain by dependency layers |
| landing-report | See claimed version slots across workspaces | Read-only view of the version-queue helper; tooling, not a method |
| captain | Coordinate a crew of coding agents | Lanes never merge; a READY block is the only merge trigger; merges land on verified green head or a train; owner decisions recorded in their own words; flakes fixed daily, not retried |
| runaway-stopper | Detect stalled or looping agent threads | Read-only telemetry first, no default ceilings; stop only own subagents on concrete evidence; only the Captain rotates/archives |
| pair-agent | Share the browser with another agent | One-time setup key (5 min, single use) exchanged for a 24 h token, one tab per agent; tooling, not a method |
| ci-audit | Audit GitHub Actions speed and cost | Deterministic rule IDs CI-01..CI-14, critical-path profile over 14 days, billing CSV reconcile; base-owned config blocks PR self-waivers; report-only |
| plan-tune | Tune which questions skills ask | Typed question registry with per-question preference (never-ask auto-decides); declared + inferred profile that never changes skill defaults |
| skillify | Codify a scrape into a deterministic skill | "Never write a half-broken skill to disk"; extracted page strings treated as attacker input when generating code |
| scrape | Pull data from a page as JSON | Read-only by contract, refuses intents that mutate; page content is untrusted; one JSON document to stdout |
| browse | Drive the user's real browser | One flow per script, fresh session each call, 120 s budget; tooling, not a method |
| open-gstack-browser | Launch the bundled Chromium | Tooling, not a method |
| setup-browser-cookies | Import browser cookies to headless session | Tooling, not a method |
| setup-deploy | Detect and persist deploy settings | Tooling, not a method (detect once, persist to CLAUDE.md) |
| setup-gbrain | Install a knowledge-base CLI/MCP | Tooling, not a method |
| sync-gbrain | Reindex repo into gbrain | Tooling, not a method |
| ubicloud | Run suites on an ephemeral VM | Tooling, not a method (small default VM, reaper and watchdog) |
| gstack-upgrade | Upgrade gstack | Tooling, not a method |
| make-pdf | Markdown to publication PDF | Tooling, not a method (fixed styles, clean copy-paste text) |
| design-consultation | Build a design system (DESIGN.md) | Research the space, propose a full coherent system with reasons, preview fonts/colors; update/start fresh/cancel gate; no writes until final approval |
| design-review | Visual QA of a live site, then fix | Senior designer + frontend role; graded checklist incl. 9 "AI slop" detection (blacklist patterns + detector rule IDs); goodwill meter (start 70, named drains); clean tree so each fix is one atomic commit |
| design-shotgun | Explore design variants | Generate N variants, side-by-side comparison board, iterate on feedback until a direction is approved |
| design-html | Production HTML from an approved design | Computed text layout (Pretext) instead of CSS guesses; craft rules derived from landing-page skills |
| design-motion | Animate UI or loop a design as video | Motion doctrine: one authored motion moment per page; content never hidden behind animation timing; no bounce, no scale(0) |
| design-taste | Extract a reference site's visual tokens | Measure, never guess: palette by k-means, contrast badges, blind-spot warning when >=15% of area is canvas/video/iframe |
| devex-review | Live DX audit of a developer product | Dogfood the real getting-started flow; 9 DX first principles incl. "agents are users too"; measure TTHW, do not guess |
| ios-qa | Live-device iOS QA | Debug bridge with typed state accessors; closed find -> fix -> verify loop on real hardware |
| ios-fix | Fix an iOS bug | Iron law: no fix without a reproducing state snapshot, which becomes the regression fixture |
| ios-design-review | Visual audit of an iOS app | Plan-design-review 0-10 rubric ported to iOS idioms, on a real device |
| ios-clean | Remove the iOS debug bridge | Tooling, not a method |
| ios-sync | Regenerate iOS bridge accessors | Tooling, not a method |
| openclaw/, capy/, qm/ variants | Same skills for other hosts (OpenClaw ceo-review, office-hours, retro; Capy bootstrap; qm edition) | Variants of the main skills; no separate method |

### A2. pstack (89 rows, plus sibling plugins)

| name | need it covers | what makes it strong (concrete technique) |
|---|---|---|
| poteto-mode | Front door router for any task: match a playbook, run it with principles and subagents | Router: match task to 1 of 22 playbooks, copy its steps into the todo list first; no match or large/unattended work goes to figure-it-out; reply must name each principle that changed a decision, citing only leaves read this session |
| poteto-mode/worker.md | Rules every spawned agent must follow (operator rules do not reach subagents otherwise) | First line of every kickoff is "Read <path>/worker.md before anything else"; "the bar in your kickoff is the whole bar" (no added gates); hold only for a failing run at this head or a user-visible bug |
| poteto-mode/investigation | Read-only "how/why/should we" questions | Fixed output shape (Overview / Key Concepts / How It Works / Where Things Live / Gotchas) or a tradeoffs table; explicit "no PR, no architect"; re-route to Bug fix/Feature if a change follows |
| poteto-mode/bug-fix | Fix a defect | Reproduce yourself on the real surface; binary-search hypotheses ("split that cuts the most problem space"); failing repro lands before the fix in git history; reply pastes failing-then-passing output verbatim |
| poteto-mode/perf-issue | One-off slowness fix | 7 performance mantras in cost order (don't do it, don't do it again, do less, later, when not looking, concurrently, cheaper); stop at the first mantra that meets target; every number vetted by benchmark-checklist |
| poteto-mode/hillclimb | Sustained improvement of one metric | One change, one measurement, keep or revert; frozen harness proven sensitive before use; stop predicate = target AND a floor on attempts ("50% better and at least 10 iterations"); decision.tsv row per attempt |
| poteto-mode/runtime-forensics | Diagnose a live process (spin, leak, glitch) | Capture a real artifact (CPU profile, heap snapshot, CDP trace), reduce to the smoking gun, prove the mechanism by injected instrumentation before believing it; no fix |
| poteto-mode/trace-forensics | Diagnose from an existing capture | Load artifact into sqlite (one row per sample/frame/node) before reading; a frame with no source mapping "is not yet a diagnosis"; paired capture confirms, else "strongest hypothesis" |
| poteto-mode/feature | Add behavior | Throughput checkpoint as 4 todo items (blocking first steps, independent workstreams, shared mutable state, smallest decomposition), each kept with "n/a: <reason>" not dropped; delegate with named data shape; arena when several valid shapes |
| poteto-mode/refactoring | Change structure, keep behavior | Pin behavior first (characterization test/snapshot/equivalence harness; "type check is not a pin"); subtraction commit, then reshape; revert if reader load did not drop |
| poteto-mode/prototype | Decide a design cheaply | Throwaway in a scratch dir, variants behind one switcher (button/keypress), observation is the test; "no decision means no prototype" |
| poteto-mode/visual-parity | Pixel-exact migration | Baseline screenshot harness first; anti-shortcut clauses (no harness edits, no baseline tampering); nonzero image diff = fail, /loop per component until zero |
| poteto-mode/authoring-a-skill | Write or edit a skill | "When in doubt, delete. Keep only prose that changes a decision"; delegate to other skills by path, never restate; reply = summary, design decisions, validation notes |
| poteto-mode/eval | Test a prompt/skill variant | Blinding rules (no "eval/judge/score" words visible to candidates, organic prompt), preregistered threshold, control arm, negative-control task, ablation, k>=2 trials, cross-vendor judge, adherence checked from transcripts not self-report |
| poteto-mode/babysit | Drive a PR to merge-ready | Declare mode in first line (drive / threads-only / check); order conflicts > threads > CI; conflict is reported, never resolved; flake earns one rebuild; never merges |
| poteto-mode/shipping | Land a verified stack | Verdict only from an agent that did not write the code (PASS / PASS+NOTES / FAIL); land the contiguous verified run bottom-up; `git patch-id` decides if an old verdict still covers a rebased head |
| poteto-mode/autonomous-run | Unattended run to a goal | Exit condition stated as a checkable predicate first; wake by event watcher with heartbeat fallback; plateau is not a stop; never relax the predicate |
| poteto-mode/autopilot-full | Run a PR queue to merge | One owner per PR, independent verifier swarm owns verdicts; loosening a gate needs verifier proof plus a fresh countersign; hourly audit tick judges agents by side effects, not status text |
| poteto-mode/autopilot-stack | Same, but stop before merge | Stops at "verified and green"; restacked PR with unchanged `git patch-id` keeps its verdict |
| poteto-mode/session-pickup | Resume another agent's work | Prior trail is authoritative: diff done vs pending, do not redo; then verify inherited claims on the real artifact; route remainder to a playbook |
| poteto-mode/pause-safely | Clean stop | Finish or back out of the atomic step, one `wip:` commit, resume note off-context (intent, verified state, next step, gotchas); only on explicit pause |
| poteto-mode/multi-phase-plan | Plan a multi-PR change | Skip the plan for 1-2 obvious files; settle questions by prototype; per-PR checkboxes (depends on, files, change, visible result, verification); verified only when unit, live and perf boxes are all checked |
| poteto-mode/opening-a-pr | Every playbook's final step | Worktree off trunk; title `type(scope): subject`; body <=40 lines with fixed headings Why / What changed / Scope / Tradeoffs / Blast Radius / Verification, empty ones dropped |
| poteto-mode/worktree-cleanup | Reclaim disk safely | Audit script classifies each worktree (size, age, merged, wip:N, scratch:N, chat activity); bucket is advice, pinned chats win; pause on uncommitted work; df -h before/after |
| poteto-mode/references/bugbot-triage | Handle bot review comments | Classify each thread fix / dismiss / ask; learned-pattern format with confidence candidate/recurring/strong and explicit "skip when / do not skip when"; ask-by-default list (security, data, migrations) |
| figure-it-out | Task no playbook fits, or large/unattended | Designs a playbook before code: falsifiable done predicate, quantified scope, rigor level; riskiest unknown first; verification harness and baseline before the work; verdict VERIFIED / NOT VERIFIED / INCONCLUSIVE |
| architect | Shape before code | Trace every touched system, sketch two different shapes, pick by "each state has one owner, each task one way, callers know least"; arena for contested designs |
| arena | Best-of-N design or code | 6 phases: Frame (3-6 criterion rubric, candidates see only the task), Fan out (N models, own worktree each), Cross-judge (other-vendor judge), Pick base criterion by criterion, Graft 1-2 ideas per loser by hand, Verify; wild divergence means reframe, not average |
| swarm | Coverage or race across many workers | Partition, race or mix, with selection rule (first pass / rank all / best-of) declared before spawn; PASS / ISSUES / BLOCKED with evidence; result missing its SHAs and method is dropped and respawned once, then a gap that never counts as pass |
| interrogate | Adversarial review of a change or design | Multi-model adversaries must prove each finding with a run (command, output, expected output); orchestrator reruns every command; unproven findings dropped with counts per adversary |
| blast-radius | What a change breaks elsewhere | Find the one fact the change is safe because of and prove it; 5-level confidence ladder (said so, pointed at line, walked failure, ran it, reproduced in app); look where grep stops (lib source, timing, wire formats) |
| how | How does X work | One read-only subagent with a fixed brief ("explanation a senior engineer unfamiliar with this area could work from"); present lightly edited |
| why | Why is X this way | Answer from the record (commits, PRs), not the code; cite authors, mark inferences, say what the record does not answer |
| teach | Make a person understand a body of work | Runs how + why in parallel, smallest complete answer first then stop; diagrams built up incrementally (A to B, then redraw adding C); bans framing labels and pacing theater |
| recall | Rebuild recent working context | Lock scope (default last 7 days, this workspace); parallel mining subagents with one schema per chat; sweep shared record (git, tracker, chat, errors); verify against live state; output capsule (<=5) / threads with one status tag each / problems (<=5) / next move |
| reflect | Turn a session's lessons into skill edits | Keep a finding only if it holds in 6 months, changes future behavior, and routes to a skill used; enforceable items go to backlog not prose; Accepted / Rejected / Backlog then wait for approval |
| correct | Stop repeat mistakes at the source | Mistake class counts after 2 occurrences; fix at the highest level: architecture > types/lint > behavior tests > docs last; prove each new check fails on a real past mistake; rule table pairs each rule with its enforcer |
| no-prose | Shrink agent-facing instructions | Classify each claim (restates code / enforceable / judgment); enforce then delete; surviving prose must win a preregistered blinded ablation (full vs domain-only vs minimal, 3 replicates) or it is deleted |
| no-comments | Strip comments from a diff | Separate "Comment Sicko" agent with a closed keep-list; MUST KILL flags on our-code surprises become refactor targets; parent audits the report and reruns once on a rejected report |
| unslop | Remove AI patterns from prose | Numbered stable rule ids (no AI vocabulary list, no em dashes, colon only before lists, one hedge max, no abstract metaphor nouns) that other skills cite |
| technical-writing | Docs, PRs, commits | Layered: Diataxis mode first (one doc one mode), Google dev style, STE sentence limits (20/25 words), Global English ambiguity rules; counts and trees must be true at the landing commit with the regenerating command |
| tdd | Bug fix with a cheap test path | Failing test must fail for the intended reason before the fix; "prefer no new test over a bad test" with an explicit bad-test list; report failing-before and passing-after evidence |
| typescript-best-practices | TS rules | One-table rule set (discriminated unions, branded types, constructive modeling, `satisfies`, `never` exhaustiveness, narrowing hierarchy) |
| benchmark-checklist | Vet any measured number | 7 questions each needing run evidence: why not double (limiter), tuned like prod, breaks physical limits, errors counted, reproduces (>=5 alternating A/B runs, median+range), matters end to end, work actually happened |
| show-me-your-work | Auditable trail for long runs | Append-only TSV (ts, phase, decision, why, evidence pointer, result); `start` rows mark run boundaries; end-of-run audit of log vs transcript; cross-vendor reviewer writes an "Attention" section |
| ketchup | Catch the user up | Word budgets (<100 words story, ~30 words per action item); each call has pick, user impact, evidence, risk; visuals max 6 boxes, 8 words each; never invent a call |
| ketchup-video | Same as a subtitled video | <=10 slides built on one evolving picture; one ~10-word subtitle per slide in a fixed strip |
| bro | Restate last message plainly | One-line instruction: drop jargon, say it like one human to another |
| in-your-own-words | Restate the user's goal | One-line instruction; used as the intent step inside interrogate |
| sharpen | Make a prompt deeper, not bigger | 4 questions (what a top pro adds, rawest material, methods/tools, external proof of rightness), then rewrite; experiments settle forks, only preference calls go to the user |
| reframe | Find the expert vocabulary | 8-12 terms ranked by impact on what gets built, each with a confirmed real link; 2-3 neighboring fields with where the analogy breaks; rewrite the description |
| create-verification-skill | Scripted way to drive the real app | Interview the repo not the user; generated skill has Launch / Doctor / Drive / Evidence / Cleanup / Helpers plus a feature map (4 fixed H2s per feature); must be run end to end once, and evidence must survive cleanup |
| maintain-verification-skill | Keep the verify skill honest | Outcome is exactly clean / changed / blocked; one read-only source subagent per feature, then a mandatory live pass; doctor before each drive; edits only its own dir, product regressions reported not papered over |
| create-formal-verification-skill | Prove a property tests rarely reach | Pick the strongest promise, not the easiest; question picks the tool (TLA+ for orderings, code verifier for inputs); each property must be shown failing on a broken variant; records covered files and sync commit |
| maintain-formal-verification-skill | Re-sync the formal check after code changes | Update the model from the code before rerunning, never shaped by what passes; on pass re-break to prove it can still fail; on fail replay the counterexample in the real code to tell bug from model error |
| statechart | Read TLA+/Lean results in plain words | Script renders state charts in the operator's words (view module labels states/arrows); shortest bug path per violated invariant; <=20 arrows with explicit hiding rules |
| automate-me | Generate a personal `<handle>-mode` skill | Mine transcripts in 3 parallel slices; signal kept only if seen in 2+ slices; structured multi-choice questions; sections only for non-default rules |
| setup-pstack | Pick models per role and budget | Writes one always-applied rule: per-role model lines; budget large/medium/small shifts effort ladder xhigh>high>medium>low; never writes an unconfirmed slug |
| poteto-help | Help on pstack itself | Routes a help question to the file that owns the answer, hands back a prompt to send instead of starting the work; prompting reference (goal, done check, proof, known facts, constraints) |
| make-bot-ui | Local button page that wakes a bot via webhook | Secret stays server-side via a secret-request card; probe once with a harmless payload before saying "live" |
| principle-laziness-protocol | Keep diffs small | One source of truth for a choice; smallest change; fewer lines over "elegant" boilerplate |
| principle-foundational-thinking | Data shape before logic | Define types, trace access patterns, scaffold (CI, tests, shared types) first |
| principle-redesign-from-first-principles | Integrate a new requirement | Ask "if written from scratch with this requirement, what would we build?"; propagate through types, docs, examples |
| principle-attack-the-premise | Repeated failed fixes | After 2 fixes fail the same gate, write the shared premise in one sentence and test it before the next fix |
| principle-subtract-before-you-add | Sequencing change | Removal commits before construction; no speculative validators; delete a stub with no novel content |
| principle-minimize-reader-load | Hard-to-trace code | Two axes (layers, hidden state); 30-second test: "where does X come from / what can change X" |
| principle-outcome-oriented-execution | Migrations | Converge on end state; declared, scoped, reversible breakage allowed mid-plan; full verification at the end |
| principle-experience-first | UX/scope tradeoffs | Every option must be justified; maintainer and API consumer count as users |
| principle-exhaust-the-design-space | Novel decisions | Build 2-3 competing prototypes and compare side by side |
| principle-build-the-lever | Non-trivial work | Do the first unit by hand, then build the tool and rerun it on that unit; "no script in the diff means you did not apply it" |
| principle-model-the-domain | Branchy or stateful code | State machine / registry / discriminated union over scattered conditionals; skip sign: a second boolean that must stay in sync |
| principle-boundary-discipline | Validation and errors | Parse at the boundary into domain types, trust types inside; two tests (crossing a boundary now? can this be pure?) |
| principle-type-system-discipline | Typed signatures | Brand primitives, parse external data, derive types from schemas |
| principle-make-operations-idempotent | Retried/crashing operations | Derive each step from current state, apply only the diff; leftovers recognizable as stale; write temp then rename |
| principle-migrate-callers-then-delete-legacy-apis | New internal API | Migrate every caller and delete the old API in one wave; delete tests that pin old internals |
| principle-separate-before-serializing-shared-state | Concurrent writers | Give each actor its own file/key/branch first; lock only for a real invariant; "instructions are not concurrency control" |
| principle-prove-it-works | Before declaring done | Check the real thing; proxies (mtime, self-report, "it compiles") do not count; suspect the observation method first when a check fails |
| principle-fix-root-causes | Debugging | Is the triggering state legitimate? If not, a guard hides the bug; fix the pattern everywhere; propose the always-on signal that would have shown it |
| principle-sequence-verifiable-units | Multi-step work | Each unit is a bracket: known-good, one change, check, proceed; delivery order proves itself (failing test then fix, baseline then treatment) |
| principle-test-behavior-not-implementation | Tests | Two imagined edits: break the behavior (test must fail) and change internals (test must pass); keep only tests that pass both |
| principle-explain-the-number | Any metric | Write the decision and noise floor before the run; "why not double?" names the limiter; list what else the number could measure and rule each out |
| principle-guard-the-context-window | Context pressure | Bulk to subagents, summaries in main thread; cap files per phase |
| principle-never-block-on-the-human | Asking permission | Proceed on reversible work, present result; confirm only irreversible actions |
| principle-encode-lessons-in-structure | Repeated instructions | Second time you write an instruction, make it a lint/flag/check/script; if structural fix exists, use only it |
| agents/poteto-agent | Default delegate subagent | Reads poteto-mode SKILL.md in full before any work (locates it itself if path missing); fresh agent per task |
| agents/comment-sicko | Comment-deletion reviewer | Persona with a closed 5-item keep-list; "when not sure a keep applies, the comment dies"; report only, never writes app code |
| benny/triage-issue-reports | Triage Slack bug reports | Freeze source channel/thread coordinates as immutable; one verdict post with a machine marker (`[benny:bug]`); bounded cause trace before routing; prefer no ticket over a guessed one |
| benny/reproduce-and-fix-issues | Repro and fix confirmed bugs | Symptom must appear twice via real UI; control adapter must offer 7 capabilities or run is blocked; existing PR switches to verify mode; no repro, no fix |
| benny/setup-benny | Install the Benny automations | Fail closed on missing config; secrets outside the copied pack |


### Sibling plugins in cursor/plugins (needs pstack lacks or only references)

- cursor-team-kit/deslop (sibling plugin): remove AI code slop before commit; pstack calls it but does not ship it.
- cursor-team-kit/control-ui, control-cli (sibling plugin): build a CDP or PTY harness to drive a UI or CLI; pstack's "matching surface" depends on them.
- cursor-team-kit/verify-this (sibling plugin): claim restated falsifiably, baseline vs treatment artifacts in `/tmp/verify-this/<slug>/`, exactly one verdict VERIFIED / NOT VERIFIED / INCONCLUSIVE.
- cursor-team-kit/fix-ci, loop-on-ci (sibling plugin): find failing checks from logs and loop fixes until `gh pr checks` is green.
- cursor-team-kit/fix-merge-conflicts (sibling plugin): resolve conflicts non-interactively and validate build and tests (pstack babysit only reports conflicts).
- cursor-team-kit/review-and-ship, make-pr-easy-to-review, new-branch-and-pr (sibling plugin): review for bugs and intent fit, tidy history, add reviewer guidance.
- cursor-team-kit/run-smoke-tests, check-compiler-errors (sibling plugin): run Playwright smoke tests or type-check and report failures.
- cursor-team-kit/weekly-review, what-did-i-get-done (sibling plugin): summarize authored commits over a period.
- cursor-team-kit/workflow-from-chats, continual-learning (sibling plugin): mine chats into durable rules or AGENTS.md updates through one updater subagent.
- thermos/thermo-nuclear-review + thermo-nuclear-code-quality-review (sibling plugin): parallel security/correctness audit and harsh maintainability audit of a diff (scope: only added or modified code; devex breaks; feature-flag leaks). pstack has no dedicated security review.
- advisor (sibling plugin): consult a stronger or different model at fixed checkpoints (before major decisions, when stuck, before "done"); state file toggles it.
- orchestrate (sibling plugin): planner writes `plan.json`, a script spawns isolated cloud workers, workers return structured handoffs, subplanners recurse.
- ralph-loop (sibling plugin): stop hook feeds the same prompt back each turn; exit only via a true `<promise>TEXT</promise>` or `max_iterations`.
- teaching/create-learning-path, run-learning-retrospective (sibling plugin): learning roadmap with milestones and checkpoints, then a retrospective that adjusts it.
- cli-for-agent/cli-for-agents (sibling plugin): design CLIs agents can run (non-interactive flags, layered help, dry-run, actionable errors).
- dyl-stack/principle-the-algorithm (sibling plugin): question the requirement, delete, optimize, accelerate, automate, in that order.
- dyl-stack/dyl-review (sibling plugin): PR review as at most 7 copy-pasteable asks plus one green/yellow/red call.
- agent-compatibility/check-agent-compatibility (sibling plugin): scanner score, startup path, validation loop, docs reliability for a repo.

### A3. mattpocock/skills (39 rows)

| Skill | What need it covers | What makes it strong (concrete technique) |
|---|---|---|
| ask-matt | "Which skill/flow do I use now?" router over all user-invoked skills | One main flow (grill-with-docs -> optional prototype detour via handoff -> to-spec -> to-tickets -> implement/implement-spec -> tdd -> code-review -> pr -> retro) plus 3 on-ramps (triage, diagnosing-bugs, wayfinder); forces reading the target SKILL.md before recommending; PHASE-BOUNDARIES.md is an ordered 5-question tree (Continue -> /clear -> /handoff -> subagent -> /compact, first yes wins) |
| codebase-design | Vocabulary + principles for deep modules (interface, seam, depth) | Fixed glossary (module, interface, implementation, depth, seam, adapter, leverage, locality) with banned synonyms; deletion test; "interface is the test surface"; "one adapter = hypothetical seam, two = real"; DEEPENING.md 4 dependency categories; DESIGN-IT-TWICE.md 3+ parallel sub-agents with different constraints |
| code-review | Review a diff since a fixed point | Two axes (Standards vs Spec) as parallel fresh-context sub-agents, reported side by side and never merged or re-ranked; pre-flight `git rev-parse` + non-empty diff; 12-smell Fowler baseline, each "what it is -> how to fix", always judgement calls, repo standards override |
| diagnosing-bugs | Hard bugs, flakes, perf regressions | Phase 1 = build a tight, red-capable feedback loop (10 ranked ways) with a 4-box completion checklist and "no red-capable command, no Phase 2"; minimise until every element is load-bearing; 3-5 ranked falsifiable hypotheses; tagged `[DEBUG-xxxx]` logs; cleanup checklist |
| domain-modeling | Build/sharpen the project's domain language and decisions | Challenge terms against GLOSSARY.md live, invent edge-case scenarios, cross-check claims against code, update glossary inline (never batch); ADR only if hard to reverse + surprising + real trade-off; lazy file creation |
| grill-with-docs | Interview to sharpen a plan, leaving a paper trail | Pure composition: calls `grilling` + `domain-modeling`, so the interview writes GLOSSARY.md and ADRs as decisions land |
| implement | Build one spec/ticket | 6-line recipe: fetch ticket and state title, drive `tdd` at pre-agreed seams, typecheck + single test files often and full suite once at end, commit, then `code-review` over the session's commits and commit fixes on top |
| implement-spec | Build a whole spec on one integration branch | Tickets as a task graph; fresh implementer subagent per ticket in its own worktree, run across the ready **frontier** in background; merger subagent per completion; communicate via **context pointers** not retyped text; one code-review at end, fixes by one fresh implementer; draft PR after first merge |
| improve-codebase-architecture | Periodic survey for deepening opportunities | Scope by git-log hot spots (YAGNI); fresh sub-agent explores for friction; self-contained HTML report (Tailwind + Mermaid) with before/after diagram per candidate and Strong/Worth exploring/Speculative badge; "do NOT propose interfaces yet"; then grill the picked one; offer ADR on load-bearing rejection |
| pr | Shape of a PR body | Template: Summary = smallest visual (pseudocode, call tree, component tree, file tree, Mermaid, diff-of-tree), Evidence = before/after (screenshots S-tier, test output A-tier), Merge Danger = one-way/two-way door + one-word blast radius |
| prototype | Answer one design question with throwaway code | Branches: LOGIC.md (one double-clickable HTML file, pure liftable reducer/state machine, state panel re-rendered after each click, free-play buttons + guided scenario tabs) or UI.md (3-5 structurally different variants on the real route via `?variant=`, floating switcher with arrow keys, hidden in prod); kept on a `prototype/<name>` branch as a primary source |
| research | Delegate reading legwork | Background agent, fresh context, primary sources only, every claim cited, one Markdown file saved where the repo keeps notes |
| retro | Improve the agent's environment after a session | 7 categories (navigation, automated checks, coding standards, AGENTS.md size, tool economy, no-ops, information access), each with a "Use when" trigger; mechanical violations become deterministic checks, judgement calls go to CODING_STANDARDS.md; reviewer enforces standards because it has least context pressure |
| setup-matt-pocock-skills | One-time per-repo config | Explore first, then one section per answer with the recommended answer leading (accept in a word); skip sections exploration already settled; writes `docs/agents/{issue-tracker,triage-labels,domain}.md` + an `## Agent skills` pointer block; tracker docs define abstract operations ("publish", "fetch", wayfinding ops) per backend |
| tdd | Test-first red-green loop | Seams agreed with the user before any test (each with what it catches/misses); vertical slices, one test -> one impl; named anti-patterns (implementation-coupled, tautological, mock drift, horizontal slicing); mock only at system boundaries; refactor belongs to review, not the loop |
| to-spec | Turn the conversation into a spec on the tracker | No interview, pure synthesis; agree test seams first (highest seam, ideally one); template: Problem, Solution, long numbered user stories, Implementation Decisions (no file paths), Testing Decisions, Out of Scope; labelled `ready-for-agent` |
| to-tickets | Break a plan/spec into tickets | Tracer-bullet vertical slices, each demoable and fitting one fresh context, prefactor first; explicit **blocking edges**; expand-migrate-contract sequencing for wide refactors; quiz user on granularity/edges before publishing; one file per ticket with acceptance-criteria checkboxes |
| triage | Move incoming issues/PRs through a state machine | 2 category + 5 state roles, exactly one of each; redundancy check (already implemented?) + prior-rejection check against `.out-of-scope/`; reproduce the claim before grilling; AGENT-BRIEF.md contract; needs-info template; AI disclaimer on every comment |
| wayfinder | Plan work too big for one session | Map issue (Destination, Notes, Decisions so far index, Not yet specified = fog, Out of scope) + child decision tickets typed research/prototype/grilling/task, HITL vs AFK; claim by assigning first; native blocking renders the frontier; one ticket per session; "plan, don't do" |
| wizard | Steps only a human can do (credentials, dashboards, cutovers) | Generate a bash script from a fixed template library (stage N/M progress, open URL, hidden secret entry, idempotent `.env` upsert, `gh secret set`, confirm before irreversible); each stage has "Done when"; verify statically (`bash -n`, shellcheck), never run it yourself |
| grilling | Reusable interview primitive | Design tree worked in rounds: ask the whole **frontier** at once, numbered, each with a recommended answer worded so "yes" accepts it; facts are the agent's job (sub-agent lookups), decisions are the user's; done when the frontier is empty and the user confirms |
| grill-me | Interview with no repo | One line: call `grilling` (stateless sibling of grill-with-docs) |
| handoff | Pass work to another session/harness/colleague | File in OS temp dir, dated with "may have moved on: re-check state"; "suggested skills" section; reference existing artifacts by path, never duplicate; redact secrets; tailored to the argument "what will the next session do" |
| teach | Learn a topic over many sessions | Stateful workspace: MISSION.md, RESOURCES.md (annotated, Knowledge vs Wisdom), learning-records (ADR-like, written only on evidence), short Tufte-style HTML lessons with one tangible win, shared `./assets/` components; zone of proximal development; quizzes with equal-length answers; cite only URLs opened this session |
| to-questionnaire | Get a decision from someone else, async | "Grill the send, not the subject": 2 exchanges (who it goes to, what you need back), then a Markdown questionnaire with purpose/context/how-to-answer, one idea per question, answer stub under each, most-important-first |
| wait-what | Message did not land | One line: re-pitch with context in ASD-STE100 Simplified Technical English using GLOSSARY.md terms |
| writing-for-agents | Writing skills, AGENTS.md, pointed-at docs | Theory: context pointers, context vs cognitive load, information hierarchy (in-file step / in-file reference / disclosed reference), completion criteria (clarity + demand), leading words, positive phrasing over negation, single source of truth, no-op hunting; SKILL-MECHANICS.md: invocation choice and router skills |
| claude-handoff (in-progress) | Hand off and start the next agent immediately | Same summary as handoff, then `claude --bg --name "<name>" -- "$(cat file)"` (file avoids shell expansion) |
| ea (in-progress) | Personal executive assistant that never needs context management | Delegates every task to fresh background subagents briefed by context pointers; remembers in a wiki (index.md + one-thing pages; ingest/query/lint ops); "write history, not the present" (date or commit every claim); runs retro on ~1 in 5 subagent sessions; asks "what would have made that easier?" after friction |
| loop-me (in-progress) | Spec recurring workflows to delegate | Stateful grilling whose only output is `workflows/*.md`; vocabulary trigger/checkpoint/push right/brief; done when an implementer could build it without one question |
| perfect-docs (in-progress) | Target state for a library docs site | Quick starts / Learn / Guides / Reference, one home per fact; learning graph with no forward mentions; problem-first arc; 5 CI checks (examples compile, export coverage both ways, cross-links, links, redirects via committed URL list) + agent style review |
| setup-ts-deep-modules (in-progress) | Enforce deep modules in a TS repo | dependency-cruiser with 4 rules (root files are entry points, subfolders private, tests through entry points, no cycles); "Done when" per step; proves rules bite: pass -> deliberate deep import must fail -> revert pass |
| software-factory (in-progress) | Design an always-on agent system (tickets -> merged code) | Fixed vocabulary (task, trigger, run, runner, ticket tracker, ticket source, git host, orchestrator, observability platform) with _Avoid_ lists; "start slow" with 3 brakes (checks, automated review, human review) and throttled triggers; 5 questions per task incl. "what stops two runs doing the same work?"; example task catalog (explore, implement, review, rework capped, ratchet, retro) |
| writing-beats (in-progress) | Assemble raw material into an article | Choose-your-own-adventure: 2-3 candidate beats each time, write only the picked one; concept **grounding** tracked so a beat may only use grounded concepts |
| writing-fragments (in-progress) | Mine raw writing material | Grilling that silently appends heterogeneous fragments to one file split by `---`; pushes to coin a **leading word**; re-read from disk before every write |
| writing-shape (in-progress) | Shape a pile into an article | 2-3 candidate openings each implying a thesis; grow block by block arguing format (prose vs list, table vs repeated structure, callout); names gaps in the pile explicitly; raw file read-only |
| git-guardrails-claude-code (misc) | Block destructive git commands | PreToolUse hook script (push, reset --hard, clean -f, branch -D, checkout .) merged into settings; verified by piping a fake JSON and expecting exit 2 |
| migrate-to-shoehorn (misc) | Replace `as` in tests | Before/after patterns mapped to `fromPartial` / `fromAny` / `fromExact` with a checklist ending in typecheck |
| scaffold-exercises (misc) | Course exercise folder scaffolding | Naming scheme + lint rules summary; loop "create stubs -> run linter -> fix until it passes"; `git mv` for renames |

### A4. Techniques worth adopting (detail behind section C)

### gstack

- **Severity + confidence with a display rule.** `plan-eng-review/sections/review-sections.md` (Confidence Calibration), `review/SKILL.md`. Every finding is `[CRITICAL|INFORMATIONAL] (confidence: N/10) file:line — description`. 9-10 = verified by reading code, 7-8 = strong pattern, show both; 5-6 shown with "medium confidence, verify"; 3-4 appendix only; 1-2 only for a suspected catastrophe, marked speculative. Also: `plan-eng-review/sections/review-sections.md`. Before emitting a finding, quote the exact line(s) that motivate it. If you cannot quote them, confidence is forced to 4-5 and the finding never reaches 7+. For framework-generated symbols, quote the Meta/migration/decorator instead.
- **4-gate evidence bar for blockers.** `review/references/blocker-gate.md`. CRITICAL only when all four hold: path:line on every affected file, verbatim on-disk quote, reachable trigger with step-by-step trace, and a check that no caller/guard/framework prevents it. Re-read every cited line before reporting; merge duplicates into one finding with `(also: x.ts:18)` and `confirmed by: core+security`.
- **Four regression classes before "clean".** `review/checklist.md`. Before saying "No issues found" on a non-trivial diff, check: sentinel/edge values (None vs falsy, Ellipsis), side-effect contracts (env, module globals, default kwargs), call order vs early return/throw, and widened or narrowed guard clauses.
- **Fix-first triage.** `review/checklist.md` (Fix-First Heuristic). AUTO-FIX what a senior engineer would apply without discussion (dead code, N+1, stale comments, magic numbers); ASK for security, races, design, fixes >20 lines, removed behavior, user-visible change. All ASK items go into one batched question; output has `AUTO-FIXED:` and `NEEDS INPUT:` blocks. Also: `review/checklist.md` (from tstack). blocker = intended case wrong (fixed every pass); should = real bug in the intended case (fixed if in the diff, else filed); nit = a PR-body note, never a reason for another pass. Stop rules: if a pass grew the diff past the request, cut that first; reaching the pass cap approves nothing.
- **Sideways sweep.** `review/checklist.md`. A finding is a defect class, not a line: grep the same pattern at every other ingress (routes, CLI, workers, cron), rate on the worst sibling, list siblings under one decision. Data loss, trust-boundary skip and uncapped spend are forced CRITICAL and never downgraded.
- **Lead-judgment filter on subagent findings.** `review/sections/review-army.md` stage 4. The parent drops or downgrades merged findings for: nit-only returns ("found nothing"), hypothetical defects with no reaching call site, structure for a case that does not exist, "different design is not a defect", missing context. Independent agreement is the strongest signal; `NO FINDINGS` is a correct result.
- **Gate-integrity review.** `review/checklist.md` (Gate Integrity), `review/gate-integrity.md`. Inventory every hunk in tests/CI/lint/snapshots; read the tagged ones (test removed, snapshot changed without its test, suppression pragma, timeout or threshold relaxed, exception swallowed) and ask "does this silence the failure it was added for, or is it justified by a measurement in this diff?". Gate findings are always ASK, never auto-fixed.
- **Plan completion audit.** `review/sections/plan-completion.md`. Extract up to 50 actionable plan items, class each as DIFF-VERIFIABLE / CROSS-REPO / EXTERNAL-STATE, then mark DONE / PARTIAL / NOT DONE / CHANGED / UNVERIFIABLE. "Conservative with DONE, generous with CHANGED, honest with UNVERIFIABLE"; each gap gets a likely reason (scope cut, context exhaustion, misread, blocked, forgotten) and IMPACT; HIGH impact stops the review with a 3-option question.
- **Coverage diagram with star ratings and a value bar.** `ship/sections/test-coverage.md`, `test-audit/SKILL.md`. Trace every changed branch and user flow into an ASCII tree marked `[★★★ TESTED]`, `[GAP]`, `[→E2E]`, `[→EVAL]`; ★ smoke tests never count. A new test needs 4 answers (what it protects, what regression fails it, why existing coverage misses it, does it need a production seam) and a one-line value card. Also: `ship/sections/test-coverage.md`, `qa/SKILL.md` 8a.5. A regression test must fail at HEAD in its own assertion before the fix, pass at the base as control, and pass after the fix. A pass at HEAD drops the regression label; an import/fixture failure is a test defect, not proof.
- **Bounded fix loop with self-regulation.** `qa/SKILL.md` Phase 8. One minimal fix + its regression test per commit; re-test, revert on churn. Every 5 fixes and after any revert, stop and evaluate; stop immediately after 2 reverts or an unrelated edit; hard cap 50 fixes.
- **Exploratory charter + probe budget.** `qa/sections/exploratory.md`. Write a charter per behavior (contract, risk, entrypoint, exit condition); one probe at a time with a published hypothesis for the next probe; smoke budget 5 min or 12 probes; each input rule gets one probe that breaks only that rule; timeouts and refusals never count as pass.
- **Verification iron law and re-route on change.** `ship/sections/verify-and-push.md`. "No completion claims without fresh verification evidence." The reviewed tree hash is compared with the current tree; any behavior/test/build change (prompts count as behavior) re-runs tests and review before push; docs-only changes keep the earlier review.
- **Review freshness before an irreversible step.** `land-and-deploy/sections/readiness-gate.md`. A review is CURRENT only if its recorded tree still matches; plan reviews use 0 commits CURRENT, 1-3 RECENT, 4+ STALE; any later commit with "fix/refactor/rewrite" or >5 files = STALE. Collect blockers (red) and warnings (yellow) into one report, then one explicit approval.
- **Canary: change-based, persistent alerts.** `canary/SKILL.md`. Capture a baseline before deploy; alert on deltas, not absolutes (3 old console errors stay fine, 1 new is an alert); only alert after the same pattern on 2 consecutive checks; fixed severity ladder (load failure > new console error > 2x load time > new 404).
- **Vet the number (7 questions).** `benchmark/sections/vet-the-number.md` (from pstack). Write the expected claim first; then: why not double (name the limiter), was it tuned, did it break a physical limit, did it error, does it reproduce (>=5 alternating runs, median + range, gap smaller than spread = no difference), does it matter end-to-end, did the work even run. Lead with verdict + number + run count + range + limiter.
- **Design twice + 8 red flags.** `plan-eng-review/sections/review-sections.md` ("Two shapes before one"). For any new module/boundary, require a structurally different second shape (5-line sketch if missing), pick the deeper interface, and screen for: shallow module, information leakage, temporal decomposition, pass-through method, split ownership, two ways to do one task, importable internals, hand-synced list.
- **Error & Rescue map.** `plan-ceo-review/sections/review-sections.md` Section 2. A table per new codepath: what can go wrong, exception class, handler, what the user sees, which test covers it; catch-alls flagged. Paired with "zero silent failures" and "trace happy, nil, empty, upstream-error paths".
- **Rate 0-10, say what 10 looks like, re-rate.** `plan-design-review/SKILL.md`, `plan-devex-review/SKILL.md`. Each dimension gets a score and the concrete gap to 10; after the chosen fix, re-rate ("Now 8/10, still missing mobile nav"). Below 7 triggers a deeper step (mockup). Also: `references/preamble-full.md`. Every question with options that differ in coverage shows `Completeness: X/10` (10 = all edge cases, 7 = happy path, 3 = shortcut) plus a Recommendation line with a reason; options that differ in kind say so instead of a fake score. One decision per question.
- **Forcing questions + evidence ladder + anti-sycophancy.** `office-hours/sections/phase-2a-startup-diagnostic.md`. Start with "name one real user/payer"; rank evidence prepay > signed contract > paid pilot > priced LOI > unpriced LOI > praise; push twice on every vague answer; banned phrases ("That's an interesting approach", "You might want to consider"); always take a position and say what evidence would change it; end with one assignment and a dated KILL/CONTINUE test.
- **Spec interrogation with an executability gate.** `spec/SKILL.md`, `spec/sections/gate-and-file.md`. Do not draft until who/current/desired/why-now/done-when are answered and out-of-scope is locked; cite real code before technical questions; quantify ("several files" not allowed). An independent model scores executability by an unfamiliar implementer 0-10; >=7 files it, <7 gets one revise round.
- **Retirement card and knockout pre-filter for tests.** `test-audit/SKILL.md`. Shortlist mechanically (assertion-free, self-compare, grep tests), optionally stub each function body and flag functions whose tests still pass (SURVIVED). A retire/rewrite verdict needs a full card: test, detects, non_test_callers, search_command, stronger_proof, history (git log), unlocks, validation. Approval per owner batch.
- **Chesterton's fence for cuts.** `complexity-killer/SKILL.md`. Each candidate gets KEEP / NARROW / REMOVE / UNKNOWN with cost, unique harm (irreversible / reversible / unknown), safe cut and exact reversal command (`git restore --source=<sha>` or `git revert`). Never bias to deletion; UNKNOWN holds in place.
- **Shared-code rubric.** `deslop-shared-libs/SKILL.md`, `plan-eng-review/sections/review-sections.md`. Extraction needs >=2 verified first-party callers with lines; reuse an existing helper first; keep the helper small; show removed/added/saved lines separately, tests included; cap at 5 ideas, recommend 3; "none" is valid.
- **Edit ladder and levels for skills.** `write-skill/SKILL.md`, `write-skill/references/diet.md`. Put each fact on the lowest level that reaches the agent in time (description, SKILL.md, references, tool help, tool errors). Prefer fixing the tool over adding prose; add a line only with evidence; edit, do not append. For a diet: write 8-15 eval tasks before any cut, run before/after/no-skill 3 trials each, ship only if no task that passed before now fails.
- **Lean checkpoint with reversals.** `context-save/SKILL.md`. 20-30 lines: Active Decisions (replace on change), Reversals / Do-Not-Repeat with the reason, Open Promises with the exact next step, Workspace. Restore honors reversals at once and reports HEAD drift.
- **Diataxis coverage map for docs.** `document-release/SKILL.md` Step 1.5. For each new/changed public item, mark reference / how-to / tutorial / explanation coverage; zero = critical gap, reference-only = common gap; check diagrams for renamed entities. Factual fixes applied without asking; narrative, security or removal changes asked; CHANGELOG never regenerated.
- **Weighted health score with honest coverage.** `health/SKILL.md`. Per-tool thresholds map to 10/7/4/0, weighted composite over tested categories only, labelled "partial coverage" if any are skipped, "N/A" if none ran; record the checker exit code before any parser; append to a history file and show the trend.
- **Retro metrics that point at review gaps.** `retro/SKILL.md`. Fix ratio >50% flags "ship fast, fix fast"; files changed 5+ times are hotspots; reverts and same-file follow-ups within 48 h form a "second look" list; deliberate shortcut markers are harvested into a debt ledger. Also: `learn/SKILL.md`, `review/sections/plan-completion.md`. Learnings are one-sentence insights with key, type, confidence 1-10 and files; latest per key wins; prune flags entries whose files are gone or that contradict another type; only plan-sourced gaps are logged as learnings (commit-sourced ones are too noisy).
- **Disposition for stale work.** `modernize/SKILL.md`. Restate the PR as three sentences, check textual and conceptual drift on the base (renamed helper, base already fixed it, decision went the other way), pick exactly one of MODERNIZE / REWORK / CLOSE, and prove the rebase lost nothing with a range-diff where every changed hunk has one explanation line.
- **Destructive-command guard as a hook.** `careful/SKILL.md`. Pattern families return "ask" (recursive delete outside scratch, DROP/TRUNCATE, force-push, reset --hard with work, cloud delete) or hard deny (delete of /, ~, force-push to default branch); scratch paths are allowlisted; user patterns can only add rules.

### pstack

- **Router with copied steps.** `skills/poteto-mode/SKILL.md` "Playbooks": the agent matches the task to one named playbook, opens `playbooks/<title>.md`, and copies its numbered steps into the todo list before work starts. No match, large, or unattended work routes to `figure-it-out`, which first designs a new playbook.
- **Principle citation gate.** `skills/poteto-mode/SKILL.md` "Non-negotiables": the reply names each principle that shaped a decision and the specific choice it changed, and may cite only principles whose leaf file was read this session. This makes principle use checkable instead of decorative.
- **Kickoff carries the rules.** `poteto-mode/SKILL.md` + `worker.md`: every subagent kickoff starts with "Read <path>/worker.md before anything else.", because operator rules do not reach a subagent any other way. worker.md also says "the bar in your kickoff is the whole bar", which stops delegates from inventing extra gates.
- **The 5-part prompt.** `docs/guide/02-poteto-mode.md` and `poteto-help/references/prompting.md`: a prompt holds the goal, a done check that can pass or fail, the proof to show (command output, video, stored value, before/after number), what is already known, and real constraints ("repro first", "zero behavior change"). Leave out the how, the list of skills, and the user's theory of the cause, because a stated guess narrows the search.
- **Fixed reply shape per playbook.** Every playbook ends with a `**Reply:**` line that lists the exact fields (e.g. bug-fix: what was broken, root cause, fix, how verified, failing-then-passing output verbatim). The output contract lives beside the steps, so the reviewer always gets the same fields.
- **Skip with reason, never drop.** `playbooks/feature.md` step 3: the throughput checkpoint is 4 todo items, and an item that does not apply stays as `n/a: <reason>`. Read-only playbooks keep a one-line `throughput checkpoint: n/a, read-only investigation`.
- **Failing repro lands before the fix.** `playbooks/bug-fix.md` steps 1, 5 and `skills/tdd/SKILL.md`: reproduce on the real surface yourself, confirm the new test fails for the intended reason, then fix, and stage commits so the failing test is first in history. tdd adds "prefer no new test over a bad test" with a concrete list of bad tests.
- **Binary-search debugging.** `playbooks/bug-fix.md` step 2: list candidate hypotheses, each pass take the split that removes the most problem space, get runtime evidence, eliminate. Confirm the surviving mechanism with runtime evidence before any design work.
- **Attack the premise after two failures.** `principle-attack-the-premise`: when two fixes sharing one premise fail the same gate, write the premise as one sentence and run an observation that would differ if it were false. No third fix before that.
- **Keep-or-revert loop with a floor.** `playbooks/hillclimb.md`: one change, one measurement with a frozen harness, keep only if the metric beats noise and the regression gate is green, otherwise revert fully. The stop predicate pairs a target with a minimum attempt count, so a lucky early win cannot end the run, and a plateau means pivot.
- **Predicate-driven autonomy.** `playbooks/autonomous-run.md`: state the exit as a checkable predicate before iteration 1, wake on events with a heartbeat fallback, never relax the predicate. `docs/guide/07-overnight.md` adds an escape hatch ("if truly stuck after a few hours, stop and write up why") and "a duration is not a finish condition".
- **Arena: N designs, rubric, cross-vendor judge, graft.** `skills/arena/SKILL.md`: a 3-6 criterion rubric is written before fan-out and hidden from candidates; each candidate works in its own worktree; a judge from a different vendor scores per criterion while the parent reads every candidate; pick the base, then hand-graft 1-2 ideas per loser. Wild divergence means the frame was wrong, so re-run instead of averaging.
- **Swarm with a declared selection rule.** `skills/swarm/SKILL.md`: choose partition, race, or mix, and declare `first pass`, `rank all`, or `best-of` before spawning. Workers report PASS / ISSUES / BLOCKED with the exact SHAs and method; a result without them is respawned once, then recorded as a gap that never counts as a pass.
- **Findings must be proven by a run.** `skills/interrogate/SKILL.md`: adversaries on several models must give the exact command, its output, and the output the intent requires. The orchestrator reruns each command, keeps only reproduced failures that break the intent, merges by root cause, and lists dropped counts per adversary.
- **One safety fact, proven.** `skills/blast-radius/SKILL.md`: find the single fact that makes the change safe and push it down a 5-level ladder (said so, file:line, walked the failure, ran a script against the real code, reproduced in the app). The reply states which level was reached or writes "unproven".
- **Independent verifier owns the verdict.** `playbooks/shipping.md` and `autopilot-full.md`: only an agent that did not write the code can post PASS / PASS+NOTES / FAIL, because an author checks what it meant to build. Green CI and bot approvals are not verdicts. `git patch-id` comparison decides whether a verdict survives a rebase.
- **Three-way verdict, inconclusive is not a pass.** `figure-it-out` Phase C, `verify-this` (sibling), feature/perf playbooks: VERIFIED / NOT VERIFIED / INCONCLUSIVE, and wrong-surface or inconclusive evidence is flagged, never counted as success.
- **Benchmark checklist.** `skills/benchmark-checklist/SKILL.md`: 7 questions each needing run evidence, including at least 5 alternating A/B runs with median and range, the Amdahl check ("removing 10% of the run gives at most ~11%"), error counts, and proof that the work ran inside the timed region.
- **Blinded eval hygiene.** `playbooks/eval.md`: no meta words (eval, judge, score, arena) in anything a candidate sees; preregister variants, checks and threshold; control arm on identical (task, model) cells; negative-control task; ablation; k>=2 trials; swap A/B order across judge passes and check verbosity bias; verify adherence from transcripts, not self-report.
- **Prose must earn its place.** `skills/no-prose/SKILL.md`: classify each claim, convert enforceable ones to lints/types/tests whose error names the fix, delete the prose, then run a blinded ablation (full vs domain-only vs minimal, 3 replicates) against a preregistered prune rule. Prose that misses the bar is deleted.
- **Fix the class at the highest level.** `skills/correct/SKILL.md`: a mistake class needs 2 occurrences; fix by architecture, then types/lint, then behavior tests, and docs only for judgment calls. Prove each new check fails on a real past mistake, and keep a rule table pairing each rule with its enforcer.
- **Decision log with audit and reviewer.** `skills/show-me-your-work/SKILL.md`: append-only TSV with ts, phase, decision, why, evidence pointer, result; `start` rows mark each run. At the end, audit the rows against the transcript (supersede, never edit), then a different-vendor reviewer writes an "Attention" section that leads with `reviewed by <model>`.
- **Verification skill generator.** `skills/create-verification-skill/SKILL.md`: interview the repo (surface, run, drive, observe, isolate), write Launch / Doctor / Drive / Evidence / Cleanup / Helpers plus a feature map, then run it end to end once and confirm the evidence survives cleanup. "A generated skill that was never executed is a draft."
- **Checks must be seen to fail.** `create-formal-verification-skill` and `maintain-formal-verification-skill`: every property is shown failing on a deliberately broken variant; after an update that passes, break the code again to prove the check still catches it. Update the model from the code before rerunning, not from what makes it pass.
- **Catch-up contract.** `skills/ketchup/SKILL.md` and `recall`: open with one sentence naming what waits on the user, story under 100 words, each action item ~30 words with pick, impact, evidence and risk. recall uses a capsule of at most 5 bullets, one status tag per thread (`[merged #N]`, `[open PR #N]`, `[in flight <branch>]`...), at most 5 problems, and one next move.
- **Reflect with a durability filter.** `skills/reflect/SKILL.md`: keep a learning only if it holds in 6 months, changes future behavior, and routes to a skill used in the session; anything a lint could enforce goes to a backlog. Present Accepted / Rejected / Backlog and wait for approval before editing.
- **Bot-comment triage with learned patterns.** `poteto-mode/references/bugbot-triage.md`: classify fix / dismiss / ask; dismiss needs a concrete disproof; learned skip patterns carry confidence (candidate, recurring, strong) and explicit "skip when" and "do not skip when" fields; security, data, migration and concurrency findings are always ask.
- **Deeper, not bigger.** `skills/sharpen/SKILL.md`: before rewriting a prompt, state what a top professional would add, the rawest source material, the methods and tools, and what outside proof would show it is right. The rewrite tells the agent to settle forks by experiment and leave only preference calls to the user.
- **Fresh subagent per round.** `poteto-mode/SKILL.md` "Subagents": a fix round or retry goes to a fresh agent with the original brief, later directives, and the previous report; resume only when state is costly to move (checkout, uncommitted changes, running process). A second opinion is the same prompt on another vendor's model.
- **Immutable coordinates and fail-closed automation.** `automations/benny/skills/*`: freeze channel and thread ids before any work, preflight the parent before every post, accept a triage verdict only by trusted author plus exactly one machine marker, and require the symptom twice through the real UI before a fix. Missing config or adapter capability means stop, not guess.

### mattpocock/skills

1. **Tight, red-capable feedback loop before any theory** (`engineering/diagnosing-bugs/SKILL.md`). Phase 1 ends only when the agent names one command it has already run (output shown, redacted) that is red-capable on the user's exact symptom, deterministic, fast, and agent-runnable; "no red-capable command, no Phase 2". It lists 10 ways to build the loop in order (failing test, curl, CLI + snapshot diff, headless browser, replay captured trace, throwaway harness, fuzz, `git bisect run` harness, differential old-vs-new, HITL script).
2. **Minimise, then 3-5 falsifiable ranked hypotheses** (`engineering/diagnosing-bugs/SKILL.md`). Cut one element at a time until removing any one turns the loop green; each hypothesis states "If X is the cause, then changing Y makes it disappear", shown to the user (do not block if AFK). Probes map to one prediction each; debug logs get a unique tag like `[DEBUG-a4f2]` so cleanup is one grep; cleanup checklist includes stating the correct hypothesis in the commit.
3. **Regression test only at a correct seam** (`engineering/diagnosing-bugs/SKILL.md`). A seam too shallow to reproduce the real call pattern gives false confidence; "no correct seam" is itself a finding that routes to architecture work. When forcing red by mutating code, diff against a pristine copy to prove the mutation landed.
4. **Grilling in rounds over a design-tree frontier** (`productivity/grilling/SKILL.md`). Ask every question whose prerequisites are settled in one round, numbered, each with a recommended answer phrased so "yes" accepts it; dependent questions wait for a later round. Facts come from sub-agent lookups, never the user; decisions go to the user; done when the frontier is empty and the user confirms shared understanding.
5. **Inline domain glossary + strict ADR bar** (`engineering/domain-modeling/*`). Call out term conflicts with GLOSSARY.md the moment they appear, stress-test with invented edge cases, check claims against the code, and write the glossary entry immediately (format: bold term, 1-2 sentence "what it is", `_Avoid_:` synonyms). ADR (`docs/adr/NNNN-slug.md`, can be one paragraph) only when hard to reverse AND surprising AND a real trade-off; on change, write a new ADR listing the old one in Considered Options and delete the old file.
6. **Deep-module vocabulary as a shared reference skill** (`engineering/codebase-design/SKILL.md`). Depth = behaviour per unit of interface (leverage for callers, locality for maintainers); "interface" includes invariants, error modes, ordering and performance. Rules: deletion test (does complexity reappear in N callers?), interface is the test surface, one adapter = hypothetical seam, two = real.
7. **Dependency categories decide the test strategy** (`engineering/codebase-design/DEEPENING.md`). In-process (merge and test directly), local-substitutable (PGLite/in-memory FS stand-in), remote-but-owned (port + HTTP adapter + in-memory adapter), true external (injected port + mock). "Replace, don't layer": delete old shallow-module unit tests once interface tests exist.
8. **Design it twice with constrained parallel sub-agents** (`engineering/codebase-design/DESIGN-IT-TWICE.md`). Show the user a problem-space framing (constraints, dependency categories, rough sketch), then spawn 3+ fresh sub-agents each with a different constraint (minimise entry points; maximise flexibility; optimise the common caller; ports & adapters). Each returns interface, usage example, what it hides, adapter strategy, trade-offs; the lead compares on depth/locality/seam placement and gives an opinionated pick or hybrid.
9. **Two-axis review in isolated sub-agents** (`engineering/code-review/SKILL.md`). Pin a fixed point (`git diff --merge-base <ref>` + untracked files), fail early on a bad ref or empty diff, find the spec (commit issue refs -> argument -> docs/specs/.scratch -> ask). Standards agent gets all standards files plus a 12-smell Fowler baseline pasted in full; Spec agent reports missing, scope creep, and wrong-implementation items quoting the spec line; output is two verbatim sections with the worst issue per axis, never cross-ranked.
10. **TDD with pre-agreed seams and named anti-patterns** (`engineering/tdd/SKILL.md`, `tests.md`, `mocking.md`). Confirm the seams (each with a note on what it catches and misses) before writing any test; one test -> one minimal implementation per cycle. Anti-patterns with tells: implementation-coupled, tautological (expected value recomputed like the code), mock drift (mock does what the real dependency never would), horizontal slicing. Mock only at system boundaries; prefer SDK-style per-operation interfaces over a generic fetcher.
11. **Tracer-bullet tickets with blocking edges** (`engineering/to-tickets/SKILL.md`). Each ticket is a thin end-to-end slice through all layers, demoable on its own, sized for one fresh context, prefactoring first. Every ticket declares "Blocked by"; the user is quizzed on granularity and edges before publishing; wide refactors use expand -> batched migrate tickets -> contract.
12. **Spec template that avoids stale details** (`engineering/to-spec/SKILL.md`). Synthesise, do not interview; agree test seams (highest possible, ideally one). Sections: Problem, Solution, exhaustive numbered user stories, Implementation Decisions (modules, interfaces, schema, contracts; no file paths or code, except decision-dense prototype snippets), Testing Decisions with prior art, Out of Scope.
13. **Durable agent brief as the contract** (`engineering/triage/AGENT-BRIEF.md`). Fields: Category, Summary, Current behavior, Desired behavior (edge cases, errors), Key interfaces (types, signatures, config shapes), Acceptance criteria (each independently testable), Out of scope. Behavioural not procedural; never file paths or line numbers because the brief may wait weeks; includes good/bad examples and a PR variant ("what is left to do to the diff").
14. **Triage state machine + out-of-scope knowledge base** (`engineering/triage/SKILL.md`, `OUT-OF-SCOPE.md`). Exactly one category (`bug`/`enhancement`) and one state (`needs-triage`, `needs-info`, `ready-for-agent`, `ready-for-human`, `wontfix`). Before recommending: search for an existing implementation by domain concept and match `.out-of-scope/*.md` by concept, not keyword; reproduce the bug before grilling. Rejected enhancements get one file per concept with reason and a "Prior requests" list; already-implemented never goes there.
15. **Task-graph frontier execution with fresh implementers** (`engineering/implement-spec/SKILL.md`). Optional exploration subagent writes notes outside the repo for all later agents; each ticket gets a fresh implementer in its own worktree (verify base, run `tdd`, merge integration tip before reporting); a merger subagent lands work; new frontier tickets launch as blockers clear; one final code-review whose fixes go to a single fresh implementer; worktrees cleaned.
16. **Context pointers instead of retyped context** (`engineering/implement-spec/SKILL.md`, `in-progress/ea/SKILL.md`, `productivity/handoff/SKILL.md`). Briefs to subagents point at spec, tickets, notes, commits, wiki pages and add only goal, what is ruled out, and scope. Handoff docs reference existing artifacts by path/URL and never duplicate them.
17. **Wayfinder map with fog of war** (`engineering/wayfinder/SKILL.md`). The map issue holds Destination, Notes (skills to load), Decisions so far (one-line gist + link per closed ticket, an index not a store), Not yet specified (fog: ticket only when the question can be stated precisely), Out of scope (closed, never graduates). Tickets are typed research (AFK, subagent, always blocks a grilling ticket) / prototype / grilling / task; claim = assign first; one ticket per session; resolution = comment + close + pointer on the map; refer to tickets by name, not `#42`.
18. **Prototype as liftable logic + reproducible scenarios** (`engineering/prototype/LOGIC.md`, `UI.md`). Logic: question stated visibly at top, pure reducer/state machine with no DOM access, readable state panel re-rendered after every click, free-play buttons, scenario tabs that reset state (happy path, tricky edge, illegal attempt). UI: 3 (max 5) structurally different variants on the existing route behind `?variant=`, floating switcher, hidden in production; winner folded in, all variants kept on a throwaway branch as primary source.
19. **Wizard template for human-only steps** (`engineering/wizard/SKILL.md`, `template.sh`). Scope from repo files (every `secrets.*` in CI is a value to produce); per stage record where the value comes from, where it is written, and whether it is secret; never invent UI steps you do not know. Fixed library: stage N/M, `open_url`, `ask_secret`, idempotent `write_env`, `set_secret`, `confirm` before irreversible; verify with `bash -n` + shellcheck and a static trace, never run it.
20. **Every step ends on a "Done when"** (`engineering/wizard/SKILL.md`, `in-progress/setup-ts-deep-modules/SKILL.md`, `productivity/to-questionnaire/SKILL.md`; theory in `productivity/writing-for-agents/SKILL.md`). Completion criteria must be clear (checkable) and demanding (exhaustive: "every value lands where step 1 said"). setup-ts-deep-modules ends on "prove the rule bites": pass, inject a violation and see it fail, revert and pass.
21. **Writing-for-agents levers** (`productivity/writing-for-agents/SKILL.md`, `SKILL-MECHANICS.md`). Descriptions are context pointers: front-load the leading word, one trigger per distinct branch. Progressive disclosure: inline what every branch needs, push branch-only material to sibling files. Use pretrained leading words (_tight_, _red_, _frontier_, _tracer bullet_, _fog of war_) to replace restated triads; phrase the positive target instead of prohibitions; hunt no-ops; model-invoke only if the agent or another skill must reach it, otherwise user-invoke plus a router skill.
22. **Retro aimed at the environment, not the code** (`engineering/retro/SKILL.md`). Seven categories with "Use when" triggers, severity-ordered; mechanical violations become a lint rule / hook / CI job, judgement calls go to CODING_STANDARDS.md (read at review, not implementation); a repo with no guardrail is itself a finding; AGENTS.md holds only navigation pointers.
23. **PR body: smallest visual + evidence + door** (`engineering/pr/SKILL.md`). Pick the smallest view (pseudocode, call tree, component tree, file tree, Mermaid, or a diff of one of those trees); before/after evidence (screenshot best, test output next); one-way vs two-way door and a one-word blast radius.
24. **Phase-boundary decision tree** (`engineering/ask-matt/PHASE-BOUNDARIES.md`). At a boundary only, ask in order: continue (needs this phase as primary source, or smart zone left ~150k)? clear (context disposable)? handoff (new harness/dir/colleague/side task)? subagent (AFK-able)? else compact with an instruction. Every move but Continue turns a primary source into a lossy secondary one.
25. **Factory brakes and run hygiene** (`in-progress/software-factory/SKILL.md`, `EXAMPLE-TASKS.md`). Runs never wait for a human; they end and a human change re-triggers. Add one throttled trigger at a time behind automated checks, automated review, human review; cap rework loops at a few tries then label for a human; per task answer trigger, reads/writes, next trigger, human re-entry, and "what stops two runs doing the same work?". Fix runs never chain; ratchet task takes one file per day off a lint exception list.
26. **Agent memory as dated history** (`in-progress/ea/SKILL.md`). Wiki with `index.md` and one-thing pages; ingest updates every touched page, query before deciding or briefing, periodic lint pass for contradictions and orphans. Every claim is dated or pinned to a commit ("As of repo@abc1234 ..."); changes add a new claim and mark the old superseded.

## B. Need map

Legend for "mush today": `skill#job`, a role or flow (not a skill), or **GAP**.
Verdict: **as good** / **weaker: <why>** / **gap**. "Best ref" names the reference that sets the bar.

### B1. Plan and spec

| # | Need | Reference skills | mush today | Verdict vs best ref |
|---|---|---|---|---|
| N1 | Interview to settle open decisions | mp grilling, grill-with-docs; gs spec (phase 1); ps interrogate (intent step) | plan#interview | as good (adapted from mp grilling: frontier, recommended answer) |
| N2 | Write numbered build steps for another agent | gs plan-eng-review; ps multi-phase-plan, architect; mp to-spec | plan#steps | weaker: no scope challenge (gs: >=8 files or >=2 new classes asks "can this be smaller"), no second shape before the first (gs "two shapes before one"), no per-path failure map (gs Error & Rescue map), no "skip the plan for 1-2 obvious files" (ps) |
| N3 | Critique a written plan | gs plan-eng-review, autoplan; ps interrogate | plan#critique | weaker: no confidence per problem with the quote-or-cap rule (gs: cannot quote the line => confidence 4-5), no 8 design red flags (shallow module, pass-through, split ownership, hand-synced list...), no Mechanical / Taste / User-challenge classes (gs autoplan) |
| N4 | Pre-mortem risks of a change | gs plan-ceo-review (Error & Rescue), eval-plan; ps principle-outcome-oriented-execution | plan#risks; judge#risks | as good (FMEA S/L/D with categories and spikes is stronger than every ref) |
| N5 | Turn vague intent into a spec or issue | mp to-spec, triage AGENT-BRIEF; gs spec | GAP (task template S10 has 5 fields, no spec job) | gap |
| N6 | Split a plan into tickets / slices with blocking edges | mp to-tickets, wayfinder; ps multi-phase-plan | GAP | gap |
| N7 | Challenge the premise and scope ("should we build this, this big?") | gs office-hours, plan-ceo-review (4 scope modes); ps principle-attack-the-premise, sharpen | lean-code ladder rung 1 only | weaker: no forcing questions, no scope modes (expand / hold / reduce), no evidence ladder, no "name one real user" check |
| N8 | Plan work too big for one session (map, fog of war, one ticket per session) | mp wayfinder; ps figure-it-out, multi-phase-plan | GAP (a flow runs one task) | gap |

### B2. Design and architecture

| # | Need | Reference skills | mush today | Verdict vs best ref |
|---|---|---|---|---|
| N9 | Compare 2+ design shapes and pick one | mp codebase-design DESIGN-IT-TWICE; ps arena, architect, principle-exhaust-the-design-space; gs plan-eng-review | build flow council: propose role + judge#proposals | weaker: proposers are not given different constraints (mp: minimise entry points / maximise flexibility / optimise common caller / ports-adapters), no rubric written before fan-out and hidden from candidates (ps arena), no "graft 1-2 ideas per loser", no "wild divergence = reframe" |
| N10 | Survey the codebase for deepening / architecture friction | mp improve-codebase-architecture, codebase-design; ps principle-minimize-reader-load | GAP | gap |
| N11 | Domain language, glossary, ADRs | mp domain-modeling (ADR bar: hard to reverse + surprising + real trade-off) | note role (decision notes), not a skill | weaker: no glossary with `_Avoid_` synonyms, no ADR bar, terms not challenged live |
| N12 | Throwaway prototype to answer one design question | mp prototype (LOGIC.md, UI.md); ps prototype, visual-parity; gs design-shotgun | GAP | gap |
| N13 | Visual / UX design (design system, visual review) | gs design-*, plan-design-review, ios-design-review | GAP | gap (defer: needs a browser surface, see C) |

### B3. Build a feature

| # | Need | Reference skills | mush today | Verdict vs best ref |
|---|---|---|---|---|
| N14 | Build test-first | mp tdd, implement; ps tdd, feature; gs build-check | test#first + write role | weaker: test seams not agreed before the first test (mp: each seam with what it catches and misses), no vertical-slice rule (mp: one test -> one impl, horizontal slicing is an anti-pattern) |
| N15 | Honest assertions | mp tdd/tests.md; ps principle-test-behavior-not-implementation; gs test-audit value bar | test#honest | as good (hand-derived expected values, change detectors, properties, boundaries) |
| N16 | Mocks and fakes | mp tdd/mocking.md, codebase-design/DEEPENING.md; gs digital-twin | test#mocks | weaker: no dependency categories deciding the test strategy (mp: in-process / local-substitutable / remote-owned / true external), no fake tiers (gs: official simulator > spec proxy > cassettes > local twin) |
| N17 | Mutation check of the new tests | gs test-audit knockout; ps create-formal-verification-skill ("seen to fail") | test#mutation | as good |
| N18 | Run checks until green without cheating | gs build-check; ps fix-ci (sibling) | engine gate loop + writer | weaker: no written rules "never weaken a test or config", "pre-existing only if red before your first edit", "stop when the error count stops shrinking" (gs build-check) |
| N19 | Refactor with behaviour pinned | ps refactoring, principle-subtract-before-you-add, principle-migrate-callers-then-delete-legacy-apis; mp to-tickets (expand-migrate-contract) | GAP (lean-code forbids unrequested refactoring only) | gap |
| N20 | Large migration or port in slices | gs port (5,000-line slices, parity); mp to-tickets; ps principle-outcome-oriented-execution | plan#risks (risks only) | gap (execution side) |

### B4. Fix a bug

| # | Need | Reference skills | mush today | Verdict vs best ref |
|---|---|---|---|---|
| N21 | Diagnose the root cause | mp diagnosing-bugs; ps bug-fix; gs ios-fix | debug#diagnose (+ fix flow, judge#diagnoses) | weaker: no "feedback loop first" gate (mp: no red-capable command, no phase 2; 10 ranked ways to build the loop), no minimisation step, no 3-5 ranked falsifiable hypotheses ("if X, then changing Y removes it"), no binary split (ps), no tagged debug logs `[DEBUG-xxxx]` for one-grep cleanup |
| N22 | Trace a bad value to its origin | ps principle-fix-root-causes | debug#trace | as good |
| N23 | Flaky test | gs build-check (flake handling); ps babysit (one rebuild) | debug#flaky | as good (stronger than every ref) |
| N24 | Guards after a data bug | ps principle-boundary-discipline | debug#harden | as good |
| N25 | Repeated failed fixes | ps principle-attack-the-premise (after 2, write and test the premise) | debug SKILL.md "after three failed fixes, stop" | weaker: stops at 3 and talks architecture; ps tests the shared premise after 2 with one observation that would differ |
| N26 | Live process / profile forensics (spin, leak, slow frame) | ps runtime-forensics, trace-forensics | GAP | gap |
| N27 | Triage incoming bug reports and issues | mp triage (state machine, out-of-scope KB, agent brief); ps benny triage; gs spec (dedupe) | triage role and flow (notes -> tasks) | weaker: no reproduce-before-accept, no state labels (needs-info / ready-for-agent / wontfix), no "already implemented?" and prior-rejection check, no agent-brief output |

### B5. Performance

| # | Need | Reference skills | mush today | Verdict vs best ref |
|---|---|---|---|---|
| N28 | Fix one slow path | ps perf-issue (7 mantras in cost order) | GAP | gap |
| N29 | Vet a measured number / benchmark | ps benchmark-checklist, principle-explain-the-number; gs benchmark (5 runs, median + range, thresholds) | GAP | gap |
| N30 | Climb one metric over many attempts | ps hillclimb (keep or revert, floor on attempts) | GAP (a flow could loop) | gap |

### B6. Review code

| # | Need | Reference skills | mush today | Verdict vs best ref |
|---|---|---|---|---|
| N31 | Find how a diff breaks | gs review + checklist; mp code-review (standards axis); ps interrogate | review#break | weaker: no fixed finding line with severity and confidence (gs `[CRITICAL|INFORMATIONAL] (N/10) path:line`), no 4 regression classes before "clean" (sentinels, side-effect contracts, call order vs early return, widened guards), no sideways sweep (one finding = a defect class: grep the same pattern at every other entry) |
| N32 | Check the change against task / plan / spec | mp code-review (spec axis); gs review plan-completion | review#task | weaker: no item status set (gs DONE / PARTIAL / NOT DONE / CHANGED / UNVERIFIABLE, "conservative with DONE") and no gap reason (scope cut, misread, forgotten...) |
| N33 | Review a PR against its text | gs review; dyl-review (sibling) | review#pr | as good |
| N34 | Security review | gs review/specialists/security.md; thermos (sibling) | review#security, judge#security | weaker: no concrete-harm scope rule (and the "not a breach" list), no auth depth items (IDOR, role downgrade, error pages leaking past a guard, session rebinding), no LLM output trust boundary class (gs checklist) |
| N35 | Find duplicated code | gs deslop-shared-libs; mp code-review | review#reuse | as good (gs adds ">=2 verified callers" and lines saved; small add, see C) |
| N36 | Gate integrity: tests removed, thresholds relaxed, errors swallowed | gs review/gate-integrity.md | review#break step 4 (one line) | weaker: no hunk inventory of tests/CI/lint/snapshots, no "does this silence the failure it was added for?" question, gate findings not forced to ask |
| N37 | Specialist lenses (performance, data migration, API contract, concurrency, state machines) | gs review/specialists/* | GAP | gap |
| N38 | Blast radius: what else does this break | ps blast-radius (one safety fact, 5-level proof ladder) | review#break step 1 (callers) | weaker: no "name the one fact the change is safe because of", no proof level reported |
| N39 | Merge several reviews into one | gs review-army lead-judgment filter; ps interrogate; ps arena cross-judge | judge#findings, judge#security, judge#critiques | as good (anonymous labels, keep single findings with evidence, refute with evidence) |
| N40 | Findings proven by a run, not by reading | ps interrogate (command, output, expected output; orchestrator reruns) | judge#findings (reading only) | weaker: no run-proof path when the judge can run commands |
| N41 | Recheck fixes of earlier findings | ps babysit; gs ship (reviewed-tree hash) | review#recheck | as good |
| N42 | Triage review-bot and human PR comments | ps bugbot-triage; gs greptile-triage | sceptic role + judge (review flow) | as good (two blind sceptics + judge) |

### B7. Verify and QA

| # | Need | Reference skills | mush today | Verdict vs best ref |
|---|---|---|---|---|
| N43 | Drive the real app and find bugs (exploratory QA) | gs qa, qa-only; ps create-verification-skill, maintain-verification-skill; verify-this, control-ui (sibling) | GAP (the gate runs tests only) | gap |
| N44 | Prove a claim works, verdict by a non-author | ps shipping, figure-it-out, principle-prove-it-works; verify-this (sibling); gs ship (fresh evidence) | gate + review#task; task template "Proof" field | weaker: no 3-way verdict VERIFIED / NOT VERIFIED / INCONCLUSIVE, no baseline vs treatment artifact, "inconclusive" can pass as done |
| N45 | Post-deploy watch | gs canary | GAP | gap (defer: needs deploy access) |
| N46 | Fakes for external services in E2E | gs digital-twin | test#mocks (unit level only) | weaker: see N16 |

### B8. Ship, PR, land

| # | Need | Reference skills | mush today | Verdict vs best ref |
|---|---|---|---|---|
| N47 | Write the PR title and body | mp pr (smallest visual, before/after, one-way/two-way door); ps opening-a-pr (fixed headings, <=40 lines); gs ship | GAP as a skill (mush/pr.py is code) | gap |
| N48 | Drive a PR to merge-ready (CI, conflicts, threads), never merge | ps babysit, autopilot-stack; gs land-and-deploy readiness gate; fix-ci, loop-on-ci (sibling) | review flow (threads only) | weaker: no order conflicts > threads > CI, no "a flake earns one rebuild", no review-freshness rule (gs CURRENT / RECENT / STALE) |
| N49 | Fix a failing CI job | fix-ci (sibling); gs build-check | fix flow (evidence = failing gate) + debug#diagnose | as good |
| N50 | Stale PR: rebase, rework or close | gs modernize (MODERNIZE / REWORK / CLOSE, range-diff proof); fix-merge-conflicts (sibling) | GAP | gap |
| N51 | Version, changelog, release notes | gs ship, document-release (CHANGELOG edit-only) | GAP | gap |

### B9. Docs and prose

| # | Need | Reference skills | mush today | Verdict vs best ref |
|---|---|---|---|---|
| N52 | Update docs after a change | gs document-release (Diataxis coverage map); ps technical-writing; mp perfect-docs | GAP | gap |
| N53 | Write new docs for a module or project | gs document-generate; ps technical-writing; mp perfect-docs | GAP | gap |
| N54 | Plain, de-slopped prose | ps unslop, technical-writing, bro; mp wait-what | mush styles (STE `[style]`), not a skill | as good (style is applied to every agent; no skill needed) |
| N55 | Diagrams of code or state | gs diagram; ps statechart; mp pr (smallest visual) | GAP (UI draws skill/flow graphs only) | gap (low priority) |

### B10. Explain and catch up

| # | Need | Reference skills | mush today | Verdict vs best ref |
|---|---|---|---|---|
| N56 | How does X work | ps how, investigation (fixed shape: Overview / Key Concepts / How It Works / Where Things Live / Gotchas) | GAP | gap |
| N57 | Why is X this way (from commits and PRs) | ps why | GAP | gap |
| N58 | Teach a person a body of work | ps teach; mp teach | GAP | gap |
| N59 | Catch the person up / recall recent work | ps ketchup, recall; gs context-restore | digest flow (facts and tasks from a session) | weaker: no catch-up reply contract (ps: what waits on you first, story <100 words, <=5 threads with one status tag, one next move) |
| N60 | Research outside sources, cited | mp research; ps reframe | plan#risks step 3 (upstream URLs only) | gap |

### B11. Cleanup

| # | Need | Reference skills | mush today | Verdict vs best ref |
|---|---|---|---|---|
| N61 | Remove AI slop and needless comments from a diff | deslop (sibling); ps no-comments, comment-sicko | lean-code rules (for new code only) | weaker: no job that cleans an existing diff with a closed keep-list for comments |
| N62 | Cut process and code complexity safely (Chesterton's fence) | gs complexity-killer (KEEP / NARROW / REMOVE / UNKNOWN + reversal command) | GAP | gap |
| N63 | Audit the test suite for low-value tests | gs test-audit (value bar, retirement card, knockout) | GAP | gap |
| N64 | Code health score over time | gs health | GAP (mush health.py is about mush itself) | gap (low priority: tool, not a method) |

### B12. Tickets, triage, handoff

| # | Need | Reference skills | mush today | Verdict vs best ref |
|---|---|---|---|---|
| N65 | Notes, chats and meetings into tasks | mp triage; ps benny | triage flow + collect, triage roles | as good for its scope |
| N66 | Handoff, pause and resume | mp handoff; gs context-save/restore; ps pause-safely, session-pickup | digest flow; runs keep every step | weaker: no checkpoint shape with Reversals / Do-not-repeat and Open promises (gs), resume does not re-verify inherited claims (ps) |
| N67 | Ask another person for decisions async | mp to-questionnaire | GAP | gap (low priority) |
| N68 | Script the steps only a human can do (secrets, dashboards) | mp wizard | GAP | gap (low priority) |

### B13. Retro and learning

| # | Need | Reference skills | mush today | Verdict vs best ref |
|---|---|---|---|---|
| N69 | Rules from accepted review comments | ps continual-learning (sibling); gs learn | learn flow + learn role | as good |
| N70 | Session retro: fix the environment, not the prose | mp retro (7 categories); ps correct (architecture > types/lint > tests > docs), reflect (6-month filter) | note flow, digest flow | weaker: no fix-level ladder, no "prove the new check fails on a real past mistake", no durability filter |
| N71 | Team metrics retro (weekly) | gs retro | GAP | gap (low priority) |

### B14. Prompts and skills

| # | Need | Reference skills | mush today | Verdict vs best ref |
|---|---|---|---|---|
| N72 | Write a skill from a source text | gs write-skill; ps authoring-a-skill; mp writing-for-agents | skill#from-source | as good |
| N73 | Check a skill for reader problems | mp writing-for-agents; ps authoring-a-skill | skill#check + skillcheck.py | as good |
| N74 | Slim or improve a skill with evidence | gs write-skill (level table, edit ladder, diet with 8-15 eval tasks); ps no-prose (blinded ablation) | blind test (judge#compare) | weaker: no edit ladder ("fix it below the skill first"), no level table, no "each line must change a decision" pass |
| N75 | Blinded eval of a prompt or skill change | ps eval (control arm, negative control, k>=2, swap A/B order); gs eval-plan | judge#compare + mush skills compare | weaker: one trial per input, no A/B order swap, no negative-control input |
| N76 | Sharpen a task prompt | ps sharpen, reframe, poteto-help/prompting | task template (S10) | weaker: the template exists, but no job that rewrites a weak task (sharpen's 4 questions, reframe's expert terms) |

### B15. Safety and orchestration (structural in mush)

| # | Need | Reference skills | mush today | Verdict vs best ref |
|---|---|---|---|---|
| N77 | Guard destructive commands, freeze edits | gs careful, guard, freeze; mp git-guardrails | sandbox containers, read-only trails | as good (structural) |
| N78 | Unattended run to a checkable predicate | ps autonomous-run, ralph-loop (sibling) | flows + gate + task template "Done when" | as good (structural) |
| N79 | Best-of-N / swarm of workers | ps arena, swarm; gs captain | councils (`model = [...]`, merge, judge) | as good (structural); see N9 for the method |
| N80 | Decision log / audit trail | ps show-me-your-work | runs store every step, input and output | as good (structural) |

### Totals

- Needs: **80**.
- As good: **22** (N1 N4 N15 N17 N22 N23 N24 N33 N35 N39 N41 N42 N49 N54 N65 N69 N72 N73 N77 N78 N79 N80).
- Weaker: **27** (N2 N3 N7 N9 N11 N14 N16 N18 N21 N25 N27 N31 N32 N34 N36 N38 N40 N44 N46 N48 N59 N61 N66 N70 N74 N75 N76).
- Gap: **31** (N5 N6 N8 N10 N12 N13 N19 N20 N26 N28 N29 N30 N37 N43 N45 N47 N50 N51 N52 N53 N55 N56 N57 N58 N60 N62 N63 N64 N67 N68 N71).

Gaps to defer (not in the proposal; reason): N13 visual design (needs a browser and design tools; a project skill), N45 canary (needs deploy access), N55 diagrams (UI work, not a method), N64 health score (a tool, not a method), N67 questionnaire and N68 wizard (rare; a user skill), N71 team metrics retro (a report, low value for agents). That is 7 deferred gaps; the proposal closes the other 24.

## C. Proposal: the target built-in set

14 master skills. 7 stay, 7 are new. Total jobs: 27 today -> 63 (27 kept, 10 of them improved; 36 new).
Each new or changed job keeps the mush format (front matter when / input / returns; Goal, Steps with "Done when", Stop, Report with `Skipped:`), stays under 150 lines, and takes the techniques **without** the reference's booster style (gstack "IRON LAW", capitals, "STOP" blocks). The reason for each new job (rule S8) is the need number it closes.

Abbreviations: gs = gstack, ps = pstack, mp = mattpocock/skills.

### C1. lean-code (no jobs) — keep, small improve

- improve: add one rule from ps principle-subtract-before-you-add (removal commits before construction) and gs "Chesterton's fence" (do not remove a guard before you know why it is there). Two lines. Closes nothing new; supports cleanup#cuts.

### C2. plan — 4 jobs -> 7

| Job | Status | When | Match in quality | Techniques to adopt |
|---|---|---|---|---|
| interview | keep | decisions are open and the person can answer | mp grilling | already adopted. Small add: write settled terms to the glossary (design#domain) when one is in the repo |
| steps | improve | decisions settled, a writer needs steps | gs plan-eng-review; ps multi-phase-plan | 1. scope challenge: >=8 files or >=2 new classes => propose a smaller cut first. 2. Error & Rescue row per new code path (what fails, handler, what the user sees, test). 3. each step is a vertical slice with its own check; "skip the plan for 1-2 obvious files" |
| critique | improve | a plan is written, nothing built | gs plan-eng-review, autoplan; ps interrogate | 1. each problem quotes the line it rests on; no quote => marked low confidence. 2. the 8 design red flags as a checklist (shallow module, information leak, temporal decomposition, pass-through, split ownership, two ways to do one task, importable internals, hand-synced list). 3. classes Mechanical / Taste / Person-decides, only the last goes to the person |
| risks | keep | a change is planned and risks are unknown | gs plan-ceo-review | already stronger. Small add: Error & Rescue columns (exception, handler, user result) for each new failure path |
| premise | **new** (N7) | before planning: is the task the right problem at the right size? | gs office-hours, plan-ceo-review; ps principle-attack-the-premise, sharpen | 1. forcing questions with an evidence ladder (a named user or a failing case beats an opinion). 2. one scope mode chosen and stated: expand / hold / reduce. 3. end with one line GO / REDUCE / STOP and the test that would change it |
| spec | **new** (N5) | a vague request must become a spec or issue an agent can build | mp to-spec, triage AGENT-BRIEF; gs spec | 1. required fields before drafting: who, current, desired, why now, done when; out of scope locked. 2. behavioural, no file paths or line numbers (the spec waits weeks). 3. executability gate: a second model scores "could an unfamiliar implementer build this?" 0-10; <7 => one revise round |
| tickets | **new** (N6, N8, N20) | a plan or spec is too big for one run | mp to-tickets, wayfinder; ps multi-phase-plan | 1. tracer-bullet slices, each demoable and sized for one fresh context, prefactor first. 2. explicit "Blocked by" edges; the ready frontier is what a flow runs next. 3. wide changes as expand -> migrate (batched) -> contract; open questions stay as "fog" tickets, not guesses |

### C3. design — **new** master (N9-N12)

SKILL.md rules: the shared vocabulary of mp codebase-design (module, interface, depth, seam, adapter; deletion test; "one adapter = hypothetical seam, two = real") and ps architect's pick rule (each state has one owner, each task one way, callers know least).

| Job | When | Match in quality | Techniques to adopt |
|---|---|---|---|
| shapes | a new module, boundary or contested design has more than one valid shape | mp DESIGN-IT-TWICE; ps arena; gs "two shapes before one" | 1. each council member gets a different constraint (minimise entry points / maximise flexibility / optimise the common caller / ports and adapters). 2. the rubric (3-6 criteria) is written before the fan-out and hidden from candidates. 3. pick a base criterion by criterion, graft 1-2 ideas per loser; wild divergence => reframe the question, do not average. Pairs with judge#proposals |
| deepen | periodic, or before a big change: where is the code hard to change? | mp improve-codebase-architecture, DEEPENING.md; ps principle-minimize-reader-load | 1. scope by git-log hot spots, not the whole repo. 2. per candidate: before/after sketch and a Strong / Worth exploring / Speculative badge; no interface proposed yet. 3. dependency category decides the test plan (in-process / local stand-in / remote-owned / external) |
| domain | a term is ambiguous, or a decision is hard to reverse | mp domain-modeling (ADR-FORMAT, GLOSSARY-FORMAT) | 1. glossary entry: term, 1-2 sentence meaning, `_Avoid_:` synonyms, written at once. 2. ADR only when hard to reverse AND surprising AND a real trade-off; a change writes a new ADR that names the old one. 3. writes through `mush note` (decision kind) so the person confirms |
| prototype | one design question that code answers faster than talk | mp prototype LOGIC.md, UI.md; ps prototype | 1. the question at the top; "no decision means no prototype". 2. logic: a pure reducer with a visible state panel and scenario buttons (happy, edge, illegal). UI: 3-5 structurally different variants behind one switch. 3. throwaway branch kept as the source; the winner is rebuilt, not merged |

### C4. debug — 4 jobs -> 6

| Job | Status | When | Match in quality | Techniques to adopt |
|---|---|---|---|---|
| diagnose | improve (N21) | bug or failing gate needs a root cause | mp diagnosing-bugs; ps bug-fix | 1. step 0 "feedback loop": name one command that is red on the exact symptom, fast and deterministic (mp's 10 ways, as a reference file); when the job cannot run commands, design it and hand it to the gate. 2. minimise until each element is load-bearing. 3. 3-5 ranked falsifiable hypotheses ("if X, changing Y removes it"); probe by the split that removes the most space (ps); tagged debug logs `[DEBUG-<id>]` |
| trace | keep | error surfaces deep in the stack | - | - |
| flaky | keep | test passes only sometimes | - | - |
| harden | keep | bad data caused the bug | - | - |
| forensics | **new** (N26) | a live process spins, leaks or stalls, or a profile/trace exists | ps runtime-forensics, trace-forensics | 1. capture a real artifact first (CPU profile, heap snapshot, trace). 2. load it into a table (one row per sample or frame) before reading. 3. prove the mechanism with injected instrumentation; a frame with no source mapping is not a diagnosis; no fix in this job |
| perf | **new** (N28) | one path is too slow | ps perf-issue; gs benchmark | 1. the 7 mantras in cost order (don't do it, don't do it again, do less, later, when nobody waits, concurrently, cheaper); stop at the first that meets the target. 2. every number goes through verify#number. 3. report before/after with run count and range |

- improve SKILL.md (N25): after **two** failed fixes on the same gate, write the shared premise in one sentence and test it with one observation before a third fix (ps attack-the-premise). Keep the "three fixes, then architecture" rule after that.

### C5. test — 4 jobs -> 5

| Job | Status | When | Match in quality | Techniques to adopt |
|---|---|---|---|---|
| first | improve (N14) | feature, fix, refactor, behaviour change | mp tdd | 1. agree the test seams before the first test, each with what it catches and misses (highest seam, ideally one). 2. vertical slices: one test, one implementation; horizontal slicing named as an anti-pattern. 3. "prefer no new test over a bad test" with ps's bad-test list |
| honest | keep | assertions | - | small add: mp's named anti-patterns (tautological, mock drift) as the test names of the steps |
| mocks | improve (N16, N46) | a test needs a fake | mp DEEPENING.md; gs digital-twin | 1. the 4 dependency categories decide mock vs stand-in vs adapter. 2. fake tiers: official simulator > spec proxy > recorded cassettes > small local twin. 3. a fake states what it cannot prove (`no_claim`) |
| mutation | keep | finishing a change with tests | - | - |
| audit | **new** (N63) | the suite is slow or noisy, or tests keep only test-only code alive | gs test-audit | 1. 4-question value bar (what it protects, what regression fails it, why other coverage misses it, does it need a production seam). 2. mechanical shortlist (no assertion, self-comparison, grep of source) + knockout (stub the function: do its tests still pass?). 3. retire only with a full card (detects, callers, stronger proof, history); read-only report, the person approves per batch |

- improve SKILL.md (N18): "never weaken a test, a threshold or a config to get green; a failure is pre-existing only when it was red before your first edit; stop when the error count stops shrinking" (gs build-check).

### C6. review — 6 jobs -> 8

| Job | Status | When | Match in quality | Techniques to adopt |
|---|---|---|---|---|
| task | improve (N32) | finished change vs task | gs plan-completion; mp code-review spec axis | 1. each requirement and plan item gets DONE / PARTIAL / NOT DONE / CHANGED / UNVERIFIABLE ("conservative with DONE"). 2. each gap gets a likely reason (scope cut, misread, blocked, forgotten). 3. report missing, scope creep and wrong implementation separately, quoting the task line |
| break | improve (N31) | how a diff breaks | gs review checklist, blocker-gate | 1. fixed finding line `[blocker|should|nit] (confidence N/10) path:line - what`; a blocker needs path:line, a quote, a reachable trigger and a checked guard. 2. before "no findings" on a non-trivial diff, check the 4 regression classes (sentinel values, side-effect contracts, call order vs early return/throw, widened or narrowed guards). 3. sideways sweep: a finding is a defect class; grep the same pattern at every other entry point and list the siblings. Optional lens files in `references/` (performance, data migration, API contract, concurrency, state machines) read when the diff touches them (N37) |
| recheck | keep | later round | - | small add: review freshness (gs): a finding fixed in a tree that changed again is rechecked |
| pr | keep | PR vs its text | - | - |
| security | improve (N34) | security-only review | gs specialists/security.md; thermos | 1. scope rule: only a concrete named harm (exposure, auth bypass, injection/SSRF/XSS, data loss, spend abuse), and the "not a breach" list. 2. auth depth items: object ownership (IDOR), role downgrade, list/detail/download as separate paths, error pages leaking past a guard. 3. LLM output trust boundary: model output written to DB, fetched as URL or run as a command without a shape check |
| reuse | keep | duplicates | gs deslop-shared-libs | small add: an extraction needs >=2 verified callers; state lines removed/added/saved |
| gates | **new** (N36) | the diff touches tests, CI, lint config, snapshots or error handling | gs gate-integrity.md | 1. inventory every hunk in tests/CI/lint/snapshots. 2. per tagged hunk (test removed, snapshot changed without its test, suppression, timeout or threshold relaxed, exception swallowed) ask "does this silence the failure it was added for, or does a measurement in this diff justify it?". 3. every gate finding goes to the person, never auto-fixed |
| blast | **new** (N38) | a change to a shared function, format, config or contract | ps blast-radius | 1. name the one fact that makes the change safe. 2. prove it up the 5-level ladder (said so, path:line, walked the failure, ran it, reproduced in the app) and report the level reached or "unproven". 3. look where grep stops: library code, timing, wire formats, other repos |

### C7. judge — 7 jobs, keep, two improvements

| Job | Status | Techniques to adopt |
|---|---|---|
| proposals, diagnoses, critiques, risks, security | keep | - |
| findings | improve (N40) | when the judge can run commands: a finding that claims a failure is kept as "proven" only when the judge reruns its command and sees the failure (ps interrogate); report dropped counts per review |
| compare | improve (N75) | score each pair twice with A and B swapped and report a disagreement as a tie (ps eval); mush skills compare offers k>=2 runs per input and one negative-control input |

### C8. verify — **new** master (N29, N30, N43, N44)

SKILL.md rules: the verdict is VERIFIED / NOT VERIFIED / INCONCLUSIVE; inconclusive or wrong-surface evidence never counts as done; a proxy (it compiles, the agent says so, a file changed) is not proof (ps principle-prove-it-works).

| Job | When | Match in quality | Techniques to adopt |
|---|---|---|---|
| prove | a change claims a behaviour and needs proof by someone other than its writer | ps shipping, figure-it-out; verify-this (sibling); gs ship | 1. restate the claim so it can fail. 2. baseline vs treatment artifacts (output, screenshot, stored value) on the real surface. 3. one verdict line; a rebased tree keeps the verdict only when the patch is unchanged (`git patch-id`) |
| qa | the app (web, API, CLI, worker) must be driven to find bugs | gs qa, qa-only; ps create-verification-skill | 1. a charter per behaviour (contract, risk, entry point, exit condition) and a probe budget (gs: 12 probes or 5 min for a smoke run). 2. one probe at a time with its hypothesis; a timeout or refusal never counts as pass. 3. report-only by default; a fix mode is the fix flow, with a regression test that fails first, one fix per commit, stop after 2 reverts |
| number | any performance or quality number is claimed | ps benchmark-checklist, principle-explain-the-number; gs benchmark | 1. write the expected claim and noise floor first. 2. the 7 questions (why not double, tuned like prod, physical limits, errors counted, reproduces with >=5 alternating runs median + range, matters end to end, work really ran). 3. a delta inside the run spread is "no difference" |
| climb | one metric must improve over many attempts | ps hillclimb | 1. frozen harness, shown sensitive before use. 2. one change, one measurement, keep or revert fully. 3. stop predicate = target AND a minimum number of attempts; a plateau means pivot, not stop |

### C9. ship — **new** master (N47, N48, N50, N51)

| Job | When | Match in quality | Techniques to adopt |
|---|---|---|---|
| pr | open a PR for a verified change | mp pr; ps opening-a-pr | 1. title `type(scope): subject`; body <=40 lines with Why / What changed / Blast radius / Verification, empty headings dropped. 2. the smallest visual that shows the change (call tree, file tree, diff of a tree). 3. one-way or two-way door and a one-word blast radius. (mush rule: no attribution lines) |
| babysit | drive an open PR to merge-ready | ps babysit; gs land-and-deploy readiness gate | 1. order: conflicts > review threads > CI. 2. a flake earns one rebuild, then it is a bug (debug#flaky). 3. never merge; a conflict is reported with its files; review freshness CURRENT / RECENT / STALE decides if the review must run again |
| modernize | an old PR or branch must land on a moved base | gs modernize; fix-merge-conflicts (sibling) | 1. restate the PR in 3 sentences (problem, change, what must be true). 2. check textual and conceptual drift (the base fixed it, a helper was renamed, a decision went the other way). 3. one verdict MODERNIZE / REWORK / CLOSE; range-diff proof that every changed hunk has one explanation line |
| release | a change ships and needs version, changelog and release notes | gs ship, document-release | 1. CHANGELOG is edited, never regenerated. 2. one entry per user-visible change, in user words. 3. version bump rule read from the repo, not guessed |

### C10. docs — **new** master (N52, N53)

SKILL.md rules: one doc, one Diataxis mode (tutorial, how-to, reference, explanation); counts, trees and commands must be true at the commit, with the command that regenerates them (ps technical-writing). Prose style comes from the mush style, not from this skill (N54).

| Job | When | Match in quality | Techniques to adopt |
|---|---|---|---|
| update | a change touched a public surface and the docs may be stale | gs document-release | 1. coverage map: each new or changed public item x Diataxis mode; zero = critical gap, reference-only = common gap. 2. diagram and example drift check for renamed things. 3. factual fixes applied; narrative, security or removal changes go to the person |
| write | a module, feature or project has no docs | gs document-generate; mp perfect-docs | 1. read the whole surface first. 2. one home per fact, no forward mentions in a learning path. 3. every example runs (or is marked untested in `Skipped:`) |

### C11. explain — **new** master (N56-N60)

| Job | When | Match in quality | Techniques to adopt |
|---|---|---|---|
| how | how does X work | ps how, investigation | fixed shape: Overview / Key concepts / How it works / Where things live / Gotchas, each claim with path:line; read-only; "a senior engineer new to this area can work from it" |
| why | why is X this way | ps why | answer from the record (commits, PRs, notes), not from the code; mark each inference; say what the record does not answer |
| teach | a person must understand a body of work | ps teach; mp teach | smallest complete answer first, then stop; build a diagram in steps (A -> B, then add C); one check question at the end |
| catchup | the person returns and needs the state | ps ketchup, recall; gs context-restore | first line: what waits on the person; story <100 words; <=5 threads, one status tag each (`merged`, `open PR`, `in flight`, `blocked`); <=5 problems; one next move; verify each claim against live state |
| research | the answer is in outside sources | mp research; ps reframe | primary sources only, each claim cited with the URL opened in this run; one file saved where the repo keeps notes; name the expert terms of the field (reframe) |

### C12. cleanup — **new** master (N19, N61, N62)

| Job | When | Match in quality | Techniques to adopt |
|---|---|---|---|
| deslop | before a change is reviewed: remove AI slop and needless comments from the diff | deslop (sibling); ps no-comments, comment-sicko | 1. closed keep-list for comments (a "why" the code cannot say, a `lean:` limit, a legal or generated marker); when unsure, the comment goes. 2. a comment that explains a surprise is a refactor target, not a keep. 3. slop list: defensive checks with no caller, re-exports, unused options, try/except that hides errors (lean-code) |
| refactor | structure must change and behaviour must not | ps refactoring, principle-migrate-callers-then-delete-legacy-apis; mp to-tickets | 1. pin behaviour first (characterisation test, snapshot or equivalence harness; a type check is not a pin). 2. a subtraction commit first, then reshape. 3. migrate every caller and delete the old API in one wave; revert when reader load did not drop |
| cuts | CI, hooks, rules, flags or docs have grown and may be cut | gs complexity-killer | 1. per candidate: KEEP / NARROW / REMOVE / UNKNOWN on cost, unique harm, safe cut, reversal command, provenance. 2. harm tier irreversible / reversible / unknown; UNKNOWN stays. 3. read-only report; the person approves each cut |

### C13. learn — **new** master (N66, N70); moves method text out of the learn, digest and note roles

| Job | When | Match in quality | Techniques to adopt |
|---|---|---|---|
| retro | after a run or session with friction or a repeated mistake | ps correct, reflect; mp retro | 1. a mistake class counts after 2 occurrences. 2. fix at the highest level: architecture > types or lint > behaviour test > note; prove a new check fails on the real past mistake. 3. keep a lesson only if it holds in 6 months and changes future behaviour; output Accepted / Rejected / Backlog for the person |
| handoff | work stops and another session or agent continues | mp handoff; gs context-save; ps pause-safely | 1. 20-30 lines: active decisions (replaced, not appended), reversals / do-not-repeat with the reason, open promises with the exact next step, workspace state. 2. reference artifacts by path, never copy them. 3. dated, with "re-check state: it may have moved" |
| resume | a session continues someone else's work | ps session-pickup; gs context-restore | 1. the earlier trail is authoritative: diff done vs pending, do not redo. 2. verify each inherited claim on the real artifact. 3. report drift (HEAD moved, files changed) before work |
| rules | review comments or notes become candidate rules | ps continual-learning (sibling); gs learn | moves the method of the learn role into a job; add gs's STALE (file gone) and CONFLICT (opposite rule) flags |

### C14. skill — 2 jobs -> 4

| Job | Status | When | Match in quality | Techniques to adopt |
|---|---|---|---|---|
| from-source | keep | - | - | - |
| check | keep | - | - | - |
| slim | **new** (N74) | a skill grew, or a blind test shows no gain | gs write-skill (level table, edit ladder, diet); ps no-prose | 1. level table: put each fact on the lowest level that reaches the agent in time (description, SKILL.md, references, tool help, tool error). 2. edit ladder: fix the tool or the check first, edit a line before adding one, add only with evidence. 3. each line must change a decision; a rule code can check moves to skillcheck.py; ship the cut only when the blind test shows no loss |
| sharpen | **new** (N76) | a task or step prompt is vague or narrow | ps sharpen, reframe, poteto-help/prompting | 1. fill the 5-part template (goal, known, constraints, done when, proof); drop the how and the guessed cause. 2. sharpen's 4 questions: what a top professional would add, the rawest source, the methods and tools, the outside proof. 3. forks settled by experiment; only preference calls go to the person |

### Proposed list (names and jobs)

1. lean-code: (no jobs)
2. plan: interview, steps, critique, risks, premise, spec, tickets
3. design: shapes, deepen, domain, prototype
4. debug: diagnose, trace, flaky, harden, forensics, perf
5. test: first, honest, mocks, mutation, audit
6. review: task, break, recheck, pr, security, reuse, gates, blast
7. judge: proposals, diagnoses, critiques, risks, findings, security, compare
8. verify: prove, qa, number, climb
9. ship: pr, babysit, modernize, release
10. docs: update, write
11. explain: how, why, teach, catchup, research
12. cleanup: deslop, refactor, cuts
13. learn: retro, handoff, resume, rules
14. skill: from-source, check, slim, sharpen

Jobs: 0+7+4+6+5+8+7+4+4+2+5+3+4+4 = 63. Improved: plan#steps, plan#critique, debug#diagnose, test#first, test#mocks, review#task, review#break, review#security, judge#findings, judge#compare.

### Build order (by value)

1. Improve the weak jobs that built-in flows already run: review#break, review#task, review#security, debug#diagnose, plan#steps, plan#critique, test#first (the fix, build and review flows get better at once).
2. New jobs that fit existing flows: review#gates, review#blast, verify#prove, ship#pr, cleanup#deslop, learn#retro.
3. New masters for new flows: design, explain, docs, verify#qa, ship#babysit.
4. The rest.

### Conflicts with plans/skills.md to settle

- S8 says a new skill needs a failure seen in a run or a built-in flow step. This proposal uses "a user need that the references cover" as the reason. The person must approve this as a new reason, or each new job needs a flow step.
- plans/skills.md "Out of scope" names more built-in skills as "a separate plan after this one". This file is the input for that plan.
- Size: 14 skills and ~63 jobs. A prompt loads only the picked job inline, so the cost per call stays the same; the Skills page and the skill map grow.

## D. Licence notes

| Repo | Licence | Copyright | Notes for adapted text |
|---|---|---|---|
| garrytan/gstack | MIT | (c) 2026 Garry Tan | `NOTICE.md` lists derived parts: impeccable (Paul Bakaus) and the Google DESIGN.md spec under **Apache-2.0** (do not copy those parts without the Apache notice and change notes); MIT parts from Elaya, Hallmark, skill-diet (Nico Bailon), tstack (Theo Browne), pstack (Lauren Tan), ibelick/skills. Many entries are "ideas, not text". |
| cursor/plugins pstack | MIT | (c) 2026 Lauren Tan | Sibling plugins (cursor-team-kit, thermos, advisor, orchestrate, ralph-loop, teaching, continual-learning, cli-for-agent, agent-compatibility): MIT, (c) 2026 Cursor. dyl-stack: MIT, (c) 2026 Dylan Gattey. |
| mattpocock/skills | MIT | (c) 2026 Matt Pocock | `engineering/pr/CREDITS.md`: the PR summary visual menu is copied almost word for word from Dex Horthy's `show-me` skill (humanlayer); credit him if that part is adapted. mush already ships `plan/LICENSE-grilling` from this repo. |

Rule for the build: a job that adapts text (not only an idea) keeps a `LICENSE-<source>` file in its skill folder and one "Adapted from ..." line at the end of `SKILL.md`, as `debug`, `test`, `lean-code` and `plan` do today. Ideas restated in our own words need no notice, but the "Adapted from" line is still good practice.
