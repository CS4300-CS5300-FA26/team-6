"""Behave steps for telling a student their study plan is out of date (issue #53)."""
# pylint: disable=not-callable  # behave sets given/when/then at import; pylint sees placeholders
# pylint: disable=missing-function-docstring  # each step's decorator sentence documents it

from datetime import datetime, timedelta
from unittest.mock import patch

from behave import given, when, then
from bs4 import BeautifulSoup
from django.contrib.auth import get_user_model
from django.urls import reverse
from django.utils import timezone

from assignments.models import Assignment
from study_plan.models import StudyPlan, StudySession

# Copied from availability_grid_steps.py: importing a step file runs its decorators twice.
DAY_NAMES = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]
INDICATOR = ".plan-out-of-date"  # the warning's fixed class, so reworded text cannot hide it


# Helpers

def day_date(context, name):
    """A day name like "Thursday" or "next Monday" as a date in the week of the fixed today."""
    monday = context.today - timedelta(days=context.today.weekday())
    if name.startswith("next "):
        return monday + timedelta(days=7 + DAY_NAMES.index(name[len("next "):]))
    return monday + timedelta(days=DAY_NAMES.index(name))


def moment(context, day, clock):
    """ "Thursday" and "10:00 AM" as an aware datetime in the project's time zone."""
    time_of_day = datetime.strptime(clock, "%I:%M %p").time()
    return timezone.make_aware(datetime.combine(day_date(context, day), time_of_day))


def other_student(context):
    """The same other student the grid steps use, if one of them already made one."""
    if not hasattr(context, "other_user"):
        context.other_user = get_user_model().objects.create_user(
            username="behave_other_plan_student", password="test-password-123"
        )
    return context.other_user


def new_assignment(user, title, due):
    return Assignment.objects.create(
        user=user,
        title=title,
        course="CS4300",
        canvas_course_id=1,
        canvas_assignment_id=Assignment.objects.count() + 1,
        due_date=due,
    )


def new_plan(user, assignment, start, end, late=False):
    """A plan of its own with one session: each "I have a study plan" line is a separate plan."""
    plan = StudyPlan.objects.create(user=user)
    StudySession.objects.create(plan=plan, assignment=assignment, start=start, end=end, late=late)
    return plan


def span(context, day, start, end):
    """ "Thursday", "10:00 AM", "11:00 AM" as aware (start, end) datetimes."""
    return moment(context, day, start), moment(context, day, end)


def my_assignment(context, title):
    return Assignment.objects.get(user=context.user, title=title)


def page_soup(context):
    assert context.response.status_code == 200, context.response.status_code
    return BeautifulSoup(context.response.content, "html.parser")


def has_plan(user, title):
    return StudyPlan.objects.filter(user=user, sessions__assignment__title=title).exists()


# Givens

# Not "it is {when}": that would also match course_hub.feature's
# "it is Wednesday, November 11 at 5:00 PM in Denver". The year keeps them apart.
@given("it is {weekday}, {month} {day:d}, {year:d} at {clock}")
# pylint: disable-next=too-many-arguments,too-many-positional-arguments  # one per pattern field
def step_clock(context, weekday, month, day, year, clock):
    """Fix the moment. localdate() reads now(), so today follows from this one patch.

    context.today is set here too, so day names never depend on this step running
    before "I am logged in as a student", which also sets it.
    """
    fixed = datetime.strptime(f"{month} {day} {year} {clock}", "%B %d %Y %I:%M %p")
    assert f"{fixed:%A}" == weekday, f"{month} {day}, {year} is a {fixed:%A}, not a {weekday}"
    patcher = patch("django.utils.timezone.now", return_value=timezone.make_aware(fixed))
    patcher.start()
    context.add_cleanup(patcher.stop)
    context.today = fixed.date()


@given('"{title}" is due on {day} at {clock}')
def step_due(context, title, day, clock):
    new_assignment(context.user, title, moment(context, day, clock))


