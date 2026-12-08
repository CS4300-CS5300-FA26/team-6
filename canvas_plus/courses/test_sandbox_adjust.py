"""Integration tests for adjusting my assignments in the grade sandbox."""
from unittest.mock import patch

import pytest
from bs4 import BeautifulSoup

# pylint: disable=import-error
from courses.test_sandbox_views import SandboxTestCase, canvas_assignment
from courses.tests import CURRENT_COURSE

MAX_PROBLEM = ("Max points must be a number more than 0 and up to 10,000, "
               "with at most 2 decimal places.")
NAME_PROBLEM = "Give it a name of 1 to 80 characters."
POINTS_PROBLEM = ("Points must be a number more than 0 and up to 10,000, "
                  "with at most 2 decimal places.")
# Typed into a points or max box: blank, letters, commas, Python-only number forms,
# other scripts' digits, numbers out of range, and more than 2 decimal places
NOT_PLAIN_NUMBERS_IN_RANGE = ("", " ", "k", "1,000", "1_000", "1e3", "١٢", "0x10", "50%",
                              "nan", "inf", "0", "-5", "10000.01", "9.999", "0.001")


def alerts(element):
    """The problems shown in part of the page, in order."""
    return [alert.get_text(strip=True) for alert in element.find_all(attrs={"role": "alert"})]


# Exams and its midterm as a sandbox saved before #164 kept them
SAVED_EXAMS = {"id": "1", "name": "Exams", "weight": 60, "drop_lowest": 0, "drop_highest": 0}
SAVED_MIDTERM = {"category": "1", "score": 86, "max_points": 100, "counts": True,
                 "extra_credit": False, "assignment_id": 11, "name": "Midterm", "graded": True,
                 "status": ""}

# Canvas gave me 12 out of 10 on HW 1, the only assignment in the course
EXTRA_CREDIT_GROUPS = [{"id": 2, "name": "Homework", "group_weight": 100, "rules": {},
                        "assignments": [canvas_assignment(21, "HW 1", 10, score=12)]}]


class AdjustSandboxTestCase(SandboxTestCase):
    """A signed-in student's grade sandbox, with ways to post, click, and read it."""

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

    def click(self, response, action, typed=None):
        """Click a button on a drawn sandbox: htmx sends every field the page drew, as drawn,
        with anything I typed into a box or picked from a dropdown."""
        form = BeautifulSoup(response.content, "html.parser").find("form", id="sandbox-form")
        self.assertIsNotNone(form, "No sandbox form to click in")
        drawn = {field["name"]: field.get("value", "") for field in form.find_all("input")
                 if field.get("name") and not field.has_attr("disabled")
                 and (field.get("type") != "checkbox" or field.has_attr("checked"))}
        for dropdown in form.find_all("select"):
            picked = dropdown.find("option", selected=True) or dropdown.find("option")
            if dropdown.get("name") and not dropdown.has_attr("disabled") and picked:
                drawn[dropdown["name"]] = picked.get("value", "")
        clicked = self.post({**drawn, **(typed or {}), "action": action})
        self.assertEqual(clicked.status_code, 200, f"{action} was refused")
        return clicked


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


