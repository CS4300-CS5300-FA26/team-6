# Effort Estimate Read-Only and Automatic Estimation Behavior

## Request behavior

The effort-estimate page is render-only on `GET` requests. It may resolve a verified Canvas assignment snapshot for display, but it does not create a local `Assignment`, change an effort estimate, or call AI inference.

Existing local assignments are also unchanged when the page is opened. A saved estimate remains saved, and an assignment without an estimate remains without one until an explicit state-changing action occurs.

HEAD and OPTIONS requests are side-effect-free. PUT, PATCH, and DELETE requests are rejected with HTTP 405.

## POST actions

The effort-estimate form uses Django CSRF protection and exposes two explicit actions:

- `action=manual` validates and saves a positive student-entered estimate. It marks the estimate as `manual`.
- `action=automatic` performs automatic estimation only when requested with “Estimate for me.”

An unknown or bypass action field does not trigger inference or change estimate data.

## Automatic estimation

On an explicit automatic POST, the application resolves the assignment against the student's verified Canvas snapshot. A local assignment row is created or updated only as part of this state-changing action, and the estimator is called at most once.

If estimation returns no result or a handled AI inference error occurs, the application preserves the manual fallback and leaves the student with the save-estimate form.

## Automatic-estimation quota

Automatic estimation is limited to 20 calls per user in a rolling 60-minute window. The limit is backed by database rows in `EffortEstimateAICall`, with one row representing one automatic-estimation call.

Expired rows are removed before quota enforcement. The 21st call is rejected, makes no AI call, and makes no assignment or estimate change. Database quota persistence or enforcement failures fail closed.

The page disables “Estimate for me” and displays a limit notice when the database-backed quota is reached. Manual estimate saving remains available.
