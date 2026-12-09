"""Behavior steps for adjusting my assignments in the grade sandbox."""
# pylint: disable=not-callable  # behave sets given/when/then at import; pylint sees placeholders
# pylint: disable=missing-function-docstring  # each step's decorator sentence documents it
from behave import given, then, when
from bs4 import BeautifulSoup

from features.steps.grade_sandbox_steps import GRADED_COURSES, points_earned, shown, slider

# The starting sandbox: exams (86 + 200) of 300 and homework (18 + 20) of 40,
# so 0.9533 * 60 + 0.95 * 40 = 95.2
STARTING_GRADE = "95.2%"


def sliders(response):
    """Each movable slider's name and value on a drawn sandbox, as the form sends them."""
    page = BeautifulSoup(response.content, "html.parser")
    return {found["name"]: found["value"] for found in page.find_all("input", type="range")
            if found.get("name") and not found.has_attr("disabled")}


def post(context, data):
    """Send a slider change or a click the way htmx does: every slider's value goes too."""
    if not hasattr(context, "sliders"):
        context.sliders = sliders(context.response)
    sent = {**context.sliders, **data}
    context.response = context.client.post(context.sandbox_url, sent, HTTP_HX_REQUEST="true")
    assert context.response.status_code == 200, f"{data} was refused"
    if "action" in data:  # a click redraws the sandbox and its sliders
        context.sliders = sliders(context.response)
    else:
        context.sliders = {**context.sliders, **data}
    return context.response


def grade(context):
    return shown(context, id="sandbox-grade")


def add_made_up(context, category_id, name, points, extra_credit=False):
    data = {f"new-{category_id}-name": name, f"new-{category_id}-points": points,
            "action": f"add-{category_id}"}
    if extra_credit:
        data[f"new-{category_id}-extra_credit"] = "on"
    return context.client.post(context.sandbox_url, data, HTTP_HX_REQUEST="true")


@given("a locked graded assignment")
def step_locked_graded(context):
    context.assignment = 11  # the midterm, graded 86 of 100


@given("an assignment I changed")
def step_assignment_i_changed(context):
    post(context, {"score-12": "100"})  # the final, lowered from 200
    context.assignment = 12


@when("I try to move it")
def step_try_to_move(context):
    context.page, context.before = context.response, grade(context)
    post(context, {f"score-{context.assignment}": "0"})


@when("I unlock it")
def step_unlock(context):
    context.before = grade(context)
    post(context, {"action": f"unlock-{context.assignment}"})


@when("I lock it")
def step_lock(context):
    context.before = grade(context)
    post(context, {"action": f"lock-{context.assignment}"})


@then("I'm told to unlock it first")
def step_told_to_unlock(context):
    page = BeautifulSoup(context.page.content, "html.parser")
    midterm = page.find("input", attrs={"aria-label": "Score for Midterm"})
    assert midterm is not None and midterm.has_attr("disabled")
    assert "Unlock it to try a score" in midterm.find_parent(class_="sandbox-assignment").get_text()
    assert grade(context) == context.before


@then("the sandbox grade doesn't change until I move it")
def step_grade_waits_for_a_move(context):
    assert grade(context) == context.before
    post(context, {"score-11": "50"})
    assert grade(context) != context.before


@then("it keeps my score")
def step_keeps_my_score(context):
    final = slider(context, "Final")
    assert final.has_attr("disabled") and final["value"] == "100"
    post(context, {"score-12": "200"})
    assert grade(context) == context.before


@given("Canvas gave me 12 out of 10 on an assignment")
def step_canvas_gave_twelve(context):
    # Canvas now sends a course where HW 1 is 12 of 10; reopening reads it again.
    context.canvas_groups.return_value = GRADED_COURSES[
        "gave me 12 out of 10 on an assignment"][0]
    context.response = context.client.get(context.sandbox_url)


@when("I unlock it and lower its score")
def step_unlock_and_lower(context):
    context.unlocked = post(context, {"action": "unlock-21"})
    post(context, {"score-21": "5"})


@then("I can raise it back to 12")
def step_raise_back(context):
    post(context, {"score-21": "12"})
    assert shown(context, id="value-21") == "12 / 10"


@then("its max of 10 is marked on the slider")
def step_max_marked(context):
    page = BeautifulSoup(context.unlocked.content, "html.parser")
    homework = page.find("input", attrs={"aria-label": "Score for HW 1"})
    assert homework is not None and homework["max"] == "12"
    ticks = page.find(id=homework.get("list"))
    assert ticks is not None and [tick["value"] for tick in ticks.find_all("option")] == ["10"]


