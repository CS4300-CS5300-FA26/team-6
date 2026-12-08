"""Unit tests for out_of_date.py: which study plans no longer fit, and discarding them.

The module's interface, which these tests define:
* out_of_date_reasons(user, now): {plan: ["reason", ...]} for the user's plans
  that are out of date; up-to-date plans are not in it.
* discard_out_of_date_plans(user, now, shown_plan_ids): deletes the plans among
  shown_plan_ids (as the form posts them, strings) that are the user's and still
  out of date, and returns how many plans it deleted. A plan that went out of
  date after the page loaded was never shown, so it is kept.

The rules these tests pin:
* Only sessions that start at or after now are checked. One that has ended, or
  is in progress at now, is ignored: changing the plan cannot help it.
* A session is outside my availability unless one period, or touching periods
  merged together, covers all of it.
* A session that ends after its assignment is due is out of date; ending exactly
  at the due time is fine. A late session is exempt from this check only: it
  is still checked against availability. No due date means no due-date check.
* Reasons are worded as plan_out_of_date.feature words them. A session's
  problems are listed availability first, and sessions in start order.

Now is noon on Wednesday, November 18, 2020 in the project's time zone, the same
as plan_out_of_date.feature.
"""
# Test names say what each test checks, so they carry no docstrings.
# pylint: disable=missing-function-docstring,no-member
# study_plan has no __init__.py, so pylint cannot resolve these app imports.
# pylint: disable=import-error

from datetime import date, datetime, time, timedelta
from itertools import count

import pytest
from django.contrib.auth import get_user_model
from django.test import TestCase
from django.utils import timezone

from assignments.models import Assignment
from availability.models import Availability

from study_plan.models import StudyPlan, StudySession
from study_plan.out_of_date import discard_out_of_date_plans, out_of_date_reasons

pytestmark = pytest.mark.unit

MONDAY = date(2020, 11, 16)
WEDNESDAY = date(2020, 11, 18)
THURSDAY = date(2020, 11, 19)
FRIDAY = date(2020, 11, 20)
SATURDAY = date(2020, 11, 21)
CANVAS_IDS = count(1)


def at(day, hour, minute=0):
    """An aware datetime in the project's time zone."""
    return timezone.make_aware(datetime.combine(day, time(hour, minute)))


NOW = at(WEDNESDAY, 12)
DUE_SATURDAY = at(SATURDAY, 23, 59)


def outside(title, day_and_time):
    return f'my "{title}" session on {day_and_time} is outside my availability'


def ends_after_due(title, session_time, due_time):
    return f'my "{title}" session on {session_time} ends after its due date, {due_time}'


class OutOfDateCase(TestCase):
    """A student and another student, with no plans or availability to begin with."""

    def setUp(self):
        users = get_user_model().objects
        self.me = users.create_user(username="out_of_date_student")
        self.them = users.create_user(username="out_of_date_other")

    # Helpers

    def available(self, day, start, end, user=None):
        """Availability from start to end, given as (hour, minute) or an hour."""
        start, end = (t if isinstance(t, tuple) else (t, 0) for t in (start, end))
        Availability.objects.create(
            user=user or self.me, date=day, start_time=time(*start), end_time=time(*end)
        )

    def assignment(self, title="HW3", due=DUE_SATURDAY, user=None):
        return Assignment.objects.create(
            user=user or self.me,
            title=title,
            course="CS4300",
            canvas_course_id=1,
            canvas_assignment_id=next(CANVAS_IDS),
            due_date=due,
        )

    def plan(self, *sessions, user=None):
        """A plan with (assignment, start, end) or (assignment, start, end, late) sessions."""
        plan = StudyPlan.objects.create(user=user or self.me)
        for assignment, start, end, *late in sessions:
            StudySession.objects.create(
                plan=plan, assignment=assignment, start=start, end=end, late=bool(late and late[0])
            )
        return plan

    def reasons(self, user=None):
        return out_of_date_reasons(user or self.me, NOW)


