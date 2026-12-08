# Login Rate Limiting

Django Axes applies shared login protection to the student sign-in
at `/accounts/login/` and the Django admin sign-in at the route
configured through `ADMIN_URL_PATH` (default: `/admin/`).

Administrative requests must also originate from an authorized
IP address or network before reaching the admin authentication
system. See [Administrative Access Security](admin-access.md)
for configuration and access requirements.

Both authentication flows use the same database-backed policy
and generic failure response:

> Unable to sign in. Check your username and password, or try again later.

## Policy

| Limit key | Threshold | Observation window | Cool-off |
| --- | ---: | ---: | ---: |
| Normalized submitted username | 5 failed attempts | Rolling 60 seconds | Fixed 15 minutes |
| Client IP address | 15 failed attempts | Rolling 60 seconds | Fixed 15 minutes |

Username failures aggregate across source IPs and both login surfaces. IP failures aggregate across usernames and both surfaces. Unknown and blank usernames are counted under the submitted normalized username key; account existence is not disclosed.

Reaching either threshold starts a fixed cool-off for that key. During the cool-off, valid and invalid login submissions receive the same generic response as other failed attempts. Blocked requests are not added to failure counts and do not extend the deadline. The application adds no artificial delay or `Retry-After` header.

A successful login resets that username's failure count. It does not reset the source IP's failure count. When the 15-minute cool-off expires, its lockout marker and failure history outside the rolling window are cleared; the expired lockout alone cannot prevent another login.

## Database and Deployment

Axes stores failure events and lockout expiry markers in its database-backed tables using Django's `default` database connection. All application instances must use the same PostgreSQL database through `DATABASE_URL` for counters and lockouts to be shared. Production must set `DATABASE_URL` to PostgreSQL; the development SQLite fallback is not suitable for verifying persistence across workers or instances.

Apply the Axes migrations as part of deployment, alongside the project's migrations:

```console
cd canvas_plus
python manage.py migrate
```

No project-owned login-rate-limit model or migration is required; the handler uses Axes' database models.

## Client IP and Trusted Ingress

`HEROKU_TRUSTED_INGRESS` defaults to `False`. Leave it false for local development, tests, and deployments that are not known to be behind Heroku's trusted ingress. In those cases, login limits use `REMOTE_ADDR` and ignore `X-Forwarded-For`.

Set `HEROKU_TRUSTED_INGRESS=true` only in a production deployment where all public traffic is guaranteed to pass through Heroku's trusted ingress and direct access that could bypass it is not supported. For such requests, the Axes client-IP callable parses `X-Forwarded-For` from right to left and uses the rightmost syntactically valid IPv4 or IPv6 address. If the header is missing or contains no valid address, it falls back to `REMOTE_ADDR`.

Do not enable this setting merely because a forwarded-address header is present. An untrusted client can supply that header; the ingress guarantee is what makes it safe to trust.

## Verification

The focused rate-limit tests use local Django users, deterministic request IPs, and controlled time; they do not call Canvas or other external services. Run them from the repository root with the project virtual environment:

```console
.venv/bin/python -m pytest canvas_plus/accounts/test_login_rate_limit.py canvas_plus/accounts/test_login_client_ip.py
```

These tests can verify behavior under the configured test database. To verify shared persistence across application workers, run the focused integration tests with `DATABASE_URL` configured to PostgreSQL in the test environment; a SQLite-only run does not establish that production requirement.
