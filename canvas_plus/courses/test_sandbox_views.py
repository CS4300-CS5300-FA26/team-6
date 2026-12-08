"""Integration tests for the grade sandbox page."""
import json
from unittest.mock import patch

import pytest
from bs4 import BeautifulSoup
from django.core.cache import cache
from django.urls import reverse

# pylint: disable=import-error
from accounts.canvas_client import CanvasAPIError, CanvasAuthenticationError
from courses.tests import CURRENT_COURSE, ConnectedStudentTestCase

# Canvas's grade counts graded work only: exams 86 of 100 and homework 18 of 20,
# so 0.86 * 60 + 0.90 * 40 = 87.6
CANVAS_GRADE = {
    "hide_final_grades": False,
    "apply_assignment_group_weights": True,
    "enrollments": [{"type": "student", "computed_current_score": 87.6,
                     "computed_current_grade": None}],
}


def canvas_assignment(assignment_id, name, points, score=None, **changes):
    """A Canvas assignment with my submission's score, if graded."""
    return {"id": assignment_id, "name": name, "points_possible": points,
            "omit_from_final_grade": False, "grading_type": "points",
            "submission": {"score": score, "excused": False}, **changes}


GROUPS = [
    {"id": 1, "name": "Exams", "group_weight": 60, "rules": {}, "assignments": [
        canvas_assignment(11, "Midterm", 100, score=86),
        canvas_assignment(12, "Final", 200),
    ]},
    {"id": 2, "name": "Homework", "group_weight": 40, "rules": {"drop_lowest": 1},
     "assignments": [
         canvas_assignment(21, "HW 1", 20, score=18),
         canvas_assignment(22, "HW 2", 20, submission={"score": None, "excused": True}),
         canvas_assignment(23, "Reading log", 10, omit_from_final_grade=True),
     ]},
]


class SandboxTestCase(ConnectedStudentTestCase):
    """A signed-in student's grade sandbox for course 1, with Canvas's answers faked."""

    def setUp(self):
        super().setUp()
        cache.clear()
        grade = patch("courses.sandbox_views.get_course_grade", return_value=CANVAS_GRADE)
        self.canvas_grade = grade.start()
        self.addCleanup(grade.stop)
        groups = patch("courses.sandbox_views.list_assignment_groups", return_value=GROUPS)
        self.canvas_groups = groups.start()
        self.addCleanup(groups.stop)
        self.url = reverse("grade_sandbox", args=[1])

    def open_sandbox(self, course_id=1):
        """Open one course's grade sandbox as the signed-in student."""
        return self.client.get(reverse("grade_sandbox", args=[course_id]))


