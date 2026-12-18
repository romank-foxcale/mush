---
when: a test needs a mock, a fake or a stub
input: the test, the dependency to replace
returns: the test with real code where possible, and mocks only for slow or external dependencies
---

## Goal

Keep the test on real code. A mock tests what you think the dependency does, not what it does, so each mock is a place where the test can lie.

## Steps

1. **Decide if a mock is needed.** Mock only a dependency that is slow or external. Done when each mock replaces a slow or external dependency.
2. **Keep the side effects that the test needs.** Before you mock a method, learn its side effects. Keep the ones that the test relies on real, and mock the slow or external level below them. Done when no side effect that the test relies on is mocked away.
3. **Mirror the real structure.** A mock response has the complete structure of the real one, not only the fields that the test reads. Done when the mock response matches a real response field for field.
4. **Assert the real behaviour.** Assert the behaviour of the real component, not the mock itself. When the arguments, the call count or the order are the contract, assert them. Give each branch (success, error, malformed) its own fixture. Done when each assertion checks the component or a contract of the call.
5. **Keep test code out of production.** Cleanup that only tests need lives in test utilities, not in production classes. Done when the production code has no test-only method.

## Stop

When the mock setup grows bigger than the test, stop mocking. Use an integration test with real components instead.

## Report

The output format of your role, when the input gives one, wins. Otherwise:

```
## Mocks
- <dependency>: mocked because <slow | external>; real: <what stays real>
Skipped: none
```

End with the `Skipped:` list: each step you did not do, with the reason, or `Skipped: none`.
