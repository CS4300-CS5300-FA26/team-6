"""Quota enforcement for automatic assignment effort estimation."""

from datetime import timedelta

from django.contrib.auth import get_user_model
from django.db import DatabaseError, transaction
from django.utils import timezone

from .models import EffortEstimateAICall


AI_CALL_LIMIT = 20
ROLLING_WINDOW_MINUTES = 60
ROLLING_WINDOW = timedelta(minutes=ROLLING_WINDOW_MINUTES)


class EffortEstimationQuotaExceeded(Exception):
    """Raised when a user has exhausted the automatic-estimation quota."""


class EffortEstimationQuotaUnavailable(Exception):
    """Raised when quota usage cannot be safely persisted."""


def reserve_ai_call(user):
    """Atomically reserve one automatic-estimation call for a user.

    Returns False when the user is over quota. Database failures are converted
    to a fail-closed exception so callers never run inference unsafely.
    """
    try:
        with transaction.atomic():
            cutoff = timezone.now() - ROLLING_WINDOW

            EffortEstimateAICall.objects.filter(
                user=user,
                created_at__lt=cutoff,
            ).delete()

            # Serialize quota changes by locking the user row.
            user_model = get_user_model()
            user_model.objects.select_for_update().get(pk=user.pk)

            active_calls = EffortEstimateAICall.objects.filter(
                user=user,
                created_at__gte=cutoff,
            ).count()

            if active_calls >= AI_CALL_LIMIT:
                return False

            EffortEstimateAICall.objects.create(user=user)
            return True
    except DatabaseError as exc:
        raise EffortEstimationQuotaUnavailable(
            "Automatic-estimation quota could not be verified."
        ) from exc


def try_reserve_ai_call(user):
    """Compatibility-friendly quota reservation helper."""
    return reserve_ai_call(user)


def ai_call_quota_status(user):
    """Return (quota_reached, quota_status_unavailable) without raising database errors."""
    try:
        cutoff = timezone.now() - ROLLING_WINDOW
        EffortEstimateAICall.objects.filter(
            user=user,
            created_at__lt=cutoff,
        ).delete()
        reached = EffortEstimateAICall.objects.filter(
            user=user,
            created_at__gte=cutoff,
        ).count() >= AI_CALL_LIMIT
        return reached, False
    except DatabaseError:
        return True, True


def ai_call_quota_reached(user):
    """Compatibility helper: return whether usage is at the limit."""
    reached, _unavailable = ai_call_quota_status(user)
    return reached
