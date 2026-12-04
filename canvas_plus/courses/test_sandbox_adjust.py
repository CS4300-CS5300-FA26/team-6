"""Integration tests for adjusting my assignments in the grade sandbox."""
from unittest.mock import patch

import pytest
from bs4 import BeautifulSoup
from django.core.cache import cache
from django.urls import reverse

# pylint: disable=import-error
from courses.test_sandbox_views import CANVAS_GRADE, GROUPS, canvas_assignment
from courses.tests import CURRENT_COURSE, ConnectedStudentTestCase

# Canvas gave me 12 out of 10 on HW 1, the only assignment in the course
EXTRA_CREDIT_GROUPS = [{"id": 2, "name": "Homework", "group_weight": 100, "rules": {},
                        "assignments": [canvas_assignment(21, "HW 1", 10, score=12)]}]


class AdjustSandboxTestCase(ConnectedStudentTestCase):
    """A signed-in student's grade sandbox, with Canvas's answers faked."""

    def setUp(self):
        super().setUp()
        cache.clear()
        grade = patch("courses.sandbox_views.get_course_grade", return_value=CANVAS_GRADE)
        grade.start()
        self.addCleanup(grade.stop)
        groups = patch("courses.sandbox_views.list_assignment_groups", return_value=GROUPS)
        self.canvas_groups = groups.start()
        self.addCleanup(groups.stop)
        self.url = reverse("grade_sandbox", args=[1])

    def post(self, data):
        """Post to the sandbox the way htmx does, from a slider or a button."""
        return self.client.post(self.url, data, HTTP_HX_REQUEST="true")

    def slider(self, response, name):
        """The score slider for one assignment in a response."""
        page = BeautifulSoup(response.content, "html.parser")
        slider = page.find("input", attrs={"type": "range", "aria-label": f"Score for {name}"})
        self.assertIsNotNone(slider, f"No score slider for {name}")
        return slider

    def grade(self, response):
        """The sandbox grade shown in a response."""
        grade = BeautifulSoup(response.content, "html.parser").find(id="sandbox-grade")
        self.assertIsNotNone(grade, "No sandbox grade in the response")
        return grade.get_text(strip=True)


@pytest.mark.integration
@patch("courses.views.list_courses", return_value=[CURRENT_COURSE])
class LockAndUnlockTests(AdjustSandboxTestCase):
    """I can unlock any assignment to try a score on it, and lock one to keep its score."""

    def test_locked_assignment_says_to_unlock_it_first(self, _list_courses):
        """A locked graded assignment can't move, says why, and has a button to unlock it."""
        response = self.client.get(self.url)

        midterm = self.slider(response, "Midterm")
        self.assertTrue(midterm.has_attr("disabled"))
        box = midterm.find_parent(class_="sandbox-assignment")
        self.assertIn("Unlock it to try a score", box.get_text(" "))
        button = box.find("button", attrs={"name": "action", "value": "unlock-11"})
        self.assertIsNotNone(button, "No Unlock button for the midterm")
        self.assertEqual(button.get_text(strip=True), "Unlock")
        self.assertEqual((button.get("hx-post"), button.get("hx-target")), (self.url, "#sandbox"))

    def test_unlocking_keeps_my_grade_until_i_move_it(self, _list_courses):
        """Unlocking changes nothing by itself; then the slider moves my grade."""
        self.client.get(self.url)

        response = self.post({"score-12": "200", "action": "unlock-11"})

        midterm = self.slider(response, "Midterm")
        self.assertFalse(midterm.has_attr("disabled"))
        self.assertEqual(midterm.get("name"), "score-11")
        self.assertEqual(self.grade(response), "93.2%")
        # Exams (100 + 200) of 300 and homework 18 of 20: 1.0 * 60 + 0.90 * 40 = 96
        self.assertEqual(self.grade(self.post({"score-11": "100", "score-12": "200"})), "96%")

    def test_locking_keeps_my_score(self, _list_courses):
        """A score I tried and then locked stays, even if a slider later sends another."""
        self.client.get(self.url)

        response = self.post({"score-12": "100", "action": "lock-12"})

        final = self.slider(response, "Final")
        self.assertTrue(final.has_attr("disabled"))
        self.assertEqual(final["value"], "100")
        # Exams (86 + 100) of 300 is 62%: 0.62 * 60 + 0.90 * 40 = 73.2
        self.assertEqual(self.grade(response), "73.2%")
        self.assertEqual(self.grade(self.post({"score-12": "200"})), "73.2%")

    def test_real_extra_credit_stays_reachable(self, _list_courses):
        """Canvas's 12 of 10 can be lowered and raised back to 12, with the max of 10 marked."""
        self.canvas_groups.return_value = EXTRA_CREDIT_GROUPS
        self.client.get(self.url)

        response = self.post({"action": "unlock-21"})

        homework = self.slider(response, "HW 1")
        self.assertEqual(homework["max"], "12")
        ticks = BeautifulSoup(response.content, "html.parser").find(id=homework.get("list"))
        self.assertIsNotNone(ticks, "No tick marks for HW 1's slider")
        self.assertEqual([tick["value"] for tick in ticks.find_all("option")], ["10"])
        self.assertEqual(self.grade(self.post({"score-21": "8"})), "80%")
        self.assertEqual(self.grade(self.post({"score-21": "12"})), "120%")
        self.assertEqual(self.post({"score-21": "12.01"}).status_code, 400)

    def test_unknown_action_is_refused(self, _list_courses):
        """Only lock or unlock on an assignment in this sandbox is accepted."""
        self.client.get(self.url)

        for action in ("unlock-999", "unlock-abc", "explode-11", "unlock"):
            with self.subTest(action=action):
                self.assertEqual(self.post({"action": action}).status_code, 400)


