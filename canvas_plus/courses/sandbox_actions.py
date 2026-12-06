"""What each click in the grade sandbox does to my assignments."""
from dataclasses import asdict, replace

from django import forms

from .sandbox import SandboxRow
from .sandbox_forms import MAX_PROBLEM, MadeUpForm, PointsField, is_control_character
from .templatetags.scores import exact

# What each click changes on one assignment
ACTIONS = {"lock": {"locked": True}, "unlock": {"locked": False},
           "off": {"counts": False}, "on": {"counts": True}}
MAX_MADE_UP = 25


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
        typed_name = form["name"].value() or ""
        raise Refused({"add_problem": {
            "category": category_id, "messages": form.problems(),
            "name": "".join(c for c in typed_name if not is_control_character(c)),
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


def adjusted(categories, starting_rows, rows, action, data):
    """My rows after one click, or None for an action the sandbox can't do."""
    if action == "reset-all":
        return list(starting_rows)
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
