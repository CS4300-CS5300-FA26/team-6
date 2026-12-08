"""Integration tests for setting up my categories in the grade sandbox."""
from unittest.mock import patch

import pytest
from bs4 import BeautifulSoup

# Django's TestCase is 6 classes deep before the sandbox helpers start
# pylint: disable=import-error,too-many-ancestors
from courses.test_sandbox_adjust import NAME_PROBLEM, AdjustSandboxTestCase, alerts
from courses.test_sandbox_views import CANVAS_GRADE, GROUPS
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


class CategoryTestCase(AdjustSandboxTestCase):
    """A grade sandbox with ways to set up and read its categories."""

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


@pytest.mark.integration
@patch("courses.views.list_courses", return_value=[CURRENT_COURSE])
class AddCategoryTests(CategoryTestCase):
    """I can add the categories my syllabus has, at the weight it gives them."""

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

    def test_names_trim_edge_whitespace_and_refuse_other_control_characters(self, _list_courses):
        """Line breaks and tabs at the edges are trimmed like spaces, so they're never saved;
        hidden characters that aren't whitespace are refused wherever they are."""
        response = self.add_category(self.client.get(self.url), "\nLabs\t", "20")
        self.assertEqual(self.category_names(response), ["Exams", "Homework", "Labs"])

        for name in ("\x07Labs", "Labs\x00", "\x1bLabs"):
            with self.subTest(name=name):
                refused = self.add_category(response, name, "20")

                self.assertEqual(self.category_names(refused), ["Exams", "Homework", "Labs"])
                self.assertEqual(alerts(self.add_box(refused)), [NAME_PROBLEM])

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


