---
when: you write a feature, a bug fix, a refactoring or a behaviour change
input: task or plan, the code
returns: the tests and the code, each test seen red then green, and every failure you saw
---

## Goal

Build each behaviour from a failing test (red, green, refactor). A test that you saw fail for the right reason proves that it tests the behaviour, and the least code that passes it keeps the change small.

## Steps

1. **Red: write one failing test.** Use one behaviour, a clear name and real code. Name the break before you write the body. Done when the test names one behaviour and you can say which production change makes it fail.

   Good: a clear name, real behaviour, one thing.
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

   Bad: a vague name, and it tests the mock, not the code.
   ```python
   def test_retry_works():
       mock = Mock(side_effect=[IOError(), IOError(), "ok"])
       retry(mock)
       assert mock.call_count == 3
   ```
2. **Watch it fail.** Run only that test (the filter of the framework is fine). When it passes, it tests behaviour that already exists: fix the test. When it errors, fix the error and run it again. Done when it fails, not errors, with the message you expect, because the behaviour is missing and not because of a typo.
3. **Green: write the least code that passes** (`lean-code`). Add no options, features or refactoring beyond the test. For example, `retry(call, max_retries=None, backoff="linear", on_retry=None)` is code that no test asked for when the test asks for three tries. Done when the new code does only what the test asks.
4. **Watch it pass.** When the test fails, fix the code, not the test. When another test fails, fix it now. Done when the test passes, the whole suite of the project passes (in mush, the gate runs it), and the output has no errors and no warnings.
5. **Refactor while green.** Remove duplication, improve names, extract helpers. Add no behaviour. Done when the tests are still green.
6. **Repeat** for the next behaviour, from the next failing test. Done when every new function or behaviour has a test, including the edge cases and the error paths.

**Code that already exists** (it was in the repository before your task, and it has no test): write the test, then prove that it can fail. Break the behaviour it names (revert the fix, flip the branch, return the default), see the test go red, and restore the code. A test that never went red proves nothing.

**In the mush fix flow,** mush checks red for you. One writer adds the reproduction test. mush runs it and requires it to fail. Only then does a writer fix the code, and that writer does not change the test.

**When you are stuck:**
- You do not know how to test it: write the API you wish you had, and write the assertion first, or ask the person.
- The test is too complicated, or the setup is huge: the design is too complicated. Simplify the interface, or extract helpers.
- You must mock everything: the code is too coupled. Pass the dependencies in.

## Stop

Start again from red when a test passes at once, when a failure has no explanation, or when a test would still pass if the code returned a constant. Stop when every behaviour of the task has a test that you saw fail and then pass.

## Report

The output format of your role, when the input gives one, wins. Otherwise:

```
## Tests
- <test name>: red (<the failure message>) -> green
## Failures seen
- <test name>: <message> (also failures you did not cause), or None
Skipped: none
```

End with the `Skipped:` list: each step you did not do, with the reason (for example: "2: a local run in the container cannot import the module; the gate decides"), or `Skipped: none`.
