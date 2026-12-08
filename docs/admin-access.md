# Administrative Access Security

## Overview

Administrative access is restricted to authorized IP addresses
and networks. The Django admin URL is configurable through
environment variables.

These controls provide an additional layer of security alongside
existing Django staff permissions and Django Axes login rate
limiting. An authorized IP address does not bypass authentication
or grant administrative privileges.

This implementation addresses security issue #180.

## Environment Variables

| Variable | Default | Description |
| --- | --- | --- |
| `ADMIN_URL_PATH` | `admin/` | Configurable administrative URL path. |
| `ADMIN_ALLOWED_IPS` | Empty | Comma-separated authorized IP addresses and CIDR networks. |
| `HEROKU_TRUSTED_INGRESS` | Existing deployment setting | Enables trusted Heroku forwarded client address resolution. |

An empty allowlist denies all administrative access.

Invalid IP networks and malformed or reserved administrative
URL paths are rejected during middleware initialization.

## Administrative URL Configuration

The administrative URL must consist of a single URL segment
containing letters, numbers, hyphens, or underscores, followed
by a trailing slash.

Valid examples:

- `admin/`
- `management/`
- `secure-admin/`
- `administration_portal/`

Existing reserved application routes cannot be used as
administrative URLs.

Changing the administrative URL reduces exposure to automated
scanning but does not replace authentication or IP restrictions.

## Initial Administrator Authorization

The Heroku application manager must configure administrative
access before deploying this feature.

1. Sign in to the Heroku Dashboard.
2. Select the application.
3. Navigate to the **Settings** tab.
4. Locate **Config Vars**.
5. Select **Reveal Config Vars**.
6. Configure `ADMIN_URL_PATH` with the desired administrative route.
7. Configure `ADMIN_ALLOWED_IPS` with the administrator's public IP address.
8. Verify the trusted Heroku ingress configuration.
9. Allow the application to restart.
10. Navigate to the configured administrative URL from the authorized network.
11. Authenticate using an existing active Django staff or superuser account.

### Example Configuration

```ini
ADMIN_URL_PATH=management/
ADMIN_ALLOWED_IPS=192.0.2.10
HEROKU_TRUSTED_INGRESS=True
```

Only enable trusted ingress after verifying that the deployment
satisfies the trusted proxy requirements described below.

With this example configuration, the administrative interface
would be accessible at:

```text
https://your-application.herokuapp.com/management/
```

All IP addresses in this document are reserved documentation
examples and must be replaced with actual authorized addresses.

## Adding Administrators

Additional administrator IP addresses can be appended to the
existing `ADMIN_ALLOWED_IPS` Heroku Config Var using a
comma-separated list.

```ini
ADMIN_ALLOWED_IPS=192.0.2.10,198.51.100.20,203.0.113.30
```

Both IPv4 and IPv6 addresses are supported. CIDR notation can
also be used to authorize an entire network.

```ini
ADMIN_ALLOWED_IPS=192.0.2.10,198.51.100.0/24,2001:db8::10
```

### Supported Address Types

| Address Type | Example |
| --- | --- |
| Individual IPv4 address | `192.0.2.10` |
| IPv4 network | `192.0.2.0/24` |
| Individual IPv6 address | `2001:db8::10` |
| IPv6 network | `2001:db8::/64` |

Only authorize addresses and networks required for
administrative access.

Do not configure unrestricted networks such as `0.0.0.0/0`
or `::/0` in production.

New administrators must also have appropriate Django staff
permissions. Adding an IP address does not create an
administrator account or grant administrative privileges.

## Removing Administrative Access

To remove an authorized IP address:

1. Open the application in the Heroku Dashboard.
2. Navigate to **Settings > Config Vars**.
3. Locate `ADMIN_ALLOWED_IPS`.
4. Remove the appropriate IP address or network.
5. Save the updated configuration.
6. Verify that access from the removed address is denied.

When permanently removing an administrator, also revoke their
Django staff or superuser privileges.

## Updating Administrator IP Addresses

If an administrator's public IP address changes, replace the
outdated address with the new address in `ADMIN_ALLOWED_IPS`.

For example:

Previous configuration:

```ini
ADMIN_ALLOWED_IPS=192.0.2.10,198.51.100.20
```

Updated configuration:

```ini
ADMIN_ALLOWED_IPS=192.0.2.15,198.51.100.20
```

Updating Heroku Config Vars does not require source code changes,
Git commits, or database migrations. However, the application
will restart.

Administrators with frequently changing public IP addresses
may benefit from using a trusted VPN with a fixed public
egress address.

## Administrative Lockout Recovery

If all administrators lose access to the administrative
interface, an authorized Heroku application manager can
restore access through the Heroku Dashboard.

1. Sign in to Heroku.
2. Open the application settings.
3. Locate `ADMIN_ALLOWED_IPS`.
4. Add or correct the administrator's public IP address.
5. Save the configuration.
6. Verify administrative access after the application restarts.

Access to the Django admin interface is not required to modify
the allowlist.

