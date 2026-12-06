"""Axes database handler for independent account and IP failure limits."""
from datetime import timedelta

from axes.backends import AxesStandaloneBackend
from axes.handlers.database import AxesDatabaseHandler
from axes.helpers import get_client_username
from axes.models import (
    AccessAttempt,
    AccessAttemptExpiration,
    AccessFailureLog,
    AccessLog,
)
from django.contrib.auth.backends import ModelBackend
from django.utils import timezone

ACCOUNT_FAILURE_LIMIT = 5
IP_FAILURE_LIMIT = 15
FAILURE_WINDOW = timedelta(seconds=60)
COOLOFF_DURATION = timedelta(minutes=15)
ACCOUNT_LOCK_AGENT = "canvas-plus-account-lock"
IP_LOCK_AGENT = "canvas-plus-ip-lock"
ACCOUNT_LOCK_IP = "0.0.0.0"


class LoginRateLimitBackend(AxesStandaloneBackend, ModelBackend):
    """Keep Django's request-less authenticate helper usable in tests."""

    def authenticate(self, request=None, username=None, password=None, **kwargs):
        if request is None:
            return ModelBackend().authenticate(
                request, username=username, password=password, **kwargs
            )
        return super().authenticate(
            request, username=username, password=password, **kwargs
        )


class LoginRateLimitHandler(AxesDatabaseHandler):
    """Apply rolling username and IP thresholds using Axes failure records."""

    def get_failure_counts(self, request, credentials=None):
        """Return recent failed-login counts for the submitted username and IP."""
        username = get_client_username(request, credentials)
        attempt_time = timezone.now()
        recent_failures = AccessFailureLog.objects.filter(
            attempt_time__gte=attempt_time - FAILURE_WINDOW,
        )
        account_failures = recent_failures.filter(username=username)
        last_success = (
            AccessLog.objects.filter(username=username)
            .order_by("-attempt_time")
            .values_list("attempt_time", flat=True)
            .first()
        )
        if last_success is not None:
            account_failures = account_failures.filter(attempt_time__gt=last_success)
        ip_failures = recent_failures.filter(
            ip_address=request.axes_ip_address
        ).count()
        return account_failures.count(), ip_failures

    def get_failures(self, request, credentials=None):
        """Return the greater independent counter for Axes diagnostics."""
        return max(self.get_failure_counts(request, credentials))

    def is_locked(self, request, credentials=None):
        """Block while either fixed cool-off is active or a threshold is reached."""
        now = timezone.now()
        self.clear_expired_history(now)
        username = get_client_username(request, credentials) or ""
        if self.has_active_lockout(username, request.axes_ip_address, now):
            return True

        account_failures, ip_failures = self.get_failure_counts(
            request, credentials
        )
        return (
            account_failures >= ACCOUNT_FAILURE_LIMIT
            or ip_failures >= IP_FAILURE_LIMIT
        )

    def user_login_failed(self, sender, credentials, request=None, **kwargs):
        """Record failures and start one fixed cool-off for each reached limit."""
        if request is None:
            super().user_login_failed(sender, credentials, request, **kwargs)
            return

        if self.is_locked(request, credentials):
            return
        super().user_login_failed(sender, credentials, request, **kwargs)

        self.clear_expired_history(timezone.now())
        username = get_client_username(request, credentials) or ""
        account_failures, ip_failures = self.get_failure_counts(
            request, credentials
        )
        lockout_until = timezone.now() + COOLOFF_DURATION
        if account_failures >= ACCOUNT_FAILURE_LIMIT:
            self.save_lockout(
                ACCOUNT_LOCK_AGENT,
                username,
                ACCOUNT_LOCK_IP,
                lockout_until,
            )
        if request.axes_ip_address and ip_failures >= IP_FAILURE_LIMIT:
            self.save_lockout(
                IP_LOCK_AGENT,
                "",
                request.axes_ip_address,
                lockout_until,
            )

    @staticmethod
    def has_active_lockout(username, ip_address, now):
        """Check dimension-specific Axes expiry markers."""
        active = AccessAttemptExpiration.objects.filter(
            expires_at__gt=now,
            access_attempt__user_agent=ACCOUNT_LOCK_AGENT,
            access_attempt__username=username,
        ).exists()
        if active or not ip_address:
            return active
        return AccessAttemptExpiration.objects.filter(
            expires_at__gt=now,
            access_attempt__user_agent=IP_LOCK_AGENT,
            access_attempt__ip_address=ip_address,
        ).exists()

    @staticmethod
    def save_lockout(user_agent, username, ip_address, expires_at):
        """Persist a lockout deadline in Axes' existing expiration table."""
        attempt, _ = AccessAttempt.objects.get_or_create(
            username=username,
            ip_address=ip_address,
            user_agent=user_agent,
            defaults={
                "http_accept": "<rate-limit>",
                "path_info": "<rate-limit>",
                "get_data": "",
                "post_data": "",
                "failures_since_start": 0,
            },
        )
        AccessAttemptExpiration.objects.update_or_create(
            access_attempt=attempt,
            defaults={"expires_at": expires_at},
        )

    @staticmethod
    def clear_expired_history(now):
        """Remove expired lockout markers and failures outside the observation window."""
        AccessAttempt.objects.filter(
            user_agent__in=(ACCOUNT_LOCK_AGENT, IP_LOCK_AGENT),
            expiration__expires_at__lte=now,
        ).delete()
        AccessFailureLog.objects.filter(
            attempt_time__lt=now - FAILURE_WINDOW
        ).delete()
