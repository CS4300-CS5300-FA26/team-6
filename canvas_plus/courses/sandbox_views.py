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
from .models import SavedSandbox
from .sandbox import (Sandbox, SandboxCategory, SandboxRow, category_totals, sandbox_grade,
                      starting_sandbox, weight_used)
from .sandbox_actions import (MAX_MADE_UP, Refused, adjusted, category_limit_reached, ceilings,
                              deleted_from_canvas, made_up_count)
from .sandbox_forms import TriedScoresForm
from .sandbox_saved import updated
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


# The saved sandbox's shape; one saved by an older version starts over from Canvas.
# Saves in the database use it too, so raising it drops every student's saved setup.
SAVED_VERSION = 2


def _kept(sandbox):
    return {"weighted": sandbox.weighted,
            "categories": [asdict(category) for category in sandbox.categories],
            "rows": [asdict(row) for row in sandbox.rows]}


def _restored(kept):
    return Sandbox([SandboxCategory(**category) for category in kept["categories"]],
                   [SandboxRow(**row) for row in kept["rows"]], kept["weighted"])


def _setup(starting, current):
    """The starting and current sandbox as the session and a save both keep them."""
    return {"version": SAVED_VERSION, "starting": _kept(starting), "current": _kept(current)}


def _save_sandbox(request, course_id, starting, current, notes):
    """Keep the starting sandbox so sliders only need to send the scores I try.

    notes say what Canvas changed since my save, until I save again or reset.
    """
    request.session[_session_key(course_id)] = {**_setup(starting, current), "notes": notes}


def _save_current(request, course_id, sandbox, notes):
    """Keep my current sandbox, so a click can redraw it with what I've tried."""
    saved = request.session[_session_key(course_id)]
    saved["current"] = _kept(sandbox)
    saved["notes"] = notes
    request.session[_session_key(course_id)] = saved


def _readable(saved):
    """The starting and current sandbox in a kept setup, or None if there isn't one."""
    # An older sandbox is missing what this version changes: before #164 it had no locks,
    # so reading it would unlock graded scores, and before #165 its current copy had no
    # categories. It starts over from Canvas instead.
    if saved is None or saved.get("version") != SAVED_VERSION:
        return None
    return _restored(saved["starting"]), _restored(saved["current"])


def _saved_sandbox(request, course_id):
    """The starting and current sandbox kept for this course, or None if there isn't one."""
    return _readable(request.session.get(_session_key(course_id)))


def _my_save(user, course_id):
    """What I last saved for this course with Save, or None."""
    return SavedSandbox.objects.filter(user=user, course_id=course_id).first()


def _save_status(save, starting, current):
    """"Saved" when my sandbox is what I saved, "Unsaved changes" when it isn't, and nothing
    for a sandbox I haven't saved or changed."""
    if save is not None and save.setup == _setup(starting, current):
        return "Saved"
    return "Unsaved changes" if save is not None or current != starting else ""


def _slider_step(ceiling, tried):
    """A point at a time when the slider's top and score are whole, so 6 of 10 is easy.

    Otherwise any step: a browser snaps a slider to its step, which would quietly change
    a score like 10.6667 or 9.99.
    """
    return 1 if float(ceiling).is_integer() and float(tried).is_integer() else "any"


def _total_text(category, total, rows):
    """A category's points earned of points possible, as shown in its header."""
    if not category.counts:
        return "Turned off: not counted"
    if not rows:
        return "Empty: not counted"
    if total is None or not total[1]:
        return "Nothing counted"
    return f"{score(total[0])} / {score(total[1])}"


def _weights_note(sandbox, rows):
    """What the grade does with weights that don't add to 100, or None when they do."""
    used = weight_used({category.id: category.weight for category in sandbox.categories}, rows)
    if not sandbox.weighted or used is None or used == 100:
        return None
    if not used:
        return ("Weights add to 0%, so nothing counts toward your grade. "
                "Give a category some weight.")
    if used < 100:
        return f"Weights add to {score(used)}%. Canvas scales them up to 100%."
    return (f"Weights add to {score(used)}%. The extra {score(used - 100)}% counts as extra "
            "credit, as in Canvas. If your syllabus adds to 100%, lower another category.")


