"""Integration tests for Canvas course content indexing."""

from unittest.mock import patch

import pytest

from django.contrib.auth import get_user_model
from django.template.loader import render_to_string

from accounts.canvas_client import (
    CanvasAPIError,
    CanvasAuthenticationError,
)
from accounts.models import CanvasConnection
from assignments.views import load_canvas_context
from courses.models import CourseContent


@pytest.mark.django_db
def test_load_canvas_context_indexes_course_content(settings):
    """Loading upcoming assignments should index course content."""

    # Configure the Canvas host.
    settings.CANVAS_BASE_URL = "https://canvas.example.edu"

    # Create the student and their Canvas connection.
    user = get_user_model().objects.create_user(
        username="content-integration-student",
    )

    connection = CanvasConnection.objects.create(
        user=user,
        canvas_url="https://canvas.example.edu",
        is_valid=True,
    )

    # Simulate the student's active Canvas courses.
    courses = [
        {"id": 42, "name": "CS 4300"},
        {"id": 43, "name": "Cybersecurity Metrics"},
    ]

    # Mock external Canvas requests and token retrieval.
    with (
        patch(
            "accounts.models.CanvasConnection.get_token",
            return_value="test-token",
        ),
        patch(
            "assignments.views.cached_courses",
            return_value=courses,
        ),
        patch(
            "assignments.views.list_upcoming_assignments",
            return_value=[],
        ),
        patch(
            "assignments.views.recently_graded_context",
            return_value={},
        ),
        patch(
            "assignments.views.sync_canvas_assignments_if_needed",
        ) as mock_assignment_sync,
        patch(
            "assignments.views.index_canvas_course_content_if_needed",
            return_value=(True, []),
        ) as mock_content_index,
        patch(
            "assignments.views.requests.Session",
        ) as mock_session,
    ):
        # Capture the session created by the existing workflow.
        session = mock_session.return_value.__enter__.return_value

        # Execute the Canvas loading workflow used by Upcoming Assignments.
        context = load_canvas_context(
            user,
            sync_all_assignments=True,
        )

    # Confirm existing assignment synchronization still runs.
    mock_assignment_sync.assert_called_once()

    # Verify course content indexing received the correct information.
    mock_content_index.assert_called_once_with(
        user=user,
        token="test-token",
        courses=courses,
        connection=connection,
        session=session,
    )

    # Confirm the Canvas connection remains available.
    assert context["assignments_unavailable"] is False
    assert context["canvas_connection_expired"] is False
    assert context["canvas_connection_missing"] is False
    assert "course_content_index_error" not in context

@pytest.mark.django_db
def test_content_index_failure_preserves_assignments(settings):
    """Content indexing failures should not block upcoming assignments."""

    settings.CANVAS_BASE_URL = "https://canvas.example.edu"

    # Create a student with a valid Canvas connection.
    user = get_user_model().objects.create_user(
        username="failed-content-integration",
    )

    CanvasConnection.objects.create(
        user=user,
        canvas_url="https://canvas.example.edu",
        is_valid=True,
    )

    # Simulate a content indexing failure while other services succeed.
    with (
        patch(
            "accounts.models.CanvasConnection.get_token",
            return_value="test-token",
        ),
        patch(
            "assignments.views.cached_courses",
            return_value=[{"id": 42, "name": "CS 4300"}],
        ),
        patch(
            "assignments.views.list_upcoming_assignments",
            return_value=[],
        ),
        patch(
            "assignments.views.recently_graded_context",
            return_value={},
        ),
        patch(
            "assignments.views.sync_canvas_assignments_if_needed",
        ) as mock_assignment_sync,
        patch(
            "assignments.views.index_canvas_course_content_if_needed",
            side_effect=CanvasAPIError("Content retrieval failed"),
        ),
    ):
        context = load_canvas_context(
            user,
            sync_all_assignments=True,
        )

    # Verify assignment synchronization was unaffected.
    mock_assignment_sync.assert_called_once()

    # Verify the assignment page remains available.
    assert context["assignments_unavailable"] is False
    assert context["canvas_connection_expired"] is False

    # Verify the content indexing error is reported separately.
    assert context["course_content_index_error"] == (
        "Unable to index Canvas course content. Please try again."
    )

@pytest.mark.django_db
def test_content_index_authentication_failure(settings):
    """Canvas authentication failures should invalidate the connection."""

    settings.CANVAS_BASE_URL = "https://canvas.example.edu"

    # Create a student with an initially valid connection.
    user = get_user_model().objects.create_user(
        username="expired-content-integration",
    )

    connection = CanvasConnection.objects.create(
        user=user,
        canvas_url="https://canvas.example.edu",
        is_valid=True,
    )

    # Simulate an expired Canvas token during content indexing.
    with (
        patch(
            "accounts.models.CanvasConnection.get_token",
            return_value="test-token",
        ),
        patch(
            "assignments.views.cached_courses",
            return_value=[{"id": 42, "name": "CS 4300"}],
        ),
        patch(
            "assignments.views.list_upcoming_assignments",
            return_value=[],
        ),
        patch(
            "assignments.views.recently_graded_context",
            return_value={},
        ),
        patch(
            "assignments.views.sync_canvas_assignments_if_needed",
        ),
        patch(
            "assignments.views.index_canvas_course_content_if_needed",
            side_effect=CanvasAuthenticationError("Expired token"),
        ),
    ):
        context = load_canvas_context(
            user,
            sync_all_assignments=True,
        )

    # Reload the connection to verify its persisted state.
    connection.refresh_from_db()

    # Confirm existing expired-connection handling was triggered.
    assert connection.is_valid is False
    assert context["canvas_connection_expired"] is True
    assert context["assignments_unavailable"] is True

