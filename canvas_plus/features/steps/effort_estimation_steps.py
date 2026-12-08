"""Behave step definitions for assignment effort estimation."""

# Pylint can misread Behave's dynamically created decorators,
# so disable that specific false-positive for this file.
# pylint: disable=not-callable

# Import Python's datetime type for assignment due-date test data.
from datetime import datetime

# Import unittest's patch helper so Behave does not make
# a real AI provider request during acceptance testing.
from unittest.mock import patch

# Import Behave's Given, When, and Then decorators.
from behave import given, when, then

# Import the effort-estimation functions being tested.
from study_plan.effort_estimation import (
    estimate_assignment_effort,
    save_manual_effort_estimate,
)

# Import the structured AI response model.
from study_plan.schema import EffortEstimate
from django.contrib.auth import get_user_model
from django.db import DatabaseError
from django.utils import timezone
from assignments.models import Assignment, ProviderCall
from assignments.usage_budget import AI, BUDGETS
from django.urls import reverse
from django.test import Client

@given("an assignment has enough information for an effort estimate")
def step_complete_assignment_information(context):
    """Prepare complete assignment data for AI effort estimation."""

    # Store representative assignment data in Behave's shared context.
    # Later steps in this scenario can reuse these values.
    context.assignment_title = "Research Paper"
    context.assignment_due_date = datetime(2026, 11, 10, 23, 59)
    context.assignment_information = (
        "Write a five-page research paper using at least "
        "five academic sources."
    )


@when("the application estimates the assignment effort")
def step_estimate_assignment_effort(context):
    """Run effort estimation using a mocked AI response."""

    # Create the structured result we expect the shared AI layer
    # to return after validating the provider response.
    fake_estimate = EffortEstimate(
        estimated_minutes=90,
        reason="The assignment requires research, writing, and revision.",
    )

    # Mock the shared inference call so this acceptance test remains
    # deterministic and does not spend API credits or require network access.
    with patch(
        "study_plan.effort_estimation.infer",
        return_value=fake_estimate,
    ):
        context.effort_estimate = estimate_assignment_effort(
            title=context.assignment_title,
            due_date=context.assignment_due_date,
            assignment_information=context.assignment_information,
        )


@then("an estimated amount of effort should be returned")
def step_effort_estimate_returned(context):
    """Verify that the application produced a valid effort estimate."""

    # A valid estimate should exist.
    assert context.effort_estimate is not None

    # The structured result should contain a positive number of minutes.
    assert context.effort_estimate.estimated_minutes > 0


@given("an assignment is missing information required for effort estimation")
def step_missing_assignment_information(context):
    """Prepare incomplete assignment data."""

    # The missing due date represents an assignment that does not
    # contain enough information to confidently request an AI estimate.
    context.assignment_title = "Research Paper"
    context.assignment_due_date = None
    context.assignment_information = "Write a research paper."


@when("the application attempts to estimate the assignment effort")
def step_attempt_incomplete_effort_estimate(context):
    """Attempt to estimate an incomplete assignment."""

    # Call the real estimator.
    # Because required information is missing, the estimator should
    # return before making an AI provider request.
    context.effort_estimate = estimate_assignment_effort(
        title=context.assignment_title,
        due_date=context.assignment_due_date,
        assignment_information=context.assignment_information,
    )


@then("no automatic effort estimate should be returned")
def step_no_automatic_estimate(context):
    """Verify incomplete assignment data does not produce an estimate."""

    # None signals that the application should fall back to manual entry.
    assert context.effort_estimate is None


@then("the student can enter a manual estimate of 60 minutes")
def step_student_can_enter_manual_estimate(context):
    """Submit a fallback estimate through the real manual-entry form."""

    # Create a local assignment for the fallback flow if this
    # scenario has not already created one.
    if not hasattr(context, "assignment"):
        context.assignment = Assignment.objects.create(
            user=context.user,
            canvas_course_id=7001,
            canvas_assignment_id=8001,
            title="Incomplete Assignment",
            course="CS4300",
            due_date=timezone.now(),
        )

    # Log in as the assignment owner.
    context.test.client.force_login(context.user)
    # Submit the manual estimate through the real edit page.
    context.response = context.test.client.post(
        reverse(
            "edit_effort_estimate",
            args=[
                context.assignment.canvas_course_id,
                context.assignment.canvas_assignment_id,
            ],
        ),
        {
            "action": "manual",
            "estimated_effort_minutes": 60,
        },
    )

    # A successful form submission should redirect.
    assert context.response.status_code == 302


