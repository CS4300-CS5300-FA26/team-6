"""Behavior steps for setting up my categories in the grade sandbox."""
# pylint: disable=not-callable  # behave sets given/when/then at import; pylint sees placeholders
# pylint: disable=missing-function-docstring  # each step's decorator sentence documents it
from behave import given, then, when
from bs4 import BeautifulSoup

from features.steps.adjust_assignments_steps import STARTING_GRADE, grade, post, sliders
from features.steps.grade_sandbox_steps import shown, slider


def page(context):
    return BeautifulSoup(context.response.content, "html.parser")


def alerts(context):
    return [alert.get_text(" ", strip=True)
            for alert in page(context).find_all(attrs={"role": "alert"})]


def category_names(context):
    return [heading.get_text(strip=True)
            for heading in page(context).select("section.sandbox-category h2")]


def add_category(context, name, weight):
    return post(context, {"new-category-name": name, "new-category-weight": weight,
                          "action": "new-category"})


def add_made_up(context, category_id, name, points):
    return post(context, {f"new-{category_id}-name": name, f"new-{category_id}-points": points,
                          "action": f"add-{category_id}"})


# Add a category

@when('I add a "Participation" category worth 10% with an assignment in it')
def step_add_participation(context):
    add_category(context, "Participation", "10")
    add_made_up(context, "added-1", "Attendance", "10")


@when("I add an empty category")
def step_add_empty(context):
    add_category(context, "Labs", "20")


@when("I add a 16th category")
def step_add_sixteenth(context):
    for number in range(3, 16):
        add_category(context, f"Category {number}", "0")
    context.refused = context.client.post(context.sandbox_url, {
        "new-category-name": "One more", "new-category-weight": "0", "action": "new-category"},
        HTTP_HX_REQUEST="true")


@when("I add a category named like one I already have")
def step_add_taken_name(context):
    add_category(context, "exams", "10")


@when("I add a category with a name over 80 characters")
def step_add_long_name(context):
    add_category(context, "x" * 81, "10")


@when('I add a category worth "abc" percent')
def step_add_bad_weight(context):
    add_category(context, "Labs", "abc")


@then("the sandbox grade uses its weight")
def step_uses_its_weight(context):
    # Weights add to 110, so the extra 10 is extra credit: 95.2 + 1.0 * 10 = 105.2
    assert grade(context) == "105.2%"


@then('it\'s marked "Empty: not counted"')
def step_marked_empty(context):
    assert shown(context, id="total-added-1") == "Empty: not counted"
    assert grade(context) == STARTING_GRADE


@then("I'm told the limit is 15")
def step_told_limit_15(context):
    assert "The limit is 15 categories." in page(context).get_text()
    assert len(category_names(context)) == 15 and context.refused.status_code == 400


@then("I'm told there's already a category by that name")
def step_told_taken(context):
    assert alerts(context) == ["There's already a category called Exams."]
    assert category_names(context) == ["Exams", "Homework"]


@then("I'm told names are 1 to 80 characters")
def step_told_name_length(context):
    assert alerts(context) == ["Give it a name of 1 to 80 characters."]


@then("I'm told weights are a number from 0 to 100")
def step_told_weight_range(context):
    assert alerts(context) == [
        "Weights must be a number from 0 to 100, with at most 2 decimal places."]


# Edit a category

@when("I rename a category")
def step_rename(context):
    post(context, {"name-1": "Tests", "action": "rename-1"})


@when("I change the weight of a category")
def step_change_weight(context):
    post(context, {"weight-1": "0", "action": "weight-1"})


@when("I turn off a category")
def step_turn_off_category(context):
    post(context, {"action": "category_off-1"})


@when("I turn back on a category")
def step_turn_back_on(context):
    post(context, {"action": "off-12"})  # the final, on its own
    post(context, {"action": "category_off-1"})
    post(context, {"action": "category_on-1"})


@then("it shows the new name")
def step_shows_new_name(context):
    assert category_names(context) == ["Tests", "Homework"]


@then("the sandbox grade uses the new weight")
def step_uses_new_weight(context):
    # Exams at 0% count for nothing, so the grade is homework's 38 of 40
    assert grade(context) == "95%"


@then("it's greyed out, its assignments can't be changed, and the sandbox grade ignores it")
def step_greyed_out(context):
    exams = page(context).find("section", attrs={"aria-labelledby": "category-1"})
    assert "is-off" in exams["class"]
    assert all(found.has_attr("disabled") for found in exams.find_all("input", type="range"))
    assert not exams.find(class_="sandbox-assignments").find_all(["button", "select"])
    assert grade(context) == "95%"


@then("assignments I turned off one by one stay off")
def step_single_offs_stay_off(context):
    final = slider(context, "Final")
    assert not final.has_attr("name"), "The final was turned back on"
    # Exams count only the midterm, 86 of 100: 0.86 * 60 + 0.95 * 40 = 89.6
    assert grade(context) == "89.6%"


# Move an assignment

@when("I move an assignment to a different category")
def step_move(context):
    post(context, {"move-12": "2", "action": "move-12"})


@when("I move the last assignment out of a category")
def step_move_last_out(context):
    post(context, {"move-11": "2", "action": "move-11"})
    post(context, {"move-12": "2", "action": "move-12"})


