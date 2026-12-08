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
| Uploaded files in Bucketeer storage | Deleted right after the transaction commits (`transaction.on_commit`, from #173). If a storage delete fails, the error is logged and the scheduled `cleanup_orphaned_uploads` command removes the file once it is more than an hour old. |
| Axes successful sign-in log (`AccessLog`: username, IP, user agent, times) | Deleted with the account. |
| Axes failed sign-in log and lockout markers | Not deleted on request. Failures are pruned after the 60-second window and lockouts after their 15-minute cool-off, by the rate-limit handler on the next sign-in check. They are kept that long so deleting an account cannot be used to clear a lockout. |
| Registration attempts (client IP and time, not linked to the account) | Kept for the registration throttle's rolling window, then pruned. |
| Other signed-in sessions | Become unusable at once (the user no longer exists) and are removed when they expire or `python manage.py clearsessions` runs. |
| Cached Canvas course list | Held in the per-process memory cache for up to one hour, keyed by the deleted connection, then dropped. |
| Files sent to OpenAI for AI features | Already deleted from OpenAI after each request; OpenAI's own API data retention applies. |
| Database backups | Remain until they age out of the hosting provider's backup rotation. Backups are not edited to remove one student. |

Disconnecting Canvas deletes only the connection. Assignments, study plans, indexed
course content, and uploads already in Canvas+ stay until the student removes them
or deletes the account.

## Tests

- `canvas_plus/accounts/test_privacy_controls.py` covers each acceptance criterion:
  session handling after a password change, rate-limited password checks, CSRF
  refusal, confirmation pages that change nothing, deletion of only the student's
  own connection, the reconnect prompt, and removal of records and stored files.
- `canvas_plus/features/privacy_controls.feature` walks through the three flows.
