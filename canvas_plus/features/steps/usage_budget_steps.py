"""Behave steps for per-user AI and Canvas budgets (#182)."""
# pylint: disable=not-callable  # behave sets given/when/then at import; pylint sees placeholders
# pylint: disable=missing-function-docstring  # each step's decorator sentence documents it

from unittest.mock import patch

from behave import given, when, then
from cryptography.fernet import Fernet
from django.contrib.auth import get_user_model
from django.contrib.messages import get_messages
from django.test import Client, override_settings
from django.urls import reverse
from django.utils import timezone

from accounts.models import CanvasConnection
from assignments.models import Assignment, ProviderCall
from assignments.usage_budget import AI, BUDGETS, CANVAS


def _use_up(user, kind):
    ProviderCall.objects.bulk_create([
        ProviderCall(user=user, kind=kind) for _ in range(BUDGETS[kind][0])
    ])


def _new_student(context, prefix):
    user = get_user_model().objects.create_user(
        username=f"{prefix}-{get_user_model().objects.count()}",
    )
    context.client = Client()
    context.client.force_login(user)
    return user


def _student_with_assignment(context):
    context.user = _new_student(context, "budget-student")
    context.assignment = Assignment.objects.create(
        user=context.user,
        canvas_course_id=7,
        canvas_assignment_id=8,
        title="Essay draft",
        course="History",
        description="Draft the first essay.",
        due_date=timezone.now() + timezone.timedelta(days=3),
    )


@given("a student who has used their whole daily AI budget")
def step_ai_budget_spent(context):
    _student_with_assignment(context)
    _use_up(context.user, AI)


@given("another student has used their whole daily AI budget")
def step_other_ai_budget_spent(context):
    _use_up(_new_student(context, "budget-other"), AI)


@given("a student with an assignment that needs an estimate")
def step_student_needs_estimate(context):
    _student_with_assignment(context)


@when("the student asks for a study plan")
def step_ask_for_plan(context):
    # The two seams where generation would reach the AI provider.
    with patch("study_plan.generate.estimate_and_save_assignment_effort") as estimate, \
            patch("study_plan.generate.infer") as infer:
        context.response = context.client.post(
            reverse("generate_plan"), {"assignment_ids": [context.assignment.id]},
        )
    context.provider_calls = estimate.call_count + infer.call_count


@then("no request is sent to the AI provider")
def step_no_ai_request(context):
    assert context.provider_calls == 0


@then("a request is sent to the AI provider")
def step_ai_request(context):
    assert context.provider_calls > 0


@then("the student is told the daily AI limit and when it resets")
def step_told_ai_limit(context):
    message = " ".join(str(m) for m in get_messages(context.response.wsgi_request))
    assert "limit of 50 AI requests per 24 hours" in message, message
    assert "You can try again after" in message, message


@given("a connected student who has used their whole hourly Canvas budget")
def step_canvas_budget_spent(context):
    settings_override = override_settings(
        CANVAS_BASE_URL="https://canvas.example.edu",
        CANVAS_TOKEN_ENCRYPTION_KEY=Fernet.generate_key().decode(),
    )
    settings_override.enable()
    context.add_cleanup(settings_override.disable)
    context.user = _new_student(context, "canvas-budget")
    connection = CanvasConnection(user=context.user, canvas_url="https://canvas.example.edu")
    connection.set_token("fake-canvas-token")
    connection.save()
    _use_up(context.user, CANVAS)


@when("the student opens their course hub")
def step_open_course_hub(context):
    with patch("courses.views.list_courses", return_value=[]) as list_courses:
        context.response = context.client.get(reverse("course_list"))
    context.canvas_calls = list_courses.call_count


@then("Canvas is not contacted")
def step_canvas_not_contacted(context):
    assert context.canvas_calls == 0


@then("the course hub says it cannot load courses right now")
def step_course_hub_unavailable(context):
    assert b"Unable to load your courses" in context.response.content
