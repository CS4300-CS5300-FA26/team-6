"""Steps for the non-disclosing account registration journey."""
# Behave dynamically invokes decorated steps; pylint cannot infer its decorators
# or the runtime attributes Behave adds to context. Step sentences serve as docs.
# pylint: disable=not-callable,missing-function-docstring,no-member
import html

from behave import given, then, when
from django.contrib.auth import get_user_model
from django.test import Client
from django.urls import reverse

EXISTING_PASSWORD = "Original-Pass-2026!"
NEW_PASSWORD = "Fresh-Reg-Pass-2026!"


@given('an account already exists for username "{username}"')
def step_account_exists(context, username):
    context.existing_user = get_user_model().objects.create_user(
        username=username,
        password=EXISTING_PASSWORD,
    )
    context.registration_responses = {}


@when('a visitor registers with the available username "{username}"')
def step_register_available_username(context, username):
    client = Client()
    context.registration_responses["available"] = client.post(
        reverse("register"),
        {
            "username": username,
            "password1": NEW_PASSWORD,
            "password2": NEW_PASSWORD,
        },
        follow=True,
    )


@when('another visitor registers with the case-variant username "{username}"')
def step_register_case_variant_username(context, username):
    client = Client()
    context.registration_responses["duplicate"] = client.post(
        reverse("register"),
        {
            "username": username,
            "password1": NEW_PASSWORD,
            "password2": NEW_PASSWORD,
        },
        follow=True,
    )


@then("both visitors receive equivalent next-step registration feedback")
def step_both_receive_equivalent_feedback(context):
    available = context.registration_responses["available"]
    duplicate = context.registration_responses["duplicate"]

    assert available.redirect_chain == [(reverse("login"), 302)]
    assert duplicate.redirect_chain == [(reverse("login"), 302)]

    available_messages = [str(m) for m in available.context["messages"]]
    duplicate_messages = [str(m) for m in duplicate.context["messages"]]
    assert available_messages
    assert duplicate_messages == available_messages
    assert available_messages[0] in html.unescape(available.content.decode())
    assert duplicate_messages[0] in html.unescape(duplicate.content.decode())
    assert "already exists" not in duplicate.content.decode().lower()


@then('the existing "{username}" account keeps its original credentials')
def step_existing_keeps_original_credentials(_context, username):
    user = get_user_model().objects.get(username=username)
    assert user.check_password(EXISTING_PASSWORD)
    assert not user.check_password(NEW_PASSWORD)


@then('the new "{username}" account can sign in')
def step_new_account_can_sign_in(_context, username):
    client = Client()
    response = client.post(
        reverse("login"),
        {"username": username, "password": NEW_PASSWORD},
    )
    assert response.status_code == 302
    assert "_auth_user_id" in client.session