@pytest.mark.integration
@patch("courses.views.list_courses", return_value=[CURRENT_COURSE])
class ChangeMaxTests(AdjustSandboxTestCase):
    """I can change an unlocked assignment's max points."""

    def change_max(self, assignment_id, max_points, **scores):
        """Change one assignment's max the way its box does when I leave it."""
        return self.post({**scores, f"max-{assignment_id}": max_points,
                          "action": f"max-{assignment_id}"})

    def test_lowering_the_max_below_my_score_drops_the_score(self, _list_courses):
        """The final's score follows its max down from 200 to 150."""
        page = BeautifulSoup(self.client.get(self.url).content, "html.parser")
        box = page.find("input", attrs={"aria-label": "Max points for Final"})
        self.assertIsNotNone(box, "No max points box for the final")
        self.assertEqual((box.get("name"), box.get("value")), ("max-12", "200"))
        self.assertEqual((box.get("hx-post"), box.get("hx-target"), box.get("hx-trigger")),
                         (self.url, "#sandbox", "change"))

        response = self.change_max(12, "150", **{"score-12": "200"})

        final = self.slider(response, "Final")
        self.assertEqual((final["value"], final["max"]), ("150", "150"))
        # Exams (86 + 150) of 250 is 94.4%: 0.944 * 60 + 0.90 * 40 = 92.64
        self.assertEqual(self.grade(response), "92.64%")

    def test_raising_the_max_keeps_my_score_and_lets_it_go_higher(self, _list_courses):
        """Raising the final's max to 250 keeps my 100, and the slider can reach 250."""
        self.client.get(self.url)

        response = self.change_max(12, "250", **{"score-12": "100"})

        final = self.slider(response, "Final")
        self.assertEqual((final["value"], final["max"]), ("100", "250"))
        # Exams (86 + 250) of 350 is 96%: 0.96 * 60 + 0.90 * 40 = 93.6
        self.assertEqual(self.grade(self.post({"score-12": "250"})), "93.6%")

    def test_a_max_that_isnt_a_plain_number_in_range_says_why(self, _list_courses):
        """A bad max is refused with a reason, and the final keeps its max and my score."""
        self.client.get(self.url)

        for max_points in NOT_PLAIN_NUMBERS_IN_RANGE:
            with self.subTest(max_points=max_points):
                response = self.change_max(12, max_points, **{"score-12": "150"})

                self.assertEqual(response.status_code, 200)
                final = self.slider(response, "Final")
                self.assertEqual((final["value"], final["max"]), ("150", "200"))
                box = final.find_parent(class_="sandbox-assignment")
                self.assertEqual(alerts(box), [MAX_PROBLEM])
                self.assertEqual(box.find("input", attrs={"name": "max-12"})["value"], "200")

    def test_a_plain_number_max_on_an_unlocked_assignment_is_accepted(self, _list_courses):
        """Spaces around a max are fine, up to 10,000; a locked assignment's max can't change."""
        self.client.get(self.url)

        response = self.change_max(12, " 10000 ")

        self.assertEqual(self.slider(response, "Final")["max"], "10000")
        self.assertEqual(alerts(BeautifulSoup(response.content, "html.parser")), [])
        self.assertEqual(self.change_max(11, "50").status_code, 400, "The locked midterm changed")


