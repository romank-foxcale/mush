---
name: test
description: Use when you implement a feature, a bug fix, a refactoring or a behaviour change and write the test first (first), when you write or change the assertions of a test (honest), when a test needs a mock, a fake or a stub (mocks), or before you finish a change with tests (mutation). Skip for throwaway prototypes, generated code and configuration files, and only with the person's agreement.
---

# Test

A test proves that the code does what it should, and it fails when the code breaks. If you did not see a test fail, you do not know that it tests the right thing.

## Rules for every job

- **Test first.** Write no production code before a failing test. A test written after the code passes at once and proves nothing. It checks the cases you remembered, not the cases you would have found. Code written before its test is deleted and started again from the test. The one exception is code that already exists: see the `first` job.
- **Name the break.** Before you write the body of a test, name the production change that should make it fail. Check that the change is a bug, not a decision. When you cannot name one, test an observable behaviour instead.
- **One behaviour per test.** Give it a name that describes the behaviour. A test with "and" in its name is two tests.
- **Real code over mocks.** Mock only a dependency that is slow or external (the `mocks` job).
- **The gate decides.** In mush, the gate runs the whole suite on every target platform. A local run inside an agent container is no evidence: it can fail for reasons that are not the code (a missing module, tool, service or network). Leave the test as it is, say so, and let the gate decide.
- **Report every failure you saw** by name, also a failure you did not cause. A red test that you saw and did not report makes the report false.
- **Use the tools of the repository.** Use its test framework and its libraries. Do not add a new test library without saying so.

## Jobs

- first: use when you write a feature, a bug fix, a refactoring or a behaviour change. Returns the tests and the code, each test seen red then green, and every failure you saw.
- honest: use when you write or change the assertions of a test. Returns tests that fail on a real break and only on a real break.
- mocks: use when a test needs a mock, a fake or a stub. Returns the test with real code where possible, and mocks only for slow or external dependencies.
- mutation: use when you finish a change with tests. Returns each realistic mutation and the test that catches it, or the gap.

Adapted from Superpowers by Jesse Vincent (test-driven-development), MIT License; see LICENSE-superpowers.
