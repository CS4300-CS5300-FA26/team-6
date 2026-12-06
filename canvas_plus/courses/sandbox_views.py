"""The grade sandbox page: try scores on my assignments and watch my grade change."""
import re
import unicodedata
from dataclasses import asdict, replace
from functools import wraps

from django import forms
from django.contrib.auth.decorators import login_required
from django.contrib.auth.views import redirect_to_login
from django.http import HttpResponse, HttpResponseBadRequest
from django.shortcuts import render
from django.urls import reverse
from django.views.decorators.debug import sensitive_variables

from accounts.canvas_client import (MAX_ASSIGNMENT_POINTS, get_course_grade,
                                    list_assignment_groups)
from .grades import current_grade
from .sandbox import (SandboxCategory, SandboxRow, category_totals, sandbox_grade,
                      starting_sandbox)
from .templatetags.scores import exact, score
from .views import _current_courses, _load_from_canvas

TEMPLATE = "courses/grade_sandbox.html"
BODY_TEMPLATE = "courses/includes/sandbox_body.html"
RESULTS_TEMPLATE = "courses/includes/sandbox_results.html"
# What each click changes on one assignment
ACTIONS = {"lock": {"locked": True}, "unlock": {"locked": False},
           "off": {"counts": False}, "on": {"counts": True}}
MAX_MADE_UP = 25
MAX_PROBLEM = ("Max points must be a number more than 0 and up to 10,000, "
               "with at most 2 decimal places.")
NAME_PROBLEM = "Give it a name of 1 to 80 characters."
POINTS_PROBLEM = ("Points must be a number more than 0 and up to 10,000, "
                  "with at most 2 decimal places.")
# Digits with up to 2 decimal places, like 25, 7.5, or .25, so the rounded label always
# shows what I typed. Python's float() also takes 1_000, 1e3, and other scripts' digits,
# which nobody types as points.
PLAIN_NUMBER = re.compile(r"[0-9]+(\.[0-9]{0,2})?|\.[0-9]{1,2}")


def _has_control_characters(text):
    return any(unicodedata.category(character) == "Cc" for character in text)


class PointsField(forms.FloatField):
    """Points typed as a plain number, up to a top (10,000 unless a slider's top is given).

    A max or a made-up assignment's points must be more than 0, since Canvas counts a score
    on a 0-point assignment as extra credit; a score I type may be 0.
    """

    def __init__(self, top=MAX_ASSIGNMENT_POINTS, zero_allowed=False):
        super().__init__(min_value=0, max_value=top)
        self.zero_allowed = zero_allowed

    def to_python(self, value):
        text = str(value or "").strip()
        if text and not PLAIN_NUMBER.fullmatch(text):
            raise forms.ValidationError(self.error_messages["invalid"], code="invalid")
        return super().to_python(text)

    def validate(self, value):
        super().validate(value)
        if value <= 0 and not self.zero_allowed:
            raise forms.ValidationError("Points must be more than 0.", code="min_value")


class MadeUpForm(forms.Form):
    """A made-up assignment to add to one category; its prefix names the category."""

    name = forms.CharField(max_length=80)
    points = PointsField()
    extra_credit = forms.BooleanField(required=False)

    def clean_name(self):
        """No hidden control characters, which would show oddly or not at all."""
        name = self.cleaned_data["name"]
        if _has_control_characters(name):
            raise forms.ValidationError("Names can't have control characters.")
        return name

    def problems(self):
        """What's wrong, in the order the boxes appear."""
        return [problem for field, problem in (("name", NAME_PROBLEM), ("points", POINTS_PROBLEM))
                if field in self.errors]


class Refused(Exception):
    """A change I typed that can't be made, with what to show me about it."""

    def __init__(self, shown):
        super().__init__(shown)
        self.shown = shown


