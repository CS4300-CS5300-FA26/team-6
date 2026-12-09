# Effort Estimate Read-Only and Automatic Estimation Behavior

## Request behavior

The effort-estimate page is render-only on `GET` requests. It may resolve a verified Canvas assignment snapshot for display, but it does not create a local `Assignment`, change an effort estimate, or call AI inference.

Existing local assignments are also unchanged when the page is opened. A saved estimate remains saved, and an assignment without an estimate remains without one until an explicit state-changing action occurs.

HEAD and OPTIONS requests are side-effect-free. PUT, PATCH, and DELETE requests are rejected with HTTP 405.

## POST actions

The effort-estimate form uses Django CSRF protection and exposes two explicit actions:

- `action=manual` validates and saves a positive student-entered estimate. It marks the estimate as `manual`.
- `action=automatic` performs automatic estimation only when requested with “Estimate for me.”

An unknown or missing action is rejected with HTTP 400 before inference or estimate data can change.

## Automatic estimation

On an explicit automatic POST, the application resolves the assignment against the student's verified Canvas snapshot. Automatic estimation requires a nonblank title, a due date, and a nonblank description. If any of these are missing, the application leaves any existing estimate unchanged, does not reserve quota or create a local assignment row, and renders the manual-entry form.

For eligible assignments, quota is reserved before inference and any needed local assignment row is created only for that state-changing POST. A successful estimate is saved with source `automatic`, then the POST redirects to the assignment list. Following the redirect or refreshing performs a GET and does not repeat inference.

If an eligible inference returns no result or a handled AI inference error occurs, the application preserves any existing estimate and renders the manual-entry form. The attempted inference still counts against quota. The student can then submit a manual estimate.

## Automatic-estimation quota

Automatic estimation uses the shared per-user AI budget: 50 attempted inference calls per user in a rolling 24-hour window, shared with study plan generation. See [Per-user AI and Canvas budgets](usage-budgets.md). The limit is backed by `ProviderCall` rows of kind `ai`, with one row reserved for each eligible inference attempt, including attempts that end in a handled AI error or no result. Ineligible requests, budget-rejected requests, and requests blocked by budget-store failures do not call inference or reserve a row.

Expired rows are removed before the budget is checked. The 51st eligible attempt in 24 hours is rejected, makes no AI call, and makes no assignment or estimate change. Database budget persistence or enforcement failures fail closed and prevent inference.

The page disables “Estimate for me” and displays a limit notice, including when the next call frees up, when the budget is reached. Manual estimate saving remains available.
