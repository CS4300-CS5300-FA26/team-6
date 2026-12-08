"""Regression tests for restricted Django admin access."""

import pytest

from django.urls import reverse
from django.core.exceptions import ImproperlyConfigured
from django.contrib.auth import get_user_model

from importlib import reload


@pytest.mark.django_db
def test_admin_denies_unauthorized_ip(client, settings):
    """An unauthorized IP cannot access the admin dashboard."""

    # Configure a single authorized administrator IP.
    settings.ADMIN_ALLOWED_IPS = ["192.0.2.10"]
    settings.HEROKU_TRUSTED_INGRESS = False

    # Attempt access from an unauthorized IP.
    response = client.get(
        reverse("admin:index"),
        REMOTE_ADDR="198.51.100.20",
    )

    # Do not expose the administrative endpoint.
    assert response.status_code == 404


@pytest.mark.django_db
def test_admin_login_denies_unauthorized_ip(client, settings):
    """Direct access to the admin login must also be restricted."""

    settings.ADMIN_ALLOWED_IPS = ["192.0.2.10"]
    settings.HEROKU_TRUSTED_INGRESS = False

    # Attempt to access the login page directly.
    response = client.get(
        reverse("admin:login"),
        REMOTE_ADDR="198.51.100.20",
    )

    assert response.status_code == 404


@pytest.mark.django_db
def test_admin_login_allows_authorized_ip(client, settings):
    """An authorized IP can reach the existing admin login."""

    settings.ADMIN_ALLOWED_IPS = ["192.0.2.10"]
    settings.HEROKU_TRUSTED_INGRESS = False

    # Access the admin login from an approved IP.
    response = client.get(
        reverse("admin:login"),
        REMOTE_ADDR="192.0.2.10",
    )

    assert response.status_code == 200


@pytest.mark.django_db
def test_admin_denies_access_with_empty_allowlist(client, settings):
    """An unconfigured allowlist must deny admin access."""

    # Simulate a deployment without authorized addresses.
    settings.ADMIN_ALLOWED_IPS = []
    settings.HEROKU_TRUSTED_INGRESS = False

    response = client.get(
        reverse("admin:login"),
        REMOTE_ADDR="192.0.2.10",
    )

    assert response.status_code == 404

@pytest.mark.django_db
def test_admin_url_is_configurable(client, settings):
    """The admin endpoint must support a configured URL."""

    from canvas_plus import urls
    from django.urls import clear_url_caches

    # Configure an alternative administrative route.
    settings.ADMIN_URL_PATH = "management/"
    settings.ADMIN_ALLOWED_IPS = ["192.0.2.10"]
    settings.HEROKU_TRUSTED_INGRESS = False

    try:
        # Reload URL patterns using the updated configuration.
        reload(urls)
        clear_url_caches()

        # Verify the administrative login uses the configured route.
        assert reverse("admin:login") == "/management/login/"

        # Verify the configured route is accessible from an approved IP.
        response = client.get(
            "/management/login/",
            REMOTE_ADDR="192.0.2.10",
        )
        assert response.status_code == 200

        # Verify the original admin route is no longer available.
        response = client.get(
            "/admin/",
            REMOTE_ADDR="192.0.2.10",
        )
        assert response.status_code == 404

    finally:
        # Restore the original URL configuration for subsequent tests.
        settings.ADMIN_URL_PATH = "admin/"
        reload(urls)
        clear_url_caches()

@pytest.mark.parametrize(
    "invalid_path",
    [
        "",
        "/management/",
        "management",
        "management//",
        "management/../",
        "management/<str:name>/",
        "https://example.com/",
        "accounts/",
        "assignments/",
        "courses/",
        "availability/",
        "calendar-feed/",
        "health/",
    ],
)
def test_invalid_admin_url_is_rejected(settings, invalid_path):
    """Reject malformed or conflicting administrative routes."""

    from accounts.admin_access import AdminAccessMiddleware

    # Simulate an invalid environment configuration.
    settings.ADMIN_URL_PATH = invalid_path

    # Middleware initialization must reject unsafe configuration.
    with pytest.raises(ImproperlyConfigured):
        AdminAccessMiddleware(lambda request: None)