class TriedScoresForm(forms.Form):
    """The scores I'm trying on editable assignments; locked or excluded rows have no field."""

    def __init__(self, data, rows, ceilings):
        super().__init__(data)
        for row in rows:
            if row.editable:
                self.fields[f"score-{row.assignment_id}"] = forms.FloatField(
                    required=False, min_value=0, max_value=ceilings[row.assignment_id])

    def tried(self, row):
        """The score to use for a row: the one I'm trying, or where it started."""
        if not row.editable:
            return row.score
        value = self.cleaned_data.get(f"score-{row.assignment_id}")
        return row.score if value is None else value


def _login_required(view):
    """Like login_required, but an htmx request is sent to sign in as a whole page."""
    @wraps(view)
    def wrapper(request, *args, **kwargs):
        """Send a signed-out htmx request to sign in, and anything else through login_required."""
        if not request.user.is_authenticated and request.headers.get("HX-Request"):
            sign_in = redirect_to_login(request.get_full_path())["Location"]
            return HttpResponse(headers={"HX-Redirect": sign_in})
        return login_required(view)(request, *args, **kwargs)
    return wrapper


def _session_key(course_id):
    return f"grade-sandbox:{course_id}"


def _save_sandbox(request, course_id, categories, rows, weighted):
    """Keep the starting sandbox so sliders only need to send the scores I try."""
    request.session[_session_key(course_id)] = {
        "weighted": weighted,
        "categories": [asdict(category) for category in categories],
        "rows": [asdict(row) for row in rows],
        "current": [asdict(row) for row in rows],
    }


def _save_current(request, course_id, rows):
    """Keep my current sandbox, so a click can redraw it with what I've tried."""
    saved = request.session[_session_key(course_id)]
    saved["current"] = [asdict(row) for row in rows]
    request.session[_session_key(course_id)] = saved


def _saved_sandbox(request, course_id):
    """The starting and current sandbox saved for this course, or None if there isn't one."""
    saved = request.session.get(_session_key(course_id))
    # A sandbox saved before adjustments has no current copy and no locks; reading
    # it would unlock graded scores, so it starts over from Canvas instead.
    if saved is None or "current" not in saved:
        return None
    return ([SandboxCategory(**category) for category in saved["categories"]],
            [SandboxRow(**row) for row in saved["rows"]],
            [SandboxRow(**row) for row in saved["current"]], saved["weighted"])


def _ceilings(starting_rows, rows):
    """How high each slider goes: its max, or my real Canvas score when that's more."""
    canvas_scores = {row.assignment_id: row.score for row in starting_rows if row.graded}
    return {row.assignment_id: max(row.max_points, canvas_scores.get(row.assignment_id, 0))
            for row in rows}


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


def _made_up_count(rows):
    return sum(row.made_up for row in rows)


