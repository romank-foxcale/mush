# Probes, hard values and severity for qa

Read this in the `qa` job when you choose probes (step 5) and when you rate failures (step 7).

## One rule per probe

Each documented input rule (required, a maximum length, a format, a range, a permission) gets one probe that breaks only that rule and keeps every other rule. A probe that breaks two rules cannot tell which rule the app checks.

## Hard values a real person or system can send

Use values that are possible, not random noise. Do not go past a limit the data cannot exceed.

| Kind | Values |
|---|---|
| Text | empty `""` and `null` (they differ); only spaces; leading and trailing spaces from a paste; one character; the maximum length and one over it |
| Names | `José María Fernández de Córdoba`; `Siobhán O'Sullivan-Ní Bhriain`; one name only `Kalani`; `王小明`; right to left `محمد عبد الرحمن`; an emoji made of several code points `👩‍👩‍👧‍👦` |
| Long strings with no break | `maximilian.alexander.featherstonehaugh@engineering-operations.example.test`; a long URL with a query; a German compound `Datenschutzeinstellungen` |
| Numbers | 0; 1; -1; 2,147,483,647 and one more; a decimal where an integer is expected; a value just past a round number (1,000) |
| Dates and time | a leap day; the change to and from summer time; a time zone far from UTC; a missing date |
| Lists | empty; one item; many items (500 rows); two items with the same name |
| Files and paths | spaces in the name; a non-ASCII name; a path that does not exist; a file that is locked or read-only; Windows and POSIX separators |
| Timing | a double submit; two clients that change the same item; a slow or dropped network; a restart in the middle |
| Access | no session; an expired session; another user's item id; a role with fewer rights |

Use domains under `example.test`, which never resolve.

## Severity

| Severity | Meaning | Examples |
|---|---|---|
| critical | A core path is blocked, data is lost, the app crashes, or a security boundary is crossed | a submit shows an error page; data is deleted with no confirmation; another user's item opens |
| high | A main feature is broken and has no workaround | a search gives wrong results; an upload fails with no message |
| medium | A feature works with a clear problem, and a workaround exists | a slow response with no feedback; validation missing but the submit still works |
| low | A cosmetic or wording problem | a typo; an alignment issue |

## Categories

Functional (wrong result, dead action, lost state, race), error handling (an unclear message, a swallowed error, a wrong exit code), data (wrong stored value, a side effect missing), access, performance, content, visual.
