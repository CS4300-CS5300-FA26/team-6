"""Tests for manual assignment effort estimate editing."""

import pytest

from django.contrib.auth import get_user_model
from django.urls import reverse
from django.utils import timezone

from ai_inference.exceptions import AIConfigurationError, AIProviderError
from assignments.models import Assignment
from study_plan.schema import EffortEstimate
from unittest.mock import patch

@pytest.mark.django_db
def test_owner_can_update_effort_estimate(client):
    """The assignment owner can save a manual effort estimate."""

    # Create the student who owns the assignment.
    user = get_user_model().objects.create_user(
        username="owner",
        password="test-password-123",
    )

    # Create an assignment with an existing automatic estimate.
    assignment = Assignment.objects.create(
        user=user,
        canvas_course_id=1001,
        canvas_assignment_id=2001,
        title="Research Paper",
        course="CS4300",
        due_date=timezone.now(),
        estimated_effort_minutes=90,
        effort_estimate_source="automatic",
    )

    # Log in as the assignment owner.
    client.force_login(user)

    # Submit a new manual estimate.
    response = client.post(
        reverse(
            "edit_effort_estimate",
            args=[
                assignment.canvas_course_id,
                assignment.canvas_assignment_id,
            ],
        ),
        {
            "estimated_effort_minutes": 120,
        },
    )

    # Reload the assignment from the database.
    assignment.refresh_from_db()

    # A valid update should redirect back to the assignment list.
    assert response.status_code == 302

    # The manual value should replace the automatic estimate.
    assert assignment.estimated_effort_minutes == 120

    # The source should now show that the student entered it manually.
    assert assignment.effort_estimate_source == "manual"


@pytest.mark.django_db
@patch("study_plan.effort_estimation.infer")
def test_reopening_manual_effort_estimate_preserves_saved_value(infer_mock, client):
    """Reopening the edit page must not replace a student's estimate."""
    user = get_user_model().objects.create_user(username="manual-estimate-owner")
    assignment = Assignment.objects.create(
        user=user,
        canvas_course_id=1001,
        canvas_assignment_id=2001,
        title="Research Paper",
        course="CS4300",
        due_date=timezone.now(),
        description="Write a research paper using academic sources.",
        estimated_effort_minutes=90,
        effort_estimate_source="automatic",
    )
    infer_mock.return_value = EffortEstimate(
        estimated_minutes=60,
        reason="Research and writing require focused work.",
    )
    client.force_login(user)
    edit_url = reverse("edit_effort_estimate", args=[1001, 2001])

    assert client.post(edit_url, {"estimated_effort_minutes": 120}).status_code == 302
    response = client.get(edit_url)

    assignment.refresh_from_db()
    assert response.status_code == 200
    assert assignment.estimated_effort_minutes == 120
    assert assignment.effort_estimate_source == "manual"
    assert response.context["form"]["estimated_effort_minutes"].value() == 120
    infer_mock.assert_not_called()


@pytest.mark.django_db
@pytest.mark.parametrize(
    ("source", "minutes"),
    [("automatic", 90), (None, 90), (None, 0)],
)
@patch("assignments.views.estimate_and_save_assignment_effort")
def test_existing_effort_does_not_trigger_generation(estimate_mock, client, source, minutes):
    """An existing effort value is preserved regardless of its source."""
    user = get_user_model().objects.create_user(username="existing-effort-owner")
    assignment = Assignment.objects.create(
        user=user,
        canvas_course_id=1001,
        canvas_assignment_id=2001,
        title="Research Paper",
        course="CS4300",
        due_date=timezone.now(),
        description="Write a research paper using academic sources.",
        estimated_effort_minutes=minutes,
        effort_estimate_source=source,
    )
    client.force_login(user)

    response = client.get(reverse("edit_effort_estimate", args=[1001, 2001]))

    assignment.refresh_from_db()
    assert response.status_code == 200
    assert assignment.estimated_effort_minutes == minutes
    assert assignment.effort_estimate_source == source
    assert response.context["form"]["estimated_effort_minutes"].value() == minutes
    estimate_mock.assert_not_called()


