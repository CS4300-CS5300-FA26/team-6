"""The grade sandbox page: try scores on my assignments and watch my grade change."""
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
from .templatetags.scores import score
from .views import _current_courses, _load_from_canvas

TEMPLATE = "courses/grade_sandbox.html"
BODY_TEMPLATE = "courses/includes/sandbox_body.html"
RESULTS_TEMPLATE = "courses/includes/sandbox_results.html"
# What each click changes on one assignment
ACTIONS = {"lock": {"locked": True}, "unlock": {"locked": False},
           "off": {"counts": False}, "on": {"counts": True}}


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
    if saved is None:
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
    """A new max for an unlocked assignment, dropping my score to it if needed, or None."""
    try:
        new_max = forms.FloatField(min_value=0, max_value=MAX_ASSIGNMENT_POINTS).clean(value)
    except forms.ValidationError:
        return None
    if not row.editable or not new_max:
        return None
    return {"max_points": new_max, "score": min(row.score, new_max)}


def _adjusted(rows, action, data):
    """My rows after one click on an assignment, or None for an action the sandbox can't do."""
    verb, _, assignment_id = action.partition("-")
    clicked = next((row for row in rows if str(row.assignment_id) == assignment_id), None)
    if clicked is None:
        return None
    if verb == "max":
        changes = _max_changes(clicked, data.get(f"max-{assignment_id}"))
    else:
        changes = ACTIONS.get(verb)
    if changes is None:
        return None
    return [replace(row, **changes) if row is clicked else row for row in rows]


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
    shown = [{"row": row, "changed": row.score != start.score,
              "ceiling": ceilings[row.assignment_id]}
             for row, start in zip(rows, starting_rows)]
    return {
        "sandbox_grade": "—" if grade is None else f"{score(grade)}%",
        "weighted": weighted,
        "categories": [
            {"category": category, "total": _total_text(totals.get(category.id)),
             "rows": [item for item in shown if item["row"].category == category.id]}
            for category in categories
        ],
    }


def _recalculate(request, course_id):
    """Recalculate with the scores I'm trying, after any click; Canvas isn't asked again.

    A slider only updates the grade and labels; a click redraws the whole sandbox.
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
    if action is not None:
        rows = _adjusted(rows, action, request.POST)
        if rows is None:
            return HttpResponseBadRequest("That change isn't possible in this sandbox.")
    _save_current(request, course_id, rows)
    context = _results(categories, starting_rows, rows, weighted)
    if action is None:
        return render(request, RESULTS_TEMPLATE, context)
    return render(request, BODY_TEMPLATE, {**context, "course": {"id": course_id}})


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
                           canvas_grade=canvas_grade, no_assignments=not rows)
    return render(request, TEMPLATE, context)
