# Ways to build a feedback loop

Read this in step 2 of `diagnose` when the gate output is not already a fast red command on the exact symptom. Try the ways in this order. Stop at the first one that goes red on the symptom of the report.

1. **A failing test** at the seam that reaches the bug: unit, integration or end to end.
2. **An HTTP script** (`curl`, a small client) against a running development server.
3. **A CLI run** with a fixture input, with its output compared to a known good output.
4. **A headless browser script** (Playwright, Puppeteer) that drives the UI and checks the page, the console or the network.
5. **A replay of a captured trace.** Save a real request, payload or event log to disk, and send it through the code path alone.
6. **A throwaway harness.** Start the smallest part of the system (one service, the other dependencies replaced) that runs the bug path with one call.
7. **A property or fuzz loop.** When the output is only sometimes wrong, run many random inputs and look for the failure.
8. **A bisection harness.** When the bug appeared between two known states (commit, data set, version), script "start at state X, check" so that `git bisect run` can use it.
9. **A differential loop.** Run the same input through the old and the new version, or two configurations, and compare the outputs.
10. **A script that guides a person.** The last choice: when a person must click, give them numbered steps and collect their output in a fixed shape, so the loop is still structured.

## Make the loop tight

- **Faster:** cache the setup, skip unrelated start-up work, run only the affected tests.
- **Sharper:** assert the exact symptom, not "it did not crash".
- **The same every time:** fix the clock, seed the random generator, use a temporary file system, block the network.

A loop that takes 30 seconds and is sometimes red is little better than no loop. A loop of 2 seconds with the same verdict every time finds the cause.

## A bug that is only sometimes red

The goal is a higher reproduction rate, not a perfect reproduction. Run the trigger 100 times, run in parallel, add load, make the timing window narrower. A bug that is red half the time can be debugged; a bug that is red once in a hundred runs cannot yet.

## Redact

Commands, outputs and artifacts can hold secrets. Write `<REDACTED>` in place of each secret before you show them. Keep credentials in environment variables, not in the command.