@pytest.mark.integration
@patch("courses.views.list_courses", return_value=[CURRENT_COURSE])
class TurnOffTests(AdjustSandboxTestCase):
    """I can turn assignments off and on, including ones Canvas leaves out."""

    def test_turning_off_one_assignment_ignores_it(self, _list_courses):
        """A turned-off assignment can't move, and my grade ignores it."""
        box = self.slider(self.client.get(self.url), "Final").find_parent(
            class_="sandbox-assignment")
        button = box.find("button", attrs={"name": "action", "value": "off-12"})
        self.assertIsNotNone(button, "No Turn off button for the final")
        self.assertEqual(button.get_text(strip=True), "Turn off")
        self.assertEqual((button.get("hx-post"), button.get("hx-target")), (self.url, "#sandbox"))

        response = self.post({"score-12": "200", "action": "off-12"})

        final = self.slider(response, "Final")
        self.assertTrue(final.has_attr("disabled"))
        self.assertIsNotNone(final.find_parent(class_="sandbox-assignment").find(
            "button", attrs={"value": "on-12"}), "No Turn on button for the final")
        # Exams count only the midterm, 86 of 100: 0.86 * 60 + 0.90 * 40 = 87.6
        self.assertEqual(self.grade(response), "87.6%")
        self.assertEqual(self.grade(self.post({"score-12": "0"})), "87.6%")

    def test_turning_off_every_assignment_shows_a_dash(self, _list_courses):
        """With nothing left counting, there's no grade to show."""
        self.client.get(self.url)

        for assignment_id in (11, 12):
            self.post({"action": f"off-{assignment_id}"})
        response = self.post({"action": "off-21"})

        self.assertEqual(self.grade(response), "—")

    def test_assignments_canvas_leaves_out_can_be_turned_on(self, _list_courses):
        """An excused or not-counted assignment can be turned on and tried at full marks."""
        self.client.get(self.url)

        response = self.post({"action": "on-22"})

        homework = self.slider(response, "HW 2")
        self.assertFalse(homework.has_attr("disabled"))
        self.assertEqual((homework.get("name"), homework["value"]), ("score-22", "20"))
        # Exams (86 + 200) of 300 and homework (18 + 20) of 40: 57.2 + 0.95 * 40 = 95.2
        self.assertEqual(self.grade(response), "95.2%")
        # Adding the reading log's 10 of 10 makes homework 48 of 50: 57.2 + 0.96 * 40 = 95.6
        self.assertEqual(self.grade(self.post({"action": "on-23"})), "95.6%")
