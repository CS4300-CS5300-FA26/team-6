"""Tests for non-disclosing registration feedback and registration throttling."""
from datetime import timedelta
import html
import re
from unittest.mock import patch

import pytest
from django.contrib.auth import get_user_model
from django.db import IntegrityError, transaction
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from accounts.models import RegistrationAttempt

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

    def test_database_rejects_case_variant_duplicate_username(self):
        """The database enforces case-insensitive username uniqueness directly."""
        with transaction.atomic():
            with self.assertRaises(IntegrityError):
                User.objects.create_user(username="alice", password=OTHER_PASSWORD)

        self.assertEqual(User.objects.filter(username__iexact="alice").count(), 1)

    def test_case_variant_race_past_form_check_returns_standard_redirect(self):
        """If a case-variant duplicate races past clean_username, the DB index stops it cleanly."""
        with patch(
            "accounts.forms.RegistrationForm.clean_username",
            side_effect=lambda: "alice",
        ):
            response = self._register("alice", follow=True)

        self.assertEqual(response.redirect_chain, [(reverse("login"), 302)])
        self.assertEqual(response.status_code, 200)
        self.assertTrue(list(response.context["messages"]))
        self.assertEqual(User.objects.filter(username__iexact="alice").count(), 1)


@pytest.mark.integration
@override_settings(
    REGISTRATION_ATTEMPT_LIMIT=3,
    REGISTRATION_ATTEMPT_WINDOW_SECONDS=60,
)
class RegistrationThrottleTests(TestCase):
    """Repeated registration POSTs from one IP are throttled at the configured limit."""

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

    def test_attempts_outside_rolling_window_are_not_counted(self):
        """Attempts older than the rolling window do not block new registrations."""
        ip_address = "198.51.100.31"
        base_time = timezone.now()

        with patch("django.utils.timezone.now", return_value=base_time):
            for index in range(3):
                response = self._register(f"old_user{index}", ip_address=ip_address)
                self.assertRedirects(response, reverse("login"))
            blocked = self._register("blocked_in_window", ip_address=ip_address)
            self.assertEqual(blocked.status_code, 429)

        after_window = base_time + timedelta(seconds=61)
        with patch("django.utils.timezone.now", return_value=after_window):
            response = self._register("fresh_after_window", ip_address=ip_address)
            self.assertRedirects(response, reverse("login"))
            self.assertTrue(User.objects.filter(username="fresh_after_window").exists())

    def test_expired_attempt_rows_are_pruned_when_recording_new_attempt(self):
        """Recording a new attempt deletes persisted rows older than the window."""
        base_time = timezone.now()
        with patch("django.utils.timezone.now", return_value=base_time):
            self._register("stale_ip_user", ip_address="198.51.100.32")

        self.assertEqual(RegistrationAttempt.objects.count(), 1)

        after_window = base_time + timedelta(seconds=61)
        with patch("django.utils.timezone.now", return_value=after_window):
            self._register("new_ip_user", ip_address="198.51.100.33")

        self.assertFalse(
            RegistrationAttempt.objects.filter(ip_address="198.51.100.32").exists()
        )
        self.assertEqual(
            RegistrationAttempt.objects.filter(ip_address="198.51.100.33").count(), 1
        )


def _solve_challenge(response):
    """Extract and solve the arithmetic challenge from a rendered registration form."""
    label = response.context["form"].fields["challenge_answer"].label
    match = re.search(r"(\d+)\s*\+\s*(\d+)", label)
    if not match:
        raise AssertionError(f"Expected arithmetic challenge prompt, got: {label!r}")
    return str(int(match.group(1)) + int(match.group(2)))