def _with_made_up(categories, rows, category_id, data):
    """My rows with a made-up assignment added at full marks.

    None for an unknown category or past the limit, which the page never offers;
    Refused when what I typed isn't valid, keeping it in the boxes to fix.
    """
    if (category_id not in {category.id for category in categories}
            or _made_up_count(rows) >= MAX_MADE_UP):
        return None
    form = MadeUpForm(data, prefix=f"new-{category_id}")
    if not form.is_valid():
        typed_name = form["name"].value() or ""
        raise Refused({"add_problem": {
            "category": category_id, "messages": form.problems(),
            "name": "".join(c for c in typed_name if unicodedata.category(c) != "Cc"),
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


def _adjusted(categories, starting_rows, rows, action, data):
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
        top = _ceilings(starting_rows, rows)[clicked.assignment_id]
        changes = _typed_changes(clicked, data.get(f"typed-{target}"), top)
    else:
        changes = ACTIONS.get(verb)
    if changes is None:
        return None
    return [replace(row, **changes) if row is clicked else row for row in rows]


def _slider_step(ceiling, tried):
    """A point at a time when the slider's top and score are whole, so 6 of 10 is easy.

    Otherwise any step: a browser snaps a slider to its step, which would quietly change
    a score like 10.6667 or 9.99.
    """
    return 1 if float(ceiling).is_integer() and float(tried).is_integer() else "any"


def _total_text(total):
    """A category's points earned of points possible, as shown in its header."""
    if total is None or not total[1]:
        return "Nothing counted"
    return f"{score(total[0])} / {score(total[1])}"


def _results(categories, starting_rows, rows, weighted):
    """The grade, category totals, and rows to show, marking rows I've changed."""
    grade = sandbox_grade({category.id: category.weight for category in categories},
                          rows, weighted=weighted)
    totals = category_totals(rows)
    ceilings = _ceilings(starting_rows, rows)
    starting_scores = {row.assignment_id: row.score for row in starting_rows}
    shown = [{"row": row, "ceiling": ceilings[row.assignment_id],
              "step": _slider_step(ceilings[row.assignment_id], row.score),
              "changed": not row.made_up and row.score != starting_scores[row.assignment_id]}
             for row in rows]
    return {
        "sandbox_grade": "—" if grade is None else f"{score(grade)}%",
        "weighted": weighted,
        "limit_reached": _made_up_count(rows) >= MAX_MADE_UP,
        # About Canvas, so made-up assignments don't change it
        "no_assignments": not starting_rows,
        "categories": [
            {"category": category, "total": _total_text(totals.get(category.id)),
             "rows": [item for item in shown if item["row"].category == category.id]}
            for category in categories
        ],
    }


def _recalculate(request, course_id):
    """Recalculate with the scores I'm trying, after any click; Canvas isn't asked again.

    A slider only updates the grade and labels; a click saves and redraws the whole sandbox.
    """
    saved = _saved_sandbox(request, course_id)
    if saved is None:
        return HttpResponse(headers={"HX-Redirect": reverse("grade_sandbox", args=[course_id])})
    categories, starting_rows, rows, weighted = saved
    form = TriedScoresForm(request.POST, rows, _ceilings(starting_rows, rows))
    if not form.is_valid():
        return HttpResponseBadRequest("Each score must be a number from 0 to its max points.")
    rows = [replace(row, score=form.tried(row)) for row in rows]
    action = request.POST.get("action")
    if action is None:
        # A slider keeps nothing: a click sends every slider's value anyway, and a slow
        # slider request saved after a click would undo it.
        return render(request, RESULTS_TEMPLATE, {
            **_results(categories, starting_rows, rows, weighted), "course": {"id": course_id}})
    shown = {}
    try:
        rows = _adjusted(categories, starting_rows, rows, action, request.POST)
    except Refused as refused:
        # Redrawn with the reason, like a Django form shown again; htmx skips a 400's body
        shown = refused.shown
    if rows is None:
        return HttpResponseBadRequest("That change isn't possible in this sandbox.")
    _save_current(request, course_id, rows)
    return render(request, BODY_TEMPLATE, {**_results(categories, starting_rows, rows, weighted),
                                           **shown, "course": {"id": course_id}})


@_login_required
def grade_sandbox(request, course_id):
    """Show one current course's grade sandbox, starting from my real Canvas grades.

    Only students get a sandbox, and never when the instructor hides the course total.
    """
    if request.method == "POST":
        return _recalculate(request, course_id)

    @sensitive_variables("token")
    def load(connection, token, session):
        # Only courses in the student's own list are requested, so Canvas is never
        # asked about a course that could reject the token and expire the connection.
        course = next((c for c in _current_courses(connection, token, session)
                       if c["id"] == course_id), None)
        if course is None:
            return None
        return (course, get_course_grade(token, course_id, session=session),
                list_assignment_groups(token, course_id, session=session))

    found, state = _load_from_canvas(request.user, load)
    if found is None and not state:
        return render(request, TEMPLATE, {"not_found": True}, status=404)
    context = dict(state)
    if found:
        course, canvas_course, groups = found
        context["course"] = course
        canvas_grade = current_grade(canvas_course)
        if canvas_grade is None:
            context["not_student"] = True
        elif canvas_course.get("hide_final_grades"):
            context["hidden_total"] = canvas_grade
        else:
            categories, rows = starting_sandbox(groups)
            weighted = canvas_course.get("apply_assignment_group_weights", False)
            _save_sandbox(request, course_id, categories, rows, weighted)
            context.update(_results(categories, rows, rows, weighted),
                           canvas_grade=canvas_grade)
    return render(request, TEMPLATE, context)
