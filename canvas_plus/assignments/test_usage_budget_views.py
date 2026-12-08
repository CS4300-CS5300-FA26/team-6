"""Per-user AI and Canvas budgets are enforced in the views (pentest finding I6)."""

from datetime import datetime, time, timedelta
from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.contrib.messages import get_messages
from django.db import DatabaseError
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from ai_inference.exceptions import AIProviderError
from assignments.models import Assignment, ProviderCall
from assignments.test_helpers import configure_canvas_user
from assignments.usage_budget import AI, BUDGETS, CANVAS
from availability.models import Availability
from study_plan.schema import StudyPlan, StudySessionProposal


def use_up(user, kind):
    """Record a user's whole budget for one kind, as if the calls were just made."""
    ProviderCall.objects.bulk_create([
        ProviderCall(user=user, kind=kind, created_at=timezone.now())
        for _ in range(BUDGETS[kind][0])
    ])


def _save_estimate(assignment, _info):
    """Simulate a successful automatic estimate so planning proceeds to inference."""
    assignment.estimated_effort_minutes = 60
    assignment.effort_estimate_source = "automatic"
    assignment.save(update_fields=["estimated_effort_minutes", "effort_estimate_source"])


@override_settings(OPENAI_API_KEY="")
class StudyPlanAIBudgetTests(TestCase):
    """POST /assignments/generate/ stops sending inference once the AI budget is spent."""

    def setUp(self):
        """A signed-in student with future availability and one unestimated assignment."""
        self.user, _ = configure_canvas_user(self, username="plan-budget-student")
        self.tomorrow = timezone.localdate() + timedelta(days=1)
        Availability.objects.create(
            user=self.user,
            date=self.tomorrow,
            start_time=time(10, 0),
            end_time=time(12, 0),
        )
        self.assignment = Assignment.objects.create(
            user=self.user,
            canvas_course_id=1,
            canvas_assignment_id=2,
            title="Lab report",
            course="Biology",
            due_date=timezone.now() + timedelta(days=3),
            description="Write up the lab.",
        )

    def _valid_proposal(self):
        """Return a valid one-session StudyPlan inside tomorrow's availability."""
        tz = timezone.get_current_timezone()
        return StudyPlan(
            sessions=[
                StudySessionProposal(
                    assignment_id=self.assignment.id,
                    start=timezone.make_aware(datetime.combine(self.tomorrow, time(10, 0)), tz),
                    end=timezone.make_aware(datetime.combine(self.tomorrow, time(11, 0)), tz),
                    late=False,
                ),
            ],
            notices=[],
        )

    @patch("study_plan.generate.infer")
    @patch("study_plan.generate.estimate_and_save_assignment_effort")
    def test_spent_budget_sends_no_inference_and_explains(self, estimate, infer):
        """Given a spent AI budget, generating a plan calls no model and says why."""
        use_up(self.user, AI)

        response = self.client.post(
            reverse("generate_plan"), {"assignment_ids": [self.assignment.id]},
        )

        estimate.assert_not_called()
        infer.assert_not_called()
        self.assertRedirects(response, reverse("availability:list"), fetch_redirect_response=False)
        message = str(list(get_messages(response.wsgi_request))[0])
        self.assertIn("limit of 50 AI requests per 24 hours", message)
        self.assertIn("try again after", message)

    @patch("study_plan.generate.infer")
    @patch("study_plan.generate.estimate_and_save_assignment_effort", side_effect=_save_estimate)
    def test_each_inference_counts_and_the_last_slot_is_not_exceeded(self, estimate, infer):
        """The estimate uses the last slot, so the plan inference is refused at the budget."""
        ProviderCall.objects.bulk_create([
            ProviderCall(user=self.user, kind=AI) for _ in range(BUDGETS[AI][0] - 1)
        ])

        response = self.client.post(
            reverse("generate_plan"), {"assignment_ids": [self.assignment.id]},
        )

        estimate.assert_called_once()
        infer.assert_not_called()
        self.assertEqual(ProviderCall.objects.filter(user=self.user, kind=AI).count(), 50)
        message = str(list(get_messages(response.wsgi_request))[0])
        self.assertIn("limit of 50 AI requests per 24 hours", message)
        self.assertIn("try again after", message)

    @patch("study_plan.generate.infer")
    def test_plan_inference_stops_at_budget_when_estimate_already_exists(self, infer):
        """An already-estimated assignment still stops before plan inference at the cap."""
        self.assignment.estimated_effort_minutes = 60
        self.assignment.save(update_fields=["estimated_effort_minutes"])
        use_up(self.user, AI)

        response = self.client.post(
            reverse("generate_plan"), {"assignment_ids": [self.assignment.id]},
        )

        infer.assert_not_called()
        message = str(list(get_messages(response.wsgi_request))[0])
        self.assertIn("limit of 50 AI requests per 24 hours", message)
        self.assertIn("try again after", message)

    @patch("study_plan.generate.infer", side_effect=AIProviderError("provider error"))
    def test_plan_retry_respects_ai_budget(self, infer):
        """A failed first attempt spends the last slot and blocks the retry."""
        self.assignment.estimated_effort_minutes = 60
        self.assignment.save(update_fields=["estimated_effort_minutes"])
        ProviderCall.objects.bulk_create([
            ProviderCall(user=self.user, kind=AI) for _ in range(BUDGETS[AI][0] - 1)
        ])

        response = self.client.post(
            reverse("generate_plan"), {"assignment_ids": [self.assignment.id]},
        )

        infer.assert_called_once()
        self.assertEqual(ProviderCall.objects.filter(user=self.user, kind=AI).count(), 50)
        message = str(list(get_messages(response.wsgi_request))[0])
        self.assertIn("limit of 50 AI requests per 24 hours", message)

    @patch("study_plan.generate.infer")
    @patch("study_plan.generate.estimate_and_save_assignment_effort")
    def test_database_failure_blocks_plan_inference(self, estimate, infer):
        """Budget store failures fail closed before any plan or estimate inference."""
        with patch.object(ProviderCall.objects, "filter", side_effect=DatabaseError):
            response = self.client.post(
                reverse("generate_plan"), {"assignment_ids": [self.assignment.id]},
            )

        estimate.assert_not_called()
        infer.assert_not_called()
        message = str(list(get_messages(response.wsgi_request))[0])
        self.assertIn("could not be verified", message)

    @patch("study_plan.generate.infer")
    @patch("study_plan.generate.estimate_and_save_assignment_effort", side_effect=_save_estimate)
    def test_other_users_spent_budget_does_not_block_this_user(self, estimate, infer):
        """One student's exhaustion leaves another student's allowance alone."""
        infer.return_value = self._valid_proposal()
        use_up(get_user_model().objects.create_user(username="plan-budget-other"), AI)

        self.client.post(reverse("generate_plan"), {"assignment_ids": [self.assignment.id]})

        estimate.assert_called_once()
        infer.assert_called_once()
        self.assertEqual(ProviderCall.objects.filter(user=self.user, kind=AI).count(), 2)


