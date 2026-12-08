"""Restrict Django admin access to authorized client networks."""

from ipaddress import ip_address, ip_network

from django.conf import settings
from django.core.exceptions import ImproperlyConfigured
from django.http import HttpResponseNotFound
import re

from .login_client_ip import get_client_ip

# Reserve existing application routes to prevent routing conflicts.
RESERVED_ADMIN_PATHS = {
    "accounts",
    "assignments",
    "courses",
    "availability",
    "calendar-feed",
    "health",
    "static",
    "media",
}


def validate_admin_url_path():
    """Reject malformed or conflicting administrative URL paths."""

    # Retrieve the configured administrative route.
    admin_path = settings.ADMIN_URL_PATH

    # Require a single URL segment followed by a trailing slash.
    if not re.fullmatch(r"[A-Za-z0-9_-]+/", admin_path):
        raise ImproperlyConfigured(
            "ADMIN_URL_PATH must be a single URL segment "
            "followed by a trailing slash."
        )

    # Prevent the administrative route from conflicting with
    # existing application routes or static resources.
    if admin_path.rstrip("/").lower() in RESERVED_ADMIN_PATHS:
        raise ImproperlyConfigured(
            "ADMIN_URL_PATH conflicts with an existing application route."
        )

    return admin_path

def get_admin_client_ip(request):
    """Resolve the client address using a strict ingress policy."""

    # Behind trusted Heroku ingress, require the final forwarded
    # address to be present and valid.
    if settings.HEROKU_TRUSTED_INGRESS:
        forwarded = request.META.get("HTTP_X_FORWARDED_FOR", "")
        candidate = forwarded.split(",")[-1].strip()
    else:
        # Outside trusted ingress, ignore forwarded headers.
        candidate = get_client_ip(request)

    # Deny access when a valid client address cannot be determined.
    try:
        return ip_address(candidate)
    except (ValueError, TypeError):
        return None


def get_allowed_networks():
    """Validate and convert configured addresses into IP networks."""

    try:
        return tuple(
            ip_network(entry.strip(), strict=True)
            for entry in settings.ADMIN_ALLOWED_IPS
        )
    except ValueError as error:
        raise ImproperlyConfigured(
            "ADMIN_ALLOWED_IPS contains an invalid IP address or network."
        ) from error


class AdminAccessMiddleware:
    """Restrict administrative routes to approved client networks."""

    def __init__(self, get_response):
        """Initialize and validate the administrative access policy."""

        self.get_response = get_response

        # Validate and store the administrative route.
        self.admin_path = f"/{validate_admin_url_path().rstrip('/')}"

        # Validate the configured allowlist when middleware loads.
        self.allowed_networks = get_allowed_networks()

    def __call__(self, request):
        """Enforce IP restrictions for every administrative request."""

        # Protect the administrative route and all its subroutes.
        if (
            request.path_info == self.admin_path
            or request.path_info.startswith(f"{self.admin_path}/")
        ):
            client_ip = get_admin_client_ip(request)

            # Deny access when the client address is invalid
            # or does not belong to an authorized network.
            if client_ip is None or not any(
                client_ip in network
                for network in self.allowed_networks
            ):
                return HttpResponseNotFound("Not Found")


        # Preserve Django authentication and permission checks.
        return self.get_response(request)