"""Tests for non-disclosing registration feedback and registration throttling."""
import html
from unittest.mock import patch

import pytest
from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.db import IntegrityError
from django.test import TestCase, override_settings
from django.urls import reverse

User = get_user_model()

VALID_PASSWORD = "Valid-Reg-Pass-2026!"
OTHER_PASSWORD = "Other-Reg-Pass-2026!"
EXPECTED_THROTTLE_MESSAGE = "Too many registration attempts. Try again later."


@pytest.mark.integration
class RegistrationPrivacyTests(TestCase):
    """Registration responses must not disclose whether a username is taken."""

    def setUp(self):
        self.existing_user = User.objects.create_user(
            username="Alice", password=VALID_PASSWORD
        )

    def _register(self, username, password=OTHER_PASSWORD, password2=None, **extra):
        return self.client.post(
            reverse("register"),
            {
                "username": username,
                "password1": password,
                "password2": password if password2 is None else password2,
            },
            **extra,
        )

    def test_existing_and_available_usernames_receive_indistinguishable_responses(self):
        """Available, exact duplicate, and case-variant duplicate give identical feedback."""
        available = self._register("brandnew", follow=True)
        exact_duplicate = self._register("Alice", follow=True)
        case_duplicate = self._register("alice", follow=True)

        for response in (available, exact_duplicate, case_duplicate):
            self.assertEqual(response.redirect_chain, [(reverse("login"), 302)])
            self.assertEqual(response.status_code, 200)

        available_messages = [str(m) for m in available.context["messages"]]
        exact_messages = [str(m) for m in exact_duplicate.context["messages"]]
        case_messages = [str(m) for m in case_duplicate.context["messages"]]

        self.assertTrue(available_messages)
        self.assertEqual(exact_messages, available_messages)
        self.assertEqual(case_messages, available_messages)
        self.assertIn(available_messages[0], html.unescape(available.content.decode()))
        self.assertIn(exact_messages[0], html.unescape(exact_duplicate.content.decode()))
        self.assertIn(case_messages[0], html.unescape(case_duplicate.content.decode()))

        for response in (exact_duplicate, case_duplicate):
            body = response.content.decode().lower()
            self.assertNotIn("already exists", body)

    def test_duplicate_submission_creates_no_user_and_preserves_password(self):
        """Duplicate registration (including case variants) leaves existing users untouched."""
        initial_count = User.objects.count()

        self._register("Alice", password=OTHER_PASSWORD)
        self._register("ALICE", password=OTHER_PASSWORD)

        self.assertEqual(User.objects.count(), initial_count)
        self.existing_user.refresh_from_db()
        self.assertTrue(self.existing_user.check_password(VALID_PASSWORD))
        self.assertFalse(self.existing_user.check_password(OTHER_PASSWORD))

    def test_duplicate_username_with_weak_password_shows_only_password_errors(self):
        """Other validation errors render normally without revealing username existence."""
        for username in ("Alice", "alice"):
            with self.subTest(username=username):
                response = self._register(username, password="password")

                self.assertEqual(response.status_code, 200)
                body = response.content.decode().lower()
                self.assertNotIn("already exists", body)
                self.assertTrue(response.context["form"].errors)
                self.assertNotIn("username", response.context["form"].errors)

    def test_valid_registration_creates_account_that_can_log_in(self):
        """Valid registration for an available username still produces a usable account."""
        register_response = self._register("newstudent", password=OTHER_PASSWORD)
        self.assertRedirects(register_response, reverse("login"))

        login_response = self.client.post(
            reverse("login"),
            {"username": "newstudent", "password": OTHER_PASSWORD},
        )
        self.assertEqual(login_response.status_code, 302)
        self.assertIn("_auth_user_id", self.client.session)

    def test_duplicate_registration_performs_password_hashing_for_timing_parity(self):
        """The duplicate path hashes the submitted password to match creation work."""
        with patch("accounts.views.make_password") as mock_hash:
            response = self._register("alice", password=OTHER_PASSWORD)

        self.assertRedirects(response, reverse("login"))
        mock_hash.assert_called_once_with(OTHER_PASSWORD)

    def test_concurrent_integrity_error_is_handled_as_duplicate_path(self):
        """A database uniqueness race returns the same redirect instead of a 500."""
        with patch(
            "accounts.forms.RegistrationForm.save",
            side_effect=IntegrityError("UNIQUE constraint failed: auth_user.username"),
        ):
            response = self._register("raceduser", follow=True)

        self.assertEqual(response.redirect_chain, [(reverse("login"), 302)])
        self.assertEqual(response.status_code, 200)
        self.assertTrue(list(response.context["messages"]))


@pytest.mark.integration
@override_settings(
    CACHES=settings.LOCMEM_CACHE,
    REGISTRATION_ATTEMPT_LIMIT=3,
    REGISTRATION_ATTEMPT_WINDOW_SECONDS=60,
)
class RegistrationThrottleTests(TestCase):
    """Repeated registration POSTs from one IP are throttled at the configured limit."""

    def setUp(self):
        cache.clear()

    def tearDown(self):
        cache.clear()

    def _register(self, username, ip_address="198.51.100.10"):
        return self.client.post(
            reverse("register"),
            {
                "username": username,
                "password1": VALID_PASSWORD,
                "password2": VALID_PASSWORD,
            },
            REMOTE_ADDR=ip_address,
        )

    def test_attempts_up_to_limit_succeed_and_next_is_refused(self):
        """Attempts up to the limit work; the next is refused and creates no user."""
        for index in range(3):
            response = self._register(f"student{index}")
            self.assertRedirects(response, reverse("login"))

        blocked = self._register("student_blocked")
        self.assertEqual(blocked.status_code, 429)
        self.assertIn(EXPECTED_THROTTLE_MESSAGE, blocked.content.decode())
        self.assertFalse(User.objects.filter(username="student_blocked").exists())

    def test_throttle_is_scoped_per_client_ip(self):
        """Reaching the limit from one IP does not block a different client IP."""
        for index in range(3):
            self._register(f"ip1_user{index}", ip_address="198.51.100.20")

        blocked = self._register("ip1_blocked", ip_address="198.51.100.20")
        other_ip = self._register("ip2_user", ip_address="198.51.100.21")

        self.assertEqual(blocked.status_code, 429)
        self.assertRedirects(other_ip, reverse("login"))
        self.assertTrue(User.objects.filter(username="ip2_user").exists())

    def test_get_requests_do_not_consume_registration_attempts(self):
        """Viewing the registration page does not count toward the POST limit."""
        for _ in range(5):
            response = self.client.get(reverse("register"), REMOTE_ADDR="198.51.100.30")
            self.assertEqual(response.status_code, 200)

        post_response = self._register("after_gets", ip_address="198.51.100.30")
        self.assertRedirects(post_response, reverse("login"))