def _results(starting, current):
    """The grade, category totals, and rows to show, marking rows I've changed."""
    rows = current.counted_rows()
    grade = sandbox_grade({category.id: category.weight for category in current.categories},
                          rows, weighted=current.weighted)
    totals = category_totals(rows)
    tops = ceilings(starting.rows, rows)
    started = {row.assignment_id: row for row in starting.rows}
    shown = [{"row": row, "ceiling": tops[row.assignment_id],
              "step": _slider_step(tops[row.assignment_id], row.score),
              "changed": not row.made_up and row.score != started[row.assignment_id].score,
              "moved": not row.made_up and row.category != started[row.assignment_id].category}
             for row in rows]
    # Resetting an assignment brings back its Canvas category, so only these can come back that way
    canvas_homes = {row.category for row in starting.rows}
    categories = []
    for category in current.categories:
        in_category = [item for item in shown if item["row"].category == category.id]
        categories.append({"category": category, "rows": in_category,
                           "total": _total_text(category, totals.get(category.id), in_category),
                           "has_canvas_assignments": category.id in canvas_homes})
    return {
        "sandbox_grade": "—" if grade is None else f"{score(grade)}%",
        "weighted": current.weighted,
        "weights_note": _weights_note(current, rows),
        "limit_reached": made_up_count(rows) >= MAX_MADE_UP,
        "category_limit_reached": category_limit_reached(starting, current),
        "deleted_from_canvas": bool(deleted_from_canvas(starting, current)),
        # About Canvas, so made-up assignments don't change it
        "no_assignments": not starting.rows,
        "categories": categories,
    }


def _recalculate(request, course_id):
    """Recalculate with the scores I'm trying, after any click; Canvas isn't asked again.

    A slider only updates the grade and labels; a click saves and redraws the whole sandbox.
    """
    saved = _saved_sandbox(request, course_id)
    if saved is None:
        return HttpResponse(headers={"HX-Redirect": reverse("grade_sandbox", args=[course_id])})
    starting, current = saved
    # Only assignments I can move take a score, so a turned-off category's sliders are ignored
    counted = current.counted_rows()
    form = TriedScoresForm(request.POST, counted, ceilings(starting.rows, counted))
    if not form.is_valid():
        return HttpResponseBadRequest("Each score must be a number from 0 to its max points.")
    current = replace(current, rows=[replace(row, score=form.tried(seen))
                                     for row, seen in zip(current.rows, counted)])
    action = request.POST.get("action")
    if action is None:
        # A slider keeps nothing: a click sends every slider's value anyway, and a slow
        # slider request saved after a click would undo it.
        return render(request, RESULTS_TEMPLATE, {
            **_results(starting, current), "course": {"id": course_id},
            "save_status": _save_status(_my_save(request.user, course_id), starting, current)})
    shown = {}
    notes = request.session[_session_key(course_id)].get("notes", [])
    try:
        current = adjusted(starting, current, action, request.POST)
        if action == "save":
            SavedSandbox.objects.update_or_create(user=request.user, course_id=course_id,
                                                  defaults={"setup": _setup(starting, current)})
            notes = []  # what I see now is saved, so Canvas has changed nothing since
        elif action == "reset-all":
            SavedSandbox.objects.filter(user=request.user, course_id=course_id).delete()
            notes = []
    except Refused as refused:
        # Redrawn with the reason, like a Django form shown again; htmx skips a 400's body
        shown = refused.shown
        current = refused.sandbox or current
    if current is None:
        return HttpResponseBadRequest("That change isn't possible in this sandbox.")
    _save_current(request, course_id, current, notes)
    # A weight's arrows send each step, so the boxes I'm editing stay open for the next one
    verb, _, target = action.partition("-")
    edited = target if verb in {"rename", "weight"} else None
    return render(request, BODY_TEMPLATE, {
        **_results(starting, current), **shown, "edited": edited, "course": {"id": course_id},
        "save_status": _save_status(_my_save(request.user, course_id), starting, current),
        "canvas_notes": notes})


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
            sandbox = Sandbox(*starting_sandbox(groups),
                              canvas_course.get("apply_assignment_group_weights", False))
            save = _my_save(request.user, course_id)
            saved = _readable(save.setup) if save else None
            # What I saved, with anything Canvas changed since; or Canvas's sandbox
            current, notes = updated(*saved, sandbox) if saved else (sandbox, [])
            _save_sandbox(request, course_id, sandbox, current, notes)
            context.update(_results(sandbox, current), canvas_grade=canvas_grade,
                           save_status=_save_status(save, sandbox, current), canvas_notes=notes)
    return render(request, TEMPLATE, context)
