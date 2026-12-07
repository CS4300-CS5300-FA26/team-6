"""Integration tests for saving my Grade Simulator setup."""
from unittest.mock import patch

import pytest
from bs4 import BeautifulSoup
from django.contrib.auth import get_user_model
from django.test import Client

# Django's TestCase is 6 classes deep before the sandbox helpers start
# pylint: disable=import-error,too-many-ancestors
from accounts.canvas_client import CanvasAPIError
from accounts.models import CanvasConnection
from courses.test_sandbox_adjust import AdjustSandboxTestCase, alerts
from courses.tests import CURRENT_COURSE

WEIGHT_PROBLEM = "Weights must be a number from 0 to 100, with at most 2 decimal places."


class SaveTestCase(AdjustSandboxTestCase):
    """A grade sandbox with ways to read whether my setup is saved."""

    def status(self, response):
        """The save status shown in a response; blank when there's nothing to say."""
        status = BeautifulSoup(response.content, "html.parser").find(id="save-status")
        self.assertIsNotNone(status, "No save status in the response")
        return status.get_text(strip=True)

    def reopen(self):
        """Come back later: a new sign-in, so nothing is left in my session."""
        self.client.logout()
        self.client.force_login(self.user)
        return self.client.get(self.url)


@pytest.mark.integration
@patch("courses.views.list_courses", return_value=[CURRENT_COURSE])
class SaveStatusTests(SaveTestCase):
    """I can see whether what I've tried is saved."""

    def test_a_click_shows_unsaved_changes(self, _list_courses):
        """Nothing to say until I change something; then my changes aren't saved."""
        page = self.client.get(self.url)
        self.assertEqual(self.status(page), "")

        clicked = self.click(page, "lock-12")

        self.assertEqual(self.status(clicked), "Unsaved changes")

    def test_a_slider_shows_unsaved_changes(self, _list_courses):
        """A slider doesn't redraw the sandbox, so the status comes with the grade."""
        self.client.get(self.url)

        moved = self.post({"score-12": "100"})

        self.assertEqual(self.status(moved), "Unsaved changes")

    def test_saving_shows_saved_until_i_change_something(self, _list_courses):
        """Save keeps the score my slider sent; moving it again is unsaved, and back is saved."""
        page = self.client.get(self.url)

        saved = self.click(page, "save", {"score-12": "100"})
        self.assertEqual(self.status(saved), "Saved")
        self.assertEqual(self.slider(saved, "Final")["value"], "100")

        self.assertEqual(self.status(self.post({"score-12": "150"})), "Unsaved changes")
        self.assertEqual(self.status(self.post({"score-12": "100"})), "Saved")

    def test_a_bad_weight_stops_the_save_and_says_why(self, _list_courses):
        """A weight I couldn't save is refused like any click, and nothing is saved."""
        page = self.client.get(self.url)

        refused = self.click(page, "save", {"score-12": "100", "weight-1": "abc"})

        self.assertEqual(alerts(BeautifulSoup(refused.content, "html.parser")), [WEIGHT_PROBLEM])
        self.assertEqual(self.status(refused), "Unsaved changes")
        self.assertEqual(self.slider(self.reopen(), "Final")["value"], "200")


@pytest.mark.integration
@patch("courses.views.list_courses", return_value=[CURRENT_COURSE])
class ComeBackTests(SaveTestCase):
    """My saved setup is there when I come back, and only for me."""

    def test_reopening_shows_my_saved_setup(self, _list_courses):
        """A score and a weight I saved are there after signing in again."""
        page = self.client.get(self.url)
        self.click(page, "save", {"score-12": "100", "weight-1": "70"})

        reopened = self.reopen()

        self.assertEqual(self.slider(reopened, "Final")["value"], "100")
        weight = BeautifulSoup(reopened.content, "html.parser").find(
            "input", attrs={"name": "weight-1"})
        self.assertEqual(weight["value"], "70")
        self.assertEqual(self.status(reopened), "Saved")

    def test_a_save_survives_canvas_being_down(self, _list_courses):
        """If Canvas can't send my assignments, I'm asked to try again, and my save waits."""
        self.click(self.client.get(self.url), "save", {"score-12": "100"})
        self.canvas_groups.side_effect = CanvasAPIError("Down")

        self.assertContains(self.reopen(), "Unable to load your grades. Please try again.")

        self.canvas_groups.side_effect = None
        self.assertEqual(self.slider(self.reopen(), "Final")["value"], "100")

    def test_reset_to_canvas_deletes_my_save(self, _list_courses):
        """After Reset to Canvas, I see what Canvas has, now and when I come back."""
        saved = self.click(self.client.get(self.url), "save", {"score-12": "100"})

        reset = self.click(saved, "reset-all")

        self.assertEqual(self.slider(reset, "Final")["value"], "200")
        self.assertEqual(self.status(reset), "")
        reopened = self.reopen()
        self.assertEqual(self.slider(reopened, "Final")["value"], "200")
        self.assertEqual(self.status(reopened), "")

    def test_reset_to_canvas_warns_that_my_save_goes_too(self, _list_courses):
        """The browser asks before resetting, since what I saved is lost as well."""
        page = BeautifulSoup(self.client.get(self.url).content, "html.parser")

        reset = page.find("button", attrs={"value": "reset-all"})

        self.assertEqual(reset["hx-confirm"],
                         "Reset everything back to what Canvas has? "
                         "Your changes here and anything you saved will be lost.")

    def test_another_students_save_isnt_shown(self, _list_courses):
        """Another student in the course opens their own sandbox, not mine."""
        saved = self.click(self.client.get(self.url), "save", {"score-12": "100"})
        self.assertEqual(self.status(saved), "Saved")
        other = get_user_model().objects.create_user(username="other-student")
        connection = CanvasConnection(user=other, canvas_url="https://canvas.example.edu")
        connection.set_token("other-fake-canvas-token")
        connection.save()
        client = Client()
        client.force_login(other)

        page = client.get(self.url)

        self.assertEqual(self.slider(page, "Final")["value"], "200")
        self.assertEqual(self.status(page), "")
