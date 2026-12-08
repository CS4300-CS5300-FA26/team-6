"""Simultaneous calendar URL rotations leave one working URL and no errors (PostgreSQL only)."""
# Django supplies managers dynamically; pytest resolves application imports.
# pylint: disable=no-member,import-error

import threading

import pytest
from django.contrib.auth import get_user_model
from django.db import connection
from django.test import Client, TransactionTestCase

from .models import CalendarSubscription
from .services import get_subscription_by_token, issue_subscription
from .test_subscriptions import SETTINGS_URL, copyable_feed_url, feed_token

PARALLEL_REQUESTS = 6


@pytest.mark.integration
@pytest.mark.skipif(connection.vendor != "postgresql",
                    reason="SQLite locks the whole file; CI runs this against PostgreSQL")
class ConcurrentRotationTests(TransactionTestCase):
    """Real concurrent transactions, so each request thread uses its own connection."""

    def setUp(self):
        self.user = get_user_model().objects.create_user(username="rotation-student")

    def rotate_at_once(self):
        """POST the rotate action from several clients together; return statuses and tokens."""
        start = threading.Barrier(PARALLEL_REQUESTS, timeout=5)
        results = []

        def rotate():
            client = Client()
            client.force_login(self.user)
            try:
                start.wait()
                response = client.post(SETTINGS_URL, {"action": "calendar"})
                token = None
                if response.status_code == 200:
                    token = feed_token(copyable_feed_url(response))
                results.append((response.status_code, token))
            finally:
                connection.close()

        threads = [threading.Thread(target=rotate) for _ in range(PARALLEL_REQUESTS)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        return results

    def assert_one_working_url(self, results):
        """Every request succeeded, one subscription row remains, and only one URL works."""
        self.assertEqual([status for status, _ in results], [200] * PARALLEL_REQUESTS)
        self.assertEqual(CalendarSubscription.objects.filter(user=self.user).count(), 1)
        working = [token for _, token in results if get_subscription_by_token(token)]
        self.assertEqual(len(working), 1)

    def test_postgres_lock_simultaneous_first_subscriptions_leave_one_working_url(self):
        """Given no subscription yet, parallel creates race on the unique user row."""
        self.assert_one_working_url(self.rotate_at_once())

    def test_postgres_lock_simultaneous_rotations_leave_one_working_url(self):
        """Given an existing subscription, rotations revoke the old URL and all but one new one."""
        old_token = issue_subscription(self.user)

        self.assert_one_working_url(self.rotate_at_once())
        self.assertIsNone(get_subscription_by_token(old_token))
