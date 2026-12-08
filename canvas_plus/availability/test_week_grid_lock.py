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
from django.test import Client, TransactionTestCase
from django.urls import reverse

from . import views
from .models import Availability
from .week_grid import save_week

TODAY = date(2020, 11, 18)  # Wednesday
THURSDAY = date(2020, 11, 19)
FRIDAY = date(2020, 11, 20)
PARALLEL_POSTS = 6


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

    def periods_on(self, day, user=None):
        """Return sorted (start_time, end_time) pairs for one user on one day."""
        rows = Availability.objects.filter(user=user or self.user, date=day)
        return list(rows.order_by("start_time").values_list("start_time", "end_time"))

    def run_overlapping_saves(self, first_blocks, second_blocks):
        """Pause the first save mid-write, confirm the second waits on a lock, then finish both."""
        first_paused = threading.Event()
        release_first = threading.Event()
        errors = []
        started = []
        real_bulk_create = QuerySet.bulk_create

        def pause_first_save(queryset, objs, *args, **kwargs):
            if queryset.model is Availability and threading.current_thread().name == "first":
                first_paused.set()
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
            first = threading.Thread(target=save, args=(first_blocks,), name="first")
            second = threading.Thread(target=save, args=(second_blocks,), name="second")
            try:
                first.start()
                started.append(first)
                self.assertTrue(first_paused.wait(timeout=5))
                second.start()
                started.append(second)
                wait_for_lock_waiter()
            finally:
                release_first.set()
                for thread in started:
                    thread.join()
        return errors

    def test_postgres_lock_overlapping_saves_keep_only_the_later_submission(self):
        """Given one save paused mid-write, a second save waits and then replaces it whole."""
        errors = self.run_overlapping_saves(["2020-11-19T10"], ["2020-11-19T14"])

        self.assertEqual(errors, [])
        self.assertEqual(self.periods_on(THURSDAY), [(time(14), time(15))])

    def test_postgres_lock_overlapping_saves_on_empty_day_keep_only_the_later_submission(self):
        """Given no availability rows yet, the user-row lock still serializes overlapping saves."""
        Availability.objects.filter(user=self.user).delete()

        errors = self.run_overlapping_saves(["2020-11-20T10"], ["2020-11-20T14"])

        self.assertEqual(errors, [])
        self.assertEqual(self.periods_on(FRIDAY), [(time(14), time(15))])

    def test_postgres_lock_different_students_do_not_block_each_other(self):
        """Given one student paused mid-save, another student saves without waiting."""
        other = get_user_model().objects.create_user(username="other-grid-lock-student")
        first_paused = threading.Event()
        release_first = threading.Event()
        errors = []
        started = []
        real_bulk_create = QuerySet.bulk_create

        def pause_first_save(queryset, objs, *args, **kwargs):
            if queryset.model is Availability and threading.current_thread().name == "first":
                first_paused.set()
                release_first.wait(timeout=5)
            return real_bulk_create(queryset, objs, *args, **kwargs)

        def save(user, blocks):
            try:
                save_week(user, TODAY, blocks)
            except Exception as error:  # pylint: disable=broad-exception-caught
                errors.append(error)
            finally:
                connection.close()

        with patch.object(QuerySet, "bulk_create", pause_first_save):
            first = threading.Thread(
                target=save, args=(self.user, ["2020-11-19T10"]), name="first"
            )
            other_thread = threading.Thread(
                target=save, args=(other, ["2020-11-19T14"]), name="other"
            )
            try:
                first.start()
                started.append(first)
                self.assertTrue(first_paused.wait(timeout=5))
                other_thread.start()
                started.append(other_thread)
                other_thread.join(timeout=3)
                self.assertFalse(
                    other_thread.is_alive(), "Another student's save waited on self.user's lock."
                )
            finally:
                release_first.set()
                for thread in started:
                    thread.join()

        self.assertEqual(errors, [])
        self.assertEqual(self.periods_on(THURSDAY), [(time(10), time(11))])
        self.assertEqual(self.periods_on(THURSDAY, user=other), [(time(14), time(15))])

    def test_postgres_lock_parallel_grid_posts_keep_one_whole_submission(self):
        """Parallel HTTP grid saves all redirect cleanly and leave one whole submission."""
        Availability.objects.create(
            user=self.user, date=THURSDAY, start_time=time(21), end_time=time(22)
        )
        hours = list(range(10, 10 + PARALLEL_POSTS))
        clients = []
        for _ in hours:
            client = Client()
            client.force_login(self.user)
            clients.append(client)

        ready = threading.Barrier(PARALLEL_POSTS, timeout=5)
        responses = []
        errors = []
        save_url = reverse("availability:save_week")
        list_url = reverse("availability:list")

        def synchronized_save(user, today, values):
            ready.wait()
            return save_week(user, today, values)

        def post_grid(client, hour):
            try:
                response = client.post(save_url, {"block": [f"2020-11-19T{hour:02d}"]})
                responses.append((response.status_code, response.url))
            except Exception as error:  # pylint: disable=broad-exception-caught
                errors.append(error)
                ready.abort()
            finally:
                connection.close()

        with (
            patch("django.utils.timezone.localdate", return_value=TODAY),
            patch.object(views, "save_week", side_effect=synchronized_save),
        ):
            threads = [
                threading.Thread(target=post_grid, args=(client, hour))
                for client, hour in zip(clients, hours)
            ]
            for thread in threads:
                thread.start()
            for thread in threads:
                thread.join()

        self.assertEqual(errors, [])
        self.assertEqual(responses, [(302, list_url)] * PARALLEL_POSTS)
        expected_outcomes = {
            ((time(hour), time(hour + 1)), (time(21), time(22))) for hour in hours
        }
        self.assertIn(tuple(self.periods_on(THURSDAY)), expected_outcomes)
