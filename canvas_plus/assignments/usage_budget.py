"""Per-user budgets for AI and Canvas calls (pentest finding I6).

Every call is recorded as a ProviderCall row and counted over a rolling window,
so one account cannot run up the OpenAI bill or hammer Canvas for everyone else.
"""

from datetime import timedelta

from django.contrib.auth import get_user_model
from django.db import DatabaseError, transaction
from django.utils import timezone

from .models import ProviderCall


AI = ProviderCall.AI
CANVAS = ProviderCall.CANVAS

# kind: (calls allowed, rolling window). The AI cap is daily, as the report asks.
BUDGETS = {
    AI: (50, timedelta(hours=24)),
    CANVAS: (200, timedelta(hours=1)),
}
_DESCRIPTIONS = {
    AI: "AI requests per 24 hours",
    CANVAS: "Canvas requests per hour",
}


class UsageBudgetUnavailable(Exception):
    """Raised when usage cannot be safely checked or recorded."""


def reserve_call(user, kind):
    """Atomically reserve one call from the user's budget for this kind.

    Returns False when the budget is used up. Database failures are converted
    to a fail-closed exception so callers never make an unbudgeted call.
    """
    limit, window = BUDGETS[kind]
    try:
        with transaction.atomic():
            # Serialize budget changes by locking the user row before cleanup and counting.
            get_user_model().objects.select_for_update().get(pk=user.pk)

            now = timezone.now()
            cutoff = now - window
            calls = ProviderCall.objects.filter(user=user, kind=kind)
            calls.filter(created_at__lt=cutoff).delete()

            if calls.filter(created_at__gte=cutoff).count() >= limit:
                return False

            ProviderCall.objects.create(user=user, kind=kind, created_at=now)
            return True
    except DatabaseError as exc:
        raise UsageBudgetUnavailable("Usage could not be verified.") from exc


def budget_status(user, kind):
    """Return (budget_reached, status_unavailable) without raising database errors."""
    limit, window = BUDGETS[kind]
    try:
        reached = ProviderCall.objects.filter(
            user=user,
            kind=kind,
            created_at__gte=timezone.now() - window,
        ).count() >= limit
        return reached, False
    except DatabaseError:
        return True, True


def budget_message(user, kind):
    """Explain a used-up budget: the limit and when the oldest call frees a slot."""
    limit, window = BUDGETS[kind]
    message = f"You have reached your limit of {limit} {_DESCRIPTIONS[kind]}."
    try:
        oldest = ProviderCall.objects.filter(
            user=user,
            kind=kind,
            created_at__gte=timezone.now() - window,
        ).order_by("created_at").values_list("created_at", flat=True).first()
    except DatabaseError:
        oldest = None
    if oldest is None:
        return f"{message} Please try again later."
    reset_at = timezone.localtime(oldest + window).strftime("%b %d, %I:%M %p")
    return f"{message} You can try again after {reset_at}."


def reserve_or_explain(user, kind):
    """Reserve one call; return None when reserved, else a message saying why not."""
    try:
        if reserve_call(user, kind):
            return None
    except UsageBudgetUnavailable:
        return "This feature is temporarily unavailable because usage could not be verified."
    return budget_message(user, kind)
