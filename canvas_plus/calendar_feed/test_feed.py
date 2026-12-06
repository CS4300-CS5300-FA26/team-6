"""Tests for the public calendar feed endpoint."""

import hashlib
from datetime import timedelta
from unittest.mock import patch

import pytest
from django.db import OperationalError
from django.urls import reverse
from django.utils import timezone
from icalendar import Calendar

from assignments.models import Assignment
from calendar_feed.models import CalendarSubscription
from study_plan.models import StudyPlan, StudySession


pytestmark = pytest.mark.django_db


def create_subscription(user, token):
    """Create a local bearer credential fixture without storing its plaintext."""
    CalendarSubscription.objects.create(
        user=user,
        token_digest=hashlib.sha256(token.encode()).hexdigest(),
    )


def request_calendar(client, token):
    """Request a feed as an unauthenticated calendar client."""
    return client.get(reverse("calendar_feed", args=[token]))


def parsed_events(response):
    """Parse the returned iCalendar document and collect its events."""
    calendar = Calendar.from_ical(response.content)
    return [component for component in calendar.walk() if component.name == "VEVENT"]


def request_events(client, token):
    """Fetch and parse the feed, requiring a successful endpoint response."""
    response = request_calendar(client, token)
    assert response.status_code == 200
    return parsed_events(response)


def assert_source_updates_refreshed(client, token, assignment, session_assignment, session):
    """Verify source edits appear in the next feed under the same event UIDs."""
    initial_events = request_events(client, token)
    initial_assignment = next(
        event for event in initial_events if "Original deadline" in str(event["SUMMARY"])
    )
    initial_session = next(
        event
        for event in initial_events
        if "Original session assignment" in str(event["SUMMARY"])
    )
    assignment_uid = str(initial_assignment["UID"])
    session_uid = str(initial_session["UID"])

    assignment.title = "Updated deadline"
    assignment.course = "Updated assignment course"
    assignment.due_date += timedelta(days=1)
    assignment.save(update_fields=["title", "course", "due_date"])
    session_assignment.title = "Updated session assignment"
    session_assignment.course = "Updated session course"
    session_assignment.save(update_fields=["title", "course"])
    session.start += timedelta(hours=2)
    session.end += timedelta(hours=2)
    session.save(update_fields=["start", "end"])

    updated_events = request_events(client, token)
    updated_assignment = next(
        event for event in updated_events if "Updated deadline" in str(event["SUMMARY"])
    )
    updated_session = next(
        event
        for event in updated_events
        if "Updated session assignment" in str(event["SUMMARY"])
    )
    assert str(updated_assignment["UID"]) == assignment_uid
    assert str(updated_session["UID"]) == session_uid
    assert updated_assignment.decoded("DTSTART") == assignment.due_date
    assert updated_session.decoded("DTSTART") == session.start
    assert updated_session.decoded("DTEND") == session.end


def test_feed_is_valid_when_empty_or_only_one_source_has_events(
    client, django_user_model
):
    """Empty, assignment-only, and session-only feeds are valid calendars."""
    users = [
        django_user_model.objects.create_user(username="empty-feed-owner"),
        django_user_model.objects.create_user(username="assignment-feed-owner"),
        django_user_model.objects.create_user(username="session-feed-owner"),
    ]
    tokens = ("empty-feed-secret", "assignment-feed-secret", "session-feed-secret")
    for user, token in zip(users, tokens):
        create_subscription(user, token)

    Assignment.objects.create(
        user=users[1],
        title="Assignment-only deadline",
        course="Assignment course",
        due_date=timezone.now() + timedelta(days=2),
        canvas_course_id=1001,
        canvas_assignment_id=1101,
    )

    StudySession.objects.create(
        plan=StudyPlan.objects.create(user=users[2]),
        assignment=Assignment.objects.create(
            user=users[2],
            title="Session-only assignment",
            course="Session course",
            canvas_course_id=1002,
            canvas_assignment_id=1102,
        ),
        start=timezone.now() + timedelta(days=1),
        end=timezone.now() + timedelta(days=1, hours=1),
    )

    with patch("requests.get", side_effect=AssertionError("Canvas request made")):
        responses = [request_calendar(client, token) for token in tokens]

    for response in responses:
        assert response.status_code == 200
        assert response["Content-Type"].startswith("text/calendar")
    empty_events, assignment_events, session_events = [
        parsed_events(response) for response in responses
    ]
    assert empty_events == []
    assert len(assignment_events) == 1
    assert "Assignment-only deadline" in str(assignment_events[0]["SUMMARY"])
    assert len(session_events) == 1
    assert "Session-only assignment" in str(session_events[0]["SUMMARY"])