@pytest.mark.django_db
@pytest.mark.parametrize(
    "allowlist,client_ip,expected_status",
    [
        (["192.0.2.10"], "192.0.2.10", 200),
        (["192.0.2.10"], "192.0.2.11", 404),
        (["192.0.2.0/24"], "192.0.2.50", 200),
        (["192.0.2.0/24"], "192.0.3.50", 404),
        (["2001:db8::10"], "2001:db8::10", 200),
        (["2001:db8::10"], "2001:db8::11", 404),
        (["2001:db8::/64"], "2001:db8::50", 200),
        (["2001:db8::/64"], "2001:db9::50", 404),
        (["192.0.2.10", "2001:db8::10"], "2001:db8::10", 200),
        (["192.0.2.10"], "invalid", 404),
    ],
)
def test_admin_network_allowlist(
    client,
    settings,
    allowlist,
    client_ip,
    expected_status,
):
    """Enforce individual IP addresses and CIDR network restrictions."""

    # Configure the approved addresses and disable proxy trust.
    settings.ADMIN_ALLOWED_IPS = allowlist
    settings.HEROKU_TRUSTED_INGRESS = False

    # Attempt administrative access from the supplied address.
    response = client.get(
        reverse("admin:login"),
        REMOTE_ADDR=client_ip,
    )

    # Verify access matches the configured network policy.
    assert response.status_code == expected_status

@pytest.mark.django_db
@pytest.mark.parametrize(
    "trusted_ingress,remote_ip,forwarded_ip,expected_status",
    [
        (False, "198.51.100.20", "192.0.2.10", 404),
        (False, "192.0.2.10", "198.51.100.20", 200),
        (True, "10.0.0.5", "192.0.2.10", 200),
        (True, "10.0.0.5", "198.51.100.20", 404),
        (True, "10.0.0.5", "192.0.2.10, 198.51.100.20", 404),
        (True, "10.0.0.5", "198.51.100.20, 192.0.2.10", 200),
        (True, "192.0.2.10", "", 404),
        (True, "192.0.2.10", "invalid", 404),
        (True, "10.0.0.5", "192.0.2.10, invalid", 404),
    ],
)
def test_admin_forwarded_ip_policy(
    client,
    settings,
    trusted_ingress,
    remote_ip,
    forwarded_ip,
    expected_status,
):
    """Prevent unauthorized access through spoofed forwarded headers."""

    # Configure a single approved administrative address.
    settings.ADMIN_ALLOWED_IPS = ["192.0.2.10"]
    settings.HEROKU_TRUSTED_INGRESS = trusted_ingress

    # Simulate direct and proxied administrative requests.
    response = client.get(
        reverse("admin:login"),
        REMOTE_ADDR=remote_ip,
        HTTP_X_FORWARDED_FOR=forwarded_ip,
    )

    # Verify that the configured ingress trust policy is enforced.
    assert response.status_code == expected_status

@pytest.mark.parametrize(
    "invalid_network",
    [
        "invalid",
        "999.999.999.999",
        "192.0.2.0/33",
        "2001:db8::/129",
        "192.0.2.10/24",
        "",
    ],
)
def test_invalid_admin_allowlist_is_rejected(
    settings,
    invalid_network,
):
    """Invalid network configuration must not silently permit access."""

    from accounts.admin_access import AdminAccessMiddleware

    # Configure an invalid administrative network.
    settings.ADMIN_ALLOWED_IPS = [invalid_network]

    # Verify middleware rejects the invalid configuration.
    with pytest.raises(ImproperlyConfigured):
        AdminAccessMiddleware(lambda request: None)

