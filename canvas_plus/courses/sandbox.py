"""The grade sandbox's math: a course grade from assignments a student can try scores on."""
from dataclasses import dataclass, replace
from decimal import ROUND_HALF_UP, Decimal


@dataclass(frozen=True)
class SandboxRow:  # pylint: disable=too-many-instance-attributes  # one field per grade input
    """One assignment in the sandbox: its category, score, and max points.

    A graded row starts locked at my real Canvas score, and any row can be locked or
    unlocked; status says why a row starts turned off ("Excused", or not counted).
    A made-up row is one I added, with an id like "made-up-1" instead of Canvas's.
    """

    category: str
    score: float
    max_points: float
    counts: bool = True
    extra_credit: bool = False
    assignment_id: int | str | None = None
    name: str = ""
    graded: bool = False
    status: str = ""
    locked: bool = False
    made_up: bool = False

    @property
    def editable(self):
        """Whether I can try a score here: unlocked, and counted toward my grade."""
        return not self.locked and self.counts


@dataclass(frozen=True)
class SandboxCategory:
    """One grade category: its weight, and how many scores Canvas drops from it."""

    id: str
    name: str
    weight: float
    drop_lowest: int = 0
    drop_highest: int = 0
    made_up: bool = False
    counts: bool = True


@dataclass(frozen=True)
class Sandbox:
    """Everything I can change in a sandbox: categories, assignments, and how they count."""

    categories: list
    rows: list
    weighted: bool

    def counted_rows(self):
        """My assignments as the grade sees them: a turned-off category's count for nothing.

        Each assignment keeps its own on or off, so turning the category back on keeps it.
        """
        off = {category.id for category in self.categories if not category.counts}
        return [replace(row, counts=False) if row.category in off else row for row in self.rows]


NOT_COUNTED = "Doesn't count toward your grade"


def _starting_row(category, assignment):
    """The sandbox row for one Canvas assignment, or None when there's nothing to try."""
    points = assignment.get("points_possible")
    submission = assignment.get("submission") or {}
    score = submission.get("score")
    if assignment.get("grading_type") == "not_graded" or points is None:
        return None
    if submission.get("excused"):
        status = "Excused"
    elif assignment.get("omit_from_final_grade"):
        status = NOT_COUNTED
    else:
        status = ""
    shown = {"category": category, "assignment_id": assignment["id"], "name": assignment["name"],
             "counts": not status, "status": status}
    if not points:  # Canvas counts a score on a 0-point assignment as extra credit
        if score is None:
            return None
        return SandboxRow(score=score, max_points=score, extra_credit=True, graded=True,
                          locked=True, **shown)
    graded = score is not None
    return SandboxRow(score=score if graded else points, max_points=points, graded=graded,
                      locked=graded, **shown)


def starting_sandbox(groups):
    """The sandbox's categories and rows from Canvas: graded rows at my real scores,
    ungraded rows at full marks, and rows Canvas leaves out turned off."""
    categories, rows = [], []
    for group in groups:
        category = str(group["id"])
        rules = group.get("rules") or {}
        categories.append(SandboxCategory(
            category, group["name"], group.get("group_weight") or 0,
            drop_lowest=rules.get("drop_lowest", 0), drop_highest=rules.get("drop_highest", 0),
        ))
        for assignment in group.get("assignments", []):
            row = _starting_row(category, assignment)
            if row is not None:
                rows.append(row)
    return categories, rows


def _percent(earned, possible):
    """A percentage rounded half up to two places, as students expect (3.125 is 3.13)."""
    exact = Decimal(str(earned)) / Decimal(str(possible)) * 100
    return float(exact.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


def _possible(row):
    """Extra credit adds points earned but never points possible."""
    return 0 if row.extra_credit else row.max_points


def category_totals(rows):
    """Points earned and possible in each category, from the assignments that count."""
    totals = {}
    for row in rows:
        if row.counts:
            earned, possible = totals.get(row.category, (0, 0))
            totals[row.category] = (earned + row.score, possible + _possible(row))
    return totals


def weight_used(weights, rows):
    """The weights the grade uses, added exactly: categories with points possible among
    assignments that count. None when no category has any."""
    graded = [category for category, (_, possible) in category_totals(rows).items() if possible]
    if not graded:
        return None
    return sum((Decimal(str(weights[category])) for category in graded), Decimal(0))


def sandbox_grade(weights, rows, weighted=True):
    """The course grade from the assignments that count, or None when nothing counts.

    Categories with no points possible are left out, as Canvas does. When the weights
    left add to under 100 they're scaled up to 100; over 100, the extra is extra credit.
    """
    counted = [row for row in rows if row.counts]
    if not weighted:
        possible = sum(map(_possible, counted))
        return _percent(sum(row.score for row in counted), possible) if possible else None
    totals = {}
    for row in counted:
        earned, possible = totals.get(row.category, (0, 0))
        totals[row.category] = (earned + row.score, possible + _possible(row))
    graded = {category: total for category, total in totals.items() if total[1]}
    used = sum(weights[category] for category in graded)
    if not used:
        return None
    score = sum(earned / possible * weights[category]
                for category, (earned, possible) in graded.items())
    return _percent(score, used if used < 100 else 100)
