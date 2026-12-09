"""Issue #185: change password, disconnect Canvas, and delete the account (pentest I9)."""

from pathlib import Path
from unittest import mock

import pytest
from axes.models import AccessAttempt, AccessFailureLog, AccessLog
from cryptography.fernet import Fernet
from django.contrib.auth import get_user_model
from django.core.files.storage import default_storage
from django.test import Client, override_settings
from django.urls import reverse

from accounts import forms as account_forms
from accounts.models import CanvasConnection
from assignments.models import Assignment, Attachment, StudyFile
from assignments.test_models import MediaRootTestCase, upload
from calendar_feed.models import CalendarSubscription
from calendar_feed.services import issue_subscription

PASSWORD = "Old-Pass-for-185!"
NEW_PASSWORD = "Brand-New-Pass-185?"


@pytest.mark.integration
@override_settings(
    CANVAS_BASE_URL="https://canvas.example.edu",
    CANVAS_TOKEN_ENCRYPTION_KEY=Fernet.generate_key().decode(),
)
class _PrivacyControlTestCase(MediaRootTestCase):
    """Shared setup for privacy-control tests."""

    def setUp(self):
        """Sign one student in with a CSRF-enforcing browser."""
        super().setUp()
        self.user = get_user_model().objects.create_user("privacy-student", password=PASSWORD)
        self.client = Client(enforce_csrf_checks=True)
        self.client.force_login(self.user)

    def csrf_post(self, client, url, data=None):
        """POST like a browser: fetch the page for a CSRF token first."""
        client.get(url)
        payload = {"csrfmiddlewaretoken": client.cookies["csrftoken"].value, **(data or {})}
        return client.post(url, payload)

    def connect_canvas(self, user=None):
        """Save an encrypted Canvas token for a student."""
        connection = CanvasConnection(
            user=user or self.user, canvas_url="https://canvas.example.edu",
        )
        connection.set_token("fake-token-WXYZ")
        connection.save()
        return connection


class PasswordChangeTests(_PrivacyControlTestCase):
    """Students can change their password with session and rate-limit protections."""

    def test_password_change_keeps_this_session_and_signs_out_others(self):
        """A changed password rotates this session, keeps it signed in, and ends others."""
        other_browser = Client()
        other_browser.force_login(self.user)
        old_session_key = self.client.session.session_key

        response = self.csrf_post(self.client, reverse("password_change"), {
            "old_password": PASSWORD,
            "new_password1": NEW_PASSWORD,
            "new_password2": NEW_PASSWORD,
        })

        self.assertRedirects(response, reverse("settings"))
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password(NEW_PASSWORD))
        self.assertNotEqual(self.client.session.session_key, old_session_key)
        self.assertEqual(self.client.get(reverse("settings")).status_code, 200)
        self.assertEqual(other_browser.get(reverse("settings")).status_code, 302)
        self.assertNotIn("_auth_user_id", other_browser.session)

    def test_password_change_rejects_mismatched_new_passwords(self):
        """Mismatched new passwords leave the password unchanged."""
        response = self.csrf_post(self.client, reverse("password_change"), {
            "old_password": PASSWORD,
            "new_password1": NEW_PASSWORD,
            "new_password2": "Different-Pass-185!",
        })

        self.assertEqual(response.status_code, 200)
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password(PASSWORD))

    def test_password_change_rejects_weak_new_password(self):
        """A common new password fails the configured validators and changes nothing."""
        response = self.csrf_post(self.client, reverse("password_change"), {
            "old_password": PASSWORD,
            "new_password1": "password123",
            "new_password2": "password123",
        })

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "This password is too common.")
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password(PASSWORD))

    def test_password_change_cannot_restore_an_account_deleted_mid_request(self):
        """A deletion that commits after the password check is not undone by the password write."""
        real_check = account_forms.confirm_current_password
        user_pk = self.user.pk

        def check_then_lose_the_race(request, password):
            result = real_check(request, password)
            # The overlapping deletion request commits right after this check passes.
            get_user_model().objects.filter(pk=user_pk).delete()
            return result

        with mock.patch.object(
            account_forms, "confirm_current_password", side_effect=check_then_lose_the_race
        ):
            response = self.csrf_post(self.client, reverse("password_change"), {
                "old_password": PASSWORD,
                "new_password1": NEW_PASSWORD,
                "new_password2": NEW_PASSWORD,
            })

        self.assertRedirects(response, reverse("login"), fetch_redirect_response=False)
        self.assertFalse(get_user_model().objects.filter(pk=user_pk).exists())

    def test_password_change_rejects_wrong_current_password(self):
        """A wrong current password leaves the password unchanged and masks Axes post_data."""
        response = self.csrf_post(self.client, reverse("password_change"), {
            "old_password": "not-my-password",
            "new_password1": NEW_PASSWORD,
            "new_password2": NEW_PASSWORD,
        })

        self.assertEqual(response.status_code, 200)
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password(PASSWORD))
        logged = "\n".join(AccessAttempt.objects.values_list("post_data", flat=True))
        self.assertNotIn("not-my-password", logged)
        self.assertNotIn(NEW_PASSWORD, logged)

    def test_password_change_guesses_count_toward_login_rate_limit(self):
        """Wrong current passwords lock the account like failed sign-ins do."""
        for _ in range(5):
            self.csrf_post(self.client, reverse("password_change"), {
                "old_password": "guess",
                "new_password1": NEW_PASSWORD,
                "new_password2": NEW_PASSWORD,
            })

        response = self.csrf_post(self.client, reverse("password_change"), {
            "old_password": PASSWORD,
            "new_password1": NEW_PASSWORD,
            "new_password2": NEW_PASSWORD,
        })

        self.assertEqual(response.status_code, 200)
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password(PASSWORD))

    def test_password_change_requires_csrf_token(self):
        """A cross-site POST without the CSRF token is refused."""
        response = self.client.post(reverse("password_change"), {
            "old_password": PASSWORD,
            "new_password1": NEW_PASSWORD,
            "new_password2": NEW_PASSWORD,
        })

        self.assertEqual(response.status_code, 403)
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password(PASSWORD))

    def test_privacy_endpoints_require_sign_in(self):
        """Anonymous visitors are sent to sign in on GET and POST for all three controls."""
        anon = Client()
        for name in ("password_change", "disconnect_canvas", "delete_account"):
            url = reverse(name)
            for response in (anon.get(url), anon.post(url)):
                self.assertEqual(response.status_code, 302)
                self.assertIn(reverse("login"), response["Location"])


