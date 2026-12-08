"""Per-IP throttling and verification challenge for account registration."""
from datetime import timedelta
import secrets

from django.conf import settings
from django.db import transaction
from django.utils import timezone

from .login_client_ip import get_client_ip
from .models import RegistrationAttempt

REGISTRATION_THROTTLE_MESSAGE = (
    "Too many registration attempts. Try again later."
)
CHALLENGE_ERROR_MESSAGE = "Incorrect answer. Please solve the new verification question."
CHALLENGE_SESSION_KEY = "registration_challenge_answer"


def _client_ip(request):
    return get_client_ip(request) or "unknown"


def _window_cutoff(now):
    return now - timedelta(seconds=settings.REGISTRATION_ATTEMPT_WINDOW_SECONDS)


def registration_attempt_count(request):
    """Return the client IP's recorded registration POST count inside the rolling window."""
    cutoff = _window_cutoff(timezone.now())
    return RegistrationAttempt.objects.filter(
        ip_address=_client_ip(request),
        attempted_at__gte=cutoff,
    ).count()


def is_registration_throttled(request):
    """Record a registration attempt for the client IP and return True past the limit."""
    client_ip = _client_ip(request)
    now = timezone.now()
    cutoff = _window_cutoff(now)

    with transaction.atomic():
        RegistrationAttempt.objects.filter(attempted_at__lt=cutoff).delete()
        RegistrationAttempt.objects.create(ip_address=client_ip, attempted_at=now)
        count = RegistrationAttempt.objects.filter(
            ip_address=client_ip,
            attempted_at__gte=cutoff,
        ).count()

    return count > settings.REGISTRATION_ATTEMPT_LIMIT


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
