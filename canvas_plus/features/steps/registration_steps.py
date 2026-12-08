"""Steps for the non-disclosing account registration journey."""
# Behave dynamically invokes decorated steps; pylint cannot infer its decorators
# or the runtime attributes Behave adds to context. Step sentences serve as docs.
# pylint: disable=not-callable,missing-function-docstring,no-member
import html
import re

from behave import given, then, when
from django.conf import settings
from django.contrib.auth import get_user_model
from django.test import Client
from django.urls import reverse

EXISTING_PASSWORD = "Original-Pass-2026!"
NEW_PASSWORD = "Fresh-Reg-Pass-2026!"


def _solve_challenge(response):
    label = response.context["form"].fields["challenge_answer"].label
    match = re.search(r"(\d+)\s*\+\s*(\d+)", label)
    assert match, f"Expected arithmetic challenge prompt, got: {label!r}"
    return str(int(match.group(1)) + int(match.group(2)))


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


@given("a visitor has already made repeated registration attempts")
def step_visitor_made_repeated_attempts(context):
    context.visitor_client = Client()
    context.visitor_ip = "198.51.100.70"
    for index in range(settings.REGISTRATION_CHALLENGE_AFTER):
        context.visitor_client.post(
            reverse("register"),
            {
                "username": f"warmup_user_{index}",
                "password1": NEW_PASSWORD,
                "password2": NEW_PASSWORD,
            },
            REMOTE_ADDR=context.visitor_ip,
        )
    context.challenge_page = context.visitor_client.get(
        reverse("register"),
        REMOTE_ADDR=context.visitor_ip,
    )
    assert "challenge_answer" in context.challenge_page.context["form"].fields


@when('the visitor submits a wrong verification answer for username "{username}"')
def step_submit_wrong_challenge_answer(context, username):
    wrong_answer = str(int(_solve_challenge(context.challenge_page)) + 1)
    context.failure_response = context.visitor_client.post(
        reverse("register"),
        {
            "username": username,
            "password1": NEW_PASSWORD,
            "password2": NEW_PASSWORD,
            "challenge_answer": wrong_answer,
        },
        REMOTE_ADDR=context.visitor_ip,
    )


@then('no account is created for "{username}"')
def step_no_account_created(_context, username):
    assert not get_user_model().objects.filter(username__iexact=username).exists()


@then(
    "the visitor is asked a new verification question "
    "without revealing whether the username is taken"
)
def step_asked_new_question_without_hint(context):
    response = context.failure_response
    assert response.status_code == 200
    form = response.context["form"]
    assert list(form.errors.keys()) == ["challenge_answer"]
    assert "username" not in form.errors
    assert "already exists" not in response.content.decode().lower()
    _solve_challenge(response)


@given("a visitor has reached the registration attempt limit")
def step_visitor_reached_attempt_limit(context):
    context.visitor_client = Client()
    context.visitor_ip = "198.51.100.71"
    for index in range(settings.REGISTRATION_ATTEMPT_LIMIT):
        context.visitor_client.post(
            reverse("register"),
            {
                "username": f"limit_warmup_{index}",
                "password1": NEW_PASSWORD,
                "password2": NEW_PASSWORD,
            },
            REMOTE_ADDR=context.visitor_ip,
        )


@when('the visitor tries to register with username "{username}"')
def step_visitor_tries_to_register(context, username):
    context.failure_response = context.visitor_client.post(
        reverse("register"),
        {
            "username": username,
            "password1": NEW_PASSWORD,
            "password2": NEW_PASSWORD,
        },
        REMOTE_ADDR=context.visitor_ip,
    )


@then("registration is refused for too many attempts")
def step_registration_refused_for_too_many_attempts(context):
    assert context.failure_response.status_code == 429
    assert (
        "too many registration attempts"
        in context.failure_response.content.decode().lower()
    )