@when("I reset an assignment after moving it")
def step_reset_after_moving(context):
    post(context, {"move-12": "2", "action": "move-12"})
    post(context, {"action": "reset-12"})


@then("the sandbox grade uses that category's weight for it")
def step_uses_that_weight(context):
    # Exams 86 of 100 and homework (18 + 20 + 200) of 240: 0.86 * 60 + 0.99167 * 40 = 91.27
    assert grade(context) == "91.27%"


@then('that category is marked "Empty: not counted"')
def step_that_one_empty(context):
    assert shown(context, id="total-1") == "Empty: not counted"


@then("it's back in its Canvas category")
def step_back_in_canvas_category(context):
    exams = page(context).find("section", attrs={"aria-labelledby": "category-1"})
    assert exams.find("input", attrs={"aria-label": "Score for Final"}) is not None
    assert grade(context) == STARTING_GRADE


# Delete a category

@when("I delete a category with only made-up assignments")
def step_delete_made_up_only(context):
    add_category(context, "Labs", "20")
    add_made_up(context, "added-1", "Lab 1", "10")
    post(context, {"action": "delete_category-added-1"})


@when("I delete a category with nothing in it")
def step_delete_empty(context):
    post(context, {"move-11": "2", "action": "move-11"})
    post(context, {"move-12": "2", "action": "move-12"})
    post(context, {"action": "delete_category-1"})


@when("I delete a category with Canvas assignments")
def step_delete_with_canvas(context):
    post(context, {"action": "delete_category-1"})


@when("I go to delete a category")
def step_go_to_delete(context):
    context.delete = page(context).find("button", attrs={"aria-label": "Delete the Exams category"})


@then("it and its made-up assignments are gone")
def step_gone_with_made_up(context):
    assert category_names(context) == ["Exams", "Homework"]
    assert "Lab 1" not in page(context).get_text()
    assert grade(context) == STARTING_GRADE


@then("it's gone until I reset the sandbox")
def step_gone_until_reset(context):
    assert category_names(context) == ["Homework"]
    post(context, {"action": "reset-all"})
    assert category_names(context) == ["Exams", "Homework"]


@then("I'm told to move them or turn the category off instead")
def step_told_to_move_them(context):
    assert alerts(context) == [
        "Move its Canvas assignments out first, or turn the category off instead."]
    assert category_names(context) == ["Exams", "Homework"]


@then("I'm asked to confirm, and told a Canvas category comes back when I reset the sandbox "
      "or one of its assignments")
def step_asked_to_confirm_delete(context):
    assert context.delete is not None, "No Delete button for Exams"
    assert context.delete["hx-confirm"] == (
        "Delete Exams? Its made-up assignments go too. A Canvas category "
        "comes back with Reset to Canvas, or when you reset one of its assignments.")


# Weights

@given("my weights add up to 80")
def step_weights_80(context):
    post(context, {"weight-1": "40", "action": "weight-1"})


@given("my weights add up to 105")
def step_weights_105(context):
    add_category(context, "Participation", "5")
    add_made_up(context, "added-1", "Attendance", "10")


@given("my weights are 33.33%, 33.33%, and 33.34%")
def step_weights_thirds(context):
    post(context, {"weight-1": "33.33", "action": "weight-1"})
    post(context, {"weight-2": "33.33", "action": "weight-2"})
    add_category(context, "Labs", "33.34")
    add_made_up(context, "added-1", "Lab 1", "10")


@then("the sandbox grade scales the weights to 100%")
def step_scaled_to_100(context):
    # (0.95333 * 40 + 0.95 * 40) / 80 = 95.17
    assert grade(context) == "95.17%"


@then("the extra 5% counts as extra credit")
def step_extra_five(context):
    assert grade(context) == "100.2%"  # 95.2 + 1.0 * 5


@then("I see no weights note")
def step_no_weights_note(context):
    assert page(context).find(id="weights-note") is None


# Total points and weights

@when("I switch the course to total points")
def step_switch_to_points(context):
    post(context, {"action": "mode-points"})


@when("I switch the course to weights again")
def step_switch_back(context):
    post(context, {"weight-1": "50", "action": "weight-1"})
    post(context, {"action": "mode-points"})
    post(context, {"action": "mode-weights"})


@then("the sandbox grade ignores category weights")
def step_ignores_weights(context):
    assert grade(context) == "95.29%"  # (86 + 200 + 18 + 20) of 340


@then("my weights are where I left them")
def step_weights_kept(context):
    weight = page(context).find("input", attrs={"name": "weight-1"})
    assert weight is not None and weight["value"] == "50"
    # (0.95333 * 50 + 0.95 * 40) / 90 = 95.19
    assert grade(context) == "95.19%"


# Reset the sandbox

@given("I changed my categories")
def step_changed_categories(context):
    add_category(context, "Labs", "20")
    post(context, {"action": "mode-points"})


@then("I'm asked to confirm first")
def step_asked_to_confirm_reset(context):
    reset = page(context).find("button", attrs={"value": "reset-all"})
    assert reset is not None and reset.get("hx-confirm")


@then("my categories and grading mode are back to what Canvas has")
def step_categories_back(context):
    assert category_names(context) == ["Exams", "Homework"]
    assert page(context).find("input", attrs={"name": "weight-1"}) is not None
    assert grade(context) == STARTING_GRADE
    assert sliders(context.response), "No sliders after the reset"
