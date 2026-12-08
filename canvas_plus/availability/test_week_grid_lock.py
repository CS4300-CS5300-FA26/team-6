"""Overlapping weekly grid saves: the later save wins whole (PostgreSQL only)."""
# Django supplies managers dynamically; pytest resolves application imports.
# pylint: disable=no-member,import-error

import threading
import time as clock
from datetime import date, time
from unittest.mock import patch

import pytest
from django.contrib.auth import get_user_model
from django.db import connection
from django.db.models import QuerySet
from django.test import TransactionTestCase

from .models import Availability
from .week_grid import save_week

TODAY = date(2020, 11, 18)  # Wednesday
THURSDAY = date(2020, 11, 19)


def wait_for_lock_waiter(timeout=5):
    """Block until another connection is waiting on a PostgreSQL lock."""
    deadline = clock.monotonic() + timeout
    with connection.cursor() as cursor:
        while clock.monotonic() < deadline:
            cursor.execute(
                "SELECT count(*) FROM pg_stat_activity"
                " WHERE datname = current_database() AND wait_event_type = 'Lock'"
            )
            if cursor.fetchone()[0]:
                return
            clock.sleep(0.02)
    raise AssertionError("The second save never waited on a lock.")


@pytest.mark.integration
@pytest.mark.skipif(connection.vendor != "postgresql",
                    reason="SQLite locks the whole file; CI runs this against PostgreSQL")
class WeekGridSaveLockTests(TransactionTestCase):
    """Real concurrent transactions, so each save thread uses its own connection."""

    def setUp(self):
        self.user = get_user_model().objects.create_user(username="grid-lock-student")
        Availability.objects.create(
            user=self.user, date=THURSDAY, start_time=time(8), end_time=time(9)
        )

    def test_postgres_lock_overlapping_saves_keep_only_the_later_submission(self):
        """Given one save paused mid-write, a second save waits and then replaces it whole."""
        first_deleted = threading.Event()
        release_first = threading.Event()
        errors = []
        real_bulk_create = QuerySet.bulk_create

        def pause_first_save(queryset, objs, *args, **kwargs):
            if threading.current_thread().name == "first":
                first_deleted.set()
                release_first.wait(timeout=5)
            return real_bulk_create(queryset, objs, *args, **kwargs)

        def save(blocks):
            try:
                save_week(self.user, TODAY, blocks)
            except Exception as error:  # pylint: disable=broad-exception-caught
                errors.append(error)
            finally:
                connection.close()

        with patch.object(QuerySet, "bulk_create", pause_first_save):
            first = threading.Thread(target=save, args=(["2020-11-19T10"],), name="first")
            second = threading.Thread(target=save, args=(["2020-11-19T14"],), name="second")
            first.start()
            self.assertTrue(first_deleted.wait(timeout=5))
            second.start()
            try:
                wait_for_lock_waiter()
            finally:
                release_first.set()
                first.join()
                second.join()

        self.assertEqual(errors, [])
        rows = Availability.objects.filter(user=self.user, date=THURSDAY)
        self.assertEqual(
            list(rows.order_by("start_time").values_list("start_time", "end_time")),
            [(time(14), time(15))],
        )