@pytest.mark.django_db
def test_other_student_cannot_edit_assignment(client):
    """A student cannot edit another student's assignment."""

    # Create the owner and a different logged-in student.
    owner = get_user_model().objects.create_user(
        username="assignment-owner",
    )
    other_user = get_user_model().objects.create_user(
        username="other-student",
    )

    # Create an assignment owned by the first student.
    assignment = Assignment.objects.create(
        user=owner,
        canvas_course_id=1002,
        canvas_assignment_id=2002,
        title="Lab Report",
        course="CS4300",
        due_date=timezone.now(),
        estimated_effort_minutes=60,
        effort_estimate_source="automatic",
    )

    # Log in as someone who does not own the assignment.
    client.force_login(other_user)

    # Attempt to change the owner's estimate.
    response = client.post(
        reverse(
            "edit_effort_estimate",
            args=[
                assignment.canvas_course_id,
                assignment.canvas_assignment_id,
            ],
        ),
        {
            "estimated_effort_minutes": 180,
        },
    )

    # Reload the assignment to confirm nothing changed.
    assignment.refresh_from_db()

    # get_object_or_404 should hide the record from non-owners.
    assert response.status_code == 302
    assert assignment.estimated_effort_minutes == 60
    assert assignment.effort_estimate_source == "automatic"


@pytest.mark.django_db
def test_anonymous_student_is_redirected_to_login(client):
    """An anonymous user must log in before editing effort estimates."""

    # Create an assignment owner.
    user = get_user_model().objects.create_user(
        username="login-required-owner",
    )

    # Create the assignment.
    assignment = Assignment.objects.create(
        user=user,
        canvas_course_id=1003,
        canvas_assignment_id=2003,
        title="Final Project",
        course="CS4300",
        due_date=timezone.now(),
    )

    # Attempt to access the edit page without logging in.
    response = client.get(
        reverse(
            "edit_effort_estimate",
            args=[
                assignment.canvas_course_id,
                assignment.canvas_assignment_id,
            ],
        )
    )

    # Django's login_required decorator should redirect to login.
    assert response.status_code == 302
    assert "/login" in response.url


@pytest.mark.django_db
def test_invalid_effort_estimate_is_not_saved(client):
    """An invalid manual estimate should be rejected."""

    # Create the assignment owner.
    user = get_user_model().objects.create_user(
        username="invalid-owner",
    )

    # Create an assignment with a valid existing estimate.
    assignment = Assignment.objects.create(
        user=user,
        canvas_course_id=1004,
        canvas_assignment_id=2004,
        title="Programming Assignment",
        course="CS4300",
        due_date=timezone.now(),
        estimated_effort_minutes=90,
        effort_estimate_source="automatic",
    )

    # Log in as the assignment owner.
    client.force_login(user)

    # Submit an invalid zero-minute estimate.
    response = client.post(
        reverse(
            "edit_effort_estimate",
            args=[
                assignment.canvas_course_id,
                assignment.canvas_assignment_id,
            ],
        ),
        {
            "estimated_effort_minutes": 0,
        },
    )

    # Reload the assignment from the database.
    assignment.refresh_from_db()

    # Invalid input should redisplay the form rather than redirect.
    assert response.status_code == 200

    # The original valid estimate should remain unchanged.
    assert assignment.estimated_effort_minutes == 90
    assert assignment.effort_estimate_source == "automatic"

    # The form should display the validation error.
    assert b"greater than zero" in response.content