class AvailabilityTests(OutOfDateCase):
    """A session must be inside my availability."""


    def test_a_session_inside_my_availability_is_up_to_date(self):
        self.available(THURSDAY, 10, 12)
        self.plan((self.assignment(), at(THURSDAY, 10), at(THURSDAY, 11)))

        self.assertEqual(self.reasons(), {})

    def test_a_session_partly_outside_my_availability_is_out_of_date(self):
        self.available(THURSDAY, 10, 11)
        plan = self.plan((self.assignment(), at(THURSDAY, 10, 30), at(THURSDAY, 11, 30)))

        self.assertEqual(self.reasons(), {plan: [outside("HW3", "Thursday at 10:30 AM")]})

    def test_a_session_with_no_availability_at_all_is_out_of_date(self):
        plan = self.plan((self.assignment(), at(THURSDAY, 10), at(THURSDAY, 11)))

        self.assertEqual(self.reasons(), {plan: [outside("HW3", "Thursday at 10:00 AM")]})

    def test_a_session_across_two_touching_periods_is_up_to_date(self):
        self.available(THURSDAY, 10, 11)
        self.available(THURSDAY, 11, 12)
        self.plan((self.assignment(), at(THURSDAY, 10, 30), at(THURSDAY, 11, 30)))

        self.assertEqual(self.reasons(), {})

    def test_a_session_across_a_gap_between_periods_is_out_of_date(self):
        self.available(THURSDAY, 10, 11)
        self.available(THURSDAY, (11, 15), 12)
        plan = self.plan((self.assignment(), at(THURSDAY, 10, 30), at(THURSDAY, 11, 30)))

        self.assertEqual(self.reasons(), {plan: [outside("HW3", "Thursday at 10:30 AM")]})


class DueDateTests(OutOfDateCase):
    """A session must end by its assignment's due date, unless it is late on purpose."""


    def test_a_session_ending_after_the_due_date_is_out_of_date(self):
        self.available(FRIDAY, 14, 16)
        hw3 = self.assignment(due=at(FRIDAY, 9))
        plan = self.plan((hw3, at(FRIDAY, 14), at(FRIDAY, 15)))

        self.assertEqual(
            self.reasons(),
            {plan: [ends_after_due("HW3", "Friday at 2:00 PM", "Friday at 9:00 AM")]},
        )

    def test_a_session_the_due_date_falls_inside_says_it_ends_after_the_due_date(self):
        # Due mid-session: the assignment is not due before the session starts.
        self.available(FRIDAY, 14, 16)
        hw3 = self.assignment(due=at(FRIDAY, 14, 30))
        plan = self.plan((hw3, at(FRIDAY, 14), at(FRIDAY, 15)))

        self.assertEqual(
            self.reasons(),
            {plan: [ends_after_due("HW3", "Friday at 2:00 PM", "Friday at 2:30 PM")]},
        )

    def test_a_session_ending_exactly_at_the_due_date_is_up_to_date(self):
        self.available(FRIDAY, 14, 16)
        hw3 = self.assignment(due=at(FRIDAY, 15))
        self.plan((hw3, at(FRIDAY, 14), at(FRIDAY, 15)))

        self.assertEqual(self.reasons(), {})

    def test_a_late_session_is_never_flagged_for_its_due_date(self):
        self.available(FRIDAY, 14, 16)
        hw3 = self.assignment(due=at(THURSDAY, 23, 59))
        self.plan((hw3, at(FRIDAY, 14), at(FRIDAY, 15), True))

        self.assertEqual(self.reasons(), {})

    def test_a_late_session_is_still_checked_against_my_availability(self):
        hw3 = self.assignment(due=at(THURSDAY, 23, 59))
        plan = self.plan((hw3, at(FRIDAY, 14), at(FRIDAY, 15), True))

        self.assertEqual(self.reasons(), {plan: [outside("HW3", "Friday at 2:00 PM")]})

    def test_an_assignment_with_no_due_date_is_never_flagged_for_its_due_date(self):
        self.available(FRIDAY, 14, 16)
        self.plan((self.assignment(due=None), at(FRIDAY, 14), at(FRIDAY, 15)))

        self.assertEqual(self.reasons(), {})


