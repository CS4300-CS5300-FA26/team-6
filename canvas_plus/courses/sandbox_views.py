"""The grade sandbox page: try scores on my assignments and watch my grade change."""
from dataclasses import asdict, replace
from functools import wraps

from django.contrib.auth.decorators import login_required
from django.contrib.auth.views import redirect_to_login
from django.http import HttpResponse, HttpResponseBadRequest
from django.shortcuts import render
from django.urls import reverse
from django.views.decorators.debug import sensitive_variables

from accounts.canvas_client import get_course_grade, list_assignment_groups
from .grades import current_grade
from .sandbox import (SandboxCategory, SandboxRow, category_totals, sandbox_grade,
                      starting_sandbox)
from .sandbox_actions import MAX_MADE_UP, Refused, adjusted, ceilings, made_up_count
from .sandbox_forms import TriedScoresForm
from .templatetags.scores import score
from .views import _current_courses, _load_from_canvas

TEMPLATE = "courses/grade_sandbox.html"
BODY_TEMPLATE = "courses/includes/sandbox_body.html"
RESULTS_TEMPLATE = "courses/includes/sandbox_results.html"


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
    tops = ceilings(starting_rows, rows)
    starting_scores = {row.assignment_id: row.score for row in starting_rows}
    shown = [{"row": row, "ceiling": tops[row.assignment_id],
              "step": _slider_step(tops[row.assignment_id], row.score),
              "changed": not row.made_up and row.score != starting_scores[row.assignment_id]}
             for row in rows]
    return {
        "sandbox_grade": "—" if grade is None else f"{score(grade)}%",
        "weighted": weighted,
        "limit_reached": made_up_count(rows) >= MAX_MADE_UP,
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
    form = TriedScoresForm(request.POST, rows, ceilings(starting_rows, rows))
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
        rows = adjusted(categories, starting_rows, rows, action, request.POST)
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
