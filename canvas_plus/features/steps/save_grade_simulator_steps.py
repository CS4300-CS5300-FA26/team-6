"""Behavior steps for saving my Grade Simulator setup."""
# pylint: disable=import-error,missing-function-docstring,not-callable
from behave import given, then, when
from django.contrib.auth import get_user_model
from django.test import Client

from accounts.canvas_client import CanvasAPIError
from accounts.models import CanvasConnection
from features.steps.adjust_assignments_steps import post
from features.steps.grade_sandbox_steps import sandbox_course, shown, slider, step_open_sandbox


def change_my_sandbox(context):
    sandbox_course(context)
    step_open_sandbox(context)
    post(context, {"score-12": "100"})  # the final, lowered from 200


def save(context):
    post(context, {"action": "save"})


def come_back(context):
    """A new sign-in, so nothing is left in my session."""
    context.client.logout()
    context.client.force_login(context.connection.user)
    context.response = context.client.get(context.sandbox_url)


@given("I changed my sandbox")
def step_changed(context):
    change_my_sandbox(context)


@given("I changed my sandbox and saved")
@given("I saved my setup")
@given("I have a saved setup")
def step_changed_and_saved(context):
    change_my_sandbox(context)
    save(context)


@given("another student saved a setup for the same course")
def step_another_student_saved(context):
    sandbox_course(context)
    step_open_sandbox(context)
    other = get_user_model().objects.create_user(username="other-student")
    connection = CanvasConnection(user=other, canvas_url="https://canvas.example.edu")
    connection.set_token("other-fake-behave-canvas-token")
    connection.save()
    client = Client()
    client.force_login(other)
    client.get(context.sandbox_url)
    saved = client.post(context.sandbox_url, {"score-12": "100", "action": "save"},
                        HTTP_HX_REQUEST="true")
    assert "Saved" in saved.content.decode(), "Their setup wasn't saved"


@when("I open the grade sandbox later")
def step_open_later(context):
    come_back(context)


@when("Canvas can't send my assignments")
def step_canvas_down_later(context):
    context.canvas_groups.side_effect = CanvasAPIError("Down")
    come_back(context)


@when("I reset to Canvas and confirm")
def step_reset_to_canvas(context):
    # The browser asks first (hx-confirm); confirming sends the click
    post(context, {"action": "reset-all"})


@then("my saved setup is deleted and I see what Canvas has")
def step_save_deleted(context):
    see_canvas(context)
    come_back(context)
    see_canvas(context)


def see_canvas(context):
    """Canvas's score for the final, with nothing saved to say anything about."""
    assert slider(context, "Final")["value"] == "200"
    assert shown(context, id="save-status") == ""


@then("I see my saved setup")
def step_see_saved_setup(context):
    assert slider(context, "Final")["value"] == "100"
    assert shown(context, id="save-status") == "Saved"


@then("my saved setup is still there next time")
def step_still_there(context):
    context.canvas_groups.side_effect = None
    come_back(context)
    step_see_saved_setup(context)


@then("I don't see their setup")
def step_not_their_setup(context):
    assert slider(context, "Final")["value"] == "200"
    assert shown(context, id="save-status") == ""
