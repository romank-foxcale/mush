# Honest tests

A test is honest when it fails on a real break and only on a real break.

**Name the break.** Before writing the test body, name the production change that should make it fail, and check it is a bug rather than a decision. Cannot name one: test an observable behaviour instead.

**Hand-derived expectations.** Expected values are literals or hand-checked fixtures; table-driven tests with literal expected values are the preferred shape. An expectation computed with the code under test or its helpers passes whatever that code does.

**No change detectors.** A test that only fails on intentional changes (a constant's value, exact wording, private structure) fires on every redesign and sleeps through bugs. Test the behaviour that depends on the decision: not `MAX_RETRIES == 5`, but "a failing call is tried five times and never a sixth".

**Behaviour, not text.** Run scripts and programs against controlled input and assert outputs, side effects and exit codes; never grep source text.

**Your contract, not the framework's.** Test what your code promises at its boundaries (the route it registers, the query it emits, the payload it produces). Constructors, getters and forwarding earn tests only when they validate, normalise, default or have side effects.

**Properties where rules exist.** When the code has a rule that holds for all inputs (round-trips, ordering, invariants, "never negative"), add a property-based test with the repository's library for its stack (for example Hypothesis, jqwik, fast-check, FsCheck or CsCheck, proptest) next to the examples. Never add a new test library the repository does not already have without saying so.

**Boundaries.** Model-written tests tend to assert far from the edges. Test the boundary itself: zero, one, empty, maximum, just over the limit, invalid, unauthorized, and each target platform's difference (paths, line endings, encodings, locale).
