"""The grade sandbox page: try scores on my assignments and watch my grade change."""
from django.contrib.auth.decorators import login_required
from django.http import HttpResponse

# pylint: disable-next=unused-import  # the page loads these once it's written
from accounts.canvas_client import get_course_grade, list_assignment_groups


@login_required
def grade_sandbox(request, course_id):  # pylint: disable=unused-argument
    """Not written yet: an empty page so every test fails on its assertion."""
    return HttpResponse("")
