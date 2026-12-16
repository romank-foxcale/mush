---
name: tdd
description: Use when implementing any feature, bug fix, refactoring or behaviour change, before writing implementation code, and whenever you write or change a test.
---

# TDD

Write the test first. Watch it fail. Write the least code that passes.

**If you did not watch the test fail, you do not know that it tests the right thing.**

## When

**Always:** new features, bug fixes, refactoring, behaviour changes.

**Exceptions, only with the person's agreement:** throwaway prototypes, generated code, configuration files.

Thinking "skip TDD just this once"? Stop. That is a rationalization.

## The Iron Law

```
NO PRODUCTION CODE WITHOUT A FAILING TEST FIRST
```

Wrote code before its test? Delete it and start again from the test. Do not keep it as a "reference" and do not adapt it while you write the test: that is testing after.

**One exception: code that already exists** (it was in the repository before your task, and has no test). Write the test, then prove it can fail: break the behaviour it names (revert the fix, flip the branch, return the default), watch the test go red, restore the code. A test that never went red proves nothing.

## Red, green, refactor

### 1. Red: write one failing test

One behaviour, a clear name, real code (no mock unless the dependency is slow or external). A test with "and" in its name is two tests.

Good: clear name, real behaviour, one thing.
```python
def test_retries_a_failing_call_three_times():
    attempts = []
    def call():
        attempts.append(1)
        if len(attempts) < 3:
            raise IOError("fail")
        return "ok"
    assert retry(call) == "ok"
    assert len(attempts) == 3
```

Bad: vague name, tests the mock, not the code.
```python
def test_retry_works():
    mock = Mock(side_effect=[IOError(), IOError(), "ok"])
    retry(mock)
    assert mock.call_count == 3
```

Before you write the body, **name the break**: the production change that should make this test fail. Check it is a bug, not a decision. Cannot name one: test an observable behaviour instead.

### 2. Verify red: watch it fail (mandatory, never skip)

Run just that test (the framework's filter is fine). Confirm:
- it **fails**, it does not error;
- the failure message is the one you expect;
- it fails because the behaviour is missing, not because of a typo.

**It passes?** It tests existing behaviour: fix the test. **It errors?** Fix the error and run again until it fails correctly.

### 3. Green: the least code that passes

The simplest code that makes the test pass (`lean-code`). No options, features or refactoring beyond the test.

Bad: `retry(call, max_retries=None, backoff="linear", on_retry=None)` when the test asks for three tries. That is code no test asked for.

### 4. Verify green: watch it pass (mandatory)

Confirm:
- the test passes;
- the other tests still pass: the project's whole suite, not only your file;
- the output is clean: no errors, no warnings.

**The test fails?** Fix the code, not the test. **Another test fails?** Fix it now. Every failure you saw goes in your report by name, also one you did not cause. A red test you saw and did not report is a false report.

### 5. Refactor while green

Remove duplication, improve names, extract helpers. Keep the tests green. Add no behaviour.

### 6. Repeat

The next behaviour starts with the next failing test.

## Rationalizations

| Excuse | Reality |
|---|---|
| "Too simple to test" | Simple code breaks. The test takes a minute. |
| "I'll test after" | A test written after passes at once, which proves nothing. It checks the cases you remembered, not the ones you would have found. |
| "I already tested it by hand" | A manual test leaves no record and does not run again when the code changes. |
| "Keep the code as a reference" | You will adapt it. That is testing after. Delete it. |
| "I need to explore first" | Fine. Throw the exploration away, then start with a test. |
| "This one is different because…" | It is not. Back to red. |

## Red flags: stop and start again from red

Code before the test. A test that passes at once. A failure you cannot explain. Tests "later". "Just this once". "I already tested it by hand". A test that would still pass if the code returned a constant.

## Before you say done

- [ ] Every new function or behaviour has a test.
- [ ] You watched each test fail, for the expected reason.
- [ ] You wrote the least code to pass each test.
- [ ] The whole suite passes, and the output has no errors or warnings.
- [ ] Tests use real code; mocks only where unavoidable.
- [ ] Edge cases and error paths are covered.

Cannot check every box? You skipped TDD. Go back to red.

## When stuck

| Problem | Do this |
|---|---|
| You do not know how to test it | Write the API you wish you had. Write the assertion first. Ask the person. |
| The test is too complicated | The design is too complicated. Simplify the interface. |
| You must mock everything | The code is too coupled. Pass the dependencies in. |
| The test setup is huge | Extract helpers. Still huge? Simplify the design. |

## In mush

- **The gate decides.** The gate runs the whole suite on every target platform; that is the "whole suite" of step 4.
- **A local run inside an agent container is no evidence.** It can fail for reasons that are not the code: a missing module, tool, service or network. Leave the test as it is, say so, and let the gate decide.
- **The fix flow checks red for you.** One writer adds the reproduction test; mush runs it and requires it to fail. Only then does a writer fix the code, without touching that test.

## More on tests

- Expectations, change detectors, contracts, property-based tests and boundaries: see `honest-tests.md`.
- A mock, a fake or a stub in the test: see `mocks.md` first.
- Before you finish a change with tests: do the check in `mutation-check.md`.

Adapted from Superpowers by Jesse Vincent (test-driven-development), MIT License; see LICENSE-superpowers.