@pytest.mark.django_db
@patch("assignments.views.load_canvas_context")
def test_saved_effort_estimate_appears_on_assignment_list(
    load_canvas_context_mock, client,):
    """A saved effort estimate should appear on the assignments page."""

    # Create and log in the student.
    user = get_user_model().objects.create_user(
        username="estimate-display-user",
    )
    client.force_login(user)

    # Create the local Assignment that already contains a saved estimate.
    Assignment.objects.create(
        user=user,
        canvas_course_id=42,
        canvas_assignment_id=101,
        title="Project 1",
        course="CS 4300",
        due_date=timezone.now(),
        estimated_effort_minutes=120,
        effort_estimate_source="manual",
    )

    # Mock the live Canvas assignment with matching Canvas identifiers.
    load_canvas_context_mock.return_value = {
        "assignments": [
            {
                "canvas_assignment_id": 101,
                "canvas_course_id": 42,
                "title": "Project 1",
                "course_name": "CS 4300",
                "due_date": timezone.now(),
                "submitted": False,
                "priority": "Normal",
            }
        ],
        "canvas_connection_expired": False,
        "canvas_connection_missing": False,
        "assignments_unavailable": False,
        "assignments_unavailable_message": "",
    }

    # Load the assignments page.
    response = client.get(
        reverse("assignment_list")
    )

    # The page should render successfully.
    assert response.status_code == 200

    # The saved local effort estimate should be displayed.
    assert b"Estimated effort: 120 minutes" in response.content

    # Viewing the page must not create a duplicate local Assignment.
    assert Assignment.objects.filter(
        user=user,
        canvas_assignment_id=101,
    ).count() == 1
    
@pytest.mark.django_db
@patch("assignments.views.estimate_and_save_assignment_effort")
@patch("assignments.views.load_canvas_context")
def test_opening_effort_page_generates_automatic_estimate(
    load_canvas_context_mock,
    estimate_and_save_mock,
    client,
):
    """Opening the effort page should generate an estimate for a new assignment."""

    # Create and log in the student.
    user = get_user_model().objects.create_user(
        username="automatic-effort-user",
    )
    client.force_login(user)

    # Mock the Canvas assignment returned to the effort-edit view.
    load_canvas_context_mock.return_value = {
        "assignments": [
            {
                "canvas_assignment_id": 101,
                "canvas_course_id": 42,
                "title": "Research Paper",
                "course_name": "CS 4300",
                "due_date": timezone.now(),
                "submitted": False,
                "priority": "Normal",
                "description": (
                    "Write a five-page research paper using "
                    "at least five academic sources."
                ),
            }
        ],
        "canvas_connection_expired": False,
        "canvas_connection_missing": False,
        "assignments_unavailable": False,
        "assignments_unavailable_message": "",
    }

    # Mimic the real estimator by saving an automatic estimate.
    def save_fake_estimate(assignment, assignment_information):
        # Confirm the Canvas description reaches the estimator.
        assert "five-page research paper" in assignment_information

        # Save the same fields the real estimator would update.
        assignment.estimated_effort_minutes = 90
        assignment.effort_estimate_source = "automatic"
        assignment.save(
            update_fields=[
                "estimated_effort_minutes",
                "effort_estimate_source",
            ]
        )

    estimate_and_save_mock.side_effect = save_fake_estimate

    # Open the real effort-estimation page.
    response = client.get(
        reverse(
            "edit_effort_estimate",
            args=[42, 101],
        )
    )

    # The page should render successfully.
    assert response.status_code == 200

    # The effort page should create the local Assignment.
    assignment = Assignment.objects.get(
        user=user,
        canvas_course_id=42,
        canvas_assignment_id=101,
    )

    # The automatic estimate should have been persisted.
    assert assignment.estimated_effort_minutes == 90
    assert assignment.effort_estimate_source == "automatic"
    assert assignment.description == (
        "Write a five-page research paper using at least five academic sources."
    )

    # The live view should have called the estimator exactly once.
    estimate_and_save_mock.assert_called_once()

    # A later visit uses the saved local assignment rather than Canvas data.
    response = client.get(
        reverse("edit_effort_estimate", args=[42, 101])
    )

    assert response.status_code == 200
    assignment.refresh_from_db()
    assert assignment.estimated_effort_minutes == 90
    assert assignment.effort_estimate_source == "automatic"
    assert response.context["form"]["estimated_effort_minutes"].value() == 90
    estimate_and_save_mock.assert_called_once()


