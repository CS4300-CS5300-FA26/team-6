"""Unit tests for the grade sandbox's math, checked against hand-worked Canvas grades."""
import pytest

from courses.sandbox import SandboxRow, sandbox_grade  # pylint: disable=import-error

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
    """Given my course's assignments, when only what counts is used, then the grade matches Canvas."""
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
