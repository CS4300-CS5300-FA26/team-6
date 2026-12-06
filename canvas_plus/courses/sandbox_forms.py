"""What the grade sandbox accepts when I type: scores, points, max points, and names."""
import re
import unicodedata

from django import forms

from accounts.canvas_client import MAX_ASSIGNMENT_POINTS

MAX_PROBLEM = ("Max points must be a number more than 0 and up to 10,000, "
               "with at most 2 decimal places.")
NAME_PROBLEM = "Give it a name of 1 to 80 characters."
POINTS_PROBLEM = ("Points must be a number more than 0 and up to 10,000, "
                  "with at most 2 decimal places.")
WEIGHT_PROBLEM = "Weights must be a number from 0 to 100, with at most 2 decimal places."
# Digits with up to 2 decimal places, like 25, 7.5, or .25, so the rounded label always
# shows what I typed. Python's float() also takes 1_000, 1e3, and other scripts' digits,
# which nobody types as points.
PLAIN_NUMBER = re.compile(r"[0-9]+(\.[0-9]{0,2})?|\.[0-9]{1,2}")


def is_control_character(character):
    """Hidden characters like NUL or a line break, which would show oddly or not at all."""
    return unicodedata.category(character) == "Cc"


def without_control_characters(text):
    """What I typed, safe to show back to me in a box."""
    return "".join(character for character in text or "" if not is_control_character(character))


def _same_name(name):
    """A name as I'd read it: case and extra spaces don't make two names different."""
    return " ".join(name.split()).casefold()


def taken_by(name, names):
    """The name already in use that reads the same as this one, or None."""
    return next((taken for taken in names if _same_name(taken) == _same_name(name)), None)


def taken_problem(taken):
    """What to tell me when another category already has the name."""
    return f"There's already a category called {taken}."


class NameField(forms.CharField):
    """A name of 1 to 80 characters, without hidden control characters."""

    def __init__(self):
        super().__init__(max_length=80)

    def validate(self, value):
        super().validate(value)
        if any(map(is_control_character, value)):
            raise forms.ValidationError("Names can't have control characters.")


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


class WeightField(PointsField):
    """A category's weight: a plain number from 0 to 100 percent."""

    def __init__(self):
        super().__init__(top=100, zero_allowed=True)


class MadeUpForm(forms.Form):
    """A made-up assignment to add to one category; its prefix names the category."""

    name = NameField()
    points = PointsField()
    extra_credit = forms.BooleanField(required=False)

    def problems(self):
        """What's wrong, in the order the boxes appear."""
        return [problem for field, problem in (("name", NAME_PROBLEM), ("points", POINTS_PROBLEM))
                if field in self.errors]


class CategoryForm(forms.Form):
    """A category to add: a name no other category has, and a weight when weights count."""

    name = NameField()
    weight = WeightField()

    def __init__(self, data, names, weighted):
        super().__init__(data, prefix="new-category")
        self.names = names
        self.taken = None
        if not weighted:
            del self.fields["weight"]

    def clean_name(self):
        """Two categories with one name couldn't be told apart in the sandbox."""
        name = self.cleaned_data["name"]
        self.taken = taken_by(name, self.names)
        if self.taken:
            raise forms.ValidationError("That name is taken.", code="taken")
        return name

    def problems(self):
        """What's wrong, in the order the boxes appear."""
        problems = []
        if "name" in self.errors:
            problems.append(taken_problem(self.taken) if self.taken else NAME_PROBLEM)
        if "weight" in self.errors:
            problems.append(WEIGHT_PROBLEM)
        return problems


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
