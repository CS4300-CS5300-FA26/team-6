"""What each click in the grade sandbox does to my assignments."""
from dataclasses import asdict, replace

from django import forms

from .sandbox import SandboxCategory, SandboxRow
from .sandbox_forms import (MAX_PROBLEM, CategoryForm, MadeUpForm, PointsField,
                            without_control_characters)
from .templatetags.scores import exact

# What each click changes on one assignment
ACTIONS = {"lock": {"locked": True}, "unlock": {"locked": False},
           "off": {"counts": False}, "on": {"counts": True}}
MAX_MADE_UP = 25
MAX_CATEGORIES = 15


class Refused(Exception):
    """A change I typed that can't be made, with what to show me about it."""

    def __init__(self, shown):
        super().__init__(shown)
        self.shown = shown


def ceilings(starting_rows, rows):
    """How high each slider goes: its max, or my real Canvas score when that's more."""
    canvas_scores = {row.assignment_id: row.score for row in starting_rows if row.graded}
    return {row.assignment_id: max(row.max_points, canvas_scores.get(row.assignment_id, 0))
            for row in rows}


def made_up_count(rows):
    """How many made-up assignments I've added."""
    return sum(row.made_up for row in rows)


def _max_changes(row, value):
    """A new max for an unlocked assignment, dropping my score to it if needed.

    None when the assignment can't be changed; Refused when the max I typed isn't valid.
    """
    if not row.editable:
        return None
    try:
        new_max = PointsField().clean(value)
    except forms.ValidationError as error:
        raise Refused({"max_problem": {"assignment_id": row.assignment_id,
                                       "message": MAX_PROBLEM}}) from error
    return {"max_points": new_max, "score": min(row.score, new_max)}


def _with_made_up(categories, rows, category_id, data):
    """My rows with a made-up assignment added at full marks.

    None for an unknown category or past the limit, which the page never offers;
    Refused when what I typed isn't valid, keeping it in the boxes to fix.
    """
    if (category_id not in {category.id for category in categories}
            or made_up_count(rows) >= MAX_MADE_UP):
        return None
    form = MadeUpForm(data, prefix=f"new-{category_id}")
    if not form.is_valid():
        raise Refused({"add_problem": {
            "category": category_id, "messages": form.problems(),
            "name": without_control_characters(form["name"].value()),
            "points": form["points"].value() or "", "extra_credit": form["extra_credit"].value(),
        }})
    number = 1 + max((int(row.assignment_id.removeprefix("made-up-"))
                      for row in rows if row.made_up), default=0)
    points = form.cleaned_data["points"]
    return [*rows, SandboxRow(category_id, points, points, made_up=True,
                              extra_credit=form.cleaned_data["extra_credit"],
                              assignment_id=f"made-up-{number}", name=form.cleaned_data["name"])]


def _reset_changes(row, starting_rows):
    """Everything about a Canvas assignment as it started, or None for a made-up one."""
    start = next((start for start in starting_rows
                  if not row.made_up and start.assignment_id == row.assignment_id), None)
    return None if start is None else asdict(start)


def _typed_changes(row, value, top):
    """The exact score I typed for a movable assignment, from 0 to its slider's top.

    None when the assignment can't move; Refused when what I typed isn't valid.
    """
    if not row.editable:
        return None
    try:
        typed = PointsField(top=top, zero_allowed=True).clean(value)
    except forms.ValidationError as error:
        message = (f"Scores must be a number from 0 to {exact(top)}, "
                   "with at most 2 decimal places.")
        raise Refused({"score_problem": {"assignment_id": row.assignment_id,
                                         "message": message}}) from error
    return {"score": typed}


def _with_category(sandbox, data):
    """My sandbox with an empty category added, at the weight I typed when weights count.

    None past the limit, which the page never offers; Refused when what I typed isn't
    valid, keeping it in the boxes to fix.
    """
    if len(sandbox.categories) >= MAX_CATEGORIES:
        return None
    form = CategoryForm(data, [category.name for category in sandbox.categories],
                        sandbox.weighted)
    if not form.is_valid():
        raise Refused({"category_problem": {
            "messages": form.problems(), "name": without_control_characters(form["name"].value()),
            "weight": (form["weight"].value() or "") if sandbox.weighted else "",
        }})
    number = 1 + max((int(category.id.removeprefix("added-"))
                      for category in sandbox.categories if category.made_up), default=0)
    added = SandboxCategory(f"added-{number}", form.cleaned_data["name"],
                            form.cleaned_data.get("weight", 0), made_up=True)
    return replace(sandbox, categories=[*sandbox.categories, added])


def adjusted(starting, current, action, data):
    """My sandbox after one click, or None for an action the sandbox can't do."""
    if action == "reset-all":
        return starting
    if action == "new-category":
        return _with_category(current, data)
    rows = _adjusted_rows(current.categories, starting.rows, current.rows, action, data)
    return None if rows is None else replace(current, rows=rows)


def _adjusted_rows(categories, starting_rows, rows, action, data):
    """My assignments after a click on one of them, or None for one the sandbox can't do."""
    verb, _, target = action.partition("-")
    if verb == "add":
        return _with_made_up(categories, rows, target, data)
    clicked = next((row for row in rows if str(row.assignment_id) == target), None)
    if clicked is None:
        return None
    if verb == "delete":
        return [row for row in rows if row is not clicked] if clicked.made_up else None
    if verb == "reset":
        changes = _reset_changes(clicked, starting_rows)
    elif verb == "max":
        changes = _max_changes(clicked, data.get(f"max-{target}"))
    elif verb == "type":
        top = ceilings(starting_rows, rows)[clicked.assignment_id]
        changes = _typed_changes(clicked, data.get(f"typed-{target}"), top)
    else:
        changes = ACTIONS.get(verb)
    if changes is None:
        return None
    return [replace(row, **changes) if row is clicked else row for row in rows]
