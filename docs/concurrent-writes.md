# Concurrent writes

The security assessment (finding I8, issue #184) saw occasional HTTP 500s when
the same student sent parallel requests to rotate the calendar URL or save the
weekly availability grid. It only saw them on its SQLite replica and asked us to
investigate on PostgreSQL before changing production behavior. This page records
what we found and the policy each write follows.

## What we found on PostgreSQL

Both writes were reproduced with real concurrent transactions against
PostgreSQL 17, the database CI and Heroku use.

**Calendar URL rotation was already safe.** `issue_subscription` uses
`update_or_create`, which locks the student's subscription row while it replaces
the digest. When two first-time requests race to create the row, the loser hits
the unique `user` constraint and Django re-reads, locks, and updates the
winner's row instead of raising. Six parallel rotations all returned 200 and
left one row. No code changed; the regression tests lock this behavior in.

**The weekly grid save had a real race.** `save_week` reads the week, deletes the
changed days, and inserts the new periods inside one transaction, but nothing
stopped a second save from reading the same old rows. With one save paused
after its delete, a second save blocked on the deleted rows (or did not block at
all on an empty day with no rows to delete), then inserted its own periods
without seeing the first save's new ones. Both sets survived, so the grid showed
the union of the two submissions instead of either one. This was a silent wrong
result, not a 500, which is why the replica's "data stayed consistent" note did
not catch it.

The 500s the assessment saw were SQLite's `database is locked` error, which
comes from SQLite allowing one writer for the whole file. Production does not
run SQLite, so nothing was changed for it.

## Conflict policy

Both writes are **last write wins per student**:

- **Calendar URL rotation.** Parallel rotations are applied one at a time. Each
  request shows a URL, but only the last one to commit keeps working; the rest
  are revoked like any earlier URL. Rotating again gives a fresh working URL.
- **Weekly availability grid.** `save_week` locks the student's user row first
  (the same `select_for_update` pattern the upload quota and effort-estimate
  quota use). A second save for the same student waits for the first to commit,
  then applies its whole submission to the committed result. The grid ends up
  exactly as the later save submitted it, never a mix of two saves. Different
  students never wait on each other.

## Tests

The PostgreSQL regression tests are named `test_postgres_lock_*`, so CI's
"Run PostgreSQL-only regression tests" step runs them against PostgreSQL. They
skip on SQLite.

- `canvas_plus/calendar_feed/test_concurrent_rotation.py`: six parallel
  rotations through the account settings view, for a first subscription and an
  existing one; every response is 200 with a distinct token, one row remains,
  and only one URL fetches the feed while the rest return 404.
- `canvas_plus/availability/test_week_grid_lock.py`: pauses one save mid-write
  (both on a day with existing rows and on an empty day), waits until a second
  save is blocked on a lock, and checks the grid holds only the second
  submission; checks that different students do not block each other; and runs
  six parallel HTTP POSTs to the grid save view to verify clean 302 redirects,
  one whole winning submission, and preserved non-grid periods. The overlapping
  save tests fail without the user-row lock.

To run them locally, point `DATABASE_URL` at a PostgreSQL database (add
`?sslmode=disable` for a local server) and run
`python -m pytest -k postgres_lock`.
