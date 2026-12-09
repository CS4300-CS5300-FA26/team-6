"""Executable issue #185 scenarios: password change, Canvas disconnect, account deletion."""
# pylint: disable=not-callable  # behave sets given/when/then at import; pylint sees placeholders
# pylint: disable=missing-function-docstring  # each step's decorator sentence documents it

import shutil
import tempfile

from behave import given, when, then
from cryptography.fernet import Fernet
from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client, override_settings
from django.urls import reverse

from accounts.models import CanvasConnection
from assignments.models import StudyFile

PASSWORD = "Old-Pass-for-185!"
NEW_PASSWORD = "Brand-New-Pass-185?"


@given("I am a signed-in student with a saved Canvas connection")
def step_signed_in_with_connection(context):
    media_root = tempfile.mkdtemp()
    context.add_cleanup(shutil.rmtree, media_root, ignore_errors=True)
    configured = override_settings(
        MEDIA_ROOT=media_root,
        CANVAS_BASE_URL="https://canvas.example.edu",
        CANVAS_TOKEN_ENCRYPTION_KEY=Fernet.generate_key().decode(),
    )
    configured.enable()
    context.add_cleanup(configured.disable)
    context.user = get_user_model().objects.create_user("privacy-student", password=PASSWORD)
    connection = CanvasConnection(user=context.user, canvas_url="https://canvas.example.edu")
    connection.set_token("fake-behave-token-AB12")
    connection.save()
    context.client = Client()
    context.client.force_login(context.user)


@given("I have uploaded a study file")
def step_uploaded_file(context):
    context.study_file = StudyFile.objects.create(
        user=context.user,
        file=SimpleUploadedFile("notes.pdf", b"%PDF-1.4 notes"),
        original_name="notes.pdf",
        size=14,
    )
    context.stored_name = context.study_file.file.name
    assert context.study_file.file.storage.exists(context.stored_name)


@when("I change my password from the settings page")
def step_change_password(context):
    assert reverse("password_change") in context.client.get(reverse("settings")).content.decode()
    context.response = context.client.post(reverse("password_change"), {
        "old_password": PASSWORD,
        "new_password1": NEW_PASSWORD,
        "new_password2": NEW_PASSWORD,
    }, follow=True)


@then("I can sign in with my new password")
def step_sign_in_new_password(_context):
    assert Client().login(username="privacy-student", password=NEW_PASSWORD)


@when('I open "Disconnect Canvas" from the settings page')
def step_open_disconnect(context):
    assert reverse("disconnect_canvas") in context.client.get(reverse("settings")).content.decode()
    context.response = context.client.get(reverse("disconnect_canvas"))


@then("my Canvas connection is still saved")
def step_connection_saved(context):
    assert CanvasConnection.objects.filter(user=context.user).exists()


@when("I confirm disconnecting Canvas")
def step_confirm_disconnect(context):
    context.response = context.client.post(reverse("disconnect_canvas"), follow=True)


@then("my Canvas connection and encrypted token are gone")
def step_connection_gone(context):
    assert not CanvasConnection.objects.filter(user=context.user).exists()


@when("I open the courses page")
def step_open_courses(context):
    context.response = context.client.get(reverse("course_list"))


@when("I confirm deleting my account with my password")
def step_confirm_delete(context):
    context.response = context.client.post(
        reverse("delete_account"), {"password": PASSWORD, "confirm": "on"}, follow=True,
    )


@then("my account, Canvas connection, and uploaded file are gone")
def step_account_gone(context):
    user_id = context.user.pk
    assert not get_user_model().objects.filter(pk=user_id).exists()
    assert not CanvasConnection.objects.filter(user_id=user_id).exists()
    assert not StudyFile.objects.filter(user_id=user_id).exists()
    assert not context.study_file.file.storage.exists(context.stored_name)


@when("I try to delete my account with the wrong password")
def step_delete_wrong_password(context):
    context.response = context.client.post(
        reverse("delete_account"), {"password": "not-my-password", "confirm": "on"},
    )
    assert context.response.status_code == 200


@then("my account, Canvas connection, and uploaded file are still saved")
def step_account_kept(context):
    assert get_user_model().objects.filter(pk=context.user.pk).exists()
    assert CanvasConnection.objects.filter(user=context.user).exists()
    assert StudyFile.objects.filter(pk=context.study_file.pk).exists()
    assert context.study_file.file.storage.exists(context.stored_name)
