"""Request-level tests for shared login rate limiting."""
from datetime import timedelta
from unittest.mock import patch

import pytest
from django.contrib.auth import get_user_model
from django.test import Client, TestCase
from django.urls import reverse
from django.utils import timezone
from axes.models import AccessFailureLog, AccessLog

from accounts.login_rate_limit import LoginRateLimitHandler

LOGIN_FAILURE_MESSAGE = (
    "Unable to sign in. Check your username and password, or try again later."
)


@pytest.mark.integration
class LoginRateLimitTests(TestCase):
    """Login limits apply across the student and admin authentication flows."""

    def setUp(self):
        self.next_address = 1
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

    def test_overlong_usernames_are_generic_and_count_toward_ip_limit(self):
        """Oversized usernames follow normal Axes handling on both surfaces."""
        login_paths = ["/accounts/login/", reverse("admin:login")]
        source_ip = "198.51.100.88"

        # Test one-over-limit inputs: 151 for Django's 150 and 256 for Axes' 255.
        for attempt in range(15):
            client = Client()
            username_length = 151 if attempt % 2 == 0 else 256
            username_prefix = f"oversized-{attempt}-"
            response = client.post(
                login_paths[attempt % len(login_paths)],
                {
                    "username": username_prefix
                    + ("x" * (username_length - len(username_prefix))),
                    "password": "wrong-password",
                },
                REMOTE_ADDR=source_ip,
            )
            self.assertEqual(response.status_code, 200)
            self.assertContains(response, LOGIN_FAILURE_MESSAGE)
            self.assertIsNotNone(response.context)
            form = response.context["form"]
            self.assertEqual(
                tuple(form.non_field_errors()), (LOGIN_FAILURE_MESSAGE,)
            )
            self.assertFalse(any(field != "__all__" for field in form.errors))
            self.assertNotIn("_auth_user_id", client.session)

        failures = AccessFailureLog.objects.filter(ip_address=source_ip)
        logged_usernames = set(failures.values_list("username", flat=True))
        self.assertEqual(failures.count(), 15)
        self.assertEqual(len(logged_usernames), 15)
        self.assertTrue(all(name.startswith("oversized-") for name in logged_usernames))

        client = Client()
        response = client.post(
            "/accounts/login/",
            {"username": self.user.username, "password": "s3cure-Pass-99"},
            REMOTE_ADDR=source_ip,
        )
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, LOGIN_FAILURE_MESSAGE)
        self.assertNotIn("_auth_user_id", client.session)

    def _post_login(self, path, username, password):
        """Submit credentials from a unique deterministic test IP."""
        address = f"203.0.113.{self.next_address}"
        self.next_address += 1
        client = Client()
        response = client.post(
            path,
            {"username": username, "password": password},
            REMOTE_ADDR=address,
        )
        return client, response

    def _failure_signature(self, response):
        """Assert and describe the exact generic failed-login response."""
        self.assertEqual(response.status_code, 200)
        self.assertIsNotNone(response.context)
        self.assertContains(response, LOGIN_FAILURE_MESSAGE)
        form = response.context["form"]
        self.assertEqual(tuple(form.non_field_errors()), (LOGIN_FAILURE_MESSAGE,))
        self.assertFalse(any(field != "__all__" for field in form.errors))
        return (
            response.status_code,
            tuple(template.name for template in response.templates),
            tuple(form.non_field_errors()),
        )

    def _assert_failed_login(self, path, username, password):
        """Assert credentials fail without creating an authenticated session."""
        client, response = self._post_login(path, username, password)
        self.assertNotIn("_auth_user_id", client.session)
        return self._failure_signature(response)

    def test_limited_and_failed_logins_are_indistinguishable(self):
        """Every failed or limited login displays the same exact message."""
        login_paths = ["/accounts/login/", reverse("admin:login")]
        baselines = {}

        for login_path in login_paths:
            existing = self._assert_failed_login(
                login_path, self.user.username, "wrong-password"
            )
            unknown = self._assert_failed_login(
                login_path, "unknown-account", "wrong-password"
            )
            blank = self._assert_failed_login(login_path, "", "wrong-password")
            self.assertEqual(existing, unknown)
            self.assertEqual(existing, blank)
            baselines[login_path] = {
                "existing": existing,
                "unknown": unknown,
            }

        for attempt in range(3):
            login_path = login_paths[attempt % len(login_paths)]
            self.assertEqual(
                self._assert_failed_login(
                    login_path, self.user.username, "wrong-password"
                ),
                baselines[login_path]["existing"],
            )

        for login_path in login_paths:
            self.assertEqual(
                self._assert_failed_login(
                    login_path, self.user.username, "s3cure-Pass-99"
                ),
                baselines[login_path]["existing"],
            )

        for attempt in range(3):
            login_path = login_paths[attempt % len(login_paths)]
            self.assertEqual(
                self._assert_failed_login(
                    login_path, "unknown-account", "wrong-password"
                ),
                baselines[login_path]["unknown"],
            )

        for login_path in login_paths:
            self.assertEqual(
                self._assert_failed_login(
                    login_path, "unknown-account", "wrong-password"
                ),
                baselines[login_path]["unknown"],
            )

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
            self.assertTrue(
                AccessLog.objects.filter(username=self.user.username).exists()
            )
            self.assertEqual(
                LoginRateLimitHandler().get_failure_counts(
                    response.wsgi_request, {"username": self.user.username}
                ),
                (0, 14),
            )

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

    def test_blank_passwords_count_across_ips_and_login_surfaces(self):
        """Missing passwords count once per request toward the account limit."""
        login_paths = ["/accounts/login/", reverse("admin:login")]

        for attempt in range(5):
            client = Client()
            response = client.post(
                login_paths[attempt % len(login_paths)],
                {"username": self.user.username, "password": ""},
                REMOTE_ADDR=f"203.0.113.{attempt + 1}",
            )
            self._failure_signature(response)
            self.assertNotIn("_auth_user_id", client.session)
            self.assertEqual(
                AccessFailureLog.objects.filter(username=self.user.username).count(),
                attempt + 1,
            )

        client = Client()
        response = client.post(
            "/accounts/login/",
            {"username": self.user.username, "password": "s3cure-Pass-99"},
            REMOTE_ADDR="203.0.113.6",
        )
        self._failure_signature(response)
        self.assertNotIn("_auth_user_id", client.session)

    def test_both_blank_credentials_are_recorded_on_each_login_surface(self):
        """Empty credentials produce one failure and the generic error."""
        for attempt, login_path in enumerate(
            ("/accounts/login/", reverse("admin:login")), start=1
        ):
            client = Client()
            response = client.post(
                login_path,
                {"username": "", "password": ""},
                REMOTE_ADDR=f"203.0.113.{attempt}",
            )
            self._failure_signature(response)
            self.assertNotIn("_auth_user_id", client.session)
            self.assertEqual(
                AccessFailureLog.objects.filter(username="").count(), attempt
            )
