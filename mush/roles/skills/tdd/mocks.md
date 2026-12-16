# Mocks

Real code first. Mock only a dependency that is slow or external.

- Never assert on the mock itself; assert the real component's behaviour.
- Before mocking a method, learn its side effects and keep the ones the test relies on real; mock the slow or external level below them.
- Mock responses mirror the complete real structure, not only the fields the test reads.
- When arguments, call counts or order are the contract, assert them; give each branch (success, error, malformed) its own fixture.
- When mock setup outgrows the test, use an integration test with real components.
- Cleanup that only tests need lives in test utilities, never in production classes.