class CanvasDisconnectTests(_PrivacyControlTestCase):
    """Students can confirm and remove their saved Canvas connection."""

    def test_disconnect_page_asks_for_confirmation_without_deleting(self):
        """Opening the disconnect page only asks; the connection is kept."""
        self.connect_canvas()

        response = self.client.get(reverse("disconnect_canvas"))

        self.assertContains(response, "Disconnect Canvas?")
        self.assertContains(response, 'method="post"')
        self.assertTrue(CanvasConnection.objects.filter(user=self.user).exists())

    def test_confirmed_disconnect_deletes_only_this_students_connection(self):
        """Confirming deletes the saved connection and its encrypted token."""
        self.connect_canvas()
        other = get_user_model().objects.create_user("other-student", password=PASSWORD)
        self.connect_canvas(other)

        response = self.csrf_post(self.client, reverse("disconnect_canvas"))

        self.assertRedirects(response, reverse("settings"), fetch_redirect_response=False)
        self.assertFalse(CanvasConnection.objects.filter(user=self.user).exists())
        self.assertTrue(CanvasConnection.objects.filter(user=other).exists())

    def test_canvas_features_ask_to_reconnect_after_disconnect(self):
        """After disconnecting, Canvas-backed pages say to connect Canvas again."""
        self.connect_canvas()
        self.csrf_post(self.client, reverse("disconnect_canvas"))

        for url in (
            reverse("course_list"),
            reverse("assignment_list"),
            reverse("grade_sandbox", args=[1]),
        ):
            response = self.client.get(url)
            self.assertContains(response, "Connect Canvas to see your")

    def test_disconnect_without_saved_connection_reports_none_saved(self):
        """Confirming disconnect with no saved connection does not claim a token was deleted."""
        response = self.csrf_post(self.client, reverse("disconnect_canvas"))

        self.assertRedirects(response, reverse("settings"), fetch_redirect_response=False)
        settings_page = self.client.get(reverse("settings"))
        self.assertContains(settings_page, "No Canvas connection was saved.")
        self.assertNotContains(settings_page, "Your saved token was deleted.")

    def test_disconnect_requires_csrf_token(self):
        """A cross-site POST cannot disconnect Canvas."""
        self.connect_canvas()

        response = self.client.post(reverse("disconnect_canvas"))

        self.assertEqual(response.status_code, 403)
        self.assertTrue(CanvasConnection.objects.filter(user=self.user).exists())


