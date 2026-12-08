"""Behavior steps for the grade sandbox."""
# pylint: disable=not-callable  # behave sets given/when/then at import; pylint sees placeholders
# pylint: disable=missing-function-docstring  # each step's decorator sentence documents it
from unittest.mock import Mock, patch

from behave import given, then, when
from bs4 import BeautifulSoup
from django.urls import reverse

from accounts.canvas_client import CanvasAPIError
from features.steps.course_list_steps import course_with_syllabus


def assignment(assignment_id, name, points, my_score=None, **changes):
    """A Canvas assignment with my submission's score, if graded."""
    return {"id": assignment_id, "name": name, "points_possible": points,
            "omit_from_final_grade": False, "grading_type": "points",
            "submission": {"score": my_score, "excused": None}, **changes}


MIDTERM = assignment(11, "Midterm", 100, 86)
HW_1 = assignment(21, "HW 1", 20, 18)


def categories(exams=(MIDTERM,), homework=(HW_1,)):
    """Exams worth 60% and homework worth 40%, with these assignments."""
    return [{"id": 1, "name": "Exams", "group_weight": 60, "assignments": list(exams)},
            {"id": 2, "name": "Homework", "group_weight": 40, "assignments": list(homework)}]


# Graded work only: exams 86 of 100, homework 18 of 20, so 0.86 * 60 + 0.90 * 40 = 87.6
STARTING_COURSE = categories(exams=(MIDTERM, assignment(12, "Final", 200)),
                             homework=(HW_1, assignment(22, "HW 2", 20)))

# Each course is fully graded, with the grade Canvas would show worked out by hand.
GRADED_COURSES = {
    "weights its categories": (categories(), True, 87.6),
    "is graded by total points": (categories(), False, 86.67),  # 104 of 120
    "has a category with no assignments yet": (categories(homework=()), True, 86),
    "has an excused assignment": (categories(exams=(MIDTERM, assignment(
        12, "Exam 2", 100, submission={"score": None, "excused": True}))), True, 87.6),
    "has an assignment that doesn't count toward my grade": (categories(exams=(MIDTERM, assignment(
        12, "Practice exam", 100, 0, omit_from_final_grade=True))), True, 87.6),
    "gave me 12 out of 10 on an assignment": (categories(homework=(
        assignment(21, "HW 1", 10, 12), assignment(22, "HW 2", 10, 8))), True, 91.6),
    "has an extra credit assignment worth 0 points": (categories(homework=(
        HW_1, assignment(23, "Bonus", 0, 2))), True, 91.6),
}


def sandbox_course(context, groups=None, weighted=True, canvas_score=87.6):
    """A connected student in one current course with these Canvas grade categories."""
    course_with_syllabus(context, None)
    context.canvas_grade.return_value = {
        "hide_final_grades": False, "apply_assignment_group_weights": weighted,
        "enrollments": [{"type": "student", "computed_current_score": canvas_score,
                         "computed_current_grade": None}],
    }
    context.canvas_groups = Mock(return_value=STARTING_COURSE if groups is None else groups)


def shown(context, **attrs):
    element = BeautifulSoup(context.response.content, "html.parser").find(**attrs)
    assert element is not None, f"Nothing matching {attrs} on the page"
    return element.get_text(" ", strip=True)


def slider(context, name):
    found = BeautifulSoup(context.response.content, "html.parser").find(
        "input", attrs={"type": "range", "aria-label": f"Score for {name}"})
    assert found is not None, f"No score slider for {name}"
    return found


@given("my course has graded and ungraded assignments")
def step_graded_and_ungraded(context):
    sandbox_course(context)


@given("my graded course {kind}")
def step_graded_course(context, kind):
    groups, weighted, canvas_score = GRADED_COURSES[kind]
    sandbox_course(context, groups, weighted, canvas_score)


@given("my course has no assignments in Canvas")
def step_no_assignments(context):
    sandbox_course(context, [{"id": 1, "name": "Exams", "group_weight": 60, "assignments": []}])


@given("the course isn't in my current list")
def step_not_my_course(context):
    sandbox_course(context)
    context.course_id = 999


@given("I'm not a student in the course")
def step_not_a_student(context):
    sandbox_course(context)
    context.canvas_grade.return_value = {"enrollments": [{"type": "ta"}]}


@given("Canvas can't send my assignments")
def step_canvas_down(context):
    sandbox_course(context)
    context.canvas_groups.side_effect = CanvasAPIError("Down")


@given("I have opened the grade sandbox")
@when("I open the grade sandbox")
def step_open_sandbox(context):
    # Any course set up for a course page (like a hidden total) works here too.
    groups = getattr(context, "canvas_groups", None) or Mock(return_value=STARTING_COURSE)
    for target, fake in (("courses.sandbox_views.get_course_grade", context.canvas_grade),
                         ("courses.sandbox_views.list_assignment_groups", groups)):
        patcher = patch(target, fake)
        patcher.start()
        context.add_cleanup(patcher.stop)
    context.sandbox_url = reverse("grade_sandbox", args=[getattr(context, "course_id", 1)])
    context.response = context.client.get(context.sandbox_url)


@when("I lower an ungraded assignment's score")
def step_lower_a_score(context):
    context.before = (shown(context, id="sandbox-grade"), shown(context, id="total-1"))
    context.response = context.client.post(context.sandbox_url, {"score-12": "100"},
                                           HTTP_HX_REQUEST="true")


@then("my graded assignments are locked at my real scores")
def step_graded_locked(context):
    for name, real_score in (("Midterm", "86"), ("HW 1", "18")):
        found = slider(context, name)
        assert found.has_attr("disabled") and found["value"] == real_score


@then("my ungraded assignments start at full marks")
def step_ungraded_full(context):
    for name in ("Final", "HW 2"):
        found = slider(context, name)
        assert not found.has_attr("disabled") and found["value"] == found["max"]


@then("I see my Canvas grade next to the sandbox grade")
def step_both_grades(context):
    assert shown(context, class_="current-grade") == "Current grade: 87.6%"
    assert shown(context, id="sandbox-grade").endswith("%")


@then("the sandbox grade equals my Canvas grade")
def step_grades_agree(context):
    canvas_grade = shown(context, class_="current-grade").removeprefix("Current grade: ")
    assert shown(context, id="sandbox-grade") == canvas_grade


def percent(text):
    """A shown grade like "95.2%" as a number."""
    assert text.endswith("%"), f"No grade shown, only {text!r}"
    return float(text.rstrip("%"))


def points_earned(text):
    """A shown category total like "286 / 300" as its points earned."""
    assert " / " in text, f"No category total shown, only {text!r}"
    return float(text.split(" / ")[0])


@then("the sandbox grade and that category's total drop")
def step_grade_and_total_drop(context):
    grade_before, total_before = context.before
    assert percent(shown(context, id="sandbox-grade")) < percent(grade_before)
    assert points_earned(shown(context, id="total-1")) < points_earned(total_before)


@then("that assignment is marked as changed")
def step_marked_changed(context):
    assert shown(context, id="changed-12") == "Changed"


@then("the sandbox grade shows a dash")
def step_grade_dash(context):
    assert shown(context, id="sandbox-grade") == "—"
