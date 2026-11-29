# Live recalculation with htmx

Status: Accepted for the grade sandbox card, 2026-11-29.

## Context

The grade sandbox updates a predicted grade as a student moves score sliders. The
project has no JavaScript of its own; all logic is Python, tested with pytest and
Behave, and the backend must stay Django. Doing the grade math in browser JavaScript
would need a new test setup and would split the math across two languages.

## Decision

Keep the grade math in Python. When the page opens, the starting sandbox read from
Canvas is kept in the student's session. Each slider change sends only the tried scores
to a Django view, which validates them, combines them with the saved sandbox, and
returns the updated grade, category totals, and score labels; htmx swaps those in
without replacing the sliders. htmx is a pinned static file, not inline script. The
calculation never calls Canvas; Canvas is read once when the page opens.

## Consequences

The math is tested with pytest like the rest of the app, and Behave exercises it as an
ordinary request. The grade updates a moment after a slider moves rather than during
the drag. Locked scores, weights, and categories never come from the browser, so they
can't be tampered with, and each request carries one field per slider, far under
Django's limit on form fields. Tried scores are validated by a Django form, and
requests are synced so a slow response can't overwrite a newer one. If the session is
gone, the page reloads and reads Canvas again.