@pytest.mark.integration
@patch("courses.views.list_courses", return_value=[CURRENT_COURSE])
class EditCategoryTests(CategoryTestCase):
    """I can rename, reweight, or turn off a category to match my syllabus."""

    def box(self, response, name):
        """One of the edit boxes, like name-1 or weight-1, in a response."""
        found = BeautifulSoup(response.content, "html.parser").find("input", attrs={"name": name})
        self.assertIsNotNone(found, f"No {name} box")
        return found

    def assert_frozen(self, exams):
        """Nothing in a turned-off category can be tried, changed, or added to."""
        for slider in exams.find_all("input", type="range"):
            self.assertTrue(slider.has_attr("disabled"), f"{slider['aria-label']} can still move")
            self.assertIsNone(slider.get("name"), f"{slider['aria-label']} still sends a score")
        assignments = exams.find(class_="sandbox-assignments")
        self.assertEqual(assignments.find_all(["button", "select"]), [],
                         "An assignment can still be clicked or moved")
        for box in ("typed-12", "max-12", "new-1-name"):
            self.assertIsNone(exams.find("input", attrs={"name": box}), f"{box} is still there")

    def test_rename_shows_the_new_name(self, _list_courses):
        """A new name shows everywhere, and changing only its case is fine."""
        page = self.client.get(self.url)
        for name in ("Tests", "EXAMS"):
            with self.subTest(name=name):
                response = self.click(page, "rename-1", {"name-1": name})

                self.assertEqual(self.category_names(response), [name, "Homework"])
                self.assertEqual(self.box(response, "name-1")["value"], name)
                self.assertContains(response, f"Add a made-up assignment to {name}")

    def test_a_bad_rename_says_why_and_keeps_the_old_name(self, _list_courses):
        """A name that's blank, too long, hidden, or another category's isn't used."""
        page = self.client.get(self.url)
        taken = "There's already a category called Homework."
        for name, problem in ([(name, NAME_PROBLEM) for name in NOT_NAMES]
                              + [("Homework", taken), (" homework ", taken)]):
            with self.subTest(name=name):
                response = self.click(page, "rename-1", {"name-1": name})

                self.assertEqual(self.category_names(response), ["Exams", "Homework"])
                exams = self.category(response, "Exams")
                self.assertEqual(alerts(exams), [problem])
                self.assertTrue(exams.find("details").has_attr("open"), "The reason is folded away")
                self.assertEqual(self.box(response, "name-1")["value"], "Exams")

    def test_changing_the_weight_changes_my_grade(self, _list_courses):
        """At 0%, exams count for nothing, so my grade is homework's: 18 of 20 is 90%."""
        response = self.click(self.client.get(self.url), "weight-1", {"weight-1": "0"})

        self.assertEqual(self.grade(response), "90%")
        self.assertIn("Weight 0%", self.category(response, "Exams").get_text(" "))
        self.assertEqual(self.box(response, "weight-1")["value"], "0")

    def test_a_bad_weight_says_why_and_keeps_the_old_weight(self, _list_courses):
        """A weight must be a plain number from 0 to 100, as when adding a category."""
        page = self.client.get(self.url)
        for weight in NOT_WEIGHTS:
            with self.subTest(weight=weight):
                response = self.click(page, "weight-1", {"weight-1": weight})

                self.assertEqual(alerts(self.category(response, "Exams")), [WEIGHT_PROBLEM])
                self.assertEqual(self.box(response, "weight-1")["value"], "60")
                self.assertEqual(self.grade(response), STARTING_GRADE)

    def test_an_edit_keeps_its_boxes_open(self, _list_courses):
        """Each click on a weight's arrows is sent, so the boxes stay open for the next one."""
        page = self.client.get(self.url)
        for action, typed in (("weight-1", {"weight-1": "59"}), ("rename-1", {"name-1": "Tests"})):
            with self.subTest(action=action):
                response = BeautifulSoup(self.click(page, action, typed).content, "html.parser")

                exams = response.find("section", attrs={"aria-labelledby": "category-1"})
                homework = response.find("section", attrs={"aria-labelledby": "category-2"})
                self.assertTrue(exams.find("details").has_attr("open"), "The boxes closed")
                self.assertFalse(homework.find("details").has_attr("open"), "Homework opened")
                self.assertEqual(alerts(exams), [])

    def test_quick_arrow_clicks_send_one_weight(self, _list_courses):
        """A weight waits for a pause in clicking, so the box isn't redrawn under the next click,
        and keeps its id, so the redrawn box gets the cursor back."""
        weight = self.box(self.client.get(self.url), "weight-1")

        self.assertEqual(weight.get("hx-trigger"), "change delay:300ms")
        self.assertEqual(weight.get("id"), "weight-1")

    def test_edit_boxes_name_their_category(self, _list_courses):
        """A screen reader hears which category each box changes, not just "Name"."""
        page = self.client.get(self.url)
        for box, label in (("name-1", "Name for Exams"), ("weight-1", "Weight for Exams"),
                           ("name-2", "Name for Homework"), ("weight-2", "Weight for Homework")):
            with self.subTest(box=box):
                self.assertEqual(self.box(page, box).get("aria-label"), label)

    def test_a_click_right_after_a_weight_change_keeps_it(self, _list_courses):
        """A weight waits 0.3 s before sending, but every click sends the weight boxes too,
        so a click in that pause still applies the new weight. A bad one stops the click and
        says why, since the redraw would otherwise drop it without a word."""
        page = self.client.get(self.url)

        response = self.click(page, "category_off-2", {"weight-1": "50"})

        self.assertEqual(self.box(response, "weight-1")["value"], "50")
        self.assertIn("Weight 50%", self.category(response, "Exams").get_text(" "))
        response = self.click(response, "category_on-2", {"weight-1": "abc"})
        exams = self.category(response, "Exams")
        self.assertEqual(alerts(exams), [WEIGHT_PROBLEM])
        self.assertTrue(exams.find("details").has_attr("open"), "The reason is folded away")
        self.assertEqual(self.box(response, "weight-1")["value"], "50")
        self.assertIn("is-off", self.category(response, "Homework")["class"],
                      "Homework was turned on past a bad weight")

    def test_a_refused_click_still_keeps_a_weight_change_sent_with_it(self, _list_courses):
        """A good weight sent with a click that's refused, like renaming Homework to a name
        Exams has, is still kept, so the redraw doesn't quietly put the old weight back."""
        page = self.client.get(self.url)

        response = self.click(page, "rename-2", {"weight-1": "50", "name-2": "exams"})

        self.assertEqual(alerts(self.category(response, "Homework")),
                         ["There's already a category called Exams."])
        self.assertEqual(self.box(response, "weight-1")["value"], "50")
        # Saved too: a later click that doesn't send the weight boxes still has it
        response = self.post({"action": "category_off-2"})
        self.assertIn("Weight 50%", self.category(response, "Exams").get_text(" "))

    def test_a_canvas_weight_i_couldnt_type_doesnt_stop_clicks(self, _list_courses):
        """Canvas can set a weight like 33.333 or 150 that a box would refuse, and every click
        sends the weight boxes, so a box still showing the weight in use is left alone."""
        for weight, shown in ((33.333, "33.333"), (150, "150")):
            with self.subTest(weight=weight):
                self.canvas_groups.return_value = [{**GROUPS[0], "group_weight": weight},
                                                   GROUPS[1]]
                page = self.client.get(self.url)

                response = self.click(page, "category_off-2")

                self.assertEqual(alerts(BeautifulSoup(response.content, "html.parser")), [])
                self.assertIn("is-off", self.category(response, "Homework")["class"])
                self.assertEqual(self.box(response, "weight-1")["value"], shown)

    def test_a_bad_weight_keeps_the_good_ones_sent_with_it(self, _list_courses):
        """A bad weight stops the click and says why, but other weights sent with it that are
        good are kept, whichever box comes first."""
        page = self.client.get(self.url)

        response = self.click(page, "category_off-1", {"weight-1": "30", "weight-2": "abc"})

        self.assertEqual(alerts(self.category(response, "Homework")), [WEIGHT_PROBLEM])
        self.assertEqual(self.box(response, "weight-1")["value"], "30")
        self.assertEqual(self.box(response, "weight-2")["value"], "40")
        self.assertNotIn("is-off", self.category(response, "Exams")["class"])
        response = self.post({"action": "category_off-2"})
        self.assertIn("Weight 30%", self.category(response, "Exams").get_text(" "))

    def test_total_points_course_has_no_weight_boxes(self, _list_courses):
        """Weights don't count, so only the name can be edited."""
        self.canvas_grade.return_value = {**CANVAS_GRADE, "apply_assignment_group_weights": False}
        page = BeautifulSoup(self.client.get(self.url).content, "html.parser")

        self.assertIsNotNone(page.find("input", attrs={"name": "name-1"}), "No name box")
        self.assertIsNone(page.find("input", attrs={"name": "weight-1"}), "A weight box shows")

    def test_turning_off_a_category_greys_it_and_leaves_it_out(self, _list_courses):
        """With exams off, my grade is homework's: 18 of 20 is 90%."""
        response = self.click(self.client.get(self.url), "category_off-1")

        exams = self.category(response, "Exams")
        self.assertIn("is-off", exams["class"])
        self.assertIn("Turned off: not counted", exams.get_text(" "))
        turn_on = exams.find("button", attrs={"aria-label": "Turn on the Exams category"})
        self.assertIsNotNone(turn_on, "No Turn on button for Exams")
        self.assert_frozen(exams)
        self.assertEqual(self.grade(response), "90%")

    def test_a_turned_off_category_ignores_changes_sent_anyway(self, _list_courses):
        """The page offers nothing to change, and the server refuses it too."""
        self.click(self.client.get(self.url), "category_off-1")

        self.assertEqual(self.grade(self.post({"score-12": "0"})), "90%")
        for data in ({"action": "unlock-11"}, {"action": "reset-12"},
                     {"new-1-name": "Quiz", "new-1-points": "10", "action": "add-1"},
                     {"action": "rename-999"}, {"action": "weight-999"},
                     {"action": "category_off-999"}, {"action": "category_on-999"}):
            with self.subTest(data=data):
                self.assertEqual(self.post(data).status_code, 400)

    def test_turning_a_category_back_on_keeps_assignments_i_turned_off(self, _list_courses):
        """The final I turned off stays off: exams 86 of 100, so 0.86 * 60 + 0.90 * 40 = 87.6."""
        response = self.click(self.client.get(self.url), "off-12")
        response = self.click(response, "category_off-1")

        response = self.click(response, "category_on-1")

        self.assertEqual(self.grade(response), "87.6%")
        final = self.slider(response, "Final")
        self.assertIn("Turn on Final", final.find_parent(class_="sandbox-assignment").decode())
        self.assertFalse(final.has_attr("name"), "The final was turned back on")

    def test_turning_off_every_category_shows_a_dash(self, _list_courses):
        """With nothing counted there's no grade, as when every assignment is off."""
        response = self.click(self.client.get(self.url), "category_off-1")

        response = self.click(response, "category_off-2")

        self.assertEqual(self.grade(response), "—")