@pytest.mark.integration
@patch("courses.views.list_courses", return_value=[CURRENT_COURSE])
class GradeSandboxPageTests(SandboxTestCase):
    """The grade sandbox starts from my real Canvas grades."""

    def slider(self, page, name):
        """The score slider for one assignment on the sandbox page."""
        slider = page.find("input", attrs={"type": "range", "aria-label": f"Score for {name}"})
        self.assertIsNotNone(slider, f"No score slider for {name}")
        return slider

    def assignment_text(self, page, name):
        """All the text shown in one assignment's box."""
        return self.slider(page, name).find_parent(class_="sandbox-assignment").get_text(" ")

    def test_sandbox_starts_from_my_real_grades(self, _list_courses):
        """Graded work is locked at my real score; ungraded work starts at full marks."""
        page = BeautifulSoup(self.open_sandbox().content, "html.parser")

        midterm, final = self.slider(page, "Midterm"), self.slider(page, "Final")
        self.assertEqual((midterm["value"], midterm["max"]), ("86", "100"))
        self.assertTrue(midterm.has_attr("disabled"))
        self.assertIn("Locked at your Canvas score", self.assignment_text(page, "Midterm"))
        self.assertEqual((final["value"], final["max"]), ("200", "200"))
        self.assertFalse(final.has_attr("disabled"))

    def test_sandbox_grade_sits_next_to_my_canvas_grade(self, _list_courses):
        """The sandbox grade counts ungraded work at full marks, beside my real Canvas grade."""
        page = BeautifulSoup(self.open_sandbox().content, "html.parser")

        # Exams (86 + 200) of 300 is 95.33%; homework counts only HW 1, 18 of 20:
        # 286 / 300 * 60 + 0.90 * 40 = 93.2
        sandbox_grade = page.find(id="sandbox-grade")
        canvas_grade = page.find(class_="current-grade")
        self.assertIsNotNone(sandbox_grade, "No sandbox grade on the page")
        self.assertIsNotNone(canvas_grade, "No Canvas grade on the page")
        self.assertEqual(sandbox_grade.get_text(strip=True), "93.2%")
        self.assertEqual(canvas_grade.get_text(strip=True), "Current grade: 87.6%")

    def test_the_page_is_called_the_grade_simulator(self, _list_courses):
        """The page, its grade, and its reset button use the Grade Simulator's names."""
        page = BeautifulSoup(self.open_sandbox().content, "html.parser")

        self.assertEqual(page.title.get_text(strip=True), "Operating Systems I Grade Simulator")
        self.assertEqual(page.h1.get_text(strip=True), "Operating Systems I · Grade Simulator")
        summary = page.find(class_="sandbox-summary")
        self.assertEqual(summary.get("aria-label"), "Simulated grade")
        self.assertEqual(summary.find(class_="sandbox-label").get_text(strip=True),
                         "Simulated grade")
        reset = page.find("button", attrs={"value": "reset-all"})
        self.assertEqual(reset.get_text(strip=True), "Reset to Canvas")

    def test_assignments_canvas_leaves_out_are_labeled(self, _list_courses):
        """Excused and not-counted assignments say why they start turned off."""
        page = BeautifulSoup(self.open_sandbox().content, "html.parser")

        self.assertIn("Excused", self.assignment_text(page, "HW 2"))
        self.assertIn("Doesn't count toward your grade", self.assignment_text(page, "Reading log"))

    def test_categories_show_their_weight_and_drop_rule(self, _list_courses):
        """Each category shows its weight, and one that drops scores says so."""
        response = self.open_sandbox()

        self.assertContains(response, "Weight 60%")
        self.assertContains(response, "Weight 40%")
        self.assertContains(
            response, "Canvas drops your lowest 1 here, so your Canvas grade may leave one out.")

    def test_sandbox_loads_canvas_over_one_shared_session(self, list_courses):
        """The course list, grade, and categories all come over the same connection."""
        self.open_sandbox()

        self.canvas_grade.assert_called_once()
        session = self.canvas_grade.call_args.kwargs["session"]
        self.assertIsNotNone(session)
        list_courses.assert_called_once_with("fake-canvas-token", session=session)
        self.canvas_groups.assert_called_once_with("fake-canvas-token", 1, session=session)