@pytest.mark.django_db
def test_content_index_skipped_without_sync(settings):
    """Other Canvas loading operations should not trigger indexing."""

    settings.CANVAS_BASE_URL = "https://canvas.example.edu"

    # Create a student with a valid Canvas connection.
    user = get_user_model().objects.create_user(
        username="skip-content-integration",
    )

    CanvasConnection.objects.create(
        user=user,
        canvas_url="https://canvas.example.edu",
        is_valid=True,
    )

    # Load Canvas context without requesting synchronization.
    with (
        patch(
            "accounts.models.CanvasConnection.get_token",
            return_value="test-token",
        ),
        patch(
            "assignments.views.cached_courses",
            return_value=[{"id": 42, "name": "CS 4300"}],
        ),
        patch(
            "assignments.views.list_upcoming_assignments",
            return_value=[],
        ),
        patch(
            "assignments.views.recently_graded_context",
            return_value={},
        ),
        patch(
            "assignments.views.sync_canvas_assignments_if_needed",
        ) as mock_assignment_sync,
        patch(
            "assignments.views.index_canvas_course_content_if_needed",
        ) as mock_content_index,
    ):
        context = load_canvas_context(
            user,
            sync_all_assignments=False,
        )

    # Verify neither indexing operation was triggered.
    mock_assignment_sync.assert_not_called()
    mock_content_index.assert_not_called()

    # Normal Canvas loading should remain available.
    assert context["assignments_unavailable"] is False

@pytest.mark.django_db
def test_failed_course_retrieval_preserves_indexed_content(settings):
    """Failed course retrieval must not trigger content deletion."""

    settings.CANVAS_BASE_URL = "https://canvas.example.edu"

    # Create a student with a valid Canvas connection.
    user = get_user_model().objects.create_user(
        username="failed-course-retrieval-student",
    )

    CanvasConnection.objects.create(
        user=user,
        canvas_url="https://canvas.example.edu",
        is_valid=True,
    )

    # Create previously indexed course content.
    content = CourseContent.objects.create(
        user=user,
        canvas_course_id=42,
        canvas_content_id=101,
        course="CS 4300",
        content_type="module",
        title="Existing Module",
        canvas_url="https://canvas.example.edu/courses/42/modules",
    )

    # Simulate a failed request for the student's active courses.
    with (
        patch(
            "accounts.models.CanvasConnection.get_token",
            return_value="test-token",
        ),
        patch(
            "assignments.views.cached_courses",
            side_effect=CanvasAPIError("Course retrieval failed"),
        ),
        patch(
            "assignments.views.index_canvas_course_content_if_needed",
        ) as mock_content_index,
    ):
        context = load_canvas_context(
            user,
            sync_all_assignments=True,
        )

    # Failed course retrieval must prevent content indexing.
    mock_content_index.assert_not_called()

    # Previously indexed content must remain intact.
    assert CourseContent.objects.filter(pk=content.pk).exists()

    # Verify the existing application error handling.
    assert context["assignments_unavailable"] is True

@pytest.mark.django_db
@pytest.mark.parametrize("indexing_performed", [True, False])
def test_partial_content_index_displays_warning(
    settings,
    indexing_performed,
):
    """Incomplete indexing should report a warning even on cache hits."""

    settings.CANVAS_BASE_URL = "https://canvas.example.edu"

    # Create a student with a valid Canvas connection.
    user = get_user_model().objects.create_user(
        username="partial-index-warning-student",
    )

    CanvasConnection.objects.create(
        user=user,
        canvas_url="https://canvas.example.edu",
        is_valid=True,
    )

    # Simulate a successful Canvas connection with incomplete indexing.
    with (
        patch(
            "accounts.models.CanvasConnection.get_token",
            return_value="test-token",
        ),
        patch(
            "assignments.views.cached_courses",
            return_value=[
                {"id": 42, "name": "Accessible Course"},
                {"id": 43, "name": "Restricted Course"},
            ],
        ),
        patch(
            "assignments.views.list_upcoming_assignments",
            return_value=[],
        ),
        patch(
            "assignments.views.recently_graded_context",
            return_value={},
        ),
        patch(
            "assignments.views.sync_canvas_assignments_if_needed",
        ),
        patch(
            "assignments.views.index_canvas_course_content_if_needed",
            return_value=(indexing_performed, [43]),
        ),
    ):
        context = load_canvas_context(
            user,
            sync_all_assignments=True,
        )

    # Verify assignments remain available.
    assert context["assignments_unavailable"] is False
    assert context["canvas_connection_expired"] is False

    # Verify incomplete indexing is reported to the student.
    assert context["course_content_index_error"] == (
        "Some Canvas course content could not be indexed. "
        "Search results may be incomplete."
    )

@pytest.mark.django_db
@pytest.mark.parametrize("has_warning", [True, False])
def test_course_content_index_warning_rendering(has_warning):
    """Display the indexing warning only when one is provided."""

    # Define the warning presented to the student.
    warning = (
        "Some Canvas course content could not be indexed. "
        "Search results may be incomplete."
    )

    # Prepare the template context with or without a warning.
    context = {}
    if has_warning:
        context["course_content_index_error"] = warning

    # Render the actual Upcoming Assignments template.
    rendered = render_to_string(
        "assignments/assignment_list.html",
        context,
    )

    # Verify that the warning appears only when required.
    assert (warning in rendered) == has_warning