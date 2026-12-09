# Account and Canvas privacy controls

Issue #185 (pentest item I9) lets a signed-in student change their password,
disconnect Canvas, and delete their account from **Settings**. Every change is a
POST with Django's CSRF token. Disconnect and deletion each open a confirmation
page first; opening that page changes nothing.

## Change password

`/accounts/settings/password/` uses Django's `PasswordChangeForm`. The current
password is checked with `authenticate()`, so wrong guesses count toward the same
Axes limits as failed sign-ins (5 per username or 15 per IP in 60 seconds, then a
15-minute cool-off; see [login rate limiting](login-rate-limiting.md)). During a
cool-off even the correct current password is refused.

Session policy: after a change, `update_session_auth_hash` keeps the current
browser signed in with a new session key. Every other session for the account is
signed out on its next request, because its stored password hash no longer matches.

## Disconnect Canvas

`/accounts/settings/disconnect-canvas/` deletes the student's `CanvasConnection`
row, which holds the Fernet-encrypted token, its last four characters, and the
Canvas URL. Course, grade, and assignment pages then show the existing "Connect
Canvas" prompt until a new token is saved.

Disconnecting does not revoke the token inside Canvas. The page tells the student
to delete it in Canvas under Account, Settings, Approved Integrations.

## Delete account

`/accounts/settings/delete-account/` asks for the current password (rate limited
the same way as password change) and a confirmation checkbox. It then deletes the
user in one transaction and signs the browser out.

## Retention

| Data | What happens on account deletion |
| --- | --- |
| Account, Canvas connection and encrypted token, calendar subscription digest, assignments, attachments, study files, study plans and sessions, availability, indexed course content, saved grade sandboxes, AI estimate call records | Deleted immediately; every one has a cascading foreign key to the user. |
| Uploaded files in Bucketeer storage | Deleted right after the transaction commits (`transaction.on_commit`, from #173). If a storage delete fails, the error is logged and running `python manage.py cleanup_orphaned_uploads` (for example via Heroku Scheduler) removes the file once it is more than an hour old. |
| Axes successful sign-in log (`AccessLog`: username, IP, user agent, times) | Deleted with the account. |
| Axes failed sign-in logs (`AccessFailureLog`, `AccessAttempt`) and lockout markers | Not deleted on request, so deleting an account cannot be used to clear a lockout. `AccessFailureLog` rows are pruned after the 60-second window and lockout markers after their 15-minute cool-off on the next sign-in check; `AccessAttempt` rows (with password fields masked) are pruned after 15 minutes on the next sign-in, logout, or failed sign-in. |
| Registration attempts (client IP and time, not linked to the account) | Kept for the registration throttle's rolling window, then pruned on the next registration POST. |
| Other signed-in sessions | Become unusable at once (the user no longer exists); expired database session rows are removed when `python manage.py clearsessions` runs (or when a client sends that expired cookie). |
| Cached Canvas course list and sync markers | Held in the per-process memory cache for up to one hour, keyed by the deleted connection, then dropped. |
| External calendar apps using the calendar feed URL | The feed URL stops working immediately (its subscription digest is deleted), though events already downloaded by a calendar client remain cached there until that client refreshes or removes the subscription. |
| Prompts and files sent to OpenAI for AI features | Uploaded provider files are deleted after inference when used; OpenAI's own API data retention applies to requests already sent. |
| Database backups | Remain until they age out of the hosting provider's backup rotation. Backups are not edited to remove one student. |

Disconnecting Canvas deletes only the connection. Assignments, study plans, indexed
course content, saved grade sandboxes, calendar subscriptions, and uploads already
in Canvas+ stay until the student removes them or deletes the account.

## Tests

- `canvas_plus/accounts/test_privacy_controls.py` covers each acceptance criterion:
  session handling after a password change, rate-limited password checks, CSRF
  refusal, confirmation pages that change nothing, deletion of only the student's
  own connection, the reconnect prompt, and removal of records and stored files.
- `canvas_plus/features/privacy_controls.feature` walks through the three flows.