@pytest.mark.integration
@patch("courses.views.list_courses", return_value=[CURRENT_COURSE])
class GradeSandboxStateTests(SandboxTestCase):
    """The grade sandbox explains when it can't open, instead of showing an empty page."""

    def test_course_not_in_my_list_is_not_found(self, _list_courses):
        """Only my own current courses open, and Canvas is never asked about others."""
        response = self.open_sandbox(999)

        self.assertContains(response, "Course not found", status_code=404)
        self.canvas_grade.assert_not_called()
        self.canvas_groups.assert_not_called()

    def test_student_only(self, _list_courses):
        """Someone who isn't a student in the course is told the simulator is for students."""
        self.canvas_grade.return_value = {"enrollments": [{"type": "ta"}]}

        response = self.open_sandbox()

        self.assertContains(response, "The Grade Simulator is only for students")
        self.assertNotContains(response, 'type="range"')

    def test_hidden_course_total_is_respected(self, _list_courses):
        """When my instructor hides the course total, the sandbox doesn't work one out."""
        self.canvas_grade.return_value = {**CANVAS_GRADE, "hide_final_grades": True}

        response = self.open_sandbox()

        self.assertContains(response, "Your instructor isn&#x27;t showing a course total")
        self.assertContains(response, "so the Grade Simulator isn't available.")
        self.assertNotContains(response, 'type="range"')

    def test_course_with_no_assignments_says_so(self, _list_courses):
        """A course with nothing in Canvas yet says so, and the grade shows a dash."""
        self.canvas_groups.return_value = [{"id": 1, "name": "Exams", "group_weight": 60,
                                            "assignments": []}]

        page = BeautifulSoup(self.open_sandbox().content, "html.parser")

        self.assertIn("No assignments in Canvas yet", page.get_text())
        grade = page.find(id="sandbox-grade")
        self.assertIsNotNone(grade, "No sandbox grade on the page")
        self.assertEqual(grade.get_text(strip=True), "—")

    def test_canvas_outage_asks_to_try_again(self, _list_courses):
        """If Canvas can't send my assignments, I'm asked to try again."""
        self.canvas_groups.side_effect = CanvasAPIError("Down")

        response = self.open_sandbox()

        self.assertContains(response, "Unable to load your grades. Please try again.")

    def test_rejected_token_asks_to_reconnect(self, _list_courses):
        """A token Canvas rejects is saved as expired and I'm asked to reconnect."""
        self.canvas_groups.side_effect = CanvasAuthenticationError("Rejected")

        response = self.open_sandbox()

        self.connection.refresh_from_db()
        self.assertFalse(self.connection.is_valid)
        self.assertContains(response, "Your Canvas connection expired. Please reconnect.")

    def test_missing_connection_asks_to_connect(self, list_courses):
        """Without a saved connection, I'm asked to connect and Canvas is never asked."""
        self.connection.delete()

        response = self.open_sandbox()

        self.assertContains(response, "Connect Canvas to see your courses")
        list_courses.assert_not_called()
        self.canvas_groups.assert_not_called()

    def test_signed_out_visitor_is_sent_to_sign_in(self, _list_courses):
        """The sandbox is only for signed-in students."""
        self.client.logout()

        response = self.open_sandbox()

        self.assertEqual(response.status_code, 302)
        self.assertIn(reverse("login"), response["Location"])


def big_course(count):
    """One category with this many ungraded 10-point assignments."""
    return [{"id": 1, "name": "Quizzes", "group_weight": 100, "assignments": [
        canvas_assignment(1000 + number, f"Quiz {number}", 10) for number in range(count)]}]


