---
when: you write or change the assertions of a test
input: the test, the code under test
returns: tests that fail on a real break and only on a real break
---

## Goal

Make each test honest: it fails on a real break, and only on a real break. A dishonest test either passes whatever the code does, or fails on every redesign and misses the bugs.

## Steps

1. **Use expected values that you derived by hand.** Expected values are literals or fixtures that you checked by hand. A table-driven test with literal expected values is the best shape. An expectation computed with the code under test or its helpers passes whatever that code does. Done when no expected value comes from the code under test.
2. **Remove change detectors.** A test that fails only on an intentional change (the value of a constant, exact wording, private structure) fires on every redesign and misses the bugs. Test the behaviour that depends on the decision: not `MAX_RETRIES == 5`, but "a failing call is tried five times and not a sixth". Done when each assertion checks a behaviour, not a decision.
3. **Test behaviour, not text.** Run scripts and programs on controlled input. Assert the outputs, the side effects and the exit codes. Do not grep the source text. Done when no test reads source text to pass.
4. **Test your contract, not the framework.** Test what your code promises at its boundaries: the route it registers, the query it sends, the payload it makes. A constructor, a getter or a forwarding function gets a test only when it validates, normalises, sets a default or has a side effect. Done when each test checks a promise of your code.
5. **Add properties where rules exist.** When the code has a rule that holds for all inputs (a round trip, an order, an invariant, "never negative"), add a property-based test next to the examples. Use the library of the repository for its stack (for example Hypothesis, jqwik, fast-check, FsCheck or CsCheck, proptest). Done when each such rule has a property test, or the step is in `Skipped:` with the reason (for example: no property library in the repository).
6. **Test the boundaries.** Tests written by a model often assert far from the edges. Test the boundary itself: zero, one, empty, the maximum, just over the limit, invalid, unauthorized, and the difference of each target platform (paths, line endings, encodings, locale). Done when each limit of the code has a test at the limit.

## Stop

Stop when each test has a named break and passes steps 1-4. When a test has no break you can name, replace it with a test of an observable behaviour, or remove it.

## Report

The output format of your role, when the input gives one, wins. Otherwise:

```
## Tests
- <test name>: catches <the break>
Skipped: none
```

End with the `Skipped:` list: each step you did not do, with the reason, or `Skipped: none`.