@pytest.mark.integration
@patch("courses.views.list_courses", return_value=[CURRENT_COURSE])
class MadeUpAssignmentTests(AdjustSandboxTestCase):
    """I can add made-up assignments to a category, and delete them."""

    def add(self, category_id, name, points, extra_credit=False):
        """Add a made-up assignment the way a category's Add button does."""
        data = {f"new-{category_id}-name": name, f"new-{category_id}-points": points,
                "action": f"add-{category_id}"}
        if extra_credit:
            data[f"new-{category_id}-extra_credit"] = "on"
        return self.post(data)

    def test_made_up_assignment_starts_at_full_marks_and_counts(self, _list_courses):
        """A made-up 100-point project starts at 100 of 100 and counts toward my grade."""
        page = BeautifulSoup(self.client.get(self.url).content, "html.parser")
        button = page.find("button", attrs={"name": "action", "value": "add-1"})
        self.assertIsNotNone(button, "No Add button for Exams")
        self.assertEqual((button.get("hx-post"), button.get("hx-target")), (self.url, "#sandbox"))

        response = self.add(1, "Final project", "100")

        project = self.slider(response, "Final project")
        self.assertEqual((project["value"], project["max"]), ("100", "100"))
        self.assertTrue(project.get("name", "").startswith("score-"))
        self.assertIn("Made up", project.find_parent(class_="sandbox-assignment").get_text(" "))
        # Exams (86 + 200 + 100) of 400 is 96.5%: 0.965 * 60 + 0.90 * 40 = 93.9
        self.assertEqual(self.grade(response), "93.9%")

    def test_course_with_no_assignments_yet_can_still_add_one(self, _list_courses):
        """With categories but nothing in Canvas yet, I can add my first made-up assignment."""
        self.canvas_groups.return_value = [{"id": 1, "name": "Exams", "group_weight": 60,
                                            "rules": {}, "assignments": []}]
        page = BeautifulSoup(self.client.get(self.url).content, "html.parser")
        self.assertIn("No assignments in Canvas yet", page.get_text())
        self.assertIsNotNone(page.find("button", attrs={"name": "action", "value": "add-1"}),
                             "No Add button for Exams")

        response = self.add(1, "Final project", "100")

        self.assertEqual(self.slider(response, "Final project")["value"], "100")
        self.assertEqual(self.grade(response), "100%")

    def test_empty_course_keeps_saying_so_after_every_click(self, _list_courses):
        """Adding, deleting, or resetting doesn't put assignments in Canvas, so the note stays."""
        self.canvas_groups.return_value = [{"id": 1, "name": "Exams", "group_weight": 60,
                                            "rules": {}, "assignments": []}]
        self.client.get(self.url)

        for label, data in (
                ("add", {"new-1-name": "Final project", "new-1-points": "100", "action": "add-1"}),
                ("delete", {"action": "delete-made-up-1"}),
                ("reset", {"action": "reset-all"})):
            with self.subTest(click=label):
                self.assertContains(self.post(data), "No assignments in Canvas yet")

    def test_made_up_extra_credit_adds_points_but_not_points_possible(self, _list_courses):
        """A 5-point extra credit quiz makes homework 23 of 20."""
        self.client.get(self.url)

        response = self.add(2, "Bonus quiz", "5", extra_credit=True)

        self.assertEqual(self.slider(response, "Bonus quiz")["value"], "5")
        total = BeautifulSoup(response.content, "html.parser").find(id="total-2")
        self.assertIsNotNone(total, "No homework total in the response")
        self.assertEqual(total.get_text(strip=True), "23 / 20")
        # Exams 286 of 300 and homework 23 of 20: 57.2 + 1.15 * 40 = 103.2
        self.assertEqual(self.grade(response), "103.2%")

    def test_deleting_a_made_up_assignment_takes_it_out_of_my_grade(self, _list_courses):
        """A deleted made-up assignment is gone; Canvas's own assignments can't be deleted."""
        self.client.get(self.url)
        added = self.add(1, "Final project", "100")
        made_up_id = self.slider(added, "Final project")["name"].removeprefix("score-")
        page = BeautifulSoup(added.content, "html.parser")
        button = page.find("button", attrs={"name": "action", "value": f"delete-{made_up_id}"})
        self.assertIsNotNone(button, "No Delete button for the made-up project")
        self.assertEqual(button.get_text(strip=True), "Delete")
        self.assertEqual((button.get("hx-post"), button.get("hx-target")), (self.url, "#sandbox"))
        self.assertIsNone(page.find("button", attrs={"value": "delete-12"}), "Final can be deleted")

        response = self.post({"action": f"delete-{made_up_id}"})

        page = BeautifulSoup(response.content, "html.parser")
        self.assertIsNone(page.find("input", attrs={"aria-label": "Score for Final project"}))
        self.assertEqual(self.grade(response), "93.2%")
        self.assertEqual(self.post({"action": "delete-12"}).status_code, 400)

    def test_twenty_sixth_made_up_assignment_is_refused(self, _list_courses):
        """After 25 made-up assignments I'm told the limit, and a 26th isn't added."""
        self.client.get(self.url)

        for number in range(1, 26):
            response = self.add(1, f"Project {number}", "10")
            self.assertEqual(response.status_code, 200, f"Project {number} wasn't added")

        self.assertContains(response, "The limit is 25 made-up assignments.")
        self.assertNotContains(response, 'value="add-1"')
        self.assertEqual(self.add(1, "Project 26", "10").status_code, 400)

    def add_box(self, response, category_id):
        """The Add box for one category in a response."""
        button = BeautifulSoup(response.content, "html.parser").find(
            "button", attrs={"name": "action", "value": f"add-{category_id}"})
        self.assertIsNotNone(button, f"No Add button for category {category_id}")
        return button.find_parent("fieldset")

    def test_a_bad_name_says_why_and_keeps_my_points(self, _list_courses):
        """A name must be 1 to 80 characters with no hidden control characters."""
        self.client.get(self.url)

        for name in ("", "   ", "x" * 81, "Pro\x00ject", "Pro\x07ject"):
            with self.subTest(name=name):
                response = self.add(1, name, "10")

                self.assertEqual(response.status_code, 200)
                box = self.add_box(response, 1)
                self.assertEqual(alerts(box), [NAME_PROBLEM])
                self.assertEqual(box.find("input", attrs={"name": "new-1-points"})["value"], "10")
                self.assertEqual(self.grade(response), "93.2%", "Something was added")

    def test_bad_points_say_why_and_keep_my_name(self, _list_courses):
        """Points must be a plain number more than 0 and up to 10,000."""
        self.client.get(self.url)

        for points in NOT_PLAIN_NUMBERS_IN_RANGE:
            with self.subTest(points=points):
                response = self.add(2, "Bonus quiz", points, extra_credit=True)

                self.assertEqual(response.status_code, 200)
                box = self.add_box(response, 2)
                self.assertEqual(alerts(box), [POINTS_PROBLEM])
                self.assertEqual(box.find("input", attrs={"name": "new-2-name"})["value"],
                                 "Bonus quiz")
                self.assertEqual(box.find("input", attrs={"name": "new-2-points"})["value"], points)
                self.assertTrue(box.find("input", attrs={"name": "new-2-extra_credit"})
                                .has_attr("checked"), "Extra credit was unticked")
                self.assertEqual(self.grade(response), "93.2%", "Something was added")

    def test_a_blank_add_names_both_problems(self, _list_courses):
        """Clicking Add with nothing typed says what's missing in both boxes."""
        self.client.get(self.url)

        self.assertEqual(alerts(self.add_box(self.add(1, "", ""), 1)),
                         [NAME_PROBLEM, POINTS_PROBLEM])

    def test_a_plain_name_and_points_are_added(self, _list_courses):
        """Spaces around a name or points are fine; an unknown category is refused."""
        self.client.get(self.url)

        project = self.slider(self.add(1, "  Project  ", " 0.5 "), "Project")

        self.assertEqual((project["value"], project["max"]), ("0.5", "0.5"))
        self.assertEqual(self.add(999, "Project", "10").status_code, 400, "No such category")