def step_insufficient_time_detected(context):
    """Verify insufficient study time is detected."""

    # False means the available study time cannot cover the estimate.
    assert context.has_enough_time is False

@given("the student has an assignment with an estimated effort of 90 minutes")
def step_assignment_has_existing_estimate(context):
    """Create an assignment that already has an automatic effort estimate."""

    # Create a student who owns the assignment.
    user = get_user_model().objects.create_user(
        username="behave-effort-student",
    )

    # Save the user on the Behave context so later steps can reuse it.
    context.user = user

    # Create an assignment with an existing automatic estimate.
    context.assignment = Assignment.objects.create(
        user=user,
        canvas_course_id=5001,
        canvas_assignment_id=6001,
        title="Behave Assignment",
        course="CS4300",
        due_date=timezone.now(),
        estimated_effort_minutes=90,
        effort_estimate_source="automatic",
    )


@when("the student changes the effort estimate to 120 minutes through the edit page")
def step_student_changes_estimate_through_page(context):
    """Submit the manual override through the real Django edit form."""

    # Log in as the student who owns the assignment.
    context.test.client.force_login(context.user)

    # Submit the new estimate through the actual edit page.
    context.response = context.test.client.post(
        reverse(
            "edit_effort_estimate",
            args=[
                context.assignment.canvas_course_id,
                context.assignment.canvas_assignment_id,
            ],
        ),
        {
            "action": "manual",
            "estimated_effort_minutes": 120,
        },
    )

    # A successful update should redirect back to the assignment list.
    assert context.response.status_code == 302


@then("the new effort estimate should be saved as 120 minutes")
def step_new_estimate_is_saved(context):
    """Verify the student's new estimate was persisted."""

    # Reload the assignment so this assertion checks the database.
    context.assignment.refresh_from_db()

    # Confirm the updated value is stored.
    assert context.assignment.estimated_effort_minutes == 120

    # Confirm the estimate is now marked as manual.
    assert context.assignment.effort_estimate_source == "manual"


@given("the assignment is missing information needed for an effort estimate")
def step_assignment_missing_information(context):
    """Create an incomplete assignment state that cannot be estimated automatically."""

    # Create a student for the fallback/manual-entry flow.
    context.user = get_user_model().objects.create_user(
        username="behave-fallback-student",
    )

    # Store incomplete assignment information.
    # The missing due date prevents automatic estimation.
    context.assignment_title = "Incomplete Assignment"
    context.assignment_due_date = None
    context.assignment_information = "Complete the assignment."


@then("no automatic effort estimate should be created")
def step_no_automatic_estimate_created(context):
    """Verify incomplete assignment data did not produce an automatic estimate."""

    # The estimation step should have stored its result on the context.
    assert context.effort_estimate is None


@given("a signed-in student and a Canvas assignment with no saved local effort data")
def step_signed_in_student_canvas_assignment_no_local(context):
    """Create a signed-in student and a mocked verified Canvas assignment."""
    context.user = get_user_model().objects.create_user(
        username=f"behave-readonly-{get_user_model().objects.count()}",
    )
    context.client = Client()
    context.client.force_login(context.user)
    context.canvas_course_id = 7001
    context.canvas_assignment_id = 8001


@given("a signed-in student and an existing local assignment with an effort estimate")
def step_signed_in_student_existing_estimate(context):
    """Create a signed-in owner with a local assignment estimate."""
    context.user = get_user_model().objects.create_user(
        username=f"behave-existing-{get_user_model().objects.count()}",
    )
    context.assignment = Assignment.objects.create(
        user=context.user,
        canvas_course_id=7002,
        canvas_assignment_id=8002,
        title="Existing Behave Assignment",
        course="CS4300",
        due_date=timezone.now(),
        description="Complete the existing assignment.",
        estimated_effort_minutes=90,
        effort_estimate_source="automatic",
    )
    context.canvas_course_id = context.assignment.canvas_course_id
    context.canvas_assignment_id = context.assignment.canvas_assignment_id
    context.client = Client()
    context.client.force_login(context.user)