@pytest.mark.integration
@patch("courses.views.list_courses", return_value=[CURRENT_COURSE])
class MoveAssignmentTests(CategoryTestCase):
    """I can move an assignment to the category my syllabus puts it in."""

    def move(self, response, assignment_id, category_id):
        """Pick another category from an assignment's Move to dropdown."""
        return self.click(response, f"move-{assignment_id}", {f"move-{assignment_id}": category_id})

    def assignment(self, response, name):
        """One assignment's box in a response."""
        return self.slider(response, name).find_parent(class_="sandbox-assignment")

    def in_category(self, response, category, name):
        """Whether an assignment shows in a category."""
        found = self.category(response, category).find(
            "input", attrs={"type": "range", "aria-label": f"Score for {name}"})
        return found is not None

    def test_moving_uses_the_new_categorys_weight(self, _list_courses):
        """The final counts as homework: exams 86 of 100 and homework (18 + 200) of 220,
        so 0.86 * 60 + 0.99091 * 40 = 91.24."""
        response = self.move(self.client.get(self.url), 12, "2")

        self.assertTrue(self.in_category(response, "Homework", "Final"),
                        "Final isn't in Homework")
        self.assertFalse(self.in_category(response, "Exams", "Final"), "Final is still in Exams")
        self.assertIn("Moved", self.assignment(response, "Final").get_text(" "))
        self.assertEqual(self.grade(response), "91.24%")

    def test_moving_the_last_one_out_leaves_it_empty(self, _list_courses):
        """Empty exams are left out: homework (18 + 86 + 200) of 320 is 95%."""
        response = self.move(self.client.get(self.url), 11, "2")

        response = self.move(response, 12, "2")

        self.assertIn("Empty: not counted", self.category(response, "Exams").get_text(" "))
        self.assertEqual(self.grade(response), "95%")

    def test_reset_puts_a_moved_assignment_back(self, _list_courses):
        """Reset returns the final to its Canvas category, as if it never moved."""
        response = self.move(self.client.get(self.url), 12, "2")

        response = self.click(response, "reset-12")

        self.assertTrue(self.in_category(response, "Exams", "Final"),
                        "Final isn't back in Exams")
        self.assertNotIn("Moved", self.assignment(response, "Final").get_text(" "))
        self.assertEqual(self.grade(response), STARTING_GRADE)

    def test_moving_into_a_turned_off_category_freezes_it(self, _list_courses):
        """With homework off, the final moved there counts for nothing: exams 86 of 100."""
        response = self.click(self.client.get(self.url), "category_off-2")

        response = self.move(response, 12, "2")

        final = self.slider(response, "Final")
        self.assertTrue(final.has_attr("disabled"), "The final can still move")
        self.assertIsNone(self.assignment(response, "Final").find("select"),
                          "It can still be moved")
        self.assertEqual(self.grade(response), "86%")

    def test_a_locked_assignment_keeps_its_score_when_moved(self, _list_courses):
        """The midterm stays locked at 86: exams 200 of 200 and homework (18 + 86) of 120,
        so 1.0 * 60 + 0.86667 * 40 = 94.67."""
        response = self.move(self.client.get(self.url), 11, "2")

        midterm = self.slider(response, "Midterm")
        self.assertTrue(midterm.has_attr("disabled") and midterm["value"] == "86")
        midterm_box = self.assignment(response, "Midterm")
        self.assertIn("Unlock it to try a score", midterm_box.get_text(" "))
        self.assertEqual(self.grade(response), "94.67%")

    def test_only_real_moves_are_made(self, _list_courses):
        """The page only offers other categories, and the server refuses anything else."""
        moved = self.move(self.client.get(self.url), 12, "2")
        self.assertTrue(self.in_category(moved, "Homework", "Final"), "Final isn't in Homework")
        self.click(moved, "category_off-2")

        for label, data in (("unknown category", {"move-21": "999", "action": "move-21"}),
                            ("where it is", {"move-11": "1", "action": "move-11"}),
                            ("out of a turned-off category", {"move-12": "1", "action": "move-12"}),
                            ("unknown assignment", {"move-999": "1", "action": "move-999"})):
            with self.subTest(move=label):
                self.assertEqual(self.post(data).status_code, 400)