@pytest.mark.integration
@patch("courses.views.list_courses", return_value=[CURRENT_COURSE])
class GradeSandboxRecalculationTests(SandboxTestCase):
    """Moving a slider recalculates my grade without asking Canvas again."""

    def try_scores(self, scores, client=None):
        """Send tried scores the way htmx does when a slider moves."""
        return (client or self.client).post(self.url, scores, HTTP_HX_REQUEST="true")

    def shown(self, response, element_id):
        """The text of one element in a response."""
        element = BeautifulSoup(response.content, "html.parser").find(id=element_id)
        self.assertIsNotNone(element, f"No #{element_id} in the response")
        return element.get_text(" ", strip=True)

    def test_trying_a_score_updates_my_grade(self, _list_courses):
        """Lowering the final updates the grade, its category total, its label, and marks it."""
        self.client.get(self.url)

        response = self.try_scores({"score-12": "100"})

        # Exams (86 + 100) of 300 is 62%: 0.62 * 60 + 0.90 * 40 = 73.2
        self.assertEqual(self.shown(response, "sandbox-grade"), "73.2%")
        self.assertEqual(self.shown(response, "total-1"), "186 / 300")
        self.assertEqual(self.shown(response, "value-12"), "100 / 200")
        self.assertEqual(self.shown(response, "changed-12"), "Changed")

    def test_assignments_canvas_leaves_out_cannot_be_tried(self, _list_courses):
        """Excused and not-counted sliders are locked, and a score sent for one is ignored."""
        page = BeautifulSoup(self.client.get(self.url).content, "html.parser")
        for name in ("HW 2", "Reading log"):
            slider = page.find("input", attrs={"aria-label": f"Score for {name}"})
            self.assertIsNotNone(slider, f"No score slider for {name}")
            self.assertTrue(slider.has_attr("disabled"), f"{name} can still be moved")
            self.assertIsNone(slider.get("name"), f"{name} still sends a score")

        response = self.try_scores({"score-22": "0", "score-23": "0"})

        results = BeautifulSoup(response.content, "html.parser")
        self.assertIsNone(results.find(id="changed-22"), "HW 2 was marked as changed")
        self.assertEqual(self.shown(response, "sandbox-grade"), "93.2%")

    def test_locked_scores_stay_at_my_real_score(self, _list_courses):
        """A score sent for a locked assignment is ignored; my real score is used."""
        self.client.get(self.url)

        response = self.try_scores({"score-11": "0", "score-12": "100"})

        # The midterm stays 86, so this matches lowering only the final
        self.assertEqual(self.shown(response, "sandbox-grade"), "73.2%")

    def test_score_outside_its_slider_is_refused(self, _list_courses):
        """Only a real number from 0 to the assignment's max is accepted."""
        self.client.get(self.url)

        for tried in ("-1", "200.01", "abc", "nan", "inf"):
            with self.subTest(tried=tried):
                self.assertEqual(self.try_scores({"score-12": tried}).status_code, 400)

    def test_recalculating_never_calls_canvas(self, list_courses):
        """Canvas is read once when the page opens; sliders only do math."""
        self.client.get(self.url)
        for canvas_call in (list_courses, self.canvas_grade, self.canvas_groups):
            canvas_call.reset_mock()

        self.try_scores({"score-12": "100"})

        list_courses.assert_not_called()
        self.canvas_grade.assert_not_called()
        self.canvas_groups.assert_not_called()

    def test_recalculating_before_the_page_opens_reloads_it(self, _list_courses):
        """Without a sandbox to recalculate, the page reloads and reads Canvas again."""
        response = self.try_scores({"score-12": "100"})

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.headers.get("HX-Redirect"), self.url)

    def test_signed_out_slider_sends_me_to_sign_in(self, _list_courses):
        """If my session ends mid-drag, the whole page goes to sign in, not the grade box."""
        self.client.get(self.url)
        self.client.logout()

        response = self.try_scores({"score-12": "100"})

        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.headers.get("HX-Redirect", "").startswith(reverse("login")))

    def test_recalculating_needs_the_csrf_token(self, _list_courses):
        """A tried score from another site, without this page's token, is refused."""
        client = self.client_class(enforce_csrf_checks=True)
        client.force_login(self.user)
        client.get(self.url)

        self.assertEqual(self.try_scores({"score-12": "100"}, client=client).status_code, 403)

    def test_sliders_are_wired_for_live_recalculation(self, _list_courses):
        """Sliders post to this page with htmx, which swaps the grade but never a slider."""
        page = BeautifulSoup(self.client.get(self.url).content, "html.parser")

        form = page.find("form", id="sandbox-form")
        self.assertIsNotNone(form, "No sandbox form on the page")
        self.assertEqual(form.get("hx-post"), self.url)
        self.assertIn("input", form.get("hx-trigger", ""))
        self.assertEqual(form.get("hx-target"), "#sandbox-grade")
        # Queued, not replaced: a cancelled click the server already applied wouldn't redraw
        self.assertEqual(form.get("hx-sync"), "this:queue all")
        self.assertIsNotNone(form.find("input", attrs={"name": "csrfmiddlewaretoken"}))
        final = form.find("input", attrs={"aria-label": "Score for Final"})
        midterm = form.find("input", attrs={"aria-label": "Score for Midterm"})
        self.assertEqual(final.get("name"), "score-12")
        self.assertIsNone(midterm.get("name"))
        self.assertIsNotNone(page.find("script", src=lambda src: src and
                                       src.endswith("js/htmx.min.js")))
        config_meta = page.head.find("meta", attrs={"name": "htmx-config"})
        self.assertIsNotNone(config_meta, "No htmx-config meta tag in <head>")
        self.assertEqual(
            json.loads(config_meta["content"]),
            {"includeIndicatorStyles": False, "allowEval": False},
        )

    def test_big_course_still_recalculates(self, _list_courses):
        """A course with 300 assignments stays well under Django's limit on form fields."""
        self.canvas_groups.return_value = big_course(300)
        self.client.get(self.url)

        response = self.try_scores({f"score-{1000 + number}": "5" for number in range(300)})

        self.assertEqual(self.shown(response, "sandbox-grade"), "50%")