@pytest.mark.integration
@patch("courses.views.list_courses", return_value=[CURRENT_COURSE])
class ResetTests(AdjustSandboxTestCase):
    """I can put one assignment, or the whole sandbox, back to what Canvas has."""

    def reset_button(self, response, value):
        """The reset button that sends this action, wired to redraw the sandbox."""
        page = BeautifulSoup(response.content, "html.parser")
        button = page.find("button", attrs={"name": "action", "value": value})
        self.assertIsNotNone(button, f"No {value} button")
        self.assertEqual((button.get("hx-post"), button.get("hx-target")), (self.url, "#sandbox"))
        return button

    def test_resetting_one_assignment_puts_back_what_canvas_has(self, _list_courses):
        """Resetting the final undoes its new max and score, and leaves the midterm alone."""
        self.assertEqual(self.reset_button(self.client.get(self.url), "reset-12")
                         .get_text(strip=True), "Reset")
        self.post({"action": "unlock-11"})
        self.post({"score-11": "50", "score-12": "200", "max-12": "150", "action": "max-12"})

        response = self.post({"score-11": "50", "score-12": "150", "action": "reset-12"})

        final, midterm = self.slider(response, "Final"), self.slider(response, "Midterm")
        self.assertEqual((final["value"], final["max"]), ("200", "200"))
        self.assertEqual((midterm["value"], midterm.has_attr("disabled")), ("50", False))
        # Exams (50 + 200) of 300 and homework 18 of 20: 0.8333 * 60 + 0.90 * 40 = 86
        self.assertEqual(self.grade(response), "86%")
        midterm = self.slider(self.post({"score-11": "50", "action": "reset-11"}), "Midterm")
        self.assertEqual((midterm["value"], midterm.has_attr("disabled")), ("86", True))

    def test_resetting_the_sandbox_puts_back_everything(self, _list_courses):
        """Every change goes, made-up assignments included, and my grade is back to the start."""
        self.reset_button(self.client.get(self.url), "reset-all")
        self.post({"action": "off-12"})
        self.post({"action": "unlock-11"})
        self.post({"new-1-name": "Final project", "new-1-points": "100", "action": "add-1"})

        response = self.post({"score-11": "0", "action": "reset-all"})

        final, midterm = self.slider(response, "Final"), self.slider(response, "Midterm")
        self.assertFalse(final.has_attr("disabled"))
        self.assertEqual((midterm["value"], midterm.has_attr("disabled")), ("86", True))
        page = BeautifulSoup(response.content, "html.parser")
        self.assertIsNone(page.find("input", attrs={"aria-label": "Score for Final project"}))
        self.assertEqual(self.grade(response), "93.2%")

    def test_only_canvas_assignments_can_be_reset(self, _list_courses):
        """A made-up assignment is deleted, not reset, and an unknown one can't be reset."""
        self.client.get(self.url)
        self.post({"new-1-name": "Final project", "new-1-points": "100", "action": "add-1"})

        self.assertEqual(self.post({"action": "reset-12"}).status_code, 200)
        self.assertEqual(self.post({"action": "reset-made-up-1"}).status_code, 400)
        self.assertEqual(self.post({"action": "reset-999"}).status_code, 400)