@when("the student opens the effort estimate page")
def step_open_effort_estimate_page(context):
    """GET the effort-estimate page with Canvas loading mocked."""
    edit_url = reverse("edit_effort_estimate", args=[context.canvas_course_id, context.canvas_assignment_id])
    with patch("assignments.views.load_canvas_context") as load_context:
        load_context.return_value = {
            "assignments": [{
                "canvas_assignment_id": context.canvas_assignment_id,
                "canvas_course_id": context.canvas_course_id,
                "title": "Behave Assignment",
                "course_name": "CS4300",
                "due_date": timezone.now(),
                "submitted": False,
                "priority": "Normal",
                "description": "Complete the Behave assignment.",
            }],
            "canvas_connection_expired": False,
            "canvas_connection_missing": False,
            "assignments_unavailable": False,
            "assignments_unavailable_message": "",
        }
        with patch("assignments.views.estimate_and_save_assignment_effort") as estimate:
            with patch("study_plan.effort_estimation.infer") as infer:
                context.response = context.client.get(edit_url)
                context.estimator_was_called = estimate.called
                context.inference_was_called = infer.called


@then("the effort page should render successfully")
def step_effort_page_rendered(context):
    assert context.response.status_code == 200


@then("no saved local assignment effort data should be created")
def step_no_local_assignment_or_estimate(context):
    assert not Assignment.objects.filter(
        user=context.user,
        canvas_course_id=context.canvas_course_id,
        canvas_assignment_id=context.canvas_assignment_id,
    ).exists()
    assert not getattr(context, "estimator_was_called", False)
    assert not getattr(context, "inference_was_called", False)


@when("the student sends HEAD and OPTIONS requests to the effort page")
def step_safe_effort_methods(context):
    edit_url = reverse("edit_effort_estimate", args=[context.canvas_course_id, context.canvas_assignment_id])
    with patch("assignments.views.estimate_and_save_assignment_effort") as estimate:
        with patch("study_plan.effort_estimation.infer") as infer:
            context.head_response = context.client.head(edit_url)
            context.options_response = context.client.options(edit_url)
            context.estimator_was_called = estimate.called
            context.inference_was_called = infer.called


@then("the requests should render or describe the allowed effort page behavior")
def step_safe_responses(context):
    assert context.head_response.status_code == 200
    assert context.options_response.status_code == 200


@then("the existing estimate should remain unchanged")
def step_existing_estimate_unchanged(context):
    context.assignment.refresh_from_db()
    assert context.assignment.estimated_effort_minutes == 90
    assert context.assignment.effort_estimate_source == "automatic"
    assert not getattr(context, "estimator_was_called", False)
    assert not getattr(context, "inference_was_called", False)


@when("the student sends PUT, PATCH, and DELETE requests to the effort page")
def step_unsupported_effort_methods(context):
    edit_url = reverse("edit_effort_estimate", args=[context.canvas_course_id, context.canvas_assignment_id])
    with patch("assignments.views.load_canvas_context") as load_context:
        with patch("assignments.views.estimate_and_save_assignment_effort") as estimate:
            with patch("study_plan.effort_estimation.infer") as infer:
                context.unsupported_responses = {
                    method: getattr(context.client, method)(edit_url)
                    for method in ("put", "patch", "delete")
                }
                context.estimator_was_called = estimate.called
                context.inference_was_called = infer.called
                context.load_canvas_was_called = load_context.called


@then("each unsupported request should return 405")
def step_unsupported_responses_405(context):
    assert all(response.status_code == 405 for response in context.unsupported_responses.values())