class AccountDeletionTests(_PrivacyControlTestCase):
    """Students can confirm and delete their account, records, and stored files."""

    def make_student_data(self):
        """Give the student a Canvas connection, an attached upload, and a calendar feed."""
        self.connect_canvas()
        study_file = upload(self.user)
        assignment = Assignment.objects.create(
            user=self.user, canvas_course_id=1, canvas_assignment_id=2, title="Essay",
        )
        Attachment.objects.create(user=self.user, assignment=assignment, study_file=study_file)
        issue_subscription(self.user)
        return study_file.file.name

    def test_delete_page_asks_for_confirmation_without_deleting(self):
        """Opening the delete page only asks; the account is kept."""
        response = self.client.get(reverse("delete_account"))

        self.assertContains(response, "Delete your account?")
        self.assertTrue(get_user_model().objects.filter(pk=self.user.pk).exists())

    def test_confirmed_deletion_removes_records_and_stored_files(self):
        """Deleting removes only this student's records, files, and active sessions."""
        stored_name = self.make_student_data()
        AccessLog.objects.create(
            username=self.user.username, ip_address="192.0.2.1", user_agent="test",
        )
        other = get_user_model().objects.create_user("other-student", password=PASSWORD)
        self.connect_canvas(other)
        other_file = upload(other)
        AccessLog.objects.create(
            username=other.username, ip_address="192.0.2.2", user_agent="test",
        )
        other_browser = Client()
        other_browser.force_login(self.user)
        self.assertTrue(default_storage.exists(stored_name))

        with self.captureOnCommitCallbacks(execute=True):
            response = self.csrf_post(self.client, reverse("delete_account"), {
                "password": PASSWORD, "confirm": "on",
            })

        self.assertRedirects(response, reverse("login"), fetch_redirect_response=False)
        self.assertFalse(get_user_model().objects.filter(pk=self.user.pk).exists())
        for model in (CanvasConnection, StudyFile, Attachment, Assignment, CalendarSubscription):
            self.assertFalse(model.objects.filter(user_id=self.user.pk).exists(), model)
        self.assertFalse(AccessLog.objects.filter(username=self.user.username).exists())
        self.assertFalse(Path(self.media_root, stored_name).exists())
        self.assertNotIn("_auth_user_id", self.client.session)
        self.assertEqual(other_browser.get(reverse("settings")).status_code, 302)
        self.assertTrue(get_user_model().objects.filter(pk=other.pk).exists())
        self.assertTrue(CanvasConnection.objects.filter(user=other).exists())
        self.assertTrue(AccessLog.objects.filter(username=other.username).exists())
        self.assertTrue(Path(self.media_root, other_file.file.name).exists())

    def test_deletion_guesses_count_toward_login_rate_limit(self):
        """Wrong passwords on account deletion trigger the same Axes lockout."""
        for _ in range(5):
            self.csrf_post(self.client, reverse("delete_account"), {
                "password": "guess", "confirm": "on",
            })

        response = self.csrf_post(self.client, reverse("delete_account"), {
            "password": PASSWORD, "confirm": "on",
        })

        self.assertEqual(response.status_code, 200)
        self.assertTrue(get_user_model().objects.filter(pk=self.user.pk).exists())
        self.assertTrue(AccessFailureLog.objects.filter(username=self.user.username).exists())

    def test_deletion_preserves_axes_failure_history(self):
        """Deleting an account does not erase recent Axes failure records."""
        self.csrf_post(self.client, reverse("delete_account"), {
            "password": "wrong-once", "confirm": "on",
        })
        self.assertTrue(AccessFailureLog.objects.filter(username=self.user.username).exists())
        self.assertTrue(AccessAttempt.objects.filter(username=self.user.username).exists())

        with self.captureOnCommitCallbacks(execute=True):
            response = self.csrf_post(self.client, reverse("delete_account"), {
                "password": PASSWORD, "confirm": "on",
            })

        self.assertRedirects(response, reverse("login"), fetch_redirect_response=False)
        self.assertTrue(AccessFailureLog.objects.filter(username=self.user.username).exists())
        self.assertTrue(AccessAttempt.objects.filter(username=self.user.username).exists())

    def test_empty_post_with_csrf_header_shows_validation_errors(self):
        """An empty POST with X-CSRFToken still binds the form and shows required errors."""
        self.client.get(reverse("delete_account"))
        headers = {"HTTP_X_CSRFTOKEN": self.client.cookies["csrftoken"].value}
        response = self.client.post(reverse("delete_account"), {}, **headers)

        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.context["form"].is_bound)
        self.assertIn("password", response.context["form"].errors)
        self.assertIn("confirm", response.context["form"].errors)

    def test_deletion_requires_correct_password(self):
        """A wrong password keeps the account and its files."""
        stored_name = self.make_student_data()

        response = self.csrf_post(self.client, reverse("delete_account"), {
            "password": "not-my-password", "confirm": "on",
        })

        self.assertEqual(response.status_code, 200)
        self.assertTrue(get_user_model().objects.filter(pk=self.user.pk).exists())
        self.assertTrue(default_storage.exists(stored_name))
        logged = "\n".join(AccessAttempt.objects.values_list("post_data", flat=True))
        self.assertIn("password=", logged)
        self.assertNotIn("not-my-password", logged)

    def test_deletion_requires_confirmation_checkbox(self):
        """The correct password alone is not enough without ticking the confirmation."""
        response = self.csrf_post(self.client, reverse("delete_account"), {"password": PASSWORD})

        self.assertEqual(response.status_code, 200)
        self.assertTrue(get_user_model().objects.filter(pk=self.user.pk).exists())

    def test_deletion_requires_csrf_token(self):
        """A cross-site POST cannot delete the account."""
        response = self.client.post(reverse("delete_account"), {
            "password": PASSWORD, "confirm": "on",
        })

        self.assertEqual(response.status_code, 403)
        self.assertTrue(get_user_model().objects.filter(pk=self.user.pk).exists())

    def test_settings_links_to_privacy_controls(self):
        """Settings links to each control; disconnect shows only with a saved connection."""
        response = self.client.get(reverse("settings"))
        self.assertContains(response, reverse("password_change"))
        self.assertContains(response, reverse("delete_account"))
        self.assertNotContains(response, reverse("disconnect_canvas"))

        self.connect_canvas()
        response = self.client.get(reverse("settings"))
        self.assertContains(response, reverse("disconnect_canvas"))
