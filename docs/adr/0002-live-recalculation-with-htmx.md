# Live recalculation with htmx

Status: Accepted for the grade sandbox card, 2026-11-29.

## Context

The grade sandbox updates a predicted grade as a student moves score sliders. The
project has no JavaScript of its own; all logic is Python, tested with pytest and
Behave, and the backend must stay Django. Doing the grade math in browser JavaScript
would need a new test setup and would split the math across two languages.

## Decision

Keep the grade math in Python. Each slider change sends the sandbox form to a Django
view, which computes the grade from the submitted values and returns the updated grade
panel; htmx swaps it into the page. htmx is a pinned static file, not inline script.
The calculation never calls Canvas; Canvas is read once when the page opens.

## Consequences

The math is tested with pytest like the rest of the app, and Behave exercises it as an
ordinary request. The grade updates a moment after a slider moves rather than during
the drag. Every change is a request to our server, so input is validated by a Django
form, the number of rows is capped, and requests are synced so a slow response can't
overwrite a newer one.
