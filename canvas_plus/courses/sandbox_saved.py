"""My saved Grade Simulator setup, brought up to date with what Canvas has now.

Three sandboxes go in: Canvas's when I saved ("then"), my saved setup ("mine"), and
Canvas's now. Grades are Canvas's to decide, so a grade Canvas changed replaces mine;
anything else Canvas changed follows Canvas unless I'd changed it myself.
"""
from dataclasses import replace

from .sandbox import Sandbox
from .sandbox_actions import _with_home_categories
from .templatetags.scores import score

# What Canvas decides about an assignment's grade; when any of it changes, Canvas's wins
GRADE = ("score", "max_points", "graded", "extra_credit")


def _followed(mine, then, now):
    """Canvas's value now, unless I'd changed it from Canvas's value when I saved."""
    return now if mine == then else mine


def _updated_row(mine, then, now, notes):
    """One Canvas assignment I saved, as Canvas has it now."""
    row = replace(mine, name=now.name, status=now.status,
                  category=_followed(mine.category, then.category, now.category),
                  counts=_followed(mine.counts, then.counts, now.counts))
    if all(getattr(then, field) == getattr(now, field) for field in GRADE):
        return row
    notes.append(f"{now.name} changed in Canvas, so it's back to what Canvas has.")
    return replace(row, score=now.score, max_points=now.max_points, graded=now.graded,
                   locked=now.locked, extra_credit=now.extra_credit)


def _updated_rows(then, mine, now, notes):
    """My assignments without those Canvas removed, then any Canvas added, as they start."""
    saved = {row.assignment_id: row for row in then.rows}
    canvas = {row.assignment_id: row for row in now.rows}
    rows = []
    for row in mine.rows:
        if row.made_up:
            rows.append(row)
        elif row.assignment_id in canvas:
            rows.append(_updated_row(row, saved[row.assignment_id], canvas[row.assignment_id],
                                     notes))
        else:
            notes.append(f"{row.name} was removed from Canvas, so it's gone.")
    kept = {row.assignment_id for row in mine.rows}
    return rows + [row for row in now.rows if row.assignment_id not in kept]


def _updated_category(mine, then, now, notes):
    """One Canvas category I saved, as Canvas has it now."""
    weight = _followed(mine.weight, then.weight, now.weight)
    name = _followed(mine.name, then.name, now.name)
    if now.weight not in (then.weight, weight):  # Canvas changed it, and I kept mine
        notes.append(f"Canvas changed {name}'s weight to {score(now.weight)}%. "
                     f"Your {score(weight)}% is kept.")
    return replace(mine, name=name, weight=weight,
                   drop_lowest=now.drop_lowest, drop_highest=now.drop_highest)


def _updated_categories(then, mine, now, notes):
    """My categories; one Canvas deleted stays as mine, since a reset can't bring it back."""
    saved = {category.id: category for category in then.categories}
    canvas = {category.id: category for category in now.categories}
    categories = []
    for category in mine.categories:
        if category.made_up:
            categories.append(category)
        elif category.id in canvas:
            categories.append(_updated_category(category, saved[category.id],
                                                canvas[category.id], notes))
        else:
            categories.append(replace(category, made_up=True))
    return categories


def updated(then, mine, now):
    """My saved setup as Canvas has it now, and notes on what Canvas replaced or removed.

    A category Canvas added appears when an assignment of mine is in it.
    """
    notes = []
    sandbox = Sandbox(_updated_categories(then, mine, now, notes),
                      _updated_rows(then, mine, now, notes),
                      _followed(mine.weighted, then.weighted, now.weighted))
    return _with_home_categories(now, sandbox), notes
