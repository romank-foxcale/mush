---
name: tdd
description: Write tests that catch real breaks: test first for new behaviour and bug fixes, watch each test fail for the right reason, and keep tests honest (hand-derived expectations, no change detectors, real code over mocks, a mutation check). Use when implementing a feature or fix, or writing or changing tests.
---

# TDD

**If you never watched a test fail, you do not know that it tests anything.**

## When

- **New behaviour and bug fixes:** test first, always. A bug fix starts with a test that reproduces the bug and fails on the current code. In the mush fix flow, one writer adds that test, mush runs it and requires it to fail, and only then a writer fixes the code without touching the test.
- **Existing code without tests:** tests come after the code, so each test must still prove it can fail: break the behaviour it names (revert the fix, flip the branch, return the default) and confirm the test goes red, then restore.
- **Exceptions only with the person's agreement:** throwaway prototypes, generated code, configuration.

Code written before its test is not trusted: write the test, watch it fail against the code with the change reverted, and only then keep the code.

## The cycle

1. **Red: one test, one behaviour.** A clear name that describes the behaviour; real code, no mock unless the dependency is slow or external. A test with "and" in its name is two tests.
2. **Watch it fail, mandatory.** Run just that test when you can (the framework's filter is fine for this); otherwise mush runs it. It must *fail*, not error, with the expected message, because the behaviour is missing, not because of a typo. If it passes immediately, it tests existing behaviour: fix the test.
3. **Green: the least code that passes** (`lean-code`). No options, features or refactoring beyond the test.
4. **Watch it pass, mandatory.** Then the whole suite runs, not only your file: the gate runs it on every target platform. Report every failure you saw, including ones you did not cause. Test fails: fix the code, not the test.
5. **Refactor while green:** remove duplication, improve names. No new behaviour.
6. Next behaviour: back to red.

A local run inside an agent container can fail for reasons that have nothing to do with the code: a missing module, tool, service or network. Such a failure proves nothing either way. Leave the test as it is and say so; the gate decides.

## Name the break

Before writing the test body, name the production change that should make it fail, and check it is a bug rather than a decision. Cannot name one: test an observable behaviour instead. Expected values are literals or hand-checked fixtures, never computed with the code under test.

## When you write the test body

- Expectations, change detectors, what to test at a boundary, property-based tests and edge cases: see `honest-tests.md`.
- A mock, a fake or a stub in the test: see `mocks.md` first.
- Before you finish a change with tests: do the mutation check in `mutation-check.md`.

## Stop signals

Code before test; a test that passes at once; a failure you cannot explain; "I'll add tests later"; "I already tested it by hand"; "just this once"; a test that would still pass if the code returned a constant. All of them mean: back to red.

## Origin

Adapted from Superpowers by Jesse Vincent (https://github.com/obra/superpowers, the test-driven-development skill and its guide to good tests, at commit 8ca22dba9a94f28898bbce59f2537ff4d87c747d), MIT License; see LICENSE-superpowers in this folder. Changes: the suite runs through the gate on every target platform; tests-after for existing code allowed when each test is shown to fail against a broken version, instead of deleting code; property-based and boundary rules added; the mutation check linked to repository mutation gates; examples made language-neutral; split into this core and three reference files that an agent opens only when it needs them. Ported to mush from the Control Center kit: `./cc feature ... verify` replaced by the mush gate, the fix flow's red-before-green check by mush named, and local runs in an agent container marked as no evidence.