@then("unsupported methods should create no saved local assignment effort data")
def step_no_side_effect_after_unsupported(context):
    assert not Assignment.objects.filter(
        user=context.user,
        canvas_course_id=context.canvas_course_id,
        canvas_assignment_id=context.canvas_assignment_id,
    ).exists()
    assert not getattr(context, "load_canvas_was_called", False)
    assert not getattr(context, "estimator_was_called", False)
    assert not getattr(context, "inference_was_called", False)


@then("the manual effort estimate should be saved as 60 minutes")
def step_manual_effort_estimate_saved(context):
    """Verify the manual fallback value was persisted through the edit form."""

    # Reload the assignment from the database so we verify
    # the values that were actually persisted.
    context.assignment.refresh_from_db()

    # Include the actual values in assertion messages so a
    # failing Behave scenario tells us exactly what is wrong.
    assert context.assignment.estimated_effort_minutes == 60, (
        "Expected estimated_effort_minutes to be 60, "
        f"but got {context.assignment.estimated_effort_minutes!r}"
    )

    assert context.assignment.effort_estimate_source == "manual", (
        "Expected effort_estimate_source to be 'manual', "
        f"but got {context.assignment.effort_estimate_source!r}"
    )


@when("the student submits an explicit manual effort estimate of 60 minutes")
def step_explicit_manual_estimate(context):
    """Submit an explicitly named manual action through the edit page."""
    context.test_client = context.client
    edit_url = reverse(
        "edit_effort_estimate",
        args=[context.canvas_course_id, context.canvas_assignment_id],
    )
    with patch("assignments.views.load_canvas_context") as load_context:
        load_context.return_value = {
            "assignments": [{
                "canvas_assignment_id": context.canvas_assignment_id,
                "canvas_course_id": context.canvas_course_id,
                "title": "Behave Manual Assignment",
                "course_name": "CS4300",
                "due_date": timezone.now(),
                "submitted": False,
                "priority": "Normal",
                "description": "Complete this assignment manually.",
            }],
            "canvas_connection_expired": False,
            "canvas_connection_missing": False,
            "assignments_unavailable": False,
            "assignments_unavailable_message": "",
        }
        context.response = context.client.post(
            edit_url,
            {"action": "manual", "estimated_effort_minutes": 60},
        )


@then("the manual effort estimate should be saved as 60 minutes through the action")
def step_explicit_manual_saved(context):
    assignment = Assignment.objects.get(
        user=context.user,
        canvas_course_id=context.canvas_course_id,
        canvas_assignment_id=context.canvas_assignment_id,
    )
    assert context.response.status_code == 302
    assert assignment.estimated_effort_minutes == 60
    assert assignment.effort_estimate_source == "manual"


@when("the student submits an explicit automatic estimate request")
def step_explicit_automatic_request(context):
    """Submit automatic action with mocked Canvas and AI behavior."""
    edit_url = reverse(
        "edit_effort_estimate",
        args=[context.canvas_course_id, context.canvas_assignment_id],
    )

    load_context = {
        "assignments": [{
            "canvas_assignment_id": context.canvas_assignment_id,
            "canvas_course_id": context.canvas_course_id,
            "title": "Behave Automatic Assignment",
            "course_name": "CS4300",
            "due_date": timezone.now(),
            "submitted": False,
            "priority": "Normal",
            "description": "Complete this assignment automatically.",
        }],
        "canvas_connection_expired": False,
        "canvas_connection_missing": False,
        "assignments_unavailable": False,
        "assignments_unavailable_message": "",
    }

    def save_estimate(assignment, assignment_information):
        assignment.estimated_effort_minutes = 90
        assignment.effort_estimate_source = "automatic"
        assignment.save(update_fields=["estimated_effort_minutes", "effort_estimate_source"])
        return EffortEstimate(
            estimated_minutes=90,
            reason="Research and writing require focused work.",
        )

    with patch("assignments.views.load_canvas_context", return_value=load_context):
        with patch("assignments.views.estimate_and_save_assignment_effort") as estimate:
            estimate.side_effect = save_estimate
            context.automatic_estimate_mock = estimate
            context.response = context.client.post(edit_url, {"action": "automatic"})


