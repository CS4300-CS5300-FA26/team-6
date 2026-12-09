# Canvas Plus

Canvas Plus is the CS 4300/5300 Fall 2026 Team 6 group project. It is a Django application with `accounts` and `assignments` apps.

## Current project structure

```text
team-6/
├── .github/
│   ├── ai-review-guidelines.md
│   ├── local_test-event.json
│   └── workflows/
│       └── ci-cd.yaml                  # Lint, tests, coverage, AI review, deployment
├── canvas_plus/                        # Django project root
│   ├── accounts/                       # Registration, login, and Canvas connections
│   │   ├── migrations/
│   │   │   └── 0001_initial.py         # Per-user encrypted Canvas connection table
│   │   ├── templates/accounts/
│   │   │   ├── connect_canvas.html
│   │   │   ├── login.html
│   │   │   └── register.html
│   │   ├── apps.py
│   │   ├── canvas_client.py            # Canvas course requests and safe pagination
│   │   ├── connections.py              # Saved-connection checks and banner context
│   │   ├── forms.py                    # Registration and Canvas token forms
│   │   ├── models.py                   # Encrypted per-user Canvas credentials
│   │   ├── test_canvas_client.py       # HTTP client behavior and failure cases
│   │   ├── test_canvas_connection.py   # Connection acceptance and security tests
│   │   ├── tests.py                    # Registration, login, and logout tests
│   │   ├── urls.py
│   │   └── views.py
│   ├── assignments/                    # Assignment listing
│   │   ├── migrations/
│   │   ├── templates/assignments/
│   │   │   └── assignment_list.html
│   │   │   └── search_assignments.html
│   │   ├── management/commands/
│   │   │   └── cleanup_orphaned_uploads.py  # Sweeps stored uploads no record points to
│   │   ├── admin.py
│   │   ├── apps.py
│   │   ├── models.py
│   │   ├── signals.py                  # Deletes a removed file's stored bytes after commit
│   │   ├── sync.py
│   │   ├── uploads.py                  # Upload size and per-user quota checks, save, remove
│   │   ├── usage_budget.py             # Per-user AI and Canvas call budgets (docs/usage-budgets.md)
│   │   ├── test_assignment_search.py
│   │   ├── tests.py
│   │   ├── urls.py
│   │   └── views.py
│   ├── canvas_plus/                    # Django project configuration and landing view
│   │   ├── asgi.py
│   │   ├── settings.py
│   │   ├── settings_test.py            # Behave test settings
│   │   ├── tests.py
│   │   ├── urls.py
│   │   ├── views.py
│   │   └── wsgi.py
│   ├── courses/                        # Current course list, course pages, and syllabus files
│   │   ├── migrations/
│   │   │   └── 0001_initial.py         # Saved Grade Simulator setups table
│   │   ├── templates/courses/
│   │   │   ├── includes/
│   │   │   │   ├── file_viewer.html    # In-place PDF viewer with a download link
│   │   │   │   └── sandbox_*.html      # Grade sandbox pieces htmx swaps in place
│   │   │   ├── course_detail.html
│   │   │   ├── course_list.html
│   │   │   ├── file_download_failed.html
│   │   │   ├── grade_sandbox.html      # The Grade Simulator page
│   │   │   └── file_message.html       # Messages shown inside the file viewer
│   │   ├── apps.py
│   │   ├── assignment_summary.py       # Upcoming and past/graded summary selection
│   │   ├── test_assignment_summary.py  # Summary date, grade, and limit boundaries
│   │   ├── current.py                  # Which courses count as current
│   │   ├── files.py                    # Turns syllabus file links into viewers and downloads
│   │   ├── grades.py                   # The current grade line on a course page
│   │   ├── models.py                   # One saved Grade Simulator setup per student and course
│   │   ├── sandbox.py                  # Grade sandbox math and its starting rows
│   │   ├── sandbox_actions.py          # What each sandbox click does to my assignments
│   │   ├── sandbox_forms.py            # What the sandbox accepts when I type
│   │   ├── sandbox_saved.py            # A saved setup brought up to date with Canvas
│   │   ├── sandbox_views.py            # Grade sandbox page, session, saving, and live recalculation
│   │   ├── syllabus.py                 # Makes Canvas syllabus HTML safe to show
│   │   ├── test_current.py
│   │   ├── test_files.py
│   │   ├── test_grades.py
│   │   ├── test_sandbox.py
│   │   ├── test_sandbox_adjust.py
│   │   ├── test_sandbox_categories.py
│   │   ├── test_sandbox_save.py
│   │   ├── test_sandbox_views.py
│   │   ├── test_syllabus.py
│   │   ├── tests.py
│   │   ├── urls.py
│   │   └── views.py
│   ├── features/                       # Executable Gherkin acceptance scenarios
│   │   ├── steps/
│   │   │   ├── adjust_assignments_steps.py
│   │   │   ├── assignment_steps.py
│   │   │   ├── assignment_search_steps.py
│   │   │   ├── connect_canvas_steps.py
│   │   │   ├── course_grade_steps.py
│   │   │   ├── course_hub_assignments_steps.py # Course summary acceptance steps
│   │   │   ├── course_list_steps.py
│   │   │   ├── grade_sandbox_steps.py
│   │   │   ├── landing_steps.py
│   │   │   ├── save_grade_simulator_steps.py
│   │   │   └── set_up_categories_steps.py
│   │   ├── adjust_assignments.feature
│   │   ├── assignments_page.feature
│   │   ├── assignment_search.feature
│   │   ├── connect_canvas.feature
│   │   ├── course_grade.feature
│   │   ├── course_hub_assignments.feature # Course summary acceptance scenarios
│   │   ├── course_page.feature
│   │   ├── courses.feature
│   │   ├── grade_sandbox.feature
│   │   ├── landing_page.feature
│   │   ├── save_grade_simulator.feature
│   │   ├── set_up_categories.feature
│   │   └── syllabus_files.feature
│   ├── static/js/htmx.min.js           # Pinned htmx 2.0.4 for the grade sandbox
│   ├── templates/                      # Shared layout and landing page
│   │   ├── base.html
│   │   └── landing.html
│   └── manage.py
├── docs/
│   ├── adr/
│   │   ├── 0001-canvas-token-storage.md # Token storage architecture decision
│   │   └── 0002-live-recalculation-with-htmx.md # Grade sandbox live recalculation
│   └── canvas-connection.md            # Implementation study guide
├── src/
│   └── main.py                         # Placeholder module used by CI
├── tests/
│   └── test_main.py
├── AGENTS.md                           # Project instructions for coding agents
├── CONTRIBUTING.md                     # Dependencies and contribution workflow
├── env.example                         # Environment variable names and placeholders
├── Procfile                            # Heroku migration and web commands
├── pyproject.toml                      # Dependencies and lint/test configuration
├── uv.lock                             # Resolved dependency versions
└── README.md
```