@pytest.mark.integration
@patch("courses.views.list_courses", return_value=[CURRENT_COURSE])
class OlderSandboxTests(AdjustSandboxTestCase):
    """A sandbox saved by an older version starts over instead of breaking."""

    def assert_reloads(self, older, data):
        """A sandbox left open across an upgrade reloads from Canvas, never a server error."""
        self.client.get(self.url)
        session = self.client.session
        session["grade-sandbox:1"] = older
        session.save()
        self.client.raise_request_exception = False

        response = self.post(data)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.headers.get("HX-Redirect"), self.url)

    def test_sandbox_saved_before_adjustments_reloads_the_page(self, _list_courses):
        """Before #164: no current copy, and rows without locks."""
        self.assert_reloads({"weighted": True, "categories": [SAVED_EXAMS],
                             "rows": [SAVED_MIDTERM]}, {"score-11": "50"})

    def test_sandbox_saved_before_categories_could_change_reloads_the_page(self, _list_courses):
        """Before #165: the current copy kept only rows, so it has no categories to change."""
        midterm = {**SAVED_MIDTERM, "locked": True, "made_up": False}
        self.assert_reloads({"weighted": True, "categories": [SAVED_EXAMS],
                             "rows": [midterm], "current": [midterm]}, {"action": "unlock-11"})


@pytest.mark.integration
@patch("courses.views.list_courses", return_value=[CURRENT_COURSE])
class SliderTests(AdjustSandboxTestCase):
    """Moving a slider only does math; only clicks change what the sandbox keeps."""

    def test_moving_a_slider_keeps_nothing(self, _list_courses):
        """A slider request that arrives late, after a click, has nothing to undo it with."""
        self.client.get(self.url)
        kept = self.client.session["grade-sandbox:1"]["current"]

        response = self.post({"score-12": "100"})

        self.assertEqual(self.grade(response), "73.2%")
        self.assertEqual(self.client.session["grade-sandbox:1"]["current"], kept)


@pytest.mark.integration
@patch("courses.views.list_courses", return_value=[CURRENT_COURSE])
class ButtonLabelTests(AdjustSandboxTestCase):
    """A screen reader hears which assignment each button is for, not just "Lock"."""

    def labels(self, response):
        """Each action button's spoken name, by the action it sends."""
        page = BeautifulSoup(response.content, "html.parser")
        return {button["value"]: button.get("aria-label")
                for button in page.find_all("button", attrs={"name": "action"})}

    def test_each_button_names_its_assignment(self, _list_courses):
        """Lock, Turn off, Reset, Delete, and Add each say which assignment or category."""
        labels = self.labels(self.client.get(self.url))
        added = self.labels(self.post({"new-1-name": "Final project", "new-1-points": "100",
                                       "action": "add-1"}))

        self.assertEqual(
            [labels.get(value) for value in ("unlock-11", "lock-12", "off-12", "on-22",
                                              "reset-12", "add-1")],
            ["Unlock Midterm", "Lock Final", "Turn off Final", "Turn on HW 2", "Reset Final",
             "Add a made-up assignment to Exams"])
        self.assertEqual(added.get("delete-made-up-1"), "Delete Final project")