def test_feed_returns_error_when_local_data_cannot_be_read(
    client, django_user_model
):
    """A database read failure must not be presented as a valid empty calendar."""
    user = django_user_model.objects.create_user(username="failed-read-owner")
    token = "failed-read-feed-secret"
    create_subscription(user, token)

    with patch.object(
        Assignment.objects,
        "filter",
        side_effect=OperationalError("Local assignment read failed"),
    ):
        response = request_calendar(client, token)

    assert response.status_code != 200


def test_source_deletion_removes_events_and_source_updates_refresh_them(
    client, django_user_model
):
    """Feed refreshes reflect changed source values and omit deleted sources."""
    user = django_user_model.objects.create_user(username="source-refresh-owner")
    token = "source-refresh-feed-secret"
    create_subscription(user, token)
    assignment_due = timezone.now().replace(microsecond=0) + timedelta(days=2)
    assignment = Assignment.objects.create(
        user=user,
        title="Original deadline",
        course="Original assignment course",
        due_date=assignment_due,
        canvas_course_id=1401,
        canvas_assignment_id=1501,
    )
    session_assignment = Assignment.objects.create(
        user=user,
        title="Original session assignment",
        course="Original session course",
        canvas_course_id=1402,
        canvas_assignment_id=1502,
    )
    session = StudySession.objects.create(
        plan=StudyPlan.objects.create(user=user),
        assignment=session_assignment,
        start=timezone.now().replace(microsecond=0) + timedelta(days=1),
        end=timezone.now().replace(microsecond=0) + timedelta(days=1, hours=1),
    )

    with patch("requests.get", side_effect=AssertionError("Canvas request made")):
        assert_source_updates_refreshed(
            client, token, assignment, session_assignment, session
        )

        assignment.delete()
        session.plan.delete()
        deleted_events = request_events(client, token)

    assert deleted_events == []


def test_new_deadline_appears_on_next_fetch(client, django_user_model):
    """A deadline created after the first fetch appears in the next fetch."""
    user = django_user_model.objects.create_user(username="new-deadline-owner")
    token = "new-deadline-feed-secret"
    create_subscription(user, token)

    with patch("requests.get", side_effect=AssertionError("Canvas request made")):
        assert request_events(client, token) == []

        due_date = timezone.now().replace(microsecond=0) + timedelta(days=3)
        assignment = Assignment.objects.create(
            user=user,
            title="Newly added deadline",
            course="New deadline course",
            due_date=due_date,
            canvas_course_id=1801,
            canvas_assignment_id=1901,
        )

        events = request_events(client, token)

    assert len(events) == 1
    event = events[0]
    assert str(event["SUMMARY"]) == f"{assignment.title} - {assignment.course}"
    assert str(event["UID"]) == f"assignment-{assignment.pk}@canvas-plus"
    assert event.decoded("DTSTART") == due_date
    assert "DTEND" not in event


