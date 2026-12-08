"""Acceptance test steps for administrative network restrictions."""

from behave import given, when, then
from django.test import Client, override_settings
from django.urls import reverse


@given('the administrative allowlist contains "{address}"')
def step_admin_allowlist_contains(context, address):
    """Configure an authorized administrative address."""

    context.admin_allowlist = [address]


@given("the administrative allowlist is empty")
def step_admin_allowlist_empty(context):
    """Disable administrative network access."""

    context.admin_allowlist = []


def request_admin_page(context, path, address, forwarded=None):
    """Perform a request under the configured administrative policy."""

    # Construct the simulated client address.
    headers = {"REMOTE_ADDR": address}

    # Include a forwarded address when testing spoofing protection.
    if forwarded is not None:
        headers["HTTP_X_FORWARDED_FOR"] = forwarded

    # Isolate configuration changes to the current request.
    with override_settings(
        ADMIN_ALLOWED_IPS=context.admin_allowlist,
        HEROKU_TRUSTED_INGRESS=False,
    ):
        # Create a fresh client so middleware uses these settings.
        context.admin_response = Client().get(path, **headers)


@when('a client from "{address}" requests the admin dashboard')
def step_request_admin_dashboard(context, address):
    """Request the administrative dashboard."""

    request_admin_page(
        context,
        reverse("admin:index"),
        address,
    )


@when('a client from "{address}" requests the admin login')
def step_request_admin_login(context, address):
    """Request the administrative login."""

    request_admin_page(
        context,
        reverse("admin:login"),
        address,
    )


@when('a client from "{address}" requests the student login')
def step_request_student_login(context, address):
    """Verify normal student login remains accessible."""

    request_admin_page(
        context,
        "/accounts/login/",
        address,
    )


@when(
    'a client from "{address}" requests the admin login '
    'claiming "{forwarded}"'
)
def step_request_spoofed_admin_login(
    context,
    address,
    forwarded,
):
    """Attempt to bypass restrictions using a forwarded header."""

    request_admin_page(
        context,
        reverse("admin:login"),
        address,
        forwarded=forwarded,
    )


@then("the administrative response status is {status:d}")
def step_verify_admin_response(context, status):
    """Verify the expected HTTP response status."""

    assert context.admin_response.status_code == status, (
        f"Expected {status}, received "
        f"{context.admin_response.status_code}"
    )