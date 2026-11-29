"""The grade sandbox's math: a course grade from assignments a student can try scores on."""
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal


@dataclass(frozen=True)
class SandboxRow:
    """One assignment in the sandbox: its category, score, and max points."""

    category: str
    score: float
    max_points: float
    counts: bool = True
    extra_credit: bool = False


def _percent(earned, possible):
    """A percentage rounded half up to two places, as students expect (3.125 is 3.13)."""
    exact = Decimal(str(earned)) / Decimal(str(possible)) * 100
    return float(exact.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


def _possible(row):
    """Extra credit adds points earned but never points possible."""
    return 0 if row.extra_credit else row.max_points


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