def test_new_study_session_appears_as_timed_event_on_next_fetch(
    client, django_user_model
):
    """A session saved after the first fetch appears with its start and end."""
    user = django_user_model.objects.create_user(username="new-session-owner")
    token = "new-session-feed-secret"
    create_subscription(user, token)

    with patch("requests.get", side_effect=AssertionError("Canvas request made")):
        assert request_events(client, token) == []

        session_assignment = Assignment.objects.create(
            user=user,
            title="New session assignment",
            course="New session course",
            canvas_course_id=1802,
            canvas_assignment_id=1902,
        )
        session_start = timezone.now().replace(microsecond=0) + timedelta(days=1)
        session_end = session_start + timedelta(hours=1)
        session = StudySession.objects.create(
            plan=StudyPlan.objects.create(user=user),
            assignment=session_assignment,
            start=session_start,
            end=session_end,
        )

        events = request_events(client, token)

    assert len(events) == 1
    event = events[0]
    assert str(event["SUMMARY"]) == (
        f"{session_assignment.title} - {session_assignment.course}"
    )
    assert str(event["UID"]) == f"session-{session.pk}@canvas-plus"
    assert event.decoded("DTSTART") == session_start
    assert event.decoded("DTEND") == session_end


def test_cleared_due_date_removes_deadline_and_keeps_other_events(
    client, django_user_model
):
    """Clearing an assignment's due date drops only its deadline event."""
    user = django_user_model.objects.create_user(username="cleared-deadline-owner")
    token = "cleared-deadline-feed-secret"
    create_subscription(user, token)
    assignment = Assignment.objects.create(
        user=user,
        title="Deadline to clear",
        course="Cleared deadline course",
        due_date=timezone.now().replace(microsecond=0) + timedelta(days=2),
        canvas_course_id=1803,
        canvas_assignment_id=1903,
    )
    session_assignment = Assignment.objects.create(
        user=user,
        title="Session kept after clearing",
        course="Cleared deadline course",
        canvas_course_id=1804,
        canvas_assignment_id=1904,
    )
    session = StudySession.objects.create(
        plan=StudyPlan.objects.create(user=user),
        assignment=session_assignment,
        start=timezone.now().replace(microsecond=0) + timedelta(days=1),
        end=timezone.now().replace(microsecond=0) + timedelta(days=1, hours=1),
    )

    with patch("requests.get", side_effect=AssertionError("Canvas request made")):
        initial_events = request_events(client, token)
        assert len(initial_events) == 2
        session_uid = str(
            next(
                event
                for event in initial_events
                if "Session kept after clearing" in str(event["SUMMARY"])
            )["UID"]
        )

        assignment.due_date = None
        assignment.save(update_fields=["due_date"])

        refreshed_events = request_events(client, token)

    assert len(refreshed_events) == 1
    remaining = refreshed_events[0]
    assert "Session kept after clearing" in str(remaining["SUMMARY"])
    assert str(remaining["UID"]) == session_uid
    assert remaining.decoded("DTSTART") == session.start


def test_deleted_single_session_removes_only_its_event(client, django_user_model):
    """Deleting one session leaves its sibling session's event in place."""
    user = django_user_model.objects.create_user(username="single-session-delete")
    token = "single-session-delete-secret"
    create_subscription(user, token)
    plan = StudyPlan.objects.create(user=user)
    session_assignment = Assignment.objects.create(
        user=user,
        title="Two-session assignment",
        course="Two-session course",
        canvas_course_id=1805,
        canvas_assignment_id=1905,
    )
    kept_session = StudySession.objects.create(
        plan=plan,
        assignment=session_assignment,
        start=timezone.now().replace(microsecond=0) + timedelta(days=1),
        end=timezone.now().replace(microsecond=0) + timedelta(days=1, hours=1),
    )
    deleted_session = StudySession.objects.create(
        plan=plan,
        assignment=session_assignment,
        start=timezone.now().replace(microsecond=0) + timedelta(days=2),
        end=timezone.now().replace(microsecond=0) + timedelta(days=2, hours=1),
    )

    with patch("requests.get", side_effect=AssertionError("Canvas request made")):
        initial_events = request_events(client, token)
        assert len(initial_events) == 2
        kept_uid = f"session-{kept_session.pk}@canvas-plus"
        deleted_uid = f"session-{deleted_session.pk}@canvas-plus"
        assert {str(event["UID"]) for event in initial_events} == {
            kept_uid,
            deleted_uid,
        }

        deleted_session.delete()

        refreshed_events = request_events(client, token)

    assert len(refreshed_events) == 1
    remaining = refreshed_events[0]
    assert str(remaining["UID"]) == kept_uid
    assert remaining.decoded("DTSTART") == kept_session.start


