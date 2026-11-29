"""The grade sandbox's math: a course grade from assignments a student can try scores on."""
from dataclasses import dataclass


@dataclass(frozen=True)
class SandboxRow:
    """One assignment in the sandbox: its category, score, and max points."""

    category: str
    score: float
    max_points: float
    counts: bool = True
    extra_credit: bool = False


def sandbox_grade(weights, rows, weighted=True):  # pylint: disable=unused-argument
    """Not written yet: returns a wrong grade so every test fails on its assertion."""
    return 0.0