@pytest.mark.integration
@override_settings(
    REGISTRATION_CHALLENGE_AFTER=2,
    REGISTRATION_ATTEMPT_LIMIT=10,
    REGISTRATION_ATTEMPT_WINDOW_SECONDS=60,
)
class RegistrationChallengeTests(TestCase):
    """Repeated registration POSTs require a server-side challenge before the hard limit."""

    def setUp(self):
        self.existing_user = User.objects.create_user(
            username="Alice", password=VALID_PASSWORD
        )

    def _register(
        self,
        username,
        ip_address="198.51.100.50",
        password=OTHER_PASSWORD,
        challenge_answer=None,
        follow=False,
    ):
        payload = {
            "username": username,
            "password1": password,
            "password2": password,
        }
        if challenge_answer is not None:
            payload["challenge_answer"] = challenge_answer
        return self.client.post(
            reverse("register"),
            payload,
            follow=follow,
            REMOTE_ADDR=ip_address,
        )

    def _reach_threshold(self, ip_address="198.51.100.50", prefix="warmup"):
        for index in range(2):
            response = self._register(f"{prefix}_{index}", ip_address=ip_address)
            self.assertRedirects(response, reverse("login"))

    def test_below_threshold_shows_no_challenge_field(self):
        """Registration form omits the challenge until the IP reaches the threshold."""
        initial = self.client.get(reverse("register"), REMOTE_ADDR="198.51.100.51")
        self.assertNotIn("challenge_answer", initial.context["form"].fields)

        self._register("first_attempt", ip_address="198.51.100.51")
        after_one = self.client.get(reverse("register"), REMOTE_ADDR="198.51.100.51")
        self.assertNotIn("challenge_answer", after_one.context["form"].fields)

    def test_at_threshold_form_shows_challenge_without_hiding_answer_in_html(self):
        """At the threshold, GET shows a challenge and stores the answer server-side only."""
        self._reach_threshold(ip_address="198.51.100.52")

        page = self.client.get(reverse("register"), REMOTE_ADDR="198.51.100.52")
        self.assertEqual(page.status_code, 200)
        self.assertIn("challenge_answer", page.context["form"].fields)
        _solve_challenge(page)
        body = page.content.decode()
        self.assertNotIn('name="challenge_expected"', body)
        self.assertEqual(body.count('type="hidden"'), 1)  # only csrfmiddlewaretoken

    def test_correct_challenge_answer_allows_registration(self):
        """Solving the issued challenge lets an attempt at the threshold succeed."""
        self._reach_threshold(ip_address="198.51.100.53")

        page = self.client.get(reverse("register"), REMOTE_ADDR="198.51.100.53")
        answer = _solve_challenge(page)
        response = self._register(
            "solved_student",
            ip_address="198.51.100.53",
            challenge_answer=answer,
        )

        self.assertRedirects(response, reverse("login"))
        self.assertTrue(User.objects.filter(username="solved_student").exists())

    def test_wrong_missing_or_unissued_challenge_blocks_registration_and_reissues(self):
        """Wrong, missing, or unissued challenge fails on challenge only and issues a new one."""
        ip_address = "198.51.100.54"
        self._reach_threshold(ip_address=ip_address)

        # POST without ever loading the form (no answer in session)
        unissued = self._register(
            "no_session_user", ip_address=ip_address, challenge_answer="0"
        )
        self.assertEqual(unissued.status_code, 200)
        self.assertEqual(list(unissued.context["form"].errors.keys()), ["challenge_answer"])
        self.assertFalse(User.objects.filter(username="no_session_user").exists())
        # Re-rendered form provides a fresh challenge
        fresh_answer = _solve_challenge(unissued)

        # Wrong answer fails and creates no user
        wrong_answer = str(int(fresh_answer) + 1)
        wrong = self._register(
            "wrong_answer_user", ip_address=ip_address, challenge_answer=wrong_answer
        )
        self.assertEqual(wrong.status_code, 200)
        self.assertEqual(list(wrong.context["form"].errors.keys()), ["challenge_answer"])
        self.assertFalse(User.objects.filter(username="wrong_answer_user").exists())

        # Missing answer fails and creates no user
        missing = self._register("missing_answer_user", ip_address=ip_address)
        self.assertEqual(missing.status_code, 200)
        self.assertEqual(list(missing.context["form"].errors.keys()), ["challenge_answer"])
        self.assertFalse(User.objects.filter(username="missing_answer_user").exists())

        # Solving the newly issued challenge from the last re-render succeeds
        recovered = self._register(
            "recovered_user",
            ip_address=ip_address,
            challenge_answer=_solve_challenge(missing),
        )
        self.assertRedirects(recovered, reverse("login"))
        self.assertTrue(User.objects.filter(username="recovered_user").exists())

    def test_challenge_answer_cannot_be_reused(self):
        """A solved challenge answer is cleared immediately and cannot be replayed."""
        ip_address = "198.51.100.55"
        self._reach_threshold(ip_address=ip_address)

        page = self.client.get(reverse("register"), REMOTE_ADDR=ip_address)
        answer = _solve_challenge(page)

        first = self._register(
            "first_with_answer", ip_address=ip_address, challenge_answer=answer
        )
        self.assertRedirects(first, reverse("login"))

        replay = self._register(
            "replay_with_answer", ip_address=ip_address, challenge_answer=answer
        )
        self.assertEqual(replay.status_code, 200)
        self.assertEqual(list(replay.context["form"].errors.keys()), ["challenge_answer"])
        self.assertFalse(User.objects.filter(username="replay_with_answer").exists())

    def test_taken_and_available_usernames_behave_identically_under_challenge(self):
        """Both challenge failures and solved challenges hide whether a username exists."""
        ip_address = "198.51.100.56"
        self._reach_threshold(ip_address=ip_address)

        # Challenge failure: taken vs available give identical error keys and messages
        failure_errors = []
        for username in ("Alice", "alice", "brand_new_fail"):
            response = self._register(
                username, ip_address=ip_address, challenge_answer="999"
            )
            self.assertEqual(response.status_code, 200)
            self.assertEqual(
                list(response.context["form"].errors.keys()), ["challenge_answer"]
            )
            self.assertNotIn("already exists", response.content.decode().lower())
            failure_errors.append(list(response.context["form"].errors["challenge_answer"]))

        self.assertEqual(failure_errors[0], failure_errors[1])
        self.assertEqual(failure_errors[0], failure_errors[2])
        self.assertFalse(User.objects.filter(username="brand_new_fail").exists())

        # Solved challenge: taken vs available give identical redirect and message
        success_messages = []
        for username in ("Alice", "alice", "brand_new_pass"):
            page = self.client.get(reverse("register"), REMOTE_ADDR=ip_address)
            response = self._register(
                username,
                ip_address=ip_address,
                challenge_answer=_solve_challenge(page),
                follow=True,
            )
            self.assertEqual(response.redirect_chain, [(reverse("login"), 302)])
            self.assertNotIn("already exists", response.content.decode().lower())
            success_messages.append([str(m) for m in response.context["messages"]])

        self.assertEqual(success_messages[0], success_messages[1])
        self.assertEqual(success_messages[0], success_messages[2])
        self.assertTrue(User.objects.filter(username="brand_new_pass").exists())
        self.existing_user.refresh_from_db()
        self.assertTrue(self.existing_user.check_password(VALID_PASSWORD))

    @override_settings(
        REGISTRATION_CHALLENGE_AFTER=1,
        REGISTRATION_ATTEMPT_LIMIT=2,
    )
    def test_hard_throttle_limit_still_applies_above_challenge_threshold(self):
        """Passing the hard limit still returns HTTP 429 even with a solved challenge."""
        ip_address = "198.51.100.57"
        first = self._register("limit_one", ip_address=ip_address)
        self.assertRedirects(first, reverse("login"))

        page = self.client.get(reverse("register"), REMOTE_ADDR=ip_address)
        second = self._register(
            "limit_two", ip_address=ip_address, challenge_answer=_solve_challenge(page)
        )
        self.assertRedirects(second, reverse("login"))

        page = self.client.get(reverse("register"), REMOTE_ADDR=ip_address)
        blocked = self._register(
            "limit_three", ip_address=ip_address, challenge_answer=_solve_challenge(page)
        )
        self.assertEqual(blocked.status_code, 429)
        self.assertIn(EXPECTED_THROTTLE_MESSAGE, blocked.content.decode())
        self.assertFalse(User.objects.filter(username="limit_three").exists())