@given('I have a study plan with a session for "{title}" on {day} from {start} to {end}')
def step_my_plan(context, title, day, start, end):
    new_plan(context.user, my_assignment(context, title), *span(context, day, start, end))


@given('I have a study plan with a late session for "{title}" on {day} from {start} to {end}')
def step_my_late_plan(context, title, day, start, end):
    start_at, end_at = span(context, day, start, end)
    new_plan(context.user, my_assignment(context, title), start_at, end_at, late=True)


@given(
    'another student has a study plan with a session for "{title}" on {day} from {start} to {end}'
)
def step_other_plan(context, title, day, start, end):
    user = other_student(context)
    start_at, end_at = span(context, day, start, end)
    assignment = new_assignment(user, title, end_at + timedelta(days=7))  # due well after
    new_plan(user, assignment, start_at, end_at)


# Whens

@when('the due date for "{title}" moves to {day} at {clock}')
def step_due_date_moves(context, title, day, clock):
    """Change the due date as the Canvas sync would, straight on the stored assignment."""
    updated = Assignment.objects.filter(user=context.user, title=title).update(
        due_date=moment(context, day, clock)
    )
    assert updated == 1, f"expected one assignment called {title}, updated {updated}"


@when("I discard my out-of-date study plans")
def step_discard(context):
    """Open the page and use the discard form its warning shows, as a browser would."""
    step_see_warning(context)
    step_submit_shown_form(context)


@when("I open the Study Plan page and see the out-of-date warning")
def step_see_warning(context):
    """Keep the warning's discard form, as an open browser tab would; no form fails the step."""
    context.response = context.client.get(reverse("availability:list"))
    form = page_soup(context).select_one(f"{INDICATOR} form")
    assert form is not None and form.get("action"), "the out-of-date warning has no discard form"
    assert form.get("method", "").lower() == "post", "the discard form does not POST"
    context.shown_discard_form = form


@when("I press Discard on the warning I saw")
def step_submit_shown_form(context):
    """Post the kept form's own inputs, even if things changed since it loaded."""
    form = context.shown_discard_form
    # The test client adds no CSRF check, so only the plan IDs matter here.
    plan_ids = [i["value"] for i in form.select('input[name="plan"]')]
    context.response = context.client.post(form["action"], {"plan": plan_ids})
    assert context.response.status_code == 302, context.response.status_code
    assert context.response.url == reverse("availability:list"), context.response.url


@when("I follow a plain link to discard my out-of-date study plans")
def step_discard_by_link(context):
    context.response = context.client.get(reverse("availability:discard_out_of_date"))


# Thens

@then("I am told my study plan is out of date because {reason}")
def step_told_out_of_date(context, reason):
    indicator = page_soup(context).select_one(f'{INDICATOR}[role="status"]')
    assert indicator is not None, 'no out-of-date warning with role="status" on the page'
    # BeautifulSoup decodes entities, so "HW3" matches Django's &quot;HW3&quot;.
    text = " ".join(indicator.get_text().split())
    assert reason in text, f"reason {reason!r} not in warning {text!r}"


@then("I am not told that any study plan is out of date")
def step_not_told(context):
    indicator = page_soup(context).select_one(INDICATOR)
    assert indicator is None, f"warning shown: {' '.join(indicator.get_text().split())!r}"


@then("the visit is refused")
def step_refused(context):
    assert context.response.status_code == 405, context.response.status_code


@then('my study plan for "{title}" is gone')
def step_plan_gone(context, title):
    assert not has_plan(context.user, title), f"my plan for {title} is still there"


@then('my study plan for "{title}" is kept')
def step_plan_kept(context, title):
    assert has_plan(context.user, title), f"my plan for {title} was deleted"


@then('the other student\'s study plan for "{title}" is kept')
def step_other_plan_kept(context, title):
    assert has_plan(context.other_user, title), f"the other student's plan for {title} was deleted"