# Canvas's Quizzes category, with nothing in it yet
EMPTY_QUIZZES = {"id": 3, "name": "Quizzes", "group_weight": 0, "rules": {}, "assignments": []}
CANVAS_ASSIGNMENTS_INSIDE = ("Move its Canvas assignments out first, "
                             "or turn the category off instead.")


@pytest.mark.integration
@patch("courses.views.list_courses", return_value=[CURRENT_COURSE])
class DeleteCategoryTests(CategoryTestCase):
    """I can delete a category my class doesn't have, after saying I'm sure."""

    def delete_button(self, response, name):
        """A category's Delete button in a response."""
        page = BeautifulSoup(response.content, "html.parser")
        button = page.find("button", attrs={"aria-label": f"Delete the {name} category"})
        self.assertIsNotNone(button, f"No Delete button for {name}")
        return button

    def test_deleting_a_category_takes_its_made_up_assignments(self, _list_courses):
        """Labs and its made-up lab go, and my grade is back where it started."""
        response = self.add_category(self.client.get(self.url), "Labs", "20")
        response = self.click(response, "add-added-1", {"new-added-1-name": "Lab 1",
                                                        "new-added-1-points": "10"})
        self.assertEqual(self.delete_button(response, "Labs")["hx-confirm"],
                         "Delete Labs? Its made-up assignments go too.")

        response = self.click(response, "delete_category-added-1")

        self.assertEqual(self.category_names(response), ["Exams", "Homework"])
        self.assertNotContains(response, "Lab 1")
        self.assertEqual(self.grade(response), STARTING_GRADE)

    def test_an_empty_canvas_category_comes_back_only_with_reset(self, _list_courses):
        """Deleting Canvas's empty Quizzes says how to get it back, and Reset to Canvas does.

        Quizzes has no Canvas assignments to reset, so only Exams offers that way back.
        """
        self.canvas_groups.return_value = [*GROUPS, EMPTY_QUIZZES]
        page = self.client.get(self.url)
        self.assertEqual(self.delete_button(page, "Quizzes")["hx-confirm"],
                         "Delete Quizzes? Its made-up assignments go too. A Canvas category "
                         "comes back with Reset to Canvas.")
        self.assertEqual(self.delete_button(page, "Exams")["hx-confirm"],
                         "Delete Exams? Its made-up assignments go too. A Canvas category "
                         "comes back with Reset to Canvas, or when you reset one of its "
                         "assignments.")

        response = self.click(page, "delete_category-3")
        self.assertEqual(self.category_names(response), ["Exams", "Homework"])

        response = self.click(response, "reset-all")
        self.assertEqual(self.category_names(response), ["Exams", "Homework", "Quizzes"])

    def test_a_category_with_canvas_assignments_says_why_it_stays(self, _list_courses):
        """Canvas assignments need a category, even ones I moved into a category I added."""
        response = self.add_category(self.client.get(self.url), "Labs", "20")
        response = self.click(response, "move-12", {"move-12": "added-1"})

        for name, category_id in (("Exams", "1"), ("Labs", "added-1")):
            with self.subTest(category=name):
                refused = self.click(response, f"delete_category-{category_id}")

                self.assertEqual(self.category_names(refused), ["Exams", "Homework", "Labs"])
                category = self.category(refused, name)
                self.assertEqual(alerts(category), [CANVAS_ASSIGNMENTS_INSIDE])
                self.assertTrue(category.find("details").has_attr("open"),
                                "The reason is folded away")
        self.assertEqual(self.post({"action": "delete_category-999"}).status_code, 400)

    def test_deleting_the_last_category_still_lets_me_add_one(self, _list_courses):
        """With no categories left, the Add category boxes are still there."""
        self.canvas_groups.return_value = [{**EMPTY_QUIZZES, "group_weight": 100}]

        response = self.click(self.client.get(self.url), "delete_category-3")

        self.assertEqual(self.category_names(response), [])
        self.add_box(response)
        response = self.add_category(response, "Finals", "100")
        self.assertEqual(self.category_names(response), ["Finals"])

    def test_a_deleted_canvas_category_keeps_its_place_in_the_limit(self, _list_courses):
        """A reset can bring a deleted Canvas category back, so it still counts toward 15."""
        response = self.click(self.client.get(self.url), "move-11", {"move-11": "2"})
        response = self.click(response, "move-12", {"move-12": "2"})
        response = self.click(response, "delete_category-1")
        for number in range(13):  # Homework, deleted Exams, and 13 more make 15
            response = self.add_category(response, f"Category {number}", "0")

        self.assertEqual(len(self.category_names(response)), 14)
        self.assertContains(response, LIMIT)
        self.assertContains(response, "Canvas categories you deleted still count, "
                                      "since resetting an assignment can bring them back.")
        self.assertIsNone(BeautifulSoup(response.content, "html.parser").find(id="add-category"))

        response = self.click(response, "reset-12")
        self.assertEqual(len(self.category_names(response)), 15)

    def test_a_restored_category_keeps_names_unique(self, _list_courses):
        """If I've since added my own Exams, Canvas's comes back as Exams (Canvas)."""
        response = self.click(self.client.get(self.url), "move-11", {"move-11": "2"})
        response = self.click(response, "move-12", {"move-12": "2"})
        response = self.click(response, "delete_category-1")
        response = self.add_category(response, "Exams", "10")

        response = self.click(response, "reset-12")

        self.assertEqual(self.category_names(response), ["Exams (Canvas)", "Homework", "Exams"])
        self.assertIsNotNone(self.category(response, "Exams (Canvas)").find(
            "input", attrs={"aria-label": "Score for Final"}), "Final isn't in Exams (Canvas)")

    def test_resetting_an_assignment_brings_back_its_deleted_category(self, _list_courses):
        """With exams emptied and deleted, resetting the final brings Exams back with it:
        exams 200 of 200 and homework (18 + 86) of 120, so 1.0 * 60 + 0.86667 * 40 = 94.67."""
        response = self.click(self.client.get(self.url), "move-11", {"move-11": "2"})
        response = self.click(response, "move-12", {"move-12": "2"})
        response = self.click(response, "delete_category-1")
        self.assertEqual(self.category_names(response), ["Homework"])

        response = self.click(response, "reset-12")

        self.assertEqual(self.category_names(response), ["Exams", "Homework"])
        self.assertIsNotNone(self.category(response, "Exams").find(
            "input", attrs={"aria-label": "Score for Final"}), "Final isn't back in Exams")
        self.assertEqual(self.grade(response), "94.67%")


