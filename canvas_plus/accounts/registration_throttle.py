"""Per-IP throttling and verification challenge for account registration."""
import secrets

from django.conf import settings
from django.core.cache import cache

from .login_client_ip import get_client_ip

REGISTRATION_THROTTLE_MESSAGE = (
    "Too many registration attempts. Try again later."
)
CHALLENGE_ERROR_MESSAGE = "Incorrect answer. Please solve the new verification question."
CHALLENGE_SESSION_KEY = "registration_challenge_answer"
CACHE_KEY_PREFIX = "registration-attempts"


def _cache_key(request):
    client_ip = get_client_ip(request) or "unknown"
    return f"{CACHE_KEY_PREFIX}:{client_ip}"


def registration_attempt_count(request):
    """Return the client IP's recorded registration POST count without incrementing it."""
    return int(cache.get(_cache_key(request), 0) or 0)


def is_registration_throttled(request):
    """Record a registration attempt for the client IP and return True past the limit."""
    # ponytail: Django's default LocMemCache is per-process, so counters are not
    # shared across multiple web workers until a shared cache backend is configured.
    key = _cache_key(request)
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


def issue_registration_challenge(request):
    """Store a fresh arithmetic challenge answer in the session and return its prompt."""
    left = secrets.randbelow(9) + 1
    right = secrets.randbelow(9) + 1
    request.session[CHALLENGE_SESSION_KEY] = str(left + right)
    return f"What is {left} + {right}?"


def verify_registration_challenge(request):
    """Validate and consume the stored challenge answer for this registration POST."""
    expected = request.session.pop(CHALLENGE_SESSION_KEY, None)
    submitted = request.POST.get("challenge_answer", "").strip()
    return expected is not None and secrets.compare_digest(submitted, str(expected))