Local-only files such as `.venv/`, Python bytecode, and `db.sqlite3` are excluded from version control.

## Prerequisites

- Git
- Python 3.14
- `pip`

The pinned Python dependencies, including Django 6.1.1, are listed in `pyproject.toml`. Lint and test tools are in the `dev` optional dependency group.

## Local installation

Clone the repository and enter its directory:

```console
git clone git@github.com:CS4300-CS5300-FA26/team-6.git
cd team-6
```

Create a virtual environment with Python 3.14. If your prompt shows `(base)`, run `conda deactivate` first, or the venv may be built with conda's Python instead.

macOS or Linux:

```console
python3.14 -m venv .venv
```

Windows:

```console
py -3.14 -m venv .venv
```

Activate it with the command for your shell.

Fish:

```fish
source .venv/bin/activate.fish
```

Bash or Zsh:

```bash
source .venv/bin/activate
```

Windows (PowerShell or Command Prompt):

```console
.venv\Scripts\activate
```

Confirm the venv uses Python 3.14:

```console
python --version
```

Install the project dependencies:

```console
python -m pip install -e ".[dev]"
```

Create a local environment file from the example in the repository root:

```console
cp env.example .env
```

Edit `.env` to set local values. `DJANGO_DEBUG=True` enables Django debug mode, and
`DJANGO_SECRET_KEY` in the example is only a development placeholder. The Django
settings load `.env` automatically for local runs. `.env` is ignored by Git; do
not commit it or use the example secret in production. Configure production
secrets through the server's environment variables instead.