class CanvasBudgetTests(TestCase):
    """Canvas-backed pages are throttled once the hourly Canvas budget is spent."""

    def setUp(self):
        """A signed-in student with a saved Canvas connection."""
        self.user, _ = configure_canvas_user(self, username="canvas-budget-student")

    @patch("assignments.views.list_upcoming_assignments", return_value=[])
    @patch("assignments.views.list_courses", return_value=[])
    def test_assignment_page_defers_canvas_with_explanation(self, list_courses, upcoming):
        """Given a spent Canvas budget, the assignments page makes no Canvas call."""
        use_up(self.user, CANVAS)

        response = self.client.get(reverse("assignment_list"))

        list_courses.assert_not_called()
        upcoming.assert_not_called()
        self.assertContains(response, "limit of 200 Canvas requests per hour")

    @patch("assignments.views.list_all_assignments", return_value=[])
    @patch("assignments.views.list_courses", return_value=[])
    def test_availability_page_defers_canvas_with_explanation(self, list_courses, list_all):
        """Given a spent Canvas budget, the availability page makes no Canvas call."""
        use_up(self.user, CANVAS)

        response = self.client.get(reverse("availability:list"))

        list_courses.assert_not_called()
        list_all.assert_not_called()
        self.assertContains(response, "limit of 200 Canvas requests per hour")

    @patch("assignments.views.list_graded_submissions", return_value=[])
    @patch("assignments.views.list_upcoming_assignments", return_value=[])
    @patch("assignments.views.list_courses", return_value=[])
    def test_each_canvas_page_load_is_counted(self, list_courses, *_):
        """A page that talks to Canvas uses one call from the budget."""
        self.client.get(reverse("assignment_list"))

        list_courses.assert_called_once()
        self.assertEqual(ProviderCall.objects.filter(user=self.user, kind=CANVAS).count(), 1)

    @patch("courses.views.list_courses", return_value=[])
    def test_course_pages_are_throttled(self, list_courses):
        """Course hub, course detail, grade sandbox, and file fetches share the Canvas budget."""
        use_up(self.user, CANVAS)

        hub = self.client.get(reverse("course_list"))
        detail = self.client.get(reverse("course_detail", args=[1]))
        sandbox = self.client.get(reverse("grade_sandbox", args=[1]))
        file_view = self.client.get(reverse("course_file", args=[1, 2]))

        list_courses.assert_not_called()
        self.assertTrue(hub.context["canvas_unavailable"])
        self.assertTrue(detail.context["canvas_unavailable"])
        self.assertTrue(sandbox.context["canvas_unavailable"])
        self.assertEqual(file_view.context["reason"], "unavailable")

    @patch("accounts.views.list_courses", return_value=[])
    def test_connecting_canvas_is_throttled(self, list_courses):
        """Repeated token checks stop at the limit and explain why."""
        use_up(self.user, CANVAS)

        response = self.client.post(reverse("settings"), {"token": "another-token"})

        list_courses.assert_not_called()
        self.assertContains(response, "limit of 200 Canvas requests per hour")

    @patch("courses.views.list_courses", return_value=[])
    def test_other_users_spent_budget_does_not_throttle_this_user(self, list_courses):
        """One student's Canvas exhaustion leaves another student's allowance alone."""
        use_up(get_user_model().objects.create_user(username="canvas-budget-other"), CANVAS)

        response = self.client.get(reverse("course_list"))

        list_courses.assert_called_once()
        self.assertFalse(response.context.get("canvas_unavailable"))
