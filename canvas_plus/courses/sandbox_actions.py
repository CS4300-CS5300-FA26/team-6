"""What each click in the grade sandbox does to my assignments."""
from dataclasses import asdict, replace

from django import forms

from .sandbox import SandboxCategory, SandboxRow
from .sandbox_forms import (MAX_PROBLEM, NAME_PROBLEM, WEIGHT_PROBLEM, CategoryForm,
                            MadeUpForm, NameField, PointsField, WeightField, taken_by,
                            taken_problem, without_control_characters)
from .templatetags.scores import exact

# What each click changes on one assignment
ACTIONS = {"lock": {"locked": True}, "unlock": {"locked": False},
           "off": {"counts": False}, "on": {"counts": True}}
# Whether the grade counts category weights after each switch
MODES = {"mode-points": False, "mode-weights": True}
# What each click changes on one category
CATEGORY_ACTIONS = {"category_off": {"counts": False}, "category_on": {"counts": True}}
MAX_MADE_UP = 25
MAX_CATEGORIES = 15
CANVAS_ASSIGNMENTS_INSIDE = ("Move its Canvas assignments out first, "
                             "or turn the category off instead.")


class Refused(Exception):
    """A change I typed that can't be made, with what to show me about it.

    sandbox is what to keep anyway: the weights the click sent, which were valid.
    """

    def __init__(self, shown):
        super().__init__(shown)
        self.shown = shown
        self.sandbox = None


def ceilings(starting_rows, rows):
    """How high each slider goes: its max, or my real Canvas score when that's more."""
    canvas_scores = {row.assignment_id: row.score for row in starting_rows if row.graded}
    return {row.assignment_id: max(row.max_points, canvas_scores.get(row.assignment_id, 0))
            for row in rows}


def deleted_from_canvas(starting, current):
    """Canvas categories I've deleted; a reset can bring each one back."""
    kept = {category.id for category in current.categories}
    return [category for category in starting.categories if category.id not in kept]


def category_limit_reached(starting, current):
    """Whether I'm at 15 categories, counting deleted Canvas ones that could come back."""
    return len(current.categories) + len(deleted_from_canvas(starting, current)) >= MAX_CATEGORIES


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


def _with_category(starting, sandbox, data):
    """My sandbox with an empty category added, at the weight I typed when weights count.

    None past the limit, which the page never offers; Refused when what I typed isn't
    valid, keeping it in the boxes to fix.
    """
    if category_limit_reached(starting, sandbox):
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


def _edit_problem(category, message):
    return Refused({"edit_problem": {"category": category.id, "message": message}})


def _renamed(sandbox, category, value):
    """A new name for a category, if it's valid and no other category has it."""
    try:
        name = NameField().clean(value)
    except forms.ValidationError as error:
        raise _edit_problem(category, NAME_PROBLEM) from error
    taken = taken_by(name, [other.name for other in sandbox.categories if other is not category])
    if taken:
        raise _edit_problem(category, taken_problem(taken))
    return {"name": name}


def _reweighted(sandbox, category, value):
    """A new weight for a category, or None when the course doesn't use weights."""
    if not sandbox.weighted:
        return None
    try:
        return {"weight": WeightField().clean(value)}
    except forms.ValidationError as error:
        raise _edit_problem(category, WEIGHT_PROBLEM) from error


def _without_category(sandbox, category):
    """My sandbox without a category and its made-up assignments.

    Canvas assignments always need a category, so one holding any is refused.
    """
    if any(row.category == category.id and not row.made_up for row in sandbox.rows):
        raise _edit_problem(category, CANVAS_ASSIGNMENTS_INSIDE)
    return replace(sandbox,
                   categories=[found for found in sandbox.categories if found is not category],
                   rows=[row for row in sandbox.rows if row.category != category.id])


def _adjusted_category(sandbox, verb, target, data):
    """My sandbox after a click on one category, or None for one it doesn't have."""
    category = next((found for found in sandbox.categories if found.id == target), None)
    if category is None:
        return None
    if verb == "delete_category":
        return _without_category(sandbox, category)
    if verb == "rename":
        changes = _renamed(sandbox, category, data.get(f"name-{target}"))
    elif verb == "weight":
        changes = _reweighted(sandbox, category, data.get(f"weight-{target}"))
    else:
        changes = CATEGORY_ACTIONS[verb]
    if changes is None:
        return None
    return replace(sandbox, categories=[replace(found, **changes) if found is category else found
                                        for found in sandbox.categories])


