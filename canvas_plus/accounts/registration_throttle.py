"""Per-IP throttling for account registration POST requests."""
from django.conf import settings
from django.core.cache import cache

from .login_client_ip import get_client_ip

REGISTRATION_THROTTLE_MESSAGE = (
    "Too many registration attempts. Try again later."
)
CACHE_KEY_PREFIX = "registration-attempts"


def is_registration_throttled(request):
    """Record a registration attempt for the client IP and return True past the limit."""
    # ponytail: Django's default LocMemCache is per-process, so counters are not
    # shared across multiple web workers until a shared cache backend is configured.
    client_ip = get_client_ip(request) or "unknown"
    key = f"{CACHE_KEY_PREFIX}:{client_ip}"
    window = settings.REGISTRATION_ATTEMPT_WINDOW_SECONDS
    limit = settings.REGISTRATION_ATTEMPT_LIMIT

    if cache.add(key, 1, timeout=window):
        count = 1
    else:
        try:
            count = cache.incr(key)
        except ValueError:
            cache.add(key, 1, timeout=window)
            count = 1

    return count > limit