class PastAndPresentTests(OutOfDateCase):
    """Only sessions that have not started are checked."""


    def test_a_session_that_has_ended_is_ignored(self):
        hw3 = self.assignment(due=at(MONDAY, 9))
        self.plan((hw3, at(MONDAY, 10), at(MONDAY, 11)))

        self.assertEqual(self.reasons(), {})

    def test_a_session_in_progress_at_now_is_ignored(self):
        hw3 = self.assignment(due=at(WEDNESDAY, 9))
        self.plan((hw3, at(WEDNESDAY, 11, 30), at(WEDNESDAY, 12, 30)))

        self.assertEqual(self.reasons(), {})

    def test_a_session_starting_exactly_at_now_is_checked(self):
        plan = self.plan((self.assignment(), at(WEDNESDAY, 12), at(WEDNESDAY, 13)))

        self.assertEqual(self.reasons(), {plan: [outside("HW3", "Wednesday at 12:00 PM")]})


class ReasonTests(OutOfDateCase):
    """Every problem gets a reason, in a fixed order."""


    def test_a_session_with_both_problems_gives_both_reasons_availability_first(self):
        hw3 = self.assignment(due=at(FRIDAY, 9))
        plan = self.plan((hw3, at(FRIDAY, 14), at(FRIDAY, 15)))

        self.assertEqual(
            self.reasons(),
            {plan: [
                outside("HW3", "Friday at 2:00 PM"),
                ends_after_due("HW3", "Friday at 2:00 PM", "Friday at 9:00 AM"),
            ]},
        )

    def test_reasons_for_several_sessions_come_in_start_order(self):
        lab = self.assignment("Lab 4")
        hw3 = self.assignment("HW3")
        plan = self.plan(
            (lab, at(FRIDAY, 9), at(FRIDAY, 10)),
            (hw3, at(THURSDAY, 14), at(THURSDAY, 15)),
        )

        self.assertEqual(
            self.reasons(),
            {plan: [outside("HW3", "Thursday at 2:00 PM"), outside("Lab 4", "Friday at 9:00 AM")]},
        )

    def test_a_plan_with_one_good_and_one_bad_session_gives_only_the_bad_ones_reason(self):
        self.available(THURSDAY, 10, 12)
        plan = self.plan(
            (self.assignment("Lab 4"), at(THURSDAY, 10), at(THURSDAY, 11)),
            (self.assignment("HW3"), at(FRIDAY, 14), at(FRIDAY, 15)),
        )

        self.assertEqual(self.reasons(), {plan: [outside("HW3", "Friday at 2:00 PM")]})

    def test_only_the_plans_that_are_out_of_date_are_reported(self):
        self.available(THURSDAY, 11, 12)
        bad = self.plan((self.assignment("HW3"), at(THURSDAY, 10), at(THURSDAY, 11)))
        self.plan((self.assignment("Lab 4"), at(THURSDAY, 11), at(THURSDAY, 12)))

        self.assertEqual(self.reasons(), {bad: [outside("HW3", "Thursday at 10:00 AM")]})


class ScopingTests(OutOfDateCase):
    """Another student's plans and availability never affect mine."""


    def test_another_students_out_of_date_plan_is_not_reported_to_me(self):
        thesis = self.assignment("Their Thesis", user=self.them)
        theirs = self.plan((thesis, at(THURSDAY, 10), at(THURSDAY, 11)), user=self.them)

        self.assertEqual(self.reasons(), {})
        self.assertEqual(
            self.reasons(self.them),
            {theirs: [outside("Their Thesis", "Thursday at 10:00 AM")]},
        )

    def test_another_students_availability_does_not_cover_my_session(self):
        self.available(THURSDAY, 10, 12, user=self.them)
        plan = self.plan((self.assignment(), at(THURSDAY, 10), at(THURSDAY, 11)))

        self.assertEqual(self.reasons(), {plan: [outside("HW3", "Thursday at 10:00 AM")]})


class QueryTests(OutOfDateCase):
    """The check does not make a query per session."""


    def test_sessions_and_their_assignments_load_in_one_query(self):
        # One query for sessions with their plans and assignments, one for availability,
        # however many sessions there are.
        hw3 = self.assignment()
        self.plan(*[
            (hw3, at(THURSDAY, 8) + timedelta(minutes=30 * i),
             at(THURSDAY, 8) + timedelta(minutes=30 * (i + 1)))
            for i in range(20)
        ])

        with self.assertNumQueries(2):
            reasons = self.reasons()

        self.assertEqual(len(next(iter(reasons.values()))), 20)