Leave all four `BUCKETEER_*` entries empty locally: uploaded files are stored in
the Git-ignored `canvas_plus/media/` directory. Tests also use filesystem storage.
Production must set all four entries to persist private uploads in Bucketeer:
with `DJANGO_DEBUG=False`, missing entries prevent startup, and partial
configuration prevents startup in every mode. See the
[assignment upload guide](docs/assignment-models.md#upload-storage) for the storage
options and quotas. Uploaded files have no public media route.

Removing a file's last attachment, or deleting an account, deletes the stored
file once the database change commits. To sweep anything left behind by a failed
storage delete or an interrupted upload, run
`python manage.py cleanup_orphaned_uploads` periodically (for example with Heroku
Scheduler). It only deletes files under `study_files/` that no record points to
and that are more than an hour old.

## Running the application

From the repository root, enter the Django project directory and apply the database migrations:

```console
cd canvas_plus
python manage.py migrate
```

Start the development server:

```console
python manage.py runserver
```

Open <http://127.0.0.1:8000/assignments/> to see the Assignments page, which confirms the project is running. 
The Django administration site defaults to
<http://127.0.0.1:8000/admin/> unless a different route is configured
through `ADMIN_URL_PATH`.

Administrative access requires an authorized client IP address
configured through `ADMIN_ALLOWED_IPS` and an active Django
staff or superuser account.

Create an administrator account with
`python manage.py createsuperuser`.

See [Administrative Access Security](docs/admin-access.md)
for configuration and access management instructions.

## Production deployment

Live application: https://canvas-plus.dev

With `DJANGO_DEBUG=False`, Django redirects HTTP requests to HTTPS (trusting Heroku's
`X-Forwarded-Proto: https` header), marks session and CSRF cookies `Secure`, and sends a
`Strict-Transport-Security` header (`max-age=3600; includeSubDomains`, with `preload`
off). Set `DJANGO_SECURE_HSTS_SECONDS` to adjust the HSTS max-age in production.

Every response also carries a `Content-Security-Policy` that only lets the browser run
scripts and styles served by Canvas+ itself. See the
[Content Security Policy guide](docs/content-security-policy.md) for the policy, template
rules, and the `DJANGO_CSP_REPORT_ONLY` rollout switch.

## Connecting a Canvas account

Sign in to Canvas+ and open **Settings** from the sidebar. Paste a personal
access token generated in your school's Canvas account. A successful connection
shows your active student course names and saves the credential encrypted. Returning
to Settings shows only its last four characters. Opening the signed-in
home page checks the saved connection and offers reconnection if Canvas rejects it.

Configure these environment variables before connecting:

- `CANVAS_BASE_URL`: your school's HTTPS origin, such as `https://school.instructure.com`,
  without `/api/v1` or any other path.
- `CANVAS_TOKEN_ENCRYPTION_KEY`: a separate Fernet encryption key. Generate it once
  with the following command after installing dependencies, then save it in `.env`
  locally or the production platform's secret environment configuration:

```console
python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
```

Do not commit the generated key or a Canvas token. Keep the encryption key stable
across deployments and protect its backup: replacing or losing it requires students
to reconnect. The app can start without Canvas configuration, but connecting fails
closed until both settings are supplied. Apply the new accounts migration with
`python canvas_plus/manage.py migrate`; Heroku's existing release command also runs migrations.

The [Canvas connection study guide](docs/canvas-connection.md) explains the request
flow, files, tests, deployment configuration, and limitations. Assignment importing
is tracked separately in issue #39.

## Calendar subscriptions

Signed-in students can create a private calendar feed URL from **Settings**. Add
the URL to a calendar app as an internet-calendar subscription. It includes local
assignment deadlines and saved study sessions, is read-only, and does not make
Canvas requests when fetched. The URL is a bearer credential: keep it private;
rotating it immediately revokes the previous URL. Events are retained for 112
elapsed days by default, configurable with `CALENDAR_FEED_RETENTION_DAYS`.
Calendar apps control their own refresh and cache behavior, so previously
downloaded events may remain visible until the app updates its copy. See the
[calendar feed guide](docs/calendar-feed.md) for setup, credential handling, and
retention details.

## Account and Canvas privacy controls

From **Settings**, signed-in students can change their password (other devices are
signed out), disconnect Canvas (the saved encrypted token is deleted), and delete
their account along with their uploaded files. Disconnect and deletion each ask for
confirmation first. See the [privacy controls guide](docs/privacy-controls.md) for
the session policy and what is kept after deletion.

The [assignment model guide](docs/assignment-models.md) describes the user-owned
assignment, reusable file, and attachment schema for #42, including migration
preconditions and the contract for #49 estimates.

## Course Hub

The **Courses** sidebar link opens the Course Hub at `/courses/`. Its tabs use
Canvas course codes and open each course's page. The Hub lists coursework due in
the next 7 days across all current courses, grouped by due day in the app's time
zone (`TIME_ZONE`), with a link to the assignments page showing the full count.
It has at most 20 course tabs; the tab limit does not limit the courses
contributing assignments. Course pages show only their own coursework, grouped
the same way without the 7-day limit, and retain their syllabus. The Hub does not
show syllabi or contact cards. Course lists share the assignments page's one-hour
cache, refreshed when the saved Canvas connection changes.

## Assignment keyword search

Signed-in students can search their locally synchronized Canvas assignments across all connected courses.

Assignment search supports:

- Case-insensitive assignment title matching
- Case-insensitive assignment description matching
- Course name display in search results
- Direct links back to the assignment in Canvas
- Empty-search validation
- Invalid-character rejection (such as NUL bytes)
- No-results messaging

Search runs against locally synchronized `Assignment` records rather than making a live Canvas API request for every search. Only assignments owned by the signed-in student and currently marked as `synced` are included in normal search results.

## Course Content Keyword Search
The keyword search feature allows students to search locally indexed Canvas content across their active courses.
Supported content types include:
-Assignments: title and description.
-Modules: module name.
-Pages: title and body content.
-Announcements: title and message content.
Course content is retrieved through the Canvas API and indexed locally when the Upcoming Assignments page is loaded. Successful indexing is cached for one hour to reduce unnecessary API requests.
Search results display the content title, course name, content type, and a direct link to the original Canvas content that opens in a new browser tab.
Searches are case-insensitive and restricted to content belonging to the authenticated student. Search operations use locally stored data rather than making live Canvas API requests.
Canvas API pagination, response validation, duplicate prevention, and independent content indexing error handling are supported.

## Dashboard known limitations

- Overdue work stays listed for as long as the course is active, even if it is months old.
- Overdue quizzes and external-tool or attendance assignments are not shown as **Past due**, because Canvas's `overdue` bucket excludes them.
- An overdue assignment that is locked against late submission is not shown, because Canvas excludes work the student can no longer submit.
- The dashboard makes three Canvas requests per course on each load: upcoming, overdue, and graded.
- Urgency badges change only when the page is loaded or reloaded; there is no live update.

## Running tests

With the virtual environment active, run the test suite from the repository root:

```console
python -m pytest
```

This is the same command the CI pipeline runs. It uses `pytest-django` to find tests in `tests.py` and `test_*.py` files, including the Django app tests under `canvas_plus/`.

To run only the Django app tests with Django's own test runner, run this from inside `canvas_plus/`:

```console
python manage.py test
```

## AI disclaimer

AI tools were used during the completion of this course project. The use of AI was encouraged by the professor, and the course provided guidance on appropriate applications of AI through the course book. The course book's AI guidance can be found here: [SWE Book](https://www.swebook.org/index.html).

### During requirements engineering

#### Decomposing high-level user stories

Stephen Tovar used ChatGPT to assist with decomposing their assigned high-level user stories.

### During Sprint 0–3

#### Updating the README

Joshua Douglas used Codex to assist in updating the README to reflect project changes.

#### Running Django tests in CI

Jackson McGuire used Claude Code to apply the CI test configuration Joshua Douglas outlined in PR #64. Jackson reviewed each change and confirmed locally that pytest collects and runs Django tests before committing.

#### Writing the assignments page tests

Jackson McGuire used Claude Code to help write the integration tests for the assignments page. The tests were committed before the page existed and failed with a 404, then passed once the page was merged. Jackson ran every test himself and reviewed each line before committing.

#### Clean-clone check and README fixes

Jackson McGuire used Claude Code to plan a clean-clone check and draft the README fixes it found. Jackson ran every step himself in a fresh clone and confirmed the corrected venv command produces Python 3.14.

### During Sprint 1

Nathan Hinebaugh used ChatGPT to assist with building Behave testing and availability application, all suggested code and configuration changes were reviewed, tested locally, and adjusted before pushed into repository

#### AI code review in CI

Jackson McGuire designed and tested the AI Code Review job and its review guidelines, using Claude Code to help write the workflow and draft triage replies. Jackson chose the key design decisions (full-file context, a two-level severity scale, and rules against invented findings), approved each part, and ran all six acceptance checks on PR #76.

#### uv.lock check in CI

Jackson McGuire used Claude Code to help add the uv.lock check to Lint and Test. Jackson proved it works by pushing a stale lockfile on purpose (CI failed), then reverting it (CI passed).

#### Landing page

Jackson McGuire used Claude Code to help write the landing page and its pytest and Behave tests. Jackson refined the Gherkin acceptance criteria, ran every test (red before the page existed, green after), and flip-checked the failed-login test.

### During software development
Joshua Douglas used Codex to fix both availability templates to extend the shared base layout and navigation.

#### Moving navigation to the left sidebar

Joshua Douglas used Codex to update the shared base template's navigation positioning and styling from a top bar to a left sidebar, preserving the existing menu items and mobile menu toggle.

#### Connecting Canvas accounts for issue 38

Joshua Douglas used codex to generate failing test cases before any code was implemented, codex walked through tests explaining in depth
Joshua Douglas used codex to create connect_canvas.html front end
Joshua Douglas used codex to review issue #38, estimate and break down the work
Joshua douglas used codex to review and improve his form, API client code, models, and implement token encryption
Joshua Douglas used codex to fix this issue.
Joshua Douglas used Codex to implement a red banner for the expired Canvas connection message.

#### Translating ADO pipeline knowledge to GitHub Actions

Stephen Tovar used ChatGPT to translate his existing knowledge of Azure DevOps pipelines into the equivalent terminology and YAML syntax used by GitHub Actions.

#### Assistance with CD pipeline

Stephen Tovar used Copilot to assist with the steps needed to deploy the application directly to Heroku without linking in the GitHub repo.

#### Assistance with Logon and Account Registration

Stephen Tovar used Copilot to explain how `django.contrib.auth` provided django user account creation.

#### Retrieving assignments from Canvas

Stephen Tovar used copilot to help with TDD and BDD for retrieving assignments
Stephen Tovar used copilot to assist with Canvas API calls to retrieve assignments

#### Assistance with Recently Graded feature

Nathan Lucas used Claude Code to help understand Canvas API docs
Nathan Lucas used Claude Code to write the recently graded feature's pytest and behave tests
Nathan Lucas used Claude Code to review and make suggestions for written code
#### Dynamic priority indicators (issue 41)

Joshua Douglas used spec-driven development with Claude Code to write and approve a design spec and TDD implementation plan before any code was written
Joshua Douglas used Claude Code to orchestrate the implementing agents and verify each task's tests and diffs
Joshua Douglas used GLM 5.3 (via OpenCode) to implement the priority rule, Canvas client changes, and dashboard badge test-first
Joshua Douglas used GPT 6.1 sol (via Codex) to write the Behave step definitions for the acceptance scenarios

#### AI review input limit

Jackson McGuire used Claude Code to raise the AI review's input limit.

#### AI inference interface

Stephen used AI was used to assist with documenting the AI inference interface,
including credential configuration, usage examples, and failure behavior.

Stephen used AI to assist with creating the inference function, content builder, and tests

#### Current course list

Jackson McGuire used Claude Code to help build the course list. Jackson ran every test red and green himself and verified the page against his real Canvas courses on a local server.

#### Course page with syllabus

Jackson McGuire used Claude Code to help build the course page. Jackson ran every test red and green himself and verified the page against his real Canvas syllabi on a local server.

#### Syllabus file preview

Jackson McGuire used Claude Code to help build the syllabus file preview. Jackson ran every test red and green himself and verified previews, downloads, and locked files against his real Canvas courses on a local server.

#### Current grade on the course page

Jackson McGuire used Claude Code to help build the current grade on the course page. Jackson ran every test red and green himself, and checked each course's grade against Canvas's own Grades page on a local server.

#### Grade sandbox: try what-if scores

Jackson McGuire used Claude Code to help build the grade sandbox's what-if scores. Jackson ran every test red and green himself, flip-checked the tests that passed on their first run, and confirmed on a local server that the sandbox starts at his real Canvas grade and that sliders recalculate it. That local check found Canvas sending null flags, which was fixed with a regression test first.

#### Grade sandbox: adjust my assignments

Jackson McGuire used Claude Code to help build locking, turning off, changing the max of, adding, deleting, and resetting assignments in the grade sandbox. Jackson ran every test red and green himself, flip-checked the Behave scenarios and a check that passed on its first run by breaking the code on purpose, and tried each control on a local server.

#### Grade sandbox: set up my categories

Jackson McGuire used Claude Code to help build adding, editing, turning off, and deleting categories in the grade sandbox, moving assignments between them, the weights note, and switching between total points and weights. Jackson ran every test red and green himself. Claude Code flip-checked the tests by breaking the code on purpose in three places; each break was caught, and the check found one test that could never fail, which was fixed. Jackson tried each control on a local server and on a phone, which found the phone layout and quick weight-arrow clicks to fix.

#### Generating Study Sessiosn [Backend]

Stephen used ai to write tests and implement code for the generate study session behavior. 
#### Course Hub tab bar (issue 137)

Joshua Douglas used Claude Code and Codex to generate test cases which were manually verified and fixed.
Joshua Douglas used Claude Code and Codex to build the html involved in displaying courses on the course page in alignment with agreed upon new design

#### Assignment keyword search

Nathan Hinebaugh used ChatGPT to assist with implementation planning, Django search logic, pytest and Behave test development, and troubleshooting for the assignment keyword search feature. All suggested code was reviewed and tested locally before being committed.


#### Calendar Feed Generation

Stephen Tovar used copilot to assist with creating the .ics serialization and calendar feed end point.

#### Course Content Keyword Search

Nathan Hinebaugh used chatGPT to assist with implementation planning, Canvas API integration, Django model development, content synchronization, caching, keyword search functionality, pytest and Behave test development, troubleshooting, and code refactoring. All suggested code was reviewed and tested locally before being committed.
Successful content indexing also reconciles previously stored records with the latest retrieved Canvas content. Modules, pages, and announcements that are no longer returned by Canvas are removed from the local search index, along with content belonging to courses that are no longer active.

Reconciliation is restricted to the current student. Failed API requests do not trigger stale-content deletion for the affected course, and database transactions protect against partially completed course synchronization. Reconciliation occurs during the existing indexing workflow and remains subject to the established caching interval.

#### Keep the calendar feed current (issue 46)

Joshua Douglas directed verification that the next feed refresh reflects added, edited, and removed deadlines and study sessions. The Qwen4 35B A3B local model (via OpenCode) drafted the pytest tests, Behave acceptance scenarios, and documentation updates, and Claude Code reviewed the changes.

#### Handle malformed search, date, and AI inputs (issue 175)

Joshua Douglas used Claude Code (Claude Opus 5.5) as the orchestrator and Gemini 4 Neon (via Antigravity) to implement the pentest report's recommended fix for finding F5: Django forms for search and date query parameters, catching date overflow, a manual-entry fallback when AI estimation fails, and PostgreSQL regression tests in CI. Claude Code reviewed the changes, simplified the date validation, and re-ran the tests, confirming that the NUL-character tests fail against PostgreSQL without the fix.

#### Upload cleanup and per-user quotas (issue 173)

Joshua Douglas used Claude Code to plan the fix from the pentest report's recommendation for finding F3 and to review the result. Gemini 4 Neon (via Antigravity) drafted the code, the pytest and Behave tests, and the documentation updates. Claude Code tightened the cleanup command's test checks and flip-checked the tests by breaking the stored-file delete, the storage limit, and the cleanup age check on purpose; each break was caught. Claude Code ran pytest, Behave, and pylint with the CI settings before the PR was opened. After review on the PR, Claude Code wrote a failing test for simultaneous uploads getting past the quota and fixed it by re-checking the quota under a lock on the student's row.

#### Concurrent calendar rotation and grid saves (issue 184)

Joshua Douglas used Claude Code (Claude Opus 5.5) to follow the pentest report's recommendation for finding I8 and investigate before changing anything: it reproduced both writes against PostgreSQL, found calendar rotation was already safe and the weekly grid save could keep both of two overlapping saves, then wrote the PostgreSQL regression tests (seen failing first), the user-row lock fix, and the docs. Gemini 4 Neon (via Antigravity) reviewed the branch against the issue and the report, made the concurrency tests safer to tear down, and added tests for an empty day, parallel grid POSTs, and different students not blocking each other. Claude Code checked those edits, confirmed the grid tests fail with the lock removed, and re-ran pytest, Behave, and pylint with the CI settings.
#### Content Security Policy (issue 178)

Joshua Douglas used Claude Code (Claude Opus 5.5) to implement the pentest report's recommended fix for item I2: turning on Django's built-in CSP middleware, moving the inline scripts, onload handler, and style blocks into static files, and writing the pytest and Behave tests (seen failing before the fix). Gemini 4 Neon (via Antigravity) reviewed the branch against the issue's acceptance criteria and the report before the PR was opened.
#### Pylint suppression review (issue 187)

Joshua Douglas used Claude Code (Claude Opus 5.5) to review every pylint suppression in the project. Claude Code found that the import-error suppressions came from pylint not seeing canvas_plus/ as a source root, fixed that in the pylint config, removed the suppressions pylint reported as no longer needed, fixed the ones that had a clean fix, added an inline reason to the rest, and added a test plus a lint gate so suppressions without a reason or that are no longer needed fail CI. Gemini 4 Neon (via Antigravity) reviewed the branch and removed a few more suppressions (a migration's unused-argument disables and a duplicate-code disable in the assignments tests), corrected two inaccurate reasons, and tightened the suppression test. Claude Code checked those edits and re-ran pytest, Behave, and pylint with the CI settings before the PR was opened.

#### Account and Canvas privacy controls (issue 185)

Joshua Douglas used Claude Code (Claude Opus 5.5) to implement the pentest report's recommended fix for item I9: password change with the login rate limit and session policy applied, a Canvas disconnect that deletes the saved connection, account deletion with stored file cleanup, the pytest and Behave tests, and the retention documentation. Claude Code flip-checked the tests by removing the session hash update, the rate-limited password check, and the sign-in log cleanup on purpose; each break was caught. Gemini 4 Neon (via Antigravity) reviewed the branch and found that wrong current-password attempts stored the password fields unmasked in the Axes attempt log, then added the masking setting, more failure-path tests, and corrections to the retention table. Claude Code checked each of those edits, confirmed the new masking test fails without the setting, and ran pytest, Behave, and pylint with the CI settings before the PR was opened.

#### Per-user AI and Canvas budgets (issue 182)

Joshua Douglas used Claude Code (Claude Opus 5.5) to implement the pentest report's recommended fix for finding I6: the existing effort-estimate quota was generalised into one per-user budget with a daily AI cap that also covers study plan generation, and an hourly Canvas budget for Canvas page loads, file fetches, and token checks. Claude Code wrote the pytest and Behave tests, flip-checked them by turning off each budget check on purpose, and updated the docs. Gemini 4 Neon (via Antigravity) reviewed the branch against the issue's acceptance criteria and the report finding before the PR was opened.

### Administrative Access Security

Django administrative endpoints are restricted to authorized
IP addresses and networks. The administrative URL is
configurable through environment variables.

These restrictions supplement existing Django authentication,
staff permissions, and Django Axes login rate limiting.

Administrative access is managed through the following
environment variables:

- `ADMIN_URL_PATH`
- `ADMIN_ALLOWED_IPS`
- `HEROKU_TRUSTED_INGRESS`

An empty administrative IP allowlist denies administrative
access by default.

See [Administrative Access Security](docs/admin-access.md)
for configuration instructions, initial administrator
authorization, administrator IP management, lockout recovery,
and deployment verification.