def test_deleted_assignment_removes_deadline_and_session_events(
    client, django_user_model
):
    """Deleting an assignment cascades away its deadline and session events."""
    user = django_user_model.objects.create_user(username="cascade-delete-owner")
    token = "cascade-delete-feed-secret"
    create_subscription(user, token)
    assignment = Assignment.objects.create(
        user=user,
        title="Assignment to delete",
        course="Cascade delete course",
        due_date=timezone.now().replace(microsecond=0) + timedelta(days=2),
        canvas_course_id=1806,
        canvas_assignment_id=1906,
    )
    StudySession.objects.create(
        plan=StudyPlan.objects.create(user=user),
        assignment=assignment,
        start=timezone.now().replace(microsecond=0) + timedelta(days=1),
        end=timezone.now().replace(microsecond=0) + timedelta(days=1, hours=1),
    )

    with patch("requests.get", side_effect=AssertionError("Canvas request made")):
        assert len(request_events(client, token)) == 2

        assignment.delete()

        assert request_events(client, token) == []


def test_unchanged_events_keep_their_uids_across_fetches(client, django_user_model):
    """Refetching without changes returns the same event identifiers."""
    user = django_user_model.objects.create_user(username="stable-uid-owner")
    token = "stable-uid-feed-secret"
    create_subscription(user, token)
    Assignment.objects.create(
        user=user,
        title="Stable deadline assignment",
        course="Stable uid course",
        due_date=timezone.now().replace(microsecond=0) + timedelta(days=2),
        canvas_course_id=1807,
        canvas_assignment_id=1907,
    )
    session_assignment = Assignment.objects.create(
        user=user,
        title="Stable session assignment",
        course="Stable uid course",
        canvas_course_id=1808,
        canvas_assignment_id=1908,
    )
    StudySession.objects.create(
        plan=StudyPlan.objects.create(user=user),
        assignment=session_assignment,
        start=timezone.now().replace(microsecond=0) + timedelta(days=1),
        end=timezone.now().replace(microsecond=0) + timedelta(days=1, hours=1),
    )

    with patch("requests.get", side_effect=AssertionError("Canvas request made")):
        initial_events = request_events(client, token)
        refreshed_events = request_events(client, token)

    assert len(initial_events) == 2
    assert {str(event["UID"]) for event in refreshed_events} == {
        str(event["UID"]) for event in initial_events
    }


def test_feed_response_is_marked_non_cacheable(client, django_user_model):
    """The feed response forbids clients and intermediaries from caching it."""
    user = django_user_model.objects.create_user(username="non-cacheable-owner")
    token = "non-cacheable-feed-secret"
    create_subscription(user, token)

    with patch("requests.get", side_effect=AssertionError("Canvas request made")):
        response = request_calendar(client, token)

    assert response.status_code == 200
    directives = {
        directive.strip() for directive in response["Cache-Control"].split(",")
    }
    assert {"max-age=0", "no-cache", "no-store"} <= directives


def test_feed_includes_all_events_above_1000(client, django_user_model):
    """The feed includes every eligible event and does not cap at 1,000."""
    user = django_user_model.objects.create_user(username="large-feed-owner")
    token = "large-feed-secret"
    create_subscription(user, token)
    due_date = timezone.now() + timedelta(days=10)
    Assignment.objects.bulk_create(
        [
            Assignment(
                user=user,
                title=f"Assignment {index}",
                course="Large feed course",
                due_date=due_date,
                canvas_course_id=1600,
                canvas_assignment_id=1700 + index,
            )
            for index in range(1001)
        ]
    )

    with patch("requests.get", side_effect=AssertionError("Canvas request made")):
        response = request_calendar(client, token)

    assert response.status_code == 200
    assert len(parsed_events(response)) == 1001