@pytest.mark.integration
@patch("courses.views.list_courses", return_value=[CURRENT_COURSE])
class DrawnNumberTests(AdjustSandboxTestCase):
    """The page draws exactly the numbers the server has, so a click never sends back too much."""

    def test_canvas_decimals_come_back_exactly_on_every_click(self, _list_courses):
        """A quiz scored 10.6667 of 10 and an assignment worth 2.375 survive unlock, lock, reset."""
        self.canvas_groups.return_value = [{
            "id": 2, "name": "Homework", "group_weight": 100, "rules": {}, "assignments": [
                canvas_assignment(21, "Quiz 1", 10, score=10.6667),
                canvas_assignment(22, "Quiz 2", 2.375)]}]
        page = self.client.get(self.url)
        quiz_2 = self.slider(page, "Quiz 2")
        self.assertEqual((quiz_2["value"], quiz_2["max"]), ("2.375", "2.375"))

        unlocked = self.click(page, "unlock-21")

        quiz_1 = self.slider(unlocked, "Quiz 1")
        self.assertEqual((quiz_1["value"], quiz_1["max"]), ("10.6667", "10.6667"))
        self.click(self.click(unlocked, "lock-21"), "reset-all")

    def test_stephens_steps_leave_the_sandbox_working(self, _list_courses):
        """A max of 9.999 is refused with a reason, and Reset sandbox still works after it."""
        page = self.client.get(self.url)

        refused = self.click(page, "max-12", {"max-12": "9.999"})

        final = self.slider(refused, "Final")
        self.assertEqual(final["max"], "200")
        self.assertEqual(alerts(final.find_parent(class_="sandbox-assignment")), [MAX_PROBLEM])
        self.assertEqual(self.grade(self.click(refused, "reset-all")), "93.2%")


@pytest.mark.integration
@patch("courses.views.list_courses", return_value=[CURRENT_COURSE])
class OneClickAtATimeTests(AdjustSandboxTestCase):
    """Clicks are never cancelled or doubled, however fast I type, drag, or click."""

    def test_only_sliders_recalculate_as_i_go(self, _list_courses):
        """Typing in a Max or Add box sends nothing until I leave the box or click Add."""
        form = BeautifulSoup(self.client.get(self.url).content, "html.parser").find(
            "form", id="sandbox-form")

        self.assertEqual(form.get("hx-trigger"), "input target:input[type=range] delay:150ms")

    def test_every_click_greys_out_every_button_until_it_finishes(self, _list_courses):
        """A double-click or a fast second click can't send a second change mid-request."""
        form = BeautifulSoup(self.client.get(self.url).content, "html.parser").find(
            "form", id="sandbox-form")
        controls = (form.find_all("button", attrs={"name": "action"})
                    + form.find_all("input", attrs={"hx-post": True}))

        self.assertGreater(len(controls), 10)
        for control in controls:
            with self.subTest(control=control.get("value") or control.get("name")):
                self.assertEqual(control.get("hx-disabled-elt"), "#sandbox-form button")


@pytest.mark.integration
@patch("courses.views.list_courses", return_value=[CURRENT_COURSE])
class SliderStepTests(AdjustSandboxTestCase):
    """Whole-point sliders move a point at a time, so 6 of 10 is easy to land on."""

    def test_whole_points_step_by_one_and_decimals_stay_exact(self, _list_courses):
        """10, 10.00, and 12 of 10 step by 1; 7.5, 9.99, and Canvas's 10.6667 can't snap."""
        self.canvas_groups.return_value = [{
            "id": 2, "name": "Homework", "group_weight": 100, "rules": {}, "assignments": [
                canvas_assignment(21, "Quiz 1", 10, score=10.6667),
                canvas_assignment(22, "Quiz 2", 7.5),
                canvas_assignment(23, "Quiz 3", 10),
                canvas_assignment(24, "Quiz 4", 10, score=12)]}]
        page = self.client.get(self.url)
        unlocked = self.click(self.click(page, "unlock-21"), "unlock-24")
        added = self.click(self.click(unlocked, "add-2", {"new-2-name": "Bonus",
                                                           "new-2-points": "9.99"}),
                           "add-2", {"new-2-name": "Extra", "new-2-points": "10.00"})

        steps = {name: self.slider(added, name).get("step")
                 for name in ("Quiz 1", "Quiz 2", "Quiz 3", "Quiz 4", "Bonus", "Extra")}

        self.assertEqual(steps, {"Quiz 1": "any", "Quiz 2": "any", "Quiz 3": "1",
                                 "Quiz 4": "1", "Bonus": "any", "Extra": "1"})