@when("I turn off one assignment")
def step_turn_off_one(context):
    post(context, {"action": "off-12"})


@when("I turn off every assignment")
def step_turn_off_every(context):
    for assignment_id in (11, 12, 21, 22):
        post(context, {"action": f"off-{assignment_id}"})


@then("the sandbox grade shows a grade that ignores it")
def step_grade_ignores_it(context):
    # Exams count only the midterm, 86 of 100: 0.86 * 60 + 0.95 * 40 = 89.6
    assert grade(context) == "89.6%"


@when("I lower an assignment's max below its score")
def step_lower_max(context):
    post(context, {"score-12": "200", "max-12": "150", "action": "max-12"})


@then("its score drops to the new max")
def step_score_drops(context):
    final = slider(context, "Final")
    assert (final["value"], final["max"]) == ("150", "150")


@when("I type an exact score for an assignment")
def step_type_a_score(context):
    post(context, {"typed-12": "150.5", "action": "type-12"})


@then("its slider and the sandbox grade use that score")
def step_typed_score_used(context):
    assert slider(context, "Final")["value"] == "150.5"
    # Exams (86 + 150.5) of 300 is 78.83%: 0.78833 * 60 + 0.95 * 40 = 85.3
    assert grade(context) == "85.3%"


@when("I add a made-up final worth 100 points")
def step_add_made_up_final(context):
    context.response = add_made_up(context, 1, "Made-up final", "100")


@when("I add a 5-point extra credit assignment")
def step_add_extra_credit(context):
    context.before = shown(context, id="total-2")
    context.response = add_made_up(context, 2, "Bonus quiz", "5", extra_credit=True)


@when("I delete a made-up assignment")
def step_delete_made_up(context):
    context.response = add_made_up(context, 1, "Made-up final", "100")
    name = slider(context, "Made-up final")["name"]
    post(context, {"action": f"delete-{name.removeprefix('score-')}"})


@when("I try to add a 26th made-up assignment")
def step_add_twenty_sixth(context):
    for number in range(1, 26):
        context.response = add_made_up(context, 1, f"Project {number}", "10")
        assert context.response.status_code == 200, f"Project {number} wasn't added"
    context.refused = add_made_up(context, 1, "Project 26", "10")


@then("it starts at full marks and counts toward my grade")
def step_full_marks_and_counts(context):
    final = slider(context, "Made-up final")
    assert not final.has_attr("disabled") and final["value"] == final["max"] == "100"
    # Exams (86 + 200 + 100) of 400 is 96.5%: 0.965 * 60 + 0.95 * 40 = 95.9
    assert grade(context) == "95.9%"


@then("its category gains 5 points without raising the total possible")
def step_gains_five(context):
    after = shown(context, id="total-2")
    assert points_earned(after) == points_earned(context.before) + 5
    assert after.split(" / ")[1] == context.before.split(" / ")[1]


@then("it's gone and the sandbox grade ignores it")
def step_gone(context):
    page = BeautifulSoup(context.response.content, "html.parser")
    assert page.find("input", attrs={"aria-label": "Score for Made-up final"}) is None
    assert grade(context) == STARTING_GRADE


@then("I'm told the limit is 25")
def step_told_the_limit(context):
    assert "The limit is 25 made-up assignments." in context.response.content.decode()
    assert context.refused.status_code == 400


@given("I changed several assignments")
def step_changed_several(context):
    post(context, {"action": "unlock-11"})
    post(context, {"score-11": "50", "score-12": "100"})


@when("I reset one assignment")
def step_reset_one(context):
    post(context, {"action": "reset-12"})


@when("I reset the sandbox")
def step_reset_sandbox(context):
    post(context, {"action": "reset-all"})


@then("one assignment is back to what Canvas has")
def step_one_back(context):
    final, midterm = slider(context, "Final"), slider(context, "Midterm")
    assert (final["value"], final["max"]) == ("200", "200")
    assert midterm["value"] == "50", "Resetting the final changed the midterm too"


@then("the sandbox is back to what Canvas has")
def step_sandbox_back(context):
    midterm = slider(context, "Midterm")
    assert midterm.has_attr("disabled") and midterm["value"] == "86"
    assert slider(context, "Final")["value"] == "200"
    assert grade(context) == STARTING_GRADE