@pytest.mark.django_db
@pytest.mark.parametrize(
    "is_staff,is_active,expected_status",
    [
        (False, True, 302),
        (True, False, 302),
        (True, True, 200),
    ],
)
def test_admin_preserves_staff_permissions(
    client,
    settings,
    is_staff,
    is_active,
    expected_status,
):
    """IP authorization must not replace Django staff permissions."""

    # Authorize the client's network.
    settings.ADMIN_ALLOWED_IPS = ["192.0.2.10"]
    settings.HEROKU_TRUSTED_INGRESS = False

    # Create a user with the specified administrative permissions.
    user = get_user_model().objects.create_user(
        username="admin-permission-test",
        is_staff=is_staff,
        is_active=is_active,
    )

    # Establish a session to test administrative authorization.
    client.force_login(user)

    response = client.get(
        reverse("admin:index"),
        REMOTE_ADDR="192.0.2.10",
    )

    # Only active staff members should reach the dashboard.
    assert response.status_code == expected_status

    # Unauthorized users should be redirected to the login page.
    if expected_status == 302:
        assert response.url.startswith(reverse("admin:login"))


@pytest.mark.django_db
def test_admin_denies_superuser_from_unauthorized_ip(
    client,
    settings,
):
    """Even superusers must satisfy network access restrictions."""

    # Configure an approved administrative address.
    settings.ADMIN_ALLOWED_IPS = ["192.0.2.10"]
    settings.HEROKU_TRUSTED_INGRESS = False

    # Create and authenticate an active superuser.
    user = get_user_model().objects.create_user(
        username="restricted-superuser",
        is_staff=True,
        is_superuser=True,
        is_active=True,
    )

    client.force_login(user)

    # Attempt administrative access from an unauthorized network.
    response = client.get(
        reverse("admin:index"),
        REMOTE_ADDR="198.51.100.20",
    )

    assert response.status_code == 404

@pytest.mark.django_db
@pytest.mark.parametrize(
    "subpath",
    [
        "",
        "login/",
        "logout/",
        "password_change/",
        "auth/user/",
        "auth/user/add/",
        "auth/group/",
        "autocomplete/",
    ],
)
@pytest.mark.parametrize("method", ["get", "post"])
def test_admin_protects_all_subroutes(
    client,
    settings,
    subpath,
    method,
):
    """Every administrative subroute must enforce IP restrictions."""

    # Configure the approved network.
    settings.ADMIN_ALLOWED_IPS = ["192.0.2.10"]
    settings.HEROKU_TRUSTED_INGRESS = False

    # Construct a direct administrative URL.
    admin_url = reverse("admin:index") + subpath

    # Attempt the request from an unauthorized address.
    response = getattr(client, method)(
        admin_url,
        REMOTE_ADDR="198.51.100.20",
    )

    # Administrative requests must be blocked regardless of method.
    assert response.status_code == 404

@pytest.mark.django_db
def test_admin_allowlist_does_not_restrict_student_login(
    client,
    settings,
):
    """Administrative network restrictions must not affect students."""

    # Disable all administrative network access.
    settings.ADMIN_ALLOWED_IPS = []
    settings.HEROKU_TRUSTED_INGRESS = False

    # Access the regular student login page.
    response = client.get(
        "/accounts/login/",
        REMOTE_ADDR="198.51.100.20",
    )

    # Student authentication must remain accessible.
    assert response.status_code == 200


@pytest.mark.django_db
def test_admin_allowlist_does_not_restrict_health_check(
    client,
    settings,
):
    """Administrative restrictions must not affect deployment checks."""

    # Disable all administrative network access.
    settings.ADMIN_ALLOWED_IPS = []
    settings.HEROKU_TRUSTED_INGRESS = False

    # Access the application's health endpoint.
    response = client.get(
        "/health/",
        REMOTE_ADDR="198.51.100.20",
    )

    assert response.status_code == 200