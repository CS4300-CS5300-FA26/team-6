"""Axes database handler for independent account and IP failure limits."""
from datetime import timedelta

from axes.handlers.database import AxesDatabaseHandler
from axes.helpers import get_client_username
from axes.models import AccessFailureLog
from django.utils import timezone

ACCOUNT_FAILURE_LIMIT = 5
IP_FAILURE_LIMIT = 15
FAILURE_WINDOW = timedelta(seconds=60)


class LoginRateLimitHandler(AxesDatabaseHandler):
    """Apply rolling username and IP thresholds using Axes failure records."""

    def get_failure_counts(self, request, credentials=None):
        """Return recent failed-login counts for the submitted username and IP."""
        username = get_client_username(request, credentials)
        attempt_time = getattr(request, "axes_attempt_time", None)
        if attempt_time is None:
            attempt_time = timezone.now()
        recent_failures = AccessFailureLog.objects.filter(
            attempt_time__gte=attempt_time - FAILURE_WINDOW,
        )
        account_failures = recent_failures.filter(username=username).count()
        ip_failures = recent_failures.filter(
            ip_address=request.axes_ip_address
        ).count()
        return account_failures, ip_failures

    def get_failures(self, request, credentials=None):
        """Return the greater independent counter for Axes diagnostics."""
        return max(self.get_failure_counts(request, credentials))

    def is_locked(self, request, credentials=None):
        """Block when either independent rolling-window threshold is reached."""
        account_failures, ip_failures = self.get_failure_counts(
            request, credentials
        )
        return (
            account_failures >= ACCOUNT_FAILURE_LIMIT
            or ip_failures >= IP_FAILURE_LIMIT
        )