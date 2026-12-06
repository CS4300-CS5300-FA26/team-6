"""Integration tests for setting up my categories in the grade sandbox."""
from unittest.mock import patch

import pytest
from bs4 import BeautifulSoup

# pylint: disable=import-error
from courses.test_sandbox_adjust import NAME_PROBLEM, AdjustSandboxTestCase, alerts
from courses.test_sandbox_views import CANVAS_GRADE
from courses.tests import CURRENT_COURSE

LIMIT = "The limit is 15 categories."
WEIGHT_PROBLEM = "Weights must be a number from 0 to 100, with at most 2 decimal places."
# Typed into a weight box: blank, letters, commas, Python-only number forms, other
# scripts' digits, numbers out of range, and more than 2 decimal places
NOT_WEIGHTS = ("", " ", "abc", "1,0", "1e1", "١٢", "nan", "-5", "100.01", "33.333")
# Names refused: blank, only spaces, over 80 characters, and hidden control characters
NOT_NAMES = ("", "   ", "x" * 81, "Lab\x00s", "Lab\x07s")
# Exams (86 + 200) of 300 and homework 18 of 20: 0.95333 * 60 + 0.90 * 40 = 93.2
STARTING_GRADE = "93.2%"


@pytest.mark.integration
@patch("courses.views.list_courses", return_value=[CURRENT_COURSE])
class AddCategoryTests(AdjustSandboxTestCase):
    """I can add the categories my syllabus has, at the weight it gives them."""

    def add_category(self, response, name, weight=None):
        """Type a category into the Add category boxes and click Add category."""
        typed = {"new-category-name": name}
        if weight is not None:
            typed["new-category-weight"] = weight
        return self.click(response, "new-category", typed)

    def category_names(self, response):
        """The categories shown, in order."""
        page = BeautifulSoup(response.content, "html.parser")
        return [heading.get_text(strip=True)
                for heading in page.select("section.sandbox-category h2")]

    def category(self, response, name):
        """One category's section in a response."""
        page = BeautifulSoup(response.content, "html.parser")
        heading = next((found for found in page.select("section.sandbox-category h2")
                        if found.get_text(strip=True) == name), None)
        self.assertIsNotNone(heading, f"No {name} category")
        return heading.find_parent("section")

    def add_box(self, response):
        """The Add category boxes in a response."""
        add_box = BeautifulSoup(response.content, "html.parser").find(id="add-category")
        self.assertIsNotNone(add_box, "No Add category boxes")
        return add_box

    def test_a_category_i_add_counts_with_its_weight(self, _list_courses):
        """Participation at 10% with a full-marks assignment in it raises my grade by 10."""
        added = self.add_category(self.client.get(self.url), "Participation", "10")

        self.assertEqual(self.category_names(added), ["Exams", "Homework", "Participation"])
        participation = self.category(added, "Participation")
        self.assertIn("Weight 10%", participation.get_text(" "))
        category_id = participation["aria-labelledby"].removeprefix("category-")
        response = self.click(added, f"add-{category_id}", {
            f"new-{category_id}-name": "Attendance", f"new-{category_id}-points": "10"})
        # Weights add to 110, so the extra 10 is extra credit, as in Canvas:
        # 0.95333 * 60 + 0.90 * 40 + 1.0 * 10 = 103.2
        self.assertEqual(self.grade(response), "103.2%")

    def test_an_empty_category_is_marked_and_left_out(self, _list_courses):
        """A category with nothing in it says so and doesn't change my grade."""
        response = self.add_category(self.client.get(self.url), "Labs", "20")

        self.assertIn("Empty: not counted", self.category(response, "Labs").get_text(" "))
        self.assertEqual(self.grade(response), STARTING_GRADE)

    def test_the_limit_is_15_categories(self, _list_courses):
        """Exams and Homework plus 13 more make 15; then the Add category boxes go away."""
        response = self.client.get(self.url)
        for number in range(3, 16):
            response = self.add_category(response, f"Category {number}", "0")

        self.assertEqual(len(self.category_names(response)), 15)
        self.assertContains(response, LIMIT)
        self.assertIsNone(BeautifulSoup(response.content, "html.parser").find(id="add-category"))
        refused = self.post({"new-category-name": "One more", "new-category-weight": "0",
                             "action": "new-category"})
        self.assertEqual(refused.status_code, 400)

    def test_a_bad_name_says_why_and_keeps_my_weight(self, _list_courses):
        """A name that's blank, too long, or has control characters isn't added."""
        page = self.client.get(self.url)
        for name in NOT_NAMES:
            with self.subTest(name=name):
                response = self.add_category(page, name, "20")

                self.assertEqual(self.category_names(response), ["Exams", "Homework"])
                add_box = self.add_box(response)
                self.assertEqual(alerts(add_box), [NAME_PROBLEM])
                self.assertEqual(add_box.find("input", attrs={"name": "new-category-weight"})
                                 .get("value"), "20")

    def test_a_name_i_already_have_says_so(self, _list_courses):
        """Two categories with one name couldn't be told apart, whatever the case or spaces."""
        page = self.add_category(self.client.get(self.url), "Labs", "20")
        for name, existing in (("Exams", "Exams"), ("exams", "Exams"), ("  HOMEWORK ", "Homework"),
                               ("labs", "Labs")):
            with self.subTest(name=name):
                response = self.add_category(page, name, "10")

                self.assertEqual(self.category_names(response), ["Exams", "Homework", "Labs"])
                self.assertEqual(alerts(self.add_box(response)),
                                 [f"There's already a category called {existing}."])

    def test_a_bad_weight_says_why_and_keeps_my_name(self, _list_courses):
        """A weight must be a plain number from 0 to 100, so the grade math stays sensible."""
        page = self.client.get(self.url)
        for weight in NOT_WEIGHTS:
            with self.subTest(weight=weight):
                response = self.add_category(page, "Labs", weight)

                self.assertEqual(self.category_names(response), ["Exams", "Homework"])
                add_box = self.add_box(response)
                self.assertEqual(alerts(add_box), [WEIGHT_PROBLEM])
                self.assertEqual(add_box.find("input", attrs={"name": "new-category-name"})
                                 .get("value"), "Labs")

    def test_a_bad_name_and_weight_say_both(self, _list_courses):
        """Each problem is named, in the order the boxes appear."""
        response = self.add_category(self.client.get(self.url), "", "abc")

        self.assertEqual(alerts(self.add_box(response)), [NAME_PROBLEM, WEIGHT_PROBLEM])

    def test_categories_i_add_stay_after_other_clicks(self, _list_courses):
        """Unlocking an assignment redraws the sandbox without losing my category."""
        added = self.add_category(self.client.get(self.url), "Labs", "20")

        response = self.click(added, "unlock-11")

        self.assertEqual(self.category_names(response), ["Exams", "Homework", "Labs"])

    def test_reset_sandbox_takes_out_categories_i_added(self, _list_courses):
        """Reset sandbox goes back to the categories Canvas has."""
        added = self.add_category(self.client.get(self.url), "Labs", "20")

        response = self.click(added, "reset-all")

        self.assertEqual(self.category_names(response), ["Exams", "Homework"])

    def test_total_points_course_adds_a_category_without_a_weight(self, _list_courses):
        """When the course counts total points, weights don't matter, so there's no box."""
        self.canvas_grade.return_value = {**CANVAS_GRADE, "apply_assignment_group_weights": False}
        page = self.client.get(self.url)
        self.assertIsNone(self.add_box(page).find("input", attrs={"name": "new-category-weight"}))

        response = self.add_category(page, "Labs")

        self.assertEqual(self.category_names(response), ["Exams", "Homework", "Labs"])

    def test_course_without_categories_can_still_add_one(self, _list_courses):
        """A course with nothing in Canvas yet still lets me set up my first category."""
        self.canvas_groups.return_value = []
        page = self.client.get(self.url)

        response = self.add_category(page, "Exams", "100")

        self.assertEqual(self.category_names(response), ["Exams"])
