"""The grade sandbox page: try scores on my assignments and watch my grade change."""
from django.contrib.auth.decorators import login_required
from django.shortcuts import render
from django.views.decorators.debug import sensitive_variables

from accounts.canvas_client import get_course_grade, list_assignment_groups
from .grades import current_grade
from .sandbox import sandbox_grade, starting_sandbox
from .templatetags.scores import score
from .views import _current_courses, _load_from_canvas

TEMPLATE = "courses/grade_sandbox.html"


def _sandbox_context(canvas_course, groups):
    """The page's categories, rows, and grades, starting from my real Canvas grades."""
    categories, rows = starting_sandbox(groups)
    weighted = canvas_course.get("apply_assignment_group_weights", False)
    weights = {category.id: category.weight for category in categories}
    grade = sandbox_grade(weights, rows, weighted=weighted)
    return {
        "canvas_grade": current_grade(canvas_course),
        "sandbox_grade": "—" if grade is None else f"{score(grade)}%",
        "weighted": weighted,
        "categories": [
            {"category": category, "rows": [row for row in rows if row.category == category.id]}
            for category in categories
        ],
    }


@login_required
def grade_sandbox(request, course_id):
    """Show one current course's grade sandbox, starting from my real Canvas grades."""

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
    context = dict(state)
    if found:
        course, canvas_course, groups = found
        context.update(_sandbox_context(canvas_course, groups), course=course)
    return render(request, TEMPLATE, context)