@then("the automatic estimate should be saved once")
def step_automatic_estimate_saved_once(context):
    assignment = Assignment.objects.get(
        user=context.user,
        canvas_course_id=context.canvas_course_id,
        canvas_assignment_id=context.canvas_assignment_id,
    )
    assert assignment.estimated_effort_minutes == 90
    assert assignment.effort_estimate_source == "automatic"
    assert context.response.status_code == 302
    context.automatic_estimate_mock.assert_called_once()


@when("automatic estimation returns no result")
def step_automatic_estimation_no_result(context):
    edit_url = reverse(
        "edit_effort_estimate",
        args=[context.canvas_course_id, context.canvas_assignment_id],
    )
    load_context = {
        "assignments": [{
            "canvas_assignment_id": context.canvas_assignment_id,
            "canvas_course_id": context.canvas_course_id,
            "title": "Behave Fallback Assignment",
            "course_name": "CS4300",
            "due_date": timezone.now(),
            "submitted": False,
            "priority": "Normal",
            "description": "Insufficient data.",
        }],
        "canvas_connection_expired": False,
        "canvas_connection_missing": False,
        "assignments_unavailable": False,
        "assignments_unavailable_message": "",
    }
    with patch("assignments.views.load_canvas_context", return_value=load_context):
        with patch("assignments.views.estimate_and_save_assignment_effort", return_value=None) as estimate:
            context.automatic_estimate_mock = estimate
            context.response = context.client.post(edit_url, {"action": "automatic"})


@then("no automatic estimate should be saved")
def step_no_automatic_estimate_saved(context):
    assignment = Assignment.objects.get(
        user=context.user,
        canvas_course_id=context.canvas_course_id,
        canvas_assignment_id=context.canvas_assignment_id,
    )
    assert assignment.estimated_effort_minutes is None
    assert assignment.effort_estimate_source is None
    context.automatic_estimate_mock.assert_called_once()


@then("the manual effort estimate form should remain available")
def step_manual_form_available(context):
    assert context.response.status_code == 200
    assert b"Save Estimate" in context.response.content


@given("a signed-in student who has used their whole AI budget")
def step_quota_exhausted(context):
    context.user = get_user_model().objects.create_user(
        username=f"behave-quota-{get_user_model().objects.count()}",
    )
    context.client = Client()
    context.client.force_login(context.user)
    ProviderCall.objects.bulk_create([
        ProviderCall(user=context.user)
        for _ in range(BUDGETS[AI][0])
    ])


@given("a Canvas assignment with no saved local effort data")
def step_canvas_assignment_no_local_for_quota(context):
    context.canvas_course_id = 7003
    context.canvas_assignment_id = 8003


@then("the automatic estimate should not be called")
def step_automatic_not_called(context):
    context.automatic_estimate_mock.assert_not_called()


@then("the student should see the automatic estimation limit")
def step_quota_limit_visible(context):
    assert context.response.status_code == 200
    assert b"Automatic estimation limit reached" in context.response.content


@when("the student opens the effort estimate page while the quota store is unavailable")
def step_open_effort_page_with_unavailable_quota_store(context):
    with patch.object(ProviderCall.objects, "filter", side_effect=DatabaseError):
        step_open_effort_estimate_page(context)


@when("the student requests an automatic estimate while the quota store is unavailable")
def step_automatic_request_with_unavailable_quota_store(context):
    with patch.object(ProviderCall.objects, "filter", side_effect=DatabaseError):
        step_explicit_automatic_request(context)


@when("the student submits a manual estimate of 60 minutes while the quota store is unavailable")
def step_manual_request_with_unavailable_quota_store(context):
    with patch.object(ProviderCall.objects, "filter", side_effect=DatabaseError):
        step_explicit_manual_estimate(context)


@then("the student should see that automatic estimation is unavailable")
def step_quota_unavailable_visible(context):
    assert context.response.status_code == 200
    assert b"Automatic estimation is temporarily unavailable because usage could not be verified." in context.response.content
    assert b"Automatic estimation limit reached" not in context.response.content
    assert b'name="action" value="automatic" formnovalidate disabled' in context.response.content
