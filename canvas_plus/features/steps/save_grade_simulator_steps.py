"""Behavior steps for saving my Grade Simulator setup."""
# pylint: disable=not-callable  # behave sets given/when/then at import; pylint sees placeholders
# pylint: disable=missing-function-docstring  # each step's decorator sentence documents it
from copy import deepcopy

from behave import given, then, when
from bs4 import BeautifulSoup
from django.contrib.auth import get_user_model
from django.test import Client

from accounts.canvas_client import CanvasAPIError
from accounts.models import CanvasConnection
from features.steps.adjust_assignments_steps import post
from features.steps.grade_sandbox_steps import (STARTING_COURSE, assignment, sandbox_course,
                                                shown, slider, step_open_sandbox)


def change_my_sandbox(context):
    sandbox_course(context)
    step_open_sandbox(context)
    post(context, {"weight-1": "70", "action": "weight-1"})  # exams, raised from 60%
    post(context, {"score-12": "100"})  # the final, lowered from 200


def canvas_changes(context, change):
    """Canvas changes my course's categories and assignments, then I come back."""
    groups = deepcopy(STARTING_COURSE)
    change(groups[0])  # exams: the midterm, then the final
    context.canvas_groups.return_value = groups
    come_back(context)


def notes(context):
    page = BeautifulSoup(context.response.content, "html.parser")
    return [note.get_text(" ", strip=True) for note in page.select("#canvas-notes p")]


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


@when("Canvas posts a real grade I had a what-if for")
def step_canvas_grades_final(context):
    def graded(exams):
        exams["assignments"][1]["submission"]["score"] = 150
    canvas_changes(context, graded)


@when("Canvas adds an assignment")
def step_canvas_adds(context):
    canvas_changes(context, lambda exams: exams["assignments"].append(
        assignment(13, "Project", 50)))


@when("Canvas removes an assignment I saved")
def step_canvas_removes(context):
    canvas_changes(context, lambda exams: exams["assignments"].pop(1))


@when("Canvas changes a category's weight")
def step_canvas_reweights(context):
    canvas_changes(context, lambda exams: exams.update(group_weight=50))


@then("my real grade replaces the what-if, locked, with a note")
def step_real_grade_replaces(context):
    final = slider(context, "Final")
    assert final["value"] == "150" and final.has_attr("disabled")
    assert notes(context) == ["Final changed in Canvas, so it's back to what Canvas has."]


@then("it appears in its category at full marks")
def step_appears_at_full_marks(context):
    exams = BeautifulSoup(context.response.content, "html.parser").find(
        "section", attrs={"aria-labelledby": "category-1"})
    project = exams.find("input", attrs={"aria-label": "Score for Project"})
    assert project is not None and project["value"] == "50"


@then("it's gone, with a note")
def step_gone_with_note(context):
    assert "Score for Final" not in context.response.content.decode()
    assert notes(context) == ["Final was removed from Canvas, so it's gone."]


@then("my weight is kept, with a note")
def step_weight_kept(context):
    weight = BeautifulSoup(context.response.content, "html.parser").find(
        "input", attrs={"name": "weight-1"})
    assert weight["value"] == "70"
    assert notes(context) == ["Canvas changed Exams's weight to 50%. Your 70% is kept."]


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