@pytest.mark.django_db
@patch("study_plan.effort_estimation.infer")
@patch("assignments.views.load_canvas_context")
def test_existing_assignment_gets_automatic_estimate_from_assignment_list(
    load_canvas_context_mock, infer_mock, client,
):
    """Opening edit effort estimates an existing assignment without an estimate."""
    user = get_user_model().objects.create_user(username="existing-assignment-user")
    client.force_login(user)
    assignment = Assignment.objects.create(
        user=user,
        canvas_course_id=42,
        canvas_assignment_id=101,
        title="Research Paper",
        course="CS 4300",
        due_date=timezone.now(),
        description="Write a five-page research paper with academic sources.",
    )
    load_canvas_context_mock.return_value = {
        "assignments": [{
            "canvas_assignment_id": assignment.canvas_assignment_id,
            "canvas_course_id": assignment.canvas_course_id,
            "title": assignment.title,
            "course_name": assignment.course,
            "due_date": assignment.due_date,
            "submitted": False,
            "priority": "Normal",
        }],
        "canvas_connection_expired": False,
        "canvas_connection_missing": False,
        "assignments_unavailable": False,
        "assignments_unavailable_message": "",
    }
    infer_mock.return_value = EffortEstimate(
        estimated_minutes=90,
        reason="Research and writing require focused work.",
    )

    list_response = client.get(reverse("assignment_list"))
    edit_url = reverse("edit_effort_estimate", args=[42, 101])
    assert list_response.status_code == 200
    assert b"No effort estimate yet." in list_response.content
    assert f'href="{edit_url}"'.encode() in list_response.content

    edit_response = client.get(edit_url)

    assignment.refresh_from_db()
    assert edit_response.status_code == 200
    assert assignment.estimated_effort_minutes == 90
    assert assignment.effort_estimate_source == "automatic"
    assert edit_response.context["form"]["estimated_effort_minutes"].value() == 90
    assert b"90 minutes" in edit_response.content
    assert Assignment.objects.filter(user=user, canvas_assignment_id=101).count() == 1
    infer_mock.assert_called_once()


@pytest.mark.django_db
@patch("study_plan.effort_estimation.infer", side_effect=AIProviderError("Provider down"))
def test_edit_effort_estimate_handles_ai_provider_error_and_allows_manual_save(
    infer_mock, client
):
    """An AI provider outage shows a warning and still allows saving a manual estimate."""
    user = get_user_model().objects.create_user(username="ai-provider-error-user")
    assignment = Assignment.objects.create(
        user=user,
        canvas_course_id=42,
        canvas_assignment_id=101,
        title="Research Paper",
        course="CS 4300",
        due_date=timezone.now(),
        description="Write a five-page research paper with academic sources.",
    )
    client.force_login(user)
    edit_url = reverse("edit_effort_estimate", args=[42, 101])

    response = client.get(edit_url)

    assert response.status_code == 200
    assert (
        b"Automatic estimate is unavailable right now. Enter your own estimate below."
        in response.content
    )
    assert b'name="estimated_effort_minutes"' in response.content
    infer_mock.assert_called_once()

    post_response = client.post(edit_url, {"estimated_effort_minutes": 75})

    assert post_response.status_code == 302
    assignment.refresh_from_db()
    assert assignment.estimated_effort_minutes == 75
    assert assignment.effort_estimate_source == "manual"


@pytest.mark.django_db
@patch(
    "study_plan.effort_estimation.infer",
    side_effect=AIConfigurationError("OPENAI_API_KEY is not configured."),
)
def test_edit_effort_estimate_handles_ai_configuration_error(infer_mock, client):
    """Missing AI configuration shows a warning and renders the manual entry form."""
    user = get_user_model().objects.create_user(username="ai-config-error-user")
    Assignment.objects.create(
        user=user,
        canvas_course_id=42,
        canvas_assignment_id=102,
        title="Lab Report",
        course="CS 4300",
        due_date=timezone.now(),
        description="Summarize the experiment results and include graphs.",
    )
    client.force_login(user)

    response = client.get(reverse("edit_effort_estimate", args=[42, 102]))

    assert response.status_code == 200
    assert (
        b"Automatic estimate is unavailable right now. Enter your own estimate below."
        in response.content
    )
    assert b'name="estimated_effort_minutes"' in response.content
    infer_mock.assert_called_once()

