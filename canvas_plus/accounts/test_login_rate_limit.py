"""Request-level tests for shared login rate limiting."""
import pytest
from django.contrib.auth import get_user_model
from django.test import Client, TestCase
from django.urls import reverse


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