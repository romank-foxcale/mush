# Review lenses

Read only the part for an area the diff touches. Each item is a question. A "yes" with a real caller and a real impact is a finding. A "yes" with no caller is a nit at most.

## Performance

Read this part when the diff changes a query, a loop over stored data, a list endpoint or code on a hot path.

- Does a loop run one query or one remote call per item, where one batched call would do?
- Does a new filter or sort use a column with no index?
- Does a list endpoint or query return all rows with no limit, so it grows with the data?
- Is a lookup linear inside a loop (a search in a list inside a map), where a set or a dict would do?
- Does async code call blocking I/O or `sleep`, so it stops the event loop?
- Does the change add a heavy dependency or a large asset to what the user downloads?

State the size that makes it slow: "1 query per order; 10 000 orders is 10 000 queries".

## Data migration

Read this part when the diff adds or changes a migration, a schema or a stored format.

- Can the migration go back without data loss? Does the down step undo the change, or do nothing?
- Does it drop or narrow a column that still holds data, or rename one that code still reads?
- Does it add `NOT NULL` to a column that has null rows, with no backfill first?
- Does it lock a large table (an index without `CONCURRENTLY`, an `ALTER` on a hot table)?
- Does a backfill update all rows in one statement, where batches are needed?
- Does the old code crash on the new schema while the deploy rolls out, or the new code on old rows?

## API contract

Read this part when the diff changes a public function, an endpoint, a CLI flag, an event or a file format that other code or other people use.

- Does it remove or rename a field, or change its type?
- Does it add a required parameter, change a status code or change who may call it?
- Do old clients, stored files or queued messages still work?
- Do errors keep the same shape as the other endpoints?
- Are the docs, the examples and the schema file (OpenAPI, JSON schema) still true?

## Concurrency

Read this part when the diff adds shared state, a cache, a background job, a retry or a check-then-write.

- Is there a check-then-write (find, then create; read, then update) that two callers can interleave? Is there a unique constraint or an atomic update?
- Can a status change skip or apply twice, because the update does not check the old status?
- Does a retry repeat a side effect that is not idempotent: a payment, an email, an append?
- Is a shared object changed without a lock, from threads, tasks or processes?
- Does a cache in front of a guarded call skip the guard (auth, quota, consent) on a hit?

## State machines

Read this part when the diff adds or changes a record with a kind and a status that an action settles: proposals, approvals, invitations, queues.

1. List every kind the settle path handles after the diff, also the kinds the diff did not add.
2. List every action that settles a pending record: accept, reject, expire, withdraw.
3. For each kind and action, write the row the owner expects: the record deleted, kept, deactivated or rewritten.
4. Find the test that runs exactly that kind and action and checks that row.

A cell with no test, a cell where the code leaves another row, and a branch that sends several kinds down one destructive path are findings. A test of a sibling kind does not cover a cell.