def score_problem(top):
    """What I'm told when a typed score isn't valid for a slider reaching this top."""
    return f"Scores must be a number from 0 to {top}, with at most 2 decimal places."


@pytest.mark.integration
@patch("courses.views.list_courses", return_value=[CURRENT_COURSE])
class TypedScoreTests(AdjustSandboxTestCase):
    """I can type an exact score when a slider can't land on it."""

    def score_box(self, response, name):
        """The box for typing one assignment's score, or None when it has none."""
        page = BeautifulSoup(response.content, "html.parser")
        return page.find("input", attrs={"aria-label": f"Type a score for {name}"})

    def test_typing_a_score_moves_the_slider_and_my_grade(self, _list_courses):
        """Typing 150.5 for the final and leaving the box puts the slider and grade there."""
        page = self.client.get(self.url)
        box = self.score_box(page, "Final")
        self.assertIsNotNone(box, "No box to type the final's score")
        self.assertEqual((box.get("name"), box.get("value")), ("typed-12", "200"))
        self.assertEqual((box.get("hx-post"), box.get("hx-target"), box.get("hx-trigger"),
                          box.get("hx-disabled-elt")),
                         (self.url, "#sandbox", "change", "#sandbox-form button"))
        self.assertIn('"type-12"', box.get("hx-vals", ""))

        response = self.click(page, "type-12", {"typed-12": "150.5"})

        final = self.slider(response, "Final")
        self.assertEqual((final["value"], final["step"]), ("150.5", "any"))
        self.assertEqual(self.score_box(response, "Final")["value"], "150.5")
        # Exams (86 + 150.5) of 300 is 78.83%: 0.78833 * 60 + 0.90 * 40 = 83.3
        self.assertEqual(self.grade(response), "83.3%")

    def test_a_typed_score_can_be_zero_or_the_top(self, _list_courses):
        """0 and the slider's top are fine, and Canvas's 12 of 10 can be typed back."""
        page = self.client.get(self.url)

        self.assertEqual(self.slider(self.click(page, "type-12", {"typed-12": "0"}),
                                     "Final")["value"], "0")
        self.assertEqual(self.slider(self.click(page, "type-12", {"typed-12": " 200 "}),
                                     "Final")["value"], "200")
        self.canvas_groups.return_value = EXTRA_CREDIT_GROUPS
        unlocked = self.click(self.client.get(self.url), "unlock-21")
        self.assertEqual(self.slider(self.click(unlocked, "type-21", {"typed-21": "12"}),
                                     "HW 1")["value"], "12")

    def test_a_bad_typed_score_says_why_and_keeps_my_score(self, _list_courses):
        """Anything but a number from 0 to the slider's top, to 2 decimals, is refused."""
        page = self.client.get(self.url)

        for typed in ("", " ", "k", "1,000", "1_000", "1e3", "١٢", "nan", "inf", "-1",
                      "200.01", "9.999"):
            with self.subTest(typed=typed):
                response = self.click(page, "type-12", {"typed-12": typed})

                final = self.slider(response, "Final")
                self.assertEqual(final["value"], "200")
                self.assertEqual(alerts(final.find_parent(class_="sandbox-assignment")),
                                 [score_problem(200)])

    def test_the_message_names_the_real_top(self, _list_courses):
        """When Canvas gave me 12 of 10, the slider's top is 12, and the message says so."""
        self.canvas_groups.return_value = EXTRA_CREDIT_GROUPS
        unlocked = self.click(self.client.get(self.url), "unlock-21")

        response = self.click(unlocked, "type-21", {"typed-21": "12.01"})

        box = self.slider(response, "HW 1").find_parent(class_="sandbox-assignment")
        self.assertEqual(alerts(box), [score_problem(12)])

    def test_only_movable_assignments_have_a_box(self, _list_courses):
        """Locked, excused, and turned-off assignments show their score but can't be typed."""
        page = self.client.get(self.url)

        for name in ("Midterm", "HW 2", "Reading log"):
            with self.subTest(name=name):
                self.assertIsNone(self.score_box(page, name))
        self.assertEqual(self.post({"typed-11": "50", "action": "type-11"}).status_code, 400)