This provides an independent administrative recovery mechanism.

## Trusted Ingress and Forwarded Headers

Administrative access uses different client IP resolution
behavior depending on the trusted ingress configuration.

### Trusted Heroku Ingress Enabled

When `HEROKU_TRUSTED_INGRESS=True`, administrative authorization
uses the rightmost address in the `X-Forwarded-For` header.

Missing or invalid forwarded addresses result in denied
administrative access.

The rightmost address is trusted only when the deployment
guarantees that requests pass through the trusted Heroku
router and that the router appends the connecting client's
address.

### Trusted Heroku Ingress Disabled

When `HEROKU_TRUSTED_INGRESS=False`, administrative authorization
uses the direct client address.

Forwarded headers are ignored to prevent clients from
spoofing authorized IP addresses.

### Production Requirements

Trusted ingress must only be enabled when the deployment
guarantees that requests pass through the trusted proxy
and cannot bypass it.

The actual production ingress configuration must be verified
during deployment.

## Local Development

For direct local development, administrators can authorize
loopback addresses.

```ini
ADMIN_URL_PATH=admin/
ADMIN_ALLOWED_IPS=127.0.0.1,::1
HEROKU_TRUSTED_INGRESS=False
```

Development environments using a proxy or remote browser may
require different trusted network configuration.

The isolated test settings allow synthetic client addresses
to preserve existing authentication regression tests.

Individual administrative security tests override this
configuration to verify access restrictions.

Unrestricted test allowlists must not be used in production.

## Existing Authentication Protection

Administrative IP restrictions supplement the existing
authentication protections implemented through Django
and Django Axes.

The existing protections include:

- Django authentication requirements.
- Active staff account verification.
- Django model-level permissions.
- Account-based login rate limiting.
- IP-based login rate limiting.
- Temporary authentication lockouts.

Administrative network authorization does not replace or
bypass these controls.

## Expected Security Behavior

| Request | Expected Behavior |
| --- | --- |
| Unauthorized IP requesting admin | HTTP 404 |
| Authorized IP requesting admin login | Login page accessible |
| Empty administrative allowlist | Administrative access denied |
| Authorized IP with regular user account | Administrative privileges denied |
| Authorized IP with inactive staff account | Administrative access denied |
| Authorized IP with active staff account | Access permitted, subject to Django permissions |
| Unauthorized IP with superuser account | HTTP 404 |
| Unauthorized direct administrative POST | HTTP 404 |
| Invalid client IP address | Administrative access denied |
| Normal student login request | Unaffected |
| Deployment health check | Unaffected |

## Deployment Verification

Before considering the feature operational in production,
the Heroku application manager must complete the following:

- [ ] Configure `ADMIN_URL_PATH`.
- [ ] Configure the initial `ADMIN_ALLOWED_IPS`.
- [ ] Verify trusted Heroku ingress configuration.
- [ ] Confirm administrative access from an authorized network.
- [ ] Confirm administrative access is denied from an unauthorized network.
- [ ] Confirm administrative authentication remains required.
- [ ] Confirm the previous default admin URL is unavailable if changed.
- [ ] Confirm existing login rate limiting remains functional.
- [ ] Confirm normal student authentication remains functional.
- [ ] Confirm deployment health checks remain functional.

## Testing

Administrative access security is covered through pytest
regression tests and Behave acceptance scenarios.

Test coverage includes:

- Authorized and unauthorized IP addresses.
- Empty allowlists.
- IPv4 and IPv6 addresses.
- CIDR network restrictions.
- Invalid allowlist configuration.
- Invalid administrative URL configuration.
- Configurable administrative routing.
- Forwarded-header spoofing protection.
- Missing or malformed forwarded IP addresses.
- Django staff and active-account permissions.
- Superuser network restrictions.
- Direct administrative subroutes.
- GET and POST request restrictions.
- Normal student login availability.
- Deployment health check availability.

### Run Administrative Security Tests

From the repository root:

```bash
python -m pytest \
  canvas_plus/accounts/test_admin_access.py -v
```

### Run Existing Login Security Regression Tests

```bash
python -m pytest \
  canvas_plus/accounts/test_admin_access.py \
  canvas_plus/accounts/test_login_rate_limit.py \
  canvas_plus/accounts/test_login_client_ip.py -q
```

### Run Administrative Acceptance Tests

From the Django project directory:

```bash
python manage.py behave \
  features/admin_access.feature \
  --settings=canvas_plus.settings_test
```

## Security Limitations

IP restrictions provide defense in depth and do not replace
authentication, strong passwords, staff permissions, or
login rate limiting.

Changing the administrative URL reduces exposure to automated
scanning but is not an independent authentication control.

An authorized network may be shared by multiple users.
Administrative authentication and permissions remain necessary.

Administrators with changing public IP addresses may require
periodic allowlist updates.

Production trusted ingress behavior must be verified by
the Heroku application manager before deployment is
considered complete.

## Related Security Issues

- Issue #180: Administrative endpoint security.
- Finding F1: Existing login rate limiting and authentication
  lockout protections.