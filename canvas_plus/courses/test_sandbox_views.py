"""Integration tests for the grade sandbox page."""
from unittest.mock import patch

import pytest
from bs4 import BeautifulSoup
from django.core.cache import cache
from django.urls import reverse

# pylint: disable=import-error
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


@pytest.mark.integration
@patch("courses.views.list_courses", return_value=[CURRENT_COURSE])
class GradeSandboxPageTests(ConnectedStudentTestCase):
    """The grade sandbox starts from my real Canvas grades."""

    def setUp(self):
        super().setUp()
        cache.clear()
        grade = patch("courses.sandbox_views.get_course_grade", return_value=CANVAS_GRADE)
        self.canvas_grade = grade.start()
        self.addCleanup(grade.stop)
        groups = patch("courses.sandbox_views.list_assignment_groups", return_value=GROUPS)
        self.canvas_groups = groups.start()
        self.addCleanup(groups.stop)

    def open_sandbox(self, course_id=1):
        """Open one course's grade sandbox as the signed-in student."""
        return self.client.get(reverse("grade_sandbox", args=[course_id]))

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
