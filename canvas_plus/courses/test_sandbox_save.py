"""Integration tests for saving my Grade Simulator setup."""
from copy import deepcopy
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
from courses.test_sandbox_views import CANVAS_GRADE, GROUPS, canvas_assignment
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


def page_of(response):
    """A response's page, to look through."""
    return BeautifulSoup(response.content, "html.parser")


@pytest.mark.integration
@patch("courses.views.list_courses", return_value=[CURRENT_COURSE])
class CanvasChangedTests(SaveTestCase):
    """When Canvas changes after I saved, what Canvas decides wins and I'm told about it;
    my own changes are kept."""

    def save(self, typed=None, response=None):
        """Click Save on the drawn sandbox, with anything I typed."""
        return self.click(response or self.client.get(self.url), "save", typed)

    def reopen_after(self, change):
        """Come back after Canvas changed my course's categories and assignments."""
        groups = deepcopy(GROUPS)
        change(groups[0], groups[1], groups)  # Exams, Homework, and all of them
        self.canvas_groups.return_value = groups
        return self.reopen()

    def notes(self, response):
        """What I'm told Canvas changed, in order."""
        return [note.get_text(" ", strip=True)
                for note in page_of(response).select("#canvas-notes p")]

    def category_names(self, response):
        """The categories shown, in order."""
        return [heading.get_text(strip=True)
                for heading in page_of(response).select("section.sandbox-category h2")]

    def in_category(self, response, category_id, name):
        """The score slider for one assignment in one category, or None if it isn't there."""
        section = page_of(response).find("section",
                                         attrs={"aria-labelledby": f"category-{category_id}"})
        self.assertIsNotNone(section, f"No category {category_id}")
        return section.find("input", attrs={"type": "range", "aria-label": f"Score for {name}"})

    def test_a_grade_canvas_posts_replaces_my_what_if(self, _list_courses):
        """Canvas's grade for the final replaces the score I tried, locked, with a note."""
        self.save({"score-12": "100"})

        def graded(exams, _homework, _groups):
            exams["assignments"][1]["submission"]["score"] = 150

        reopened = self.reopen_after(graded)

        final = self.slider(reopened, "Final")
        self.assertEqual(final["value"], "150")
        self.assertTrue(final.has_attr("disabled"), "The final isn't locked")
        self.assertEqual(self.notes(reopened),
                         ["Final changed in Canvas, so it's back to what Canvas has."])
        self.assertEqual(self.status(reopened), "Unsaved changes")

    def test_the_notes_stay_until_i_save_again(self, _list_courses):
        """A click keeps the notes; Save keeps what I see now, so there's nothing left to say."""
        self.save({"score-12": "100"})

        def graded(exams, _homework, _groups):
            exams["assignments"][1]["submission"]["score"] = 150

        clicked = self.click(self.reopen_after(graded), "unlock-11")
        self.assertEqual(len(self.notes(clicked)), 1)

        saved = self.save(response=clicked)
        self.assertEqual(self.notes(saved), [])
        self.assertEqual(self.status(saved), "Saved")
        self.assertEqual(self.notes(self.reopen()), [])

    def test_a_note_goes_when_canvas_changes_back(self, _list_courses):
        """A note says how Canvas differs from my save now; once Canvas changes back, my save
        matches it again, so there's no note and my setup is saved."""
        self.save({"score-12": "100"})

        def graded(exams, _homework, _groups):
            exams["assignments"][1]["submission"]["score"] = 150

        self.assertEqual(len(self.notes(self.reopen_after(graded))), 1)
        self.canvas_groups.return_value = GROUPS

        # Still signed in, so a note kept from the last visit could carry over; it mustn't
        revisited = self.client.get(self.url)

        self.assertEqual(self.notes(revisited), [])
        self.assertEqual(self.status(revisited), "Saved")
        self.assertEqual(self.slider(revisited, "Final")["value"], "100")

    def test_reset_to_canvas_clears_the_notes(self, _list_courses):
        """After Reset to Canvas I see what Canvas has, so there's nothing left to say."""
        self.save({"score-12": "100"})

        def graded(exams, _homework, _groups):
            exams["assignments"][1]["submission"]["score"] = 150

        reset = self.click(self.reopen_after(graded), "reset-all")

        self.assertEqual(self.notes(reset), [])

    def test_an_assignment_canvas_adds_appears_at_full_marks(self, _list_courses):
        """A new assignment shows in its Canvas category at full marks, next to my changes."""
        self.save({"score-12": "100"})

        def added(exams, _homework, _groups):
            exams["assignments"].append(canvas_assignment(13, "Project", 50))

        reopened = self.reopen_after(added)

        project = self.in_category(reopened, 1, "Project")
        self.assertIsNotNone(project, "The project isn't in Exams")
        self.assertEqual(project["value"], "50")
        self.assertEqual(self.slider(reopened, "Final")["value"], "100")

    def test_an_assignment_canvas_removes_is_gone_with_a_note(self, _list_courses):
        """An assignment I saved that Canvas no longer has is gone, and I'm told."""
        self.save({"score-12": "100"})

        def removed(exams, _homework, _groups):
            del exams["assignments"][1]

        reopened = self.reopen_after(removed)

        self.assertIsNone(page_of(reopened).find("input", attrs={"aria-label": "Score for Final"}))
        self.assertEqual(self.notes(reopened), ["Final was removed from Canvas, so it's gone."])

    def test_a_weight_i_changed_is_kept_with_a_note(self, _list_courses):
        """When Canvas changes a weight I changed too, mine stays and I'm told Canvas's."""
        self.save({"weight-1": "70"})

        def reweighted(exams, _homework, _groups):
            exams["group_weight"] = 50

        reopened = self.reopen_after(reweighted)

        weight = page_of(reopened).find("input", attrs={"name": "weight-1"})
        self.assertEqual(weight["value"], "70")
        self.assertEqual(self.notes(reopened),
                         ["Canvas changed Exams's weight to 50%. Your 70% is kept."])

    def test_a_weight_i_didnt_change_follows_canvas(self, _list_courses):
        """A weight I left alone is Canvas's, so it changes with Canvas and needs no note."""
        self.save({"score-12": "100"})

        def reweighted(exams, _homework, _groups):
            exams["group_weight"] = 50

        reopened = self.reopen_after(reweighted)

        weight = page_of(reopened).find("input", attrs={"name": "weight-1"})
        self.assertEqual(weight["value"], "50")
        self.assertEqual(self.notes(reopened), [])

    def test_an_assignment_canvas_excuses_is_turned_off(self, _list_courses):
        """Canvas excusing the final turns it off, as it would have from the start."""
        self.save({"score-12": "100"})

        def excused(exams, _homework, _groups):
            exams["assignments"][1]["submission"]["excused"] = True

        reopened = self.reopen_after(excused)

        final = self.slider(reopened, "Final")
        self.assertTrue(final.has_attr("disabled"), "The final can still be tried")
        self.assertIn("Excused", final.find_parent("li").get_text())

    def test_an_assignment_canvas_moves_follows_unless_i_moved_it(self, _list_courses):
        """Canvas moves both exams to a new Projects category: the midterm I left goes with
        it, and the final I moved to Homework stays there."""
        moved = self.click(self.client.get(self.url), "move-12", {"move-12": "2"})
        self.save(response=moved)

        def regrouped(exams, _homework, groups):
            groups.append({"id": 3, "name": "Projects", "group_weight": 0, "rules": {},
                           "assignments": exams["assignments"]})
            exams["assignments"] = []

        reopened = self.reopen_after(regrouped)

        self.assertEqual(self.category_names(reopened), ["Exams", "Homework", "Projects"])
        self.assertIsNotNone(self.in_category(reopened, 3, "Midterm"), "The midterm stayed")
        self.assertIsNotNone(self.in_category(reopened, 2, "Final"), "My move was undone")

    def test_a_category_canvas_deletes_is_kept_as_mine(self, _list_courses):
        """Canvas deletes Exams and moves its assignments to Homework: Exams stays, as a
        category of mine, since a reset can't bring it back."""
        self.save({"score-12": "100"})

        def deleted(exams, homework, groups):
            homework["assignments"] += exams["assignments"]
            groups.remove(exams)

        reopened = self.reopen_after(deleted)

        self.assertEqual(self.category_names(reopened), ["Exams", "Homework"])
        self.assertIsNotNone(self.in_category(reopened, 2, "Final"), "The final didn't move")
        delete = page_of(reopened).find("button", attrs={"aria-label": "Delete the Exams category"})
        self.assertEqual(delete["hx-confirm"], "Delete Exams? Its made-up assignments go too.")

    def test_a_grading_mode_i_didnt_change_follows_canvas(self, _list_courses):
        """Canvas switching the course to total points switches my sandbox too."""
        self.save({"score-12": "100"})
        self.canvas_grade.return_value = {**CANVAS_GRADE, "apply_assignment_group_weights": False}

        reopened = self.reopen_after(lambda *_groups: None)

        self.assertIn("Your grade counts total points.",
                      page_of(reopened).get_text(" ", strip=True))
