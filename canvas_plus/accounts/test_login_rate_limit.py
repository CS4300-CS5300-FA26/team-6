"""Request-level tests for shared login rate limiting."""
from datetime import timedelta
from unittest.mock import patch

import pytest
from django.contrib.auth import get_user_model
from django.test import Client, TestCase
from django.urls import reverse
from django.utils import timezone
from axes.models import AccessFailureLog

from accounts.login_rate_limit import LoginRateLimitHandler

LOGIN_FAILURE_MESSAGE = (
    "Unable to sign in. Check your username and password, or try again later."
)


@pytest.mark.integration
class LoginRateLimitTests(TestCase):
    """Login limits apply across the student and admin authentication flows."""

    def setUp(self):
        self.user = get_user_model().objects.create_user(
            username="shared-account",
            password="s3cure-Pass-99",
            is_staff=True,
            is_superuser=True,
        )

    def test_account_limit_aggregates_across_ips_and_login_surfaces(self):
        """Five failures for one account on either surface block a valid login."""
        client = Client()
        login_paths = [
            "/accounts/login/",
            reverse("admin:login"),
            "/accounts/login/",
            reverse("admin:login"),
            "/accounts/login/",
        ]

        for attempt, login_path in enumerate(login_paths, start=1):
            response = client.post(
                login_path,
                {"username": self.user.username, "password": "wrong-password"},
                REMOTE_ADDR=f"192.0.2.{attempt}",
            )
            self.assertEqual(response.status_code, 200)

        response = client.post(
            "/accounts/login/",
            {"username": self.user.username, "password": "s3cure-Pass-99"},
            REMOTE_ADDR="192.0.2.6",
        )

        self.assertNotIn("_auth_user_id", client.session)

    def test_ip_limit_aggregates_across_usernames_and_login_surfaces(self):
        """Fifteen failures from one IP block a valid login for another account."""
        client = Client()
        login_paths = ["/accounts/login/", reverse("admin:login")]

        for attempt in range(15):
            response = client.post(
                login_paths[attempt % len(login_paths)],
                {
                    "username": f"unknown-account-{attempt}",
                    "password": "wrong-password",
                },
                REMOTE_ADDR="198.51.100.27",
            )
            self.assertEqual(response.status_code, 200)

        response = client.post(
            "/accounts/login/",
            {"username": self.user.username, "password": "s3cure-Pass-99"},
            REMOTE_ADDR="198.51.100.27",
        )

        self.assertNotIn("_auth_user_id", client.session)

    def test_limited_and_failed_logins_are_indistinguishable(self):  # pylint: disable=too-many-locals
        """Every failed or limited login displays the same exact message."""
        login_paths = ["/accounts/login/", reverse("admin:login")]
        addresses = (f"203.0.113.{octet}" for octet in range(1, 100))

        def post_login(path, username, password):
            client = Client()
            response = client.post(
                path,
                {"username": username, "password": password},
                REMOTE_ADDR=next(addresses),
            )
            return client, response

        def failure_signature(response):
            self.assertEqual(response.status_code, 200)
            self.assertIsNotNone(response.context)
            self.assertContains(response, LOGIN_FAILURE_MESSAGE)
            form = response.context["form"]
            self.assertEqual(
                tuple(form.non_field_errors()), (LOGIN_FAILURE_MESSAGE,)
            )
            self.assertFalse(
                any(field != "__all__" for field in form.errors)
            )
            return (
                response.status_code,
                tuple(template.name for template in response.templates),
                tuple(form.non_field_errors()),
            )

        baselines = {}
        for login_path in login_paths:
            existing_client, existing_response = post_login(
                login_path, self.user.username, "wrong-password"
            )
            unknown_client, unknown_response = post_login(
                login_path, "unknown-account", "wrong-password"
            )
            blank_client, blank_response = post_login(login_path, "", "wrong-password")

            self.assertNotIn("_auth_user_id", existing_client.session)
            self.assertNotIn("_auth_user_id", unknown_client.session)
            self.assertNotIn("_auth_user_id", blank_client.session)

            existing_signature = failure_signature(existing_response)
            unknown_signature = failure_signature(unknown_response)
            blank_signature = failure_signature(blank_response)
            self.assertEqual(existing_signature, unknown_signature)
            self.assertEqual(existing_signature, blank_signature)
            baselines[login_path] = {
                "existing": existing_signature,
                "unknown": unknown_signature,
            }

        for attempt in range(3):
            login_path = login_paths[attempt % len(login_paths)]
            client, response = post_login(
                login_path, self.user.username, "wrong-password"
            )
            self.assertNotIn("_auth_user_id", client.session)
            self.assertEqual(failure_signature(response), baselines[login_path]["existing"])

        for login_path in login_paths:
            client, response = post_login(
                login_path, self.user.username, "s3cure-Pass-99"
            )
            self.assertNotIn("_auth_user_id", client.session)
            self.assertEqual(failure_signature(response), baselines[login_path]["existing"])

        for attempt in range(3):
            login_path = login_paths[attempt % len(login_paths)]
            client, response = post_login(login_path, "unknown-account", "wrong-password")
            self.assertNotIn("_auth_user_id", client.session)
            self.assertEqual(failure_signature(response), baselines[login_path]["unknown"])

        for login_path in login_paths:
            client, response = post_login(login_path, "unknown-account", "wrong-password")
            self.assertNotIn("_auth_user_id", client.session)
            self.assertEqual(failure_signature(response), baselines[login_path]["unknown"])

    def test_cooloff_blocks_without_extending_and_expires(self):
        """A blocked attempt cannot extend the fixed cool-off deadline."""
        current_time = [timezone.now()]
        login_path = "/accounts/login/"

        def post_login(username, password, address):
            client = Client()
            response = client.post(
                login_path,
                {"username": username, "password": password},
                REMOTE_ADDR=address,
            )
            return client, response

        def assert_blocked(client, response):
            self.assertEqual(response.status_code, 200)
            self.assertContains(response, LOGIN_FAILURE_MESSAGE)
            self.assertNotIn("Retry-After", response.headers)
            self.assertNotIn("_auth_user_id", client.session)

        with patch(
            "django.utils.timezone.now", side_effect=lambda: current_time[0]
        ), patch("time.sleep") as sleep_mock:
            for attempt in range(5):
                _, response = post_login(
                    self.user.username,
                    "wrong-password",
                    f"192.0.2.{attempt + 1}",
                )
                self.assertEqual(response.status_code, 200)

            current_time[0] += timedelta(minutes=14, seconds=59)
            for password in ("s3cure-Pass-99", "wrong-password"):
                client, response = post_login(
                    self.user.username, password, "192.0.2.6"
                )
                assert_blocked(client, response)

            current_time[0] += timedelta(seconds=1)
            client, response = post_login(
                self.user.username, "s3cure-Pass-99", "192.0.2.7"
            )
            self.assertEqual(response.status_code, 302)
            self.assertIn("_auth_user_id", client.session)
            self.assertNotIn("Retry-After", response.headers)

            for attempt in range(14):
                client, response = post_login(
                    f"unknown-after-cooloff-{attempt}",
                    "wrong-password",
                    "192.0.2.6",
                )
                self.assertEqual(response.status_code, 200)
                self.assertContains(response, LOGIN_FAILURE_MESSAGE)

            client, response = post_login(
                self.user.username, "s3cure-Pass-99", "192.0.2.6"
            )
            self.assertEqual(response.status_code, 302)
            self.assertIn("_auth_user_id", client.session)
            sleep_mock.assert_not_called()

    def test_success_clears_account_failures_but_preserves_ip_failures(self):
        """A successful login resets account failures, not source-IP failures."""
        current_time = [timezone.now()]
        shared_ip = "198.51.100.40"

        def post_login(username, password, address):
            client = Client()
            response = client.post(
                "/accounts/login/",
                {"username": username, "password": password},
                REMOTE_ADDR=address,
            )
            current_time[0] += timedelta(microseconds=1)
            return client, response

        with patch(
            "django.utils.timezone.now", side_effect=lambda: current_time[0]
        ):
            for attempt in range(4):
                _, response = post_login(
                    self.user.username,
                    "wrong-password",
                    f"192.0.2.{attempt + 1}",
                )
                self.assertEqual(response.status_code, 200)

            for attempt in range(14):
                _, response = post_login(
                    f"unknown-ip-account-{attempt}",
                    "wrong-password",
                    shared_ip,
                )
                self.assertEqual(response.status_code, 200)

            client, response = post_login(
                self.user.username, "s3cure-Pass-99", shared_ip
            )
            self.assertEqual(response.status_code, 302)
            self.assertIn("_auth_user_id", client.session)

            for attempt in range(4):
                _, response = post_login(
                    self.user.username,
                    "wrong-password",
                    f"203.0.113.{attempt + 1}",
                )
                self.assertEqual(response.status_code, 200)

            client, response = post_login(
                self.user.username,
                "s3cure-Pass-99",
                "203.0.113.5",
            )
            self.assertEqual(response.status_code, 302)
            self.assertIn("_auth_user_id", client.session)

            _, response = post_login(
                "another-unknown-account", "wrong-password", shared_ip
            )
            self.assertEqual(response.status_code, 200)

            client, response = post_login(
                self.user.username, "s3cure-Pass-99", shared_ip
            )
            self.assertEqual(response.status_code, 200)
            self.assertNotIn("_auth_user_id", client.session)

    def test_blank_usernames_count_across_ips_and_login_surfaces(self):
        """Blank usernames share the account counter and reach its threshold."""
        login_paths = ["/accounts/login/", reverse("admin:login")]
        last_response = None

        for attempt in range(5):
            client = Client()
            last_response = client.post(
                login_paths[attempt % len(login_paths)],
                {"username": "", "password": "wrong-password"},
                REMOTE_ADDR=f"203.0.113.{attempt + 1}",
            )
            self.assertEqual(last_response.status_code, 200)
            self.assertNotIn("_auth_user_id", client.session)

        self.assertEqual(
            AccessFailureLog.objects.filter(username="").count(), 5
        )
        self.assertTrue(
            LoginRateLimitHandler().is_locked(
                last_response.wsgi_request, {"username": ""}
            )
        )