UNDER_100 = "Weights add to 80%. Canvas scales them up to 100%."
OVER_100 = ("Weights add to 105%. The extra 5% counts as extra credit, as in Canvas. "
            "If your syllabus adds to 100%, lower another category.")
NO_WEIGHT = ("Weights add to 0%, so nothing counts toward your grade. "
             "Give a category some weight.")


@pytest.mark.integration
@patch("courses.views.list_courses", return_value=[CURRENT_COURSE])
class WeightsNoteTests(CategoryTestCase):
    """When my weights don't add to 100, I'm told what the grade does about it."""

    def note(self, response):
        """The weights note's text, or None when there isn't one."""
        note = BeautifulSoup(response.content, "html.parser").find(id="weights-note")
        return None if note is None else note.get_text(" ", strip=True)

    def test_weights_under_100_are_scaled_up(self, _list_courses):
        """Exams at 40 and homework at 40: (0.95333 * 40 + 0.90 * 40) / 80 = 92.67."""
        response = self.click(self.client.get(self.url), "weight-1", {"weight-1": "40"})

        self.assertEqual(self.note(response), UNDER_100)
        self.assertEqual(self.grade(response), "92.67%")

    def test_weights_over_100_are_extra_credit(self, _list_courses):
        """Participation at 5% on top of 100 adds 5 points: 93.2 + 5 = 98.2."""
        response = self.add_category(self.client.get(self.url), "Participation", "5")
        response = self.click(response, "add-added-1", {"new-added-1-name": "Attendance",
                                                        "new-added-1-points": "10"})

        self.assertEqual(self.note(response), OVER_100)
        self.assertEqual(self.grade(response), "98.2%")

    def test_weights_adding_to_exactly_100_have_no_note(self, _list_courses):
        """16.1 + 48.2 + 35.7 is 100, though Python's floats add it to 100.00000000000001.

        (33.33 + 33.33 + 33.34 happens to come out exact in floats, so it can't show this.)
        """
        self.assertIsNone(self.note(self.client.get(self.url)), "60 + 40 has a note")
        response = self.click(self.client.get(self.url), "weight-1", {"weight-1": "16.1"})
        response = self.click(response, "weight-2", {"weight-2": "48.2"})
        self.assertIn("Weights add to 64.3%", self.note(response) or "")

        response = self.add_category(response, "Labs", "35.7")
        response = self.click(response, "add-added-1", {"new-added-1-name": "Lab 1",
                                                        "new-added-1-points": "10"})

        self.assertIsNone(self.note(response))

    def test_only_categories_that_count_are_added(self, _list_courses):
        """An empty category isn't counted, and neither is one I turned off, as in the grade."""
        response = self.add_category(self.client.get(self.url), "Labs", "20")
        self.assertIsNone(self.note(response), "The empty Labs category was counted")

        response = self.click(response, "category_off-2")

        self.assertEqual(self.note(response), "Weights add to 60%. Canvas scales them up to 100%.")

    def test_no_weight_anywhere_says_why_there_is_no_grade(self, _list_courses):
        """With every weight at 0 the grade is a dash; a course using total points has no note."""
        self.canvas_groups.return_value = [{**group, "group_weight": 0} for group in GROUPS]
        response = self.client.get(self.url)
        self.assertEqual(self.note(response), NO_WEIGHT)
        self.assertEqual(self.grade(response), "—")

        self.canvas_grade.return_value = {**CANVAS_GRADE, "apply_assignment_group_weights": False}

        self.assertIsNone(self.note(self.client.get(self.url)))