def shown(*plans):
    """Plan IDs as the warning's form posts them: strings."""
    return [str(plan.pk) for plan in plans]


class DiscardTests(OutOfDateCase):
    """Discarding deletes the plans I was shown that are still out of date, and no others."""

    def mine(self):
        return list(StudyPlan.objects.filter(user=self.me).order_by("pk"))

    def test_discarding_deletes_only_the_out_of_date_plans(self):
        self.available(THURSDAY, 11, 12)
        stale = self.plan((self.assignment("HW3"), at(THURSDAY, 10), at(THURSDAY, 11)))
        kept = self.plan((self.assignment("Lab 4"), at(THURSDAY, 11), at(THURSDAY, 12)))

        discard_out_of_date_plans(self.me, NOW, shown(stale, kept))

        self.assertEqual(self.mine(), [kept])

    def test_discarding_returns_how_many_plans_it_deleted(self):
        # Each plan has two sessions, so a count of every deleted row would say 6.
        hw3 = self.assignment()
        plans = [
            self.plan((hw3, at(day, 10), at(day, 11)), (hw3, at(day, 13), at(day, 14)))
            for day in (THURSDAY, FRIDAY)
        ]

        self.assertEqual(discard_out_of_date_plans(self.me, NOW, shown(*plans)), 2)
        self.assertEqual(self.mine(), [])

    def test_discarding_with_nothing_out_of_date_deletes_nothing(self):
        self.available(THURSDAY, 10, 12)
        plan = self.plan((self.assignment(), at(THURSDAY, 10), at(THURSDAY, 11)))

        self.assertEqual(discard_out_of_date_plans(self.me, NOW, shown(plan)), 0)
        self.assertEqual(self.mine(), [plan])

    def test_discarding_never_deletes_another_students_out_of_date_plan(self):
        thesis = self.assignment("Their Thesis", user=self.them)
        theirs = self.plan((thesis, at(THURSDAY, 10), at(THURSDAY, 11)), user=self.them)
        mine = self.plan((self.assignment(), at(THURSDAY, 10), at(THURSDAY, 11)))

        self.assertEqual(discard_out_of_date_plans(self.me, NOW, shown(mine, theirs)), 1)
        self.assertEqual(list(StudyPlan.objects.filter(user=self.them)), [theirs])

    def test_a_plan_that_went_out_of_date_after_the_page_loaded_is_kept(self):
        # I saw HW3's plan in the warning; Lab 4's went out of date in another tab later.
        seen = self.plan((self.assignment("HW3"), at(THURSDAY, 10), at(THURSDAY, 11)))
        unseen = self.plan((self.assignment("Lab 4"), at(FRIDAY, 10), at(FRIDAY, 11)))

        self.assertEqual(discard_out_of_date_plans(self.me, NOW, shown(seen)), 1)
        self.assertEqual(self.mine(), [unseen])

    def test_a_shown_plan_that_is_no_longer_out_of_date_is_kept(self):
        plan = self.plan((self.assignment(), at(THURSDAY, 10), at(THURSDAY, 11)))
        self.available(THURSDAY, 10, 11)  # fixed in another tab after the page loaded

        self.assertEqual(discard_out_of_date_plans(self.me, NOW, shown(plan)), 0)
        self.assertEqual(self.mine(), [plan])

    def test_no_shown_plans_deletes_nothing(self):
        plan = self.plan((self.assignment(), at(THURSDAY, 10), at(THURSDAY, 11)))

        self.assertEqual(discard_out_of_date_plans(self.me, NOW, []), 0)
        self.assertEqual(self.mine(), [plan])

    def test_junk_plan_ids_delete_nothing_and_do_not_fail(self):
        plan = self.plan((self.assignment(), at(THURSDAY, 10), at(THURSDAY, 11)))

        self.assertEqual(discard_out_of_date_plans(self.me, NOW, ["abc", "", "1.0", " "]), 0)
        self.assertEqual(self.mine(), [plan])
