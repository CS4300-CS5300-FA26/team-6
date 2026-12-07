"""Unit tests for the grade sandbox's math, checked against hand-worked Canvas grades."""
import pytest

from courses.sandbox import (  # pylint: disable=import-error
    SandboxCategory,
    SandboxRow,
    sandbox_grade,
    starting_sandbox,
)

EXAMS_AND_HOMEWORK = {"exams": 60, "homework": 40}
MIDTERM = SandboxRow("exams", 86, 100)
HOMEWORK = SandboxRow("homework", 18, 20)


@pytest.mark.unit
@pytest.mark.parametrize(("weights", "rows", "weighted", "grade"), [
    # Exams 86% and homework 90%: 0.86 * 60 + 0.90 * 40
    (EXAMS_AND_HOMEWORK, [MIDTERM, HOMEWORK], True, 87.6),
    # Total points ignores weights: 104 of 120
    (EXAMS_AND_HOMEWORK, [MIDTERM, HOMEWORK], False, 86.67),
    # Nothing counts in homework, so exams' 86% is the whole grade
    (EXAMS_AND_HOMEWORK, [MIDTERM], True, 86.0),
    # A turned-off assignment (excused or not counted) is ignored
    (EXAMS_AND_HOMEWORK,
     [MIDTERM, SandboxRow("exams", 0, 100, counts=False), HOMEWORK], True, 87.6),
    # 12 of 10 is kept: homework is 20 of 20
    (EXAMS_AND_HOMEWORK,
     [MIDTERM, SandboxRow("homework", 12, 10), SandboxRow("homework", 8, 10)], True, 91.6),
    # Extra credit adds points but not points possible: homework is (18 + 2) of 20
    (EXAMS_AND_HOMEWORK,
     [MIDTERM, HOMEWORK, SandboxRow("homework", 2, 2, extra_credit=True)], True, 91.6),
    # Weights adding to 80 scale to 100: (0.86 * 50 + 0.90 * 30) / 80
    ({"exams": 50, "homework": 30}, [MIDTERM, HOMEWORK], True, 87.5),
    # Weights adding to 105 give extra credit: 0.86 * 60 + 0.90 * 40 + 1.0 * 5
    ({"exams": 60, "homework": 40, "bonus": 5},
     [MIDTERM, HOMEWORK, SandboxRow("bonus", 1, 1)], True, 92.6),
    # 1 of 32 points is 3.125%, which rounds up to 3.13
    ({"exams": 100}, [SandboxRow("exams", 1, 32)], False, 3.13),
], ids=["weighted", "total-points", "category-with-nothing-counted", "turned-off-assignment",
        "score-over-max", "extra-credit-assignment", "weights-under-100", "weights-over-100",
        "rounds-half-up"])
def test_sandbox_grade_agrees_with_canvas(weights, rows, weighted, grade):
    """Given my assignments, when only what counts is used, then the grade matches Canvas."""
    assert sandbox_grade(weights, rows, weighted=weighted) == grade


@pytest.mark.unit
@pytest.mark.parametrize(("weights", "rows", "weighted"), [
    (EXAMS_AND_HOMEWORK, [SandboxRow("exams", 86, 100, counts=False)], True),
    (EXAMS_AND_HOMEWORK, [SandboxRow("exams", 86, 100, counts=False)], False),
    (EXAMS_AND_HOMEWORK, [SandboxRow("homework", 2, 2, extra_credit=True)], True),
    # Canvas's "Imported Assignments" group is often worth 0%
    ({**EXAMS_AND_HOMEWORK, "imported": 0}, [SandboxRow("imported", 5, 5)], True),
], ids=["nothing-counts-weighted", "nothing-counts-total-points", "only-extra-credit",
        "only-zero-weight-category"])
def test_sandbox_grade_is_blank_when_nothing_counts(weights, rows, weighted):
    """Given nothing in my course counts, when the sandbox grades it, then there's no grade."""
    assert sandbox_grade(weights, rows, weighted=weighted) is None


def canvas_assignment(**changes):
    """A Canvas assignment I scored 86 of 100 on, with any fields changed."""
    return {"id": 11, "name": "Midterm", "points_possible": 100, "omit_from_final_grade": False,
            "grading_type": "points", "submission": {"score": 86, "excused": False}, **changes}


def canvas_group(assignments, **changes):
    """A Canvas grade category worth 60%, with any fields changed."""
    return {"id": 1, "name": "Exams", "group_weight": 60, "rules": {},
            "assignments": assignments, **changes}