def _with_sent_weights(sandbox, data):
    """My sandbox with any weight I changed but whose box hadn't sent it yet.

    A weight box waits 0.3 s before sending, and every click sends the boxes too, so a click
    in that pause keeps the new weight. One that isn't valid stops the click and says why,
    since the click's redraw could remove the box before it explains; the valid ones are
    still kept.
    """
    if not sandbox.weighted:
        return sandbox
    categories, refused = [], None
    for category in sandbox.categories:
        value = data.get(f"weight-{category.id}")
        # A box I haven't changed, which may show a weight from Canvas like 33.333 that I
        # couldn't type; or a request without the boxes, like a test's or Behave's
        if value is None or value.strip() == exact(category.weight):
            categories.append(category)
            continue
        try:
            weight = WeightField().clean(value)
        except forms.ValidationError:
            refused = refused or _edit_problem(category, WEIGHT_PROBLEM)
            categories.append(category)
            continue
        categories.append(category if weight == category.weight
                          else replace(category, weight=weight))
    weighted = replace(sandbox, categories=categories)
    if refused:
        refused.sandbox = weighted
        raise refused
    return weighted


def adjusted(starting, current, action, data):
    """My sandbox after one click, or None for an action the sandbox can't do."""
    if action == "reset-all":
        return starting
    current = _with_sent_weights(current, data)
    try:
        return _clicked(starting, current, action, data)
    except Refused as refused:
        # The click is refused, but the weights it sent were valid, so the redraw keeps them
        refused.sandbox = current
        raise


def _clicked(starting, current, action, data):
    """My sandbox after one click, once the weights it sent are in."""
    if action == "save":  # the view keeps it; nothing else changes
        return current
    if action == "new-category":
        return _with_category(starting, current, data)
    if action in MODES:
        # Weights stay with their categories, so switching back finds them as I left them
        switched = MODES[action] != current.weighted
        return replace(current, weighted=MODES[action]) if switched else None
    verb, _, target = action.partition("-")
    if verb in {"rename", "weight", "delete_category", *CATEGORY_ACTIONS}:
        return _adjusted_category(current, verb, target, data)
    rows = _adjusted_rows(current, starting.rows, action, data)
    return None if rows is None else _with_home_categories(starting, replace(current, rows=rows))


def _with_home_categories(starting, sandbox):
    """My sandbox with any Canvas category an assignment needs back, where Canvas has it.

    Resetting an assignment puts it back in its Canvas category, even one I deleted.
    """
    missing = {row.category for row in sandbox.rows} - {found.id for found in sandbox.categories}
    if not missing:
        return sandbox
    order = {category.id: place for place, category in enumerate(starting.categories)}
    categories = list(sandbox.categories)
    for category in starting.categories:
        if category.id in missing:
            later = next((place for place, found in enumerate(categories)
                          if order.get(found.id, len(order)) > order[category.id]),
                         len(categories))
            categories.insert(later, replace(category, name=_unused_name(category, categories)))
    return replace(sandbox, categories=categories)


def _unused_name(category, categories):
    """A restored Canvas category's name, marked when I've since given it to my own."""
    names = [found.name for found in categories]
    name, number = category.name, 1
    while taken_by(name, names):
        name = f"{category.name} (Canvas)" if number == 1 else f"{category.name} (Canvas {number})"
        number += 1
    return name


def _move_changes(row, category_id, categories):
    """Another category for an assignment, or None for one that's unknown or where it is."""
    if category_id == row.category or category_id not in {found.id for found in categories}:
        return None
    return {"category": category_id}


def _adjusted_rows(sandbox, starting_rows, action, data):
    """My assignments after a click on one, or None if it can't be.

    A turned-off category's assignments can't change until it's back on, though an
    assignment can be moved into one.
    """
    turned_on = [category for category in sandbox.categories if category.counts]
    rows = sandbox.rows
    verb, _, target = action.partition("-")
    if verb == "add":
        return _with_made_up(turned_on, rows, target, data)
    clicked = next((row for row in rows if str(row.assignment_id) == target), None)
    if clicked is None or clicked.category not in {category.id for category in turned_on}:
        return None
    if verb == "delete":
        return [row for row in rows if row is not clicked] if clicked.made_up else None
    if verb == "reset":
        changes = _reset_changes(clicked, starting_rows)
    elif verb == "move":
        changes = _move_changes(clicked, data.get(f"move-{target}"), sandbox.categories)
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
