"""Integration tests for the out-of-date study plan warning and its discard action.

The discard URL is availability:discard_out_of_date. It only accepts POST, deletes
the out-of-date plans the warning showed (posted as "plan" values), and redirects
back to the Study Plan page (availability:list), whose context carries
out_of_date_reasons. Now is fixed at noon on Wednesday, November 18, 2020, as in
plan_out_of_date.feature.
"""
# Test names say what each test checks, so they carry no docstrings.
# pylint: disable=missing-function-docstring,no-member,import-error

from datetime import datetime
from unittest.mock import patch

import pytest
from bs4 import BeautifulSoup
from django.contrib.auth import get_user_model
from django.test import Client, TestCase
from django.urls import reverse
from django.utils import timezone

from assignments.models import Assignment
from study_plan.models import StudyPlan, StudySession

pytestmark = pytest.mark.integration

NOW = timezone.make_aware(datetime(2020, 11, 18, 12))  # Wednesday noon
THURSDAY_10 = timezone.make_aware(datetime(2020, 11, 19, 10))
THURSDAY_11 = timezone.make_aware(datetime(2020, 11, 19, 11))
REASON = 'my "HW3" session on Thursday at 10:00 AM is outside my availability'


class DiscardViewTests(TestCase):
    """A signed-in student with one out-of-date plan: an HW3 session and no availability."""

    def setUp(self):
        self.student = get_user_model().objects.create_user(
            username="discard_view_student", password="pw-123456"
        )
        self.client.login(username="discard_view_student", password="pw-123456")
        patcher = patch("django.utils.timezone.now", return_value=NOW)
        patcher.start()
        self.addCleanup(patcher.stop)
        hw3 = Assignment.objects.create(
            user=self.student, title="HW3", course="CS4300",
            canvas_course_id=1, canvas_assignment_id=1,
        )
        self.plan = StudyPlan.objects.create(user=self.student)
        StudySession.objects.create(
            plan=self.plan, assignment=hw3, start=THURSDAY_10, end=THURSDAY_11
        )

    def plan_exists(self):
        return StudyPlan.objects.filter(pk=self.plan.pk).exists()

    def test_a_post_discards_the_shown_out_of_date_plan_and_returns_to_the_page(self):
        response = self.client.post(
            reverse("availability:discard_out_of_date"), {"plan": self.plan.pk}
        )

        self.assertRedirects(response, reverse("availability:list"), fetch_redirect_response=False)
        self.assertFalse(self.plan_exists())

    def test_a_post_without_plan_ids_deletes_nothing(self):
        response = self.client.post(reverse("availability:discard_out_of_date"))

        self.assertEqual(response.status_code, 302)
        self.assertTrue(self.plan_exists())

    def test_the_discard_form_lists_exactly_the_plans_in_the_warning(self):
        page = BeautifulSoup(self.client.get(reverse("availability:list")).content, "html.parser")
        inputs = page.select('.plan-out-of-date form input[name="plan"]')

        self.assertEqual([i["value"] for i in inputs], [str(self.plan.pk)])

    def test_a_get_is_refused_and_deletes_nothing(self):
        response = self.client.get(reverse("availability:discard_out_of_date"))

        self.assertEqual(response.status_code, 405)
        self.assertTrue(self.plan_exists())

    def test_a_signed_out_visitor_is_sent_to_sign_in_and_nothing_is_deleted(self):
        self.client.logout()

        response = self.client.post(
            reverse("availability:discard_out_of_date"), {"plan": self.plan.pk}
        )

        self.assertEqual(response.status_code, 302)
        self.assertTrue(response.url.startswith(reverse("login")), response.url)
        self.assertTrue(self.plan_exists())

    def test_the_page_context_carries_the_reasons(self):
        response = self.client.get(reverse("availability:list"))

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["out_of_date_reasons"], {self.plan: [REASON]})

    def test_a_page_with_nothing_out_of_date_shows_no_warning(self):
        StudyPlan.objects.all().delete()

        response = self.client.get(reverse("availability:list"))

        self.assertEqual(response.context["out_of_date_reasons"], {})
        page = BeautifulSoup(response.content, "html.parser")
        self.assertIsNone(page.select_one(".plan-out-of-date"))

    def test_the_warnings_discard_form_carries_the_csrf_token_a_browser_sends(self):
        # The test client normally skips CSRF checks; a browser never does.
        browser = Client(enforce_csrf_checks=True)
        browser.login(username="discard_view_student", password="pw-123456")
        page = BeautifulSoup(browser.get(reverse("availability:list")).content, "html.parser")
        form = page.select_one(".plan-out-of-date form")
        self.assertIsNotNone(form, "the warning has no discard form")
        token = form.find("input", attrs={"name": "csrfmiddlewaretoken"})
        self.assertIsNotNone(token, "the discard form has no CSRF token")

        # Post the form's own inputs, as a browser would: the token and the plan IDs.
        data = {i["name"]: [] for i in form.select("input[name]")}
        for i in form.select("input[name]"):
            data[i["name"]].append(i["value"])

        response = browser.post(form["action"], data)

        self.assertEqual(response.status_code, 302)
        self.assertFalse(self.plan_exists())
