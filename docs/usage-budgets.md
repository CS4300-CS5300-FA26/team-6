# Per-user AI and Canvas budgets

Pentest finding I6 (issue #182) found no per-user limit on AI or Canvas calls, and
`/assignments/generate/` was unthrottled. The report's fix is a per-user daily cap that
protects the OpenAI bill. Canvas+ now counts each user's calls in `ProviderCall` rows and
checks them in `canvas_plus/assignments/usage_budget.py`.

## Limits and reset windows

| Budget | Limit | Window | What counts |
| --- | --- | --- | --- |
| AI | 50 calls | rolling 24 hours | Each automatic effort estimate, each missing estimate filled in during plan generation, and each plan inference attempt (up to 2 per plan). |
| Canvas | 200 calls | rolling 1 hour | Each page load or file fetch that opens a Canvas session (assignments, availability, Course Hub, course pages, grade sandbox, syllabus files), and each token check on Settings. |

The windows are rolling: a call stops counting once it is older than the window, so a
slot frees up 24 hours (AI) or 1 hour (Canvas) after the oldest counted call. Limits are
constants in `BUDGETS`; change them there.

Budgets are per user and per kind. One user running out does not affect anyone else, and
running out of AI calls does not block Canvas pages or the other way round.

## What the student sees

- **AI:** no request is sent. Plan generation and the effort page say which limit was
  reached and the time the next slot frees up, for example "You have reached your limit
  of 50 AI requests per 24 hours. You can try again after Dec 09, 03:15 PM." Manual
  effort entry stays available.
- **Canvas:** Canvas is not contacted. The assignments and availability pages and the
  Settings connect form show the same kind of message; Course Hub, course pages, the grade
  sandbox, and file previews show their existing "unable to load" state.

## Provider and database failures

- A call is reserved before it is sent, so a call that fails at OpenAI or Canvas still
  counts. Retrying after failures cannot get past the cap.
- If the budget rows cannot be read or written, the call is refused (fail closed) and the
  student is told usage could not be verified.
- Reservations lock the user's row, so simultaneous requests cannot both take the last
  slot (covered by a PostgreSQL integration test).

## Not covered

- Budgets are counted per request, not per Canvas API page; one Course Hub load can make
  several paginated Canvas calls but counts once.
- There is no admin screen for budgets. Rows for one user can be removed in a Django
  shell to reset that user early.