def starting_rows(assignment):
    """The sandbox rows for a course with this one assignment."""
    _, rows = starting_sandbox([canvas_group([assignment])])
    return rows


NO_SUBMISSION = {key: value for key, value in canvas_assignment().items() if key != "submission"}


@pytest.mark.unit
def test_graded_assignment_starts_locked_at_my_real_score():
    """Given Canvas has my score, when the sandbox opens, then the row is graded at that score."""
    assert starting_rows(canvas_assignment()) == [
        SandboxRow("1", 86, 100, assignment_id=11, name="Midterm", graded=True, locked=True)]


@pytest.mark.unit
@pytest.mark.parametrize("assignment", [
    canvas_assignment(submission=None),
    canvas_assignment(submission={"score": None, "excused": False}),
    NO_SUBMISSION,
], ids=["no-submission", "submission-without-a-score", "submission-left-out"])
def test_ungraded_assignment_starts_at_full_marks(assignment):
    """Given no score yet, when the sandbox opens, then the row starts at full marks."""
    assert starting_rows(assignment) == [
        SandboxRow("1", 100, 100, assignment_id=11, name="Midterm")]


@pytest.mark.unit
@pytest.mark.parametrize(("assignment", "status"), [
    (canvas_assignment(submission={"score": None, "excused": True}), "Excused"),
    (canvas_assignment(omit_from_final_grade=True), "Doesn't count toward your grade"),
    (canvas_assignment(points_possible=0, omit_from_final_grade=True,
                       submission={"score": 2, "excused": None}),
     "Doesn't count toward your grade"),
], ids=["excused", "not-counted", "not-counted-extra-credit"])
def test_assignment_canvas_leaves_out_starts_turned_off(assignment, status):
    """Given Canvas leaves an assignment out, when the sandbox opens, then it starts off."""
    assert [(row.counts, row.status) for row in starting_rows(assignment)] == [(False, status)]


@pytest.mark.unit
def test_zero_point_assignment_with_a_score_is_extra_credit():
    """Given a 0-point assignment I scored on, when the sandbox opens, then it's extra credit."""
    bonus = canvas_assignment(points_possible=0, submission={"score": 2, "excused": False})
    assert starting_rows(bonus) == [
        SandboxRow("1", 2, 2, extra_credit=True, assignment_id=11, name="Midterm", graded=True,
                   locked=True)]


@pytest.mark.unit
@pytest.mark.parametrize("assignment", [
    canvas_assignment(id=12, grading_type="not_graded"),
    canvas_assignment(id=12, points_possible=None),
    canvas_assignment(id=12, points_possible=0, submission=None),
], ids=["not-graded", "no-points-possible", "zero-points-without-a-score"])
def test_assignment_with_nothing_to_try_is_left_out(assignment):
    """Given an assignment with no points to try, when the sandbox opens, then it isn't shown."""
    _, rows = starting_sandbox([canvas_group([canvas_assignment(), assignment])])
    assert [row.assignment_id for row in rows] == [11]


@pytest.mark.unit
def test_categories_keep_their_name_weight_and_drop_rules():
    """Given Canvas's categories, when the sandbox opens, then each keeps its weight and drops."""
    categories, _ = starting_sandbox([
        canvas_group([], rules={"drop_lowest": 1}),
        canvas_group([], id=2, name="Homework", group_weight=None, rules=None),
    ])
    assert categories == [SandboxCategory("1", "Exams", 60, drop_lowest=1),
                          SandboxCategory("2", "Homework", 0)]


@pytest.mark.unit
def test_sandbox_from_canvas_agrees_with_my_canvas_grade():
    """Given a course from Canvas, when only my graded work counts, then the grade matches."""
    categories, rows = starting_sandbox([
        canvas_group([
            canvas_assignment(),
            canvas_assignment(id=12, name="Final", points_possible=200, submission=None),
        ]),
        canvas_group([
            canvas_assignment(id=21, name="HW 1", points_possible=20,
                              submission={"score": 18, "excused": False}),
            canvas_assignment(id=22, name="HW 2", points_possible=20,
                              submission={"score": None, "excused": True}),
            canvas_assignment(id=23, name="Bonus", points_possible=0,
                              submission={"score": 2, "excused": False}),
        ], id=2, name="Homework", group_weight=40),
    ])
    weights = {category.id: category.weight for category in categories}
    graded_only = [row for row in rows if row.graded]
    # Exams 86 of 100; homework (18 + 2 bonus) of 20: 0.86 * 60 + 1.0 * 40
    assert sandbox_grade(weights, graded_only, weighted=True) == 91.6
