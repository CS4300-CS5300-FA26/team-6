"""Finding and discarding study plans that no longer fit the student's availability or due dates.

A plan is out of date when one of its sessions that has not started yet is
outside the student's availability, or ends after its assignment is due (unless
the session was scheduled late on purpose). Sessions that have ended or are in
progress are not checked: changing the plan cannot help them.
"""

from django.utils import timezone

# study_plan has no __init__.py, so pylint cannot resolve these app imports.
# pylint: disable=import-error
from study_plan.availability_windows import prepare_availability_windows
from study_plan.models import StudyPlan, StudySession


def _when(moment):
    """ "Thursday at 10:00 AM" in the project's time zone. %-I does not work on Windows."""
    local = timezone.localtime(moment)
    return f"{local:%A} at {local.hour % 12 or 12}:{local:%M %p}"


def out_of_date_reasons(user, now):
    """{plan: ["reason", ...]} for this user's plans that are out of date at now.

    Two queries: the user's availability, and their sessions with plans and assignments.
    Reasons come in session start order, availability before due date.
    """
    windows = prepare_availability_windows(user, now=now)
    sessions = (
        StudySession.objects.filter(plan__user=user, start__gte=now)  # pylint: disable=no-member
        .select_related("plan", "assignment")
        .order_by("start")
    )
    reasons = {}
    for session in sessions:
        title = session.assignment.title
        due = session.assignment.due_date
        if not any(start <= session.start and session.end <= end for start, end in windows):
            reasons.setdefault(session.plan, []).append(
                f'my "{title}" session on {_when(session.start)} is outside my availability'
            )
        if not session.late and due is not None and session.end > due:
            reasons.setdefault(session.plan, []).append(
                f'my "{title}" session on {_when(session.start)} '
                f'ends after its due date, {_when(due)}'
            )
    return reasons


def discard_out_of_date_plans(user, now, shown_plan_ids):
    """Delete the plans the student was shown that are still out of date; return how many.

    shown_plan_ids are the form's values, so they are strings and may be junk. Comparing
    them with str(plan.pk) means junk matches nothing, with no conversion that can fail.
    A plan that went out of date after the page loaded was never shown, so it is kept.
    """
    shown = set(shown_plan_ids)
    stale = [plan.pk for plan in out_of_date_reasons(user, now) if str(plan.pk) in shown]
    # Filtering by user again means a mistake above can never reach another student's plans.
    _, deleted = StudyPlan.objects.filter(  # pylint: disable=no-member
        user=user, pk__in=stale
    ).delete()
    return deleted.get("study_plan.StudyPlan", 0)  # the total also counts cascaded sessions
