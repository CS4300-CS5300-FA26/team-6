"""Steps for the shared student/admin login rate-limit journey."""
# Behave dynamically invokes decorated steps; pylint cannot infer its decorators
# or the runtime attributes Behave adds to context. Step sentences serve as docs.
# pylint: disable=not-callable,missing-function-docstring,no-member
from datetime import timedelta
from unittest.mock import patch

from behave import given, then, when
from django.contrib.auth import get_user_model
from django.test import Client
from django.urls import reverse
from django.utils import timezone

GENERIC_LOGIN_MESSAGE = (
    "Unable to sign in. Check your username and password, or try again later."
)
LOGIN_PASSWORD = "Rate-Limit-Pass-123"
LOGIN_IP = "192.0.2.145"


@given("an administrator account exists for the rate-limit journey")
def step_rate_limit_admin_exists(context):
    context.rate_limit_user = get_user_model().objects.create_user(
        username="rate-limit-admin",
        password=LOGIN_PASSWORD,
        is_staff=True,
        is_superuser=True,
    )
    context.rate_limit_client = Client()
    context.rate_limit_time = [timezone.now()]
    context.rate_limit_clock = patch(
        "django.utils.timezone.now",
        side_effect=lambda: context.rate_limit_time[0],
    )
    context.rate_limit_clock.start()
    context.add_cleanup(context.rate_limit_clock.stop)


@given("five failed sign-in attempts reach the student login limit")
def step_reach_student_login_limit(context):
    context.rate_limit_trigger_responses = []
    for _ in range(5):
        response = context.rate_limit_client.post(
            reverse("login"),
            {"username": context.rate_limit_user.username, "password": "wrong"},
            REMOTE_ADDR=LOGIN_IP,
        )
        context.rate_limit_trigger_responses.append(response)


@when(
    "invalid and valid credentials are submitted to the admin login during cool-off"
)
def step_try_admin_during_cooloff(context):
    context.rate_limit_blocked = []
    for password in ("wrong", LOGIN_PASSWORD):
        client = Client()
        response = client.post(
            reverse("admin:login"),
            {"username": context.rate_limit_user.username, "password": password},
            REMOTE_ADDR=LOGIN_IP,
        )
        context.rate_limit_blocked.append((client, response))


@then("both blocked responses show the generic login message")
def step_both_blocked_responses_are_generic(context):
    for _, response in context.rate_limit_blocked:
        assert response.status_code == 200
        assert GENERIC_LOGIN_MESSAGE in response.content.decode()


@then("neither blocked attempt creates an authenticated session")
def step_blocked_attempts_remain_logged_out(context):
    for client, _ in context.rate_limit_blocked:
        assert "_auth_user_id" not in client.session


@when("the 15-minute cool-off has passed")
def step_advance_past_cooloff(context):
    context.rate_limit_time[0] += timedelta(minutes=15, seconds=1)


@when("valid credentials are submitted to the admin login")
def step_submit_valid_admin_credentials(context):
    context.rate_limit_success_client = Client()
    context.rate_limit_success_response = context.rate_limit_success_client.post(
        reverse("admin:login"),
        {
            "username": context.rate_limit_user.username,
            "password": LOGIN_PASSWORD,
        },
        REMOTE_ADDR=LOGIN_IP,
    )


@then("the administrator signs in successfully")
def step_admin_signin_succeeds(context):
    assert context.rate_limit_success_response.status_code == 302
    assert "_auth_user_id" in context.rate_limit_success_client.session