RESET_CONFIRM = ("Reset everything back to what Canvas has? "
                 "Your changes here and anything you saved will be lost.")


@pytest.mark.integration
@patch("courses.views.list_courses", return_value=[CURRENT_COURSE])
class GradingModeTests(CategoryTestCase):
    """I can count total points or category weights, whichever my class uses."""

    def has_weight_boxes(self, response):
        """Whether any category's weight can be changed."""
        page = BeautifulSoup(response.content, "html.parser")
        return page.find("input", attrs={"name": "weight-1"}) is not None

    def test_total_points_ignores_category_weights(self, _list_courses):
        """All points together: (86 + 200 + 18) of (100 + 200 + 20) is 95%."""
        response = self.click(self.client.get(self.url), "mode-points")

        self.assertEqual(self.grade(response), "95%")
        self.assertFalse(self.has_weight_boxes(response), "Weights can still be changed")
        self.assertNotIn("Weight 60%", self.category(response, "Exams").get_text(" "))
        self.assertContains(response, 'value="mode-weights"')
        self.assertEqual(self.post({"action": "mode-banana"}).status_code, 400)

    def test_switching_back_keeps_my_weights(self, _list_courses):
        """Exams at 50 come back: (0.95333 * 50 + 0.90 * 40) / 90 = 92.96."""
        response = self.click(self.client.get(self.url), "weight-1", {"weight-1": "50"})
        response = self.click(response, "mode-points")

        response = self.click(response, "mode-weights")

        self.assertEqual(self.grade(response), "92.96%")
        weight = BeautifulSoup(response.content, "html.parser").find(
            "input", attrs={"name": "weight-1"})
        self.assertIsNotNone(weight, "No weight box for Exams")
        self.assertEqual(weight["value"], "50")

    def test_a_total_points_course_can_use_its_canvas_weights(self, _list_courses):
        """Canvas keeps each category's weight even when the course doesn't use them."""
        self.canvas_grade.return_value = {**CANVAS_GRADE, "apply_assignment_group_weights": False}

        response = self.click(self.client.get(self.url), "mode-weights")

        self.assertTrue(self.has_weight_boxes(response), "Weights can't be changed")
        self.assertEqual(self.grade(response), STARTING_GRADE)

    def test_reset_sandbox_asks_first_and_restores_categories_and_mode(self, _list_courses):
        """Reset to Canvas wipes everything I tried, so the browser asks before it does."""
        page = BeautifulSoup(self.client.get(self.url).content, "html.parser")
        reset = page.find("button", attrs={"value": "reset-all"})
        self.assertIsNotNone(reset, "No Reset to Canvas button")
        self.assertEqual(reset.get("hx-confirm"), RESET_CONFIRM)
        response = self.add_category(self.client.get(self.url), "Labs", "20")
        response = self.click(response, "mode-points")

        response = self.click(response, "reset-all")

        self.assertEqual(self.category_names(response), ["Exams", "Homework"])
        self.assertTrue(self.has_weight_boxes(response), "Still counting total points")
        self.assertEqual(self.grade(response), STARTING_GRADE)

    def test_reset_to_canvas_works_past_a_blank_or_bad_weight(self, _list_courses):
        """Reset is how I undo a mess, so a weight box I left blank or bad can't stop it."""
        for weight in ("", "abc"):
            with self.subTest(weight=weight):
                response = self.add_category(self.client.get(self.url), "Labs", "20")

                response = self.click(response, "reset-all", {"weight-1": weight})

                page = BeautifulSoup(response.content, "html.parser")
                self.assertEqual(self.category_names(response), ["Exams", "Homework"])
                self.assertEqual(alerts(page), [])
                self.assertEqual(page.find("input", attrs={"name": "weight-1"})["value"], "60")